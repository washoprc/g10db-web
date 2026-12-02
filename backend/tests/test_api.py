"""API の基本動作テスト（デモモード）。"""

import os
import struct
from pathlib import Path

os.environ["USE_DEMO"] = "1"


def _resolveConfigRoot() -> str:
    """ホスト / コンテナ双方で有効な config ルートを返す。"""
    candidates = [
        os.environ.get("CONFIG_ROOT"),
        os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "config")),
        "/app/config",
    ]
    for candidate in candidates:
        if candidate and Path(candidate).is_dir():
            return candidate
    return candidates[1] or "/app/config"


os.environ["CONFIG_ROOT"] = _resolveConfigRoot()

from fastapi.testclient import TestClient

from app.main import app
from app.services.readshot import parseReadshot
from app.services.processors import applyHa, applyNl
from app.services.readshot import ShotTrace
import numpy as np

client = TestClient(app)


def testHealth() -> None:
    """ヘルスチェックが ok を返す。"""
    response = client.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["demoMode"] is True


def testLatestShots() -> None:
    """最新ショット検索（クラシック ShowTable パネル付き）。

    最新 N 件は昇順（最古が先頭）で返す。
    """
    response = client.get("/api/shots/latest?limit=3")
    assert response.status_code == 200
    body = response.json()
    assert body["mode"] == "latest"
    assert body["count"] == 3
    shotNos = [item["shotNo"] for item in body["items"]]
    assert shotNos == [262063, 262064, 262065]
    assert shotNos == sorted(shotNos)
    assert len(body["groupNames"]) == 25
    assert body["groupNames"][0] == "Main"
    assert body["groupNames"][1] == "Coil"
    assert body["groupNames"][-1] == "Comment"
    assert len(body["panels"]) == 3
    assert len(body["panels"][0]) == 25

    mainCells = body["panels"][0][0]["cells"]
    shotLinks = [c for c in mainCells if c.get("isShotLink")]
    assert shotLinks, "Main 列にショット番号リンクが必要"
    assert shotLinks[0]["shotNo"] == body["items"][0]["shotNo"]

    coilCells = body["panels"][0][1]["cells"]
    coilTexts = [c["text"] for c in coilCells]
    assert any(text.startswith("CR ") for text in coilTexts), coilTexts

    mainTexts = [c["text"] for c in mainCells]
    dateTimes = [text for text in mainTexts if "\n" in text]
    assert len(dateTimes) == 1, mainTexts
    dateLine, timeLine = dateTimes[0].split("\n")
    assert len(dateLine) == 10 and dateLine[4] == "-" and dateLine[7] == "-"
    assert len(timeLine) == 5 and timeLine[2] == ":"
    assert ":" not in timeLine[3:]


def testLatestQueryOrdersAscending(monkeypatch) -> None:
    """最新検索の SQL は最新 N 件を取り、昇順で返す。"""
    from app.services import shotService

    capturedSql: list[str] = []

    def fakeFetchAll(sql: str, params=None):
        """SQL を記録し、DB が昇順で返した行を模す。"""
        capturedSql.append(sql)
        assert params == (4, 0)
        return [
            {"main__shotno": 10, "main__datetime": "2026-11-18 09:00:00"},
            {"main__shotno": 11, "main__datetime": "2026-11-18 10:00:00"},
            {"main__shotno": 12, "main__datetime": "2026-11-18 11:00:00"},
        ]

    class FakeSettings:
        """DB 接続パスを通すための最小設定。"""

        useDemo = False
        maxShotLimit = 30

    monkeypatch.setattr(shotService, "fetchAll", fakeFetchAll)
    monkeypatch.setattr(shotService, "getSettings", lambda: FakeSettings())

    response = shotService.queryLatest(3)
    assert [item.shotNo for item in response.items] == [10, 11, 12]
    sql = capturedSql[0]
    assert "ORDER BY main__shotno DESC" in sql
    assert "OFFSET %s" in sql
    assert "ORDER BY main__shotno ASC" in sql
    assert sql.index("ORDER BY main__shotno DESC") < sql.index("OFFSET %s")
    assert sql.index("OFFSET %s") < sql.index("ORDER BY main__shotno ASC")
    assert response.offset == 0
    assert response.limit == 3
    assert response.hasMore is False


def testQueryByDateUsesMainDatetime(monkeypatch) -> None:
    """日付検索は mainview の main__datetime で絞り込む。

    main__date 列は存在しない。デモモードを外し、SQL が
    CAST(main__datetime AS date) を使うことを確認する。
    """
    from datetime import date

    from app.services import shotService

    capturedSql: list[str] = []

    def fakeFetchAll(sql: str, params=None):
        """SQL を記録し、一致なし → 最寄り日付の順で返す。"""
        capturedSql.append(sql)
        if "AS shot_date" in sql:
            return [{"shot_date": date(2026, 11, 18)}]
        # 1 回目の完全一致は空、最寄り日付の再取得で 1 件返す
        if len(capturedSql) == 1:
            return []
        return [{"main__shotno": 262100, "main__datetime": "2026-11-18 09:00:00"}]

    class FakeSettings:
        """DB 接続パスを通すための最小設定。"""

        useDemo = False
        maxShotLimit = 30

    monkeypatch.setattr(shotService, "fetchAll", fakeFetchAll)
    monkeypatch.setattr(shotService, "getSettings", lambda: FakeSettings())

    response = shotService.queryByDate(date(2026, 11, 20), 10)
    assert response.count == 1
    assert response.closestFallback is True
    assert response.matchedDate == "2026-11-18"
    joined = "\n".join(capturedSql)
    assert "main__datetime" in joined
    assert "main__date" not in joined.replace("main__datetime", "")


def testByNumberAndDate() -> None:
    """番号・日付検索。"""
    byNumber = client.get("/api/shots/by-number?start=100&limit=2")
    assert byNumber.status_code == 200
    assert byNumber.json()["count"] == 2

    byDate = client.get("/api/shots/by-date?date=2026-11-20&limit=2")
    assert byDate.status_code == 200
    assert byDate.json()["count"] == 2

    byYymmdd = client.get("/api/shots/by-date?date=261120&limit=1")
    assert byYymmdd.status_code == 200


def testShotPagesStepByLimit() -> None:
    """前へ / 次へは指定件数ずつページを進める。"""
    latest = client.get("/api/shots/latest?limit=3&offset=3")
    assert latest.status_code == 200
    latestBody = latest.json()
    assert [item["shotNo"] for item in latestBody["items"]] == [262060, 262061, 262062]
    assert latestBody["offset"] == 3
    assert latestBody["limit"] == 3
    assert latestBody["hasMore"] is True

    byNumber = client.get("/api/shots/by-number?start=100&limit=2&offset=2")
    assert byNumber.status_code == 200
    numberBody = byNumber.json()
    assert [item["shotNo"] for item in numberBody["items"]] == [102, 103]
    assert numberBody["offset"] == 2
    assert numberBody["limit"] == 2
    assert numberBody["hasMore"] is True

    first = client.get("/api/shots/latest?limit=3")
    assert first.json()["offset"] == 0
    assert first.json()["hasMore"] is True

    negative = client.get("/api/shots/latest?limit=3&offset=-1")
    assert negative.status_code == 422


def testLatestPageDropsOldestProbe(monkeypatch) -> None:
    """最新検索は昇順に並んだ余分な最古行を捨て、次ページありとする。"""
    from app.services import shotService

    def fakeFetchAll(sql: str, params=None):
        """limit+1 と offset を受け、昇順の 4 行を返す。"""
        assert "OFFSET %s" in sql
        assert params == (4, 3)
        return [
            {"main__shotno": 7, "main__datetime": "2026-11-18 07:00:00"},
            {"main__shotno": 8, "main__datetime": "2026-11-18 08:00:00"},
            {"main__shotno": 9, "main__datetime": "2026-11-18 09:00:00"},
            {"main__shotno": 10, "main__datetime": "2026-11-18 10:00:00"},
        ]

    class FakeSettings:
        """DB 接続パスを通すための最小設定。"""

        useDemo = False
        maxShotLimit = 30

    monkeypatch.setattr(shotService, "fetchAll", fakeFetchAll)
    monkeypatch.setattr(shotService, "getSettings", lambda: FakeSettings())

    response = shotService.queryLatest(3, 3)
    assert [item.shotNo for item in response.items] == [8, 9, 10]
    assert response.hasMore is True
    assert response.offset == 3
    assert response.limit == 3


def testByDateOffsetDoesNotFallback(monkeypatch) -> None:
    """日付検索の 2 ページ目が空でも、最寄り日付へ替えない。"""
    from datetime import date

    from app.services import shotService

    calls: list[str] = []

    def fakeFetchAll(sql: str, params=None):
        """日付の本検索だけが呼ばれ、行は無い。"""
        calls.append(sql)
        assert params == (date(2026, 11, 20), 11, 10)
        return []

    class FakeSettings:
        """DB 接続パスを通すための最小設定。"""

        useDemo = False
        maxShotLimit = 30

    monkeypatch.setattr(shotService, "fetchAll", fakeFetchAll)
    monkeypatch.setattr(shotService, "getSettings", lambda: FakeSettings())

    response = shotService.queryByDate(date(2026, 11, 20), 10, 10)
    assert response.count == 0
    assert response.closestFallback is False
    assert response.offset == 10
    assert len(calls) == 1


def testLimitCappedAt30() -> None:
    """limit は最大 30。"""
    response = client.get("/api/shots/latest?limit=30")
    assert response.status_code == 200
    assert response.json()["count"] == 30

    over = client.get("/api/shots/latest?limit=99")
    assert over.status_code == 422


def testWaveform() -> None:
    """波形 API（USE_DEMO=1 では合成波形）。"""
    for kind in ("Ha", "DM", "NL", "VCC"):
        response = client.get(f"/api/waveforms/120000/{kind}?startMs=50&endMs=450")
        assert response.status_code == 200
        body = response.json()
        assert body["kind"] == kind
        assert body["startMs"] == 50
        assert body["endMs"] == 450
        assert body["demoMode"] is True
        assert len(body["series"]) >= 1
        assert len(body["series"][0]["points"]) > 10
        times = [p["t"] for p in body["series"][0]["points"]]
        assert max(times) <= 450.0 + 1e-6


def testConfigMeta() -> None:
    """設定メタ。"""
    response = client.get("/api/waveforms/meta/config")
    assert response.status_code == 200
    body = response.json()
    assert "groups" in body
    assert "tables" in body
    assert any(g.get("id") == "Ha" for g in body["groups"])
    assert "haCoefFiles" in body
    assert "nlFiles" in body


def testNoArbitrarySqlRoute() -> None:
    """任意 SQL エンドポイントが無いこと。"""
    for path in ("/api/arb", "/api/sql", "/api/query"):
        assert client.get(path).status_code == 404


def testCorsWildcardIsNotReflected() -> None:
    """`*` と空設定は許可オリジンにせず、任意 Origin を反射しない。"""
    from app.config import Settings

    assert Settings(apiCorsOrigins="*").corsOriginList == []
    assert Settings(apiCorsOrigins="").corsOriginList == []
    assert Settings(apiCorsOrigins=" http://127.0.0.1:5173 , * ").corsOriginList == [
        "http://127.0.0.1:5173",
    ]

    response = client.get("/api/health", headers={"Origin": "https://evil.example"})
    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") != "https://evil.example"
    assert response.headers.get("access-control-allow-credentials") is None


def testReadshotHeaderBinary(tmp_path: Path) -> None:
    """readshot ヘッダ付きバイナリ。"""
    nPoints = 10
    dtMs = 2.0
    t0Ms = 0.0
    header = struct.pack("<iff", nPoints, dtMs, t0Ms)
    values = struct.pack("<" + "f" * nPoints, *range(nPoints))
    path = tmp_path / "ch.dat"
    path.write_bytes(header + values)
    trace = parseReadshot(path, startMs=0, endMs=100)
    assert trace is not None
    assert len(trace.values) == nPoints


def testProcessors() -> None:
    """Ha / NL フォールバック後処理が系列長を保つ。"""
    times = np.arange(5, dtype=np.float64)
    values = np.ones(5, dtype=np.float64)
    trace = ShotTrace(timesMs=times, values=values, source="test")
    ha = applyHa(trace, "HaCT")
    assert ha.values.shape == values.shape
    nl = applyNl(trace, "NLCCNEW")
    assert nl.values.shape == values.shape

import { useCallback, useState } from "react";
import {
  fetchLatestShots,
  fetchShotsByDate,
  fetchShotsByNumber,
  type ShotListResponse,
} from "./api/client";
import ShotSearch, { type AppliedSearch, type SearchMode } from "./components/ShotSearch";
import ShotTable from "./components/ShotTable";
import WaveformViewer from "./components/WaveformViewer";

const WAVEFORM_PANEL_ID = "waveform-panel";

/**
 * 直前の検索条件。
 * 最新は offset を古い方向へ進める。番号と日付は開始ショット番号を件数ぶんずらす。
 */
type ShotSearchRequest = {
  mode: SearchMode;
  value: string;
  limit: number;
  offset: number;
  /** 番号・日付のページ基準。前へ / 次へはここから件数ぶん動かす。 */
  anchorShot: number | null;
};

/**
 * 一覧の先頭ショット番号を返す。
 * @param response 検索結果
 * @returns ショット番号。無ければ null
 */
function firstShotNo(response: ShotListResponse): number | null {
  const shotNo = response.items.find((item) => item.shotNo != null)?.shotNo;
  return shotNo ?? null;
}

/**
 * 波形パネルへスクロールし、フォーカスを移す。
 */
function scrollToWaveformPanel() {
  const panel = document.getElementById(WAVEFORM_PANEL_ID);
  if (!panel) return;
  panel.scrollIntoView({ behavior: "smooth", block: "start" });
  if (typeof panel.focus === "function") {
    panel.focus({ preventScroll: true });
  }
}

/**
 * g10db-web メイン画面。
 * ショット検索と波形表示を一つの画面にまとめる。
 */
export default function App() {
  const [result, setResult] = useState<ShotListResponse | null>(null);
  const [request, setRequest] = useState<ShotSearchRequest | null>(null);
  const [appliedSearch, setAppliedSearch] = useState<AppliedSearch | null>(null);
  const [selectedShotNo, setSelectedShotNo] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const runSearch = useCallback(
    async (mode: SearchMode, value: string, limit: number, offset: number) => {
      setBusy(true);
      setError(null);
      try {
        let response: ShotListResponse;
        if (mode === "latest") {
          response = await fetchLatestShots(limit, offset);
        } else if (mode === "byNumber") {
          response = await fetchShotsByNumber(Number(value), limit, offset);
        } else {
          response = await fetchShotsByDate(value, limit, offset);
        }
        setResult(response);
        const anchorShot = mode === "byNumber"
          ? Number(value)
          : mode === "byDate"
            ? firstShotNo(response)
            : null;
        setRequest({
          mode,
          value,
          limit: response.limit || limit,
          offset: response.offset,
          anchorShot,
        });
        const first = firstShotNo(response);
        setSelectedShotNo(first);
      } catch (err) {
        setError(err instanceof Error ? err.message : String(err));
      } finally {
        setBusy(false);
      }
    },
    [],
  );

  const handleSearch = useCallback(
    (mode: SearchMode, value: string, limit: number) => {
      void runSearch(mode, value, limit, 0);
    },
    [runSearch],
  );

  /**
   * 検索結果を指定件数ぶん前後へ移動する。
   * 最新は、前へがより古く、次へがより新しい。
   * 番号と日付は、開始ショット番号を件数ぶん足し引きして取り直す。
   * @param direction -1 が前へ、1 が次へ
   */
  const movePage = useCallback(
    (direction: -1 | 1) => {
      if (!request || !result) return;
      const step = result.limit > 0 ? result.limit : request.limit;
      if (request.mode === "latest") {
        const nextOffset = request.offset - direction * step;
        if (nextOffset < 0) return;
        if (direction < 0 && !result.hasMore) return;
        void runSearch("latest", request.value, step, nextOffset);
        return;
      }
      if (request.anchorShot == null) return;
      if (direction < 0 && request.anchorShot <= 1) return;
      const nextStart = direction < 0
        ? Math.max(1, request.anchorShot - step)
        : request.anchorShot + step;
      setAppliedSearch({
        token: Date.now(),
        mode: "byNumber",
        value: String(nextStart),
      });
      void runSearch("byNumber", String(nextStart), step, 0);
    },
    [request, result, runSearch],
  );

  const pagingByShot = request != null && request.mode !== "latest";
  const prevDisabled = busy
    || request == null
    || (pagingByShot ? request.anchorShot == null || request.anchorShot <= 1 : !result?.hasMore);
  const nextDisabled = busy
    || request == null
    || (pagingByShot ? request.anchorShot == null : request.offset <= 0);

  /** ショット番号リンク: 選択して波形パネルへ遷移する。 */
  const handleSelectShot = useCallback((shotNo: number) => {
    setSelectedShotNo(shotNo);
    // 描画後にスクロール（同一ショット再クリックでも遷移）
    window.requestAnimationFrame(() => {
      scrollToWaveformPanel();
    });
  }, []);

  return (
    <div className="appShell">
      <header className="hero">
        <h1 className="brand">G10DB</h1>
      </header>

      <main className="layout">
        <ShotSearch busy={busy} appliedSearch={appliedSearch} onSearch={handleSearch} />

        <section className="results">
          <div className="resultsHeader">
            <h2>検索結果</h2>
            {result?.demoMode ? <span className="badge">demo mode</span> : null}
            {result?.closestFallback ? (
              <span className="badge">closest date → {result.matchedDate}</span>
            ) : null}
            {result ? <span className="meta">{result.count} 件 / {result.mode}</span> : null}
            {result ? (
              <div className="resultsPager" role="group" aria-label="検索結果のページ移動">
                <button
                  type="button"
                  onClick={() => movePage(-1)}
                  disabled={prevDisabled}
                >
                  前へ
                </button>
                <button
                  type="button"
                  onClick={() => movePage(1)}
                  disabled={nextDisabled}
                >
                  次へ
                </button>
              </div>
            ) : null}
          </div>
          {error && <p className="error">{error}</p>}
          {result ? (
            <ShotTable
              groupNames={result.groupNames}
              panels={result.panels}
              selectedShotNo={selectedShotNo}
              onSelect={handleSelectShot}
            />
          ) : (
            <p className="empty">検索を実行してください。</p>
          )}
        </section>

        <WaveformViewer shotNo={selectedShotNo} />
      </main>

      <footer>
        <p>Plasma Research Center / University of Tsukuba</p>
      </footer>
    </div>
  );
}

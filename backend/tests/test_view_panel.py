"""ShowTable パネルの変化なし表示。

前行と同じ実データだけのグループは "〃" にする。
データが無い列と、前行の表示が "-" の列は "-" のままにする。
"""

from app.services.viewPanel import EMPTY_MARKER, SAME_MARKER, ViewPanelConverter


def _coilConverter() -> ViewPanelConverter:
    """CR と RT だけを持つ Coil グループ。"""
    groups = [
        {
            "groupName": "Coil",
            "tables": [{"name": "coil", "show": 0}],
        }
    ]
    field = {
        "comment": "0",
        "footer": "",
        "format": "2",
        "fieldType": "Float",
        "hideValue": "0.0",
        "otherInf": "",
    }
    tableMap = {
        "coil": {
            "fields": [
                {**field, "fieldName": "cr", "header": "CR "},
                {**field, "fieldName": "rt", "header": "RT "},
            ]
        }
    }
    return ViewPanelConverter(groups=groups, tableMap=tableMap)


def _statusConverter() -> ViewPanelConverter:
    """状態コードだけのグループ。0 は OFF の "-"。"""
    groups = [
        {
            "groupName": "PG",
            "tables": [{"name": "pg", "show": 0}],
        }
    ]
    tableMap = {
        "pg": {
            "fields": [
                {
                    "fieldName": "status",
                    "comment": "0",
                    "otherInf": "status",
                    "hideValue": "-1",
                    "header": "",
                    "footer": "",
                    "format": "",
                    "fieldType": "Integer",
                }
            ]
        }
    }
    return ViewPanelConverter(groups=groups, tableMap=tableMap)


def _texts(converter: ViewPanelConverter, record: dict, prev: dict | None) -> list[str]:
    """グループ先頭列の表示文字列。"""
    panels = converter.getViewPanelArray(record, prev)
    return [cell.text for cell in panels[0].cells]


def testUnchangedGroupShowsDitto() -> None:
    """前行と同じ値だけのグループは同上を出す。"""
    converter = _coilConverter()
    row = {"coil__cr": 2.5, "coil__rt": 0.8}
    assert _texts(converter, row, row) == [SAME_MARKER]


def testChangedFieldOmitsUnchangedSibling() -> None:
    """変化した項目だけを出し、同じ項目は省略する。"""
    converter = _coilConverter()
    previous = {"coil__cr": 2.5, "coil__rt": 0.8}
    current = {"coil__cr": 2.4, "coil__rt": 0.8}
    assert _texts(converter, current, previous) == ["CR 2.40"]


def testFirstRowKeepsValue() -> None:
    """先頭行は前行が無いので、値そのものを出す。"""
    converter = _coilConverter()
    row = {"coil__cr": 2.5, "coil__rt": 0.8}
    assert _texts(converter, row, None) == ["CR 2.50", "RT 0.80"]


def testFirstEmptyGroupStaysDash() -> None:
    """先頭行でデータが無いグループは空欄のまま。"""
    converter = _coilConverter()
    empty = {"coil__cr": 0.0, "coil__rt": 0.0}
    assert _texts(converter, empty, None) == [EMPTY_MARKER]


def testStillEmptyGroupStaysDash() -> None:
    """空のまま変化しないグループは、同上にせず空欄のまま。"""
    converter = _coilConverter()
    empty = {"coil__cr": 0.0, "coil__rt": 0.0}
    assert _texts(converter, empty, empty) == [EMPTY_MARKER]


def testClearedGroupStaysDash() -> None:
    """見えていた値が消えたグループは空欄にする。"""
    converter = _coilConverter()
    previous = {"coil__cr": 2.5, "coil__rt": 0.8}
    cleared = {"coil__cr": 0.0, "coil__rt": 0.0}
    assert _texts(converter, cleared, previous) == [EMPTY_MARKER]


def testUnchangedStatusOffStaysDash() -> None:
    """OFF の "-" が続くときは、同上にせず "-" のままにする。"""
    converter = _statusConverter()
    off = {"pg__status": 0}
    assert _texts(converter, off, None) == [EMPTY_MARKER]
    assert _texts(converter, off, off) == [EMPTY_MARKER]


def testUnchangedStatusOnShowsDitto() -> None:
    """ON のまま変化しない状態は同上にする。"""
    converter = _statusConverter()
    on = {"pg__status": 1}
    assert _texts(converter, on, on) == [SAME_MARKER]


def testStatusTurnedOffStaysDash() -> None:
    """ON から OFF へ変わったときは OFF の "-" を出す。"""
    converter = _statusConverter()
    turnedOff = _texts(converter, {"pg__status": 0}, {"pg__status": 1})
    assert turnedOff == [EMPTY_MARKER]

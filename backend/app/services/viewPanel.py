"""PHP DataConverter.php（ViewPanelConverter）のポート。

ShowTable 用に mainview 行をグループ列パネルへ変換する。

主な仕様:
    前行と同じ値のフィールドはセルに出さない。グループ内の表示が
    すべて変化なしなら、空欄の "-" ではなく同上記号 "〃" を 1 つ出す。
    データが無いグループ、または値が消えて空になったグループは "-"。
    状態 OFF など、値そのものが "-" の表示は変えない。

制限:
    比較相手は同じ検索結果の直前の行だけ。ページ外のショットとは比べない。
    グループ内に変化した項目があるときは、その項目だけを出し、
    変化しない項目へ項目ごとの "〃" は付けない。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from app.models.schemas import PanelCell, PanelGroup
from app.services.configLoader import loadG10dbGroups, loadG10dbTableMap

STATUS_OFF = "-"
STATUS_ON = "○"
STATUS_PARTIAL = "×"
# グループに出すデータが無いときの印。
EMPTY_MARKER = "-"
# 前行と同じ値で、グループ全体が変化していないときの印（同上）。
SAME_MARKER = "〃"


class _FieldMark:
    """セルにしないフィールドの理由。画面には出さない内部印。"""


class _SameAsPrevious(_FieldMark):
    """前行と値が同じ。変化なし。"""


class _BecameHidden(_FieldMark):
    """前行では見えていた値が、この行では非表示になった。"""


# 変化なし。グループが空なら SAME_MARKER を出す。
_sameAsPrevious = _SameAsPrevious()
# 値が消えた。グループが空なら EMPTY_MARKER のまま。
_becameHidden = _BecameHidden()


class ViewPanelConverter:
    """GroupList / TableList に基づき 1 行分の表示パネルを組み立てる。"""

    def __init__(
        self,
        groups: list[Any] | None = None,
        tableMap: dict[str, Any] | None = None,
    ) -> None:
        self.groups = groups if groups is not None else loadG10dbGroups()
        self.tableMap = tableMap if tableMap is not None else loadG10dbTableMap()

    def groupNames(self) -> list[str]:
        """表示するグループ名一覧。"""
        names: list[str] = []
        for group in self.groups:
            if isinstance(group, dict):
                name = group.get("groupName")
                if isinstance(name, str):
                    names.append(name)
        return names

    def getViewPanelArray(
        self,
        record: dict[str, Any],
        prevRecord: dict[str, Any] | None = None,
    ) -> list[PanelGroup]:
        """1 レコード分のグループパネル配列を返す。"""
        panels: list[PanelGroup] = []
        for group in self.groups:
            if not isinstance(group, dict):
                continue
            panels.append(self.createRecordPanel(group, record, prevRecord))
        return panels

    def createRecordPanel(
        self,
        group: dict[str, Any],
        record: dict[str, Any],
        prevRecord: dict[str, Any] | None,
    ) -> PanelGroup:
        """1 グループ分のセル列を組み立てる。

        表示できるセルが無く、かつ前行から変化した項目も無いときは
        ``〃`` を 1 つ返す。データが無い、または値が消えたときは ``-``。

        Args:
            group: GroupList の 1 グループ。
            record: この行の mainview レコード。
            prevRecord: 直前の行。先頭行では None。

        Returns:
            グループ列に積むセル。
        """
        groupName = str(group.get("groupName") or "")
        isCommentGroup = groupName == "Comment"
        cells: list[PanelCell] = []
        hasSameAsPrevious = False
        hasBecameHidden = False

        tables = group.get("tables") or []
        if not isinstance(tables, list):
            tables = []

        for tableRef in tables:
            if not isinstance(tableRef, dict):
                continue
            tableName = str(tableRef.get("name") or "")
            showFlag = int(tableRef.get("show") or 0)
            tableDef = self.tableMap.get(tableName)
            if not tableDef:
                continue
            fields = tableDef.get("fields") or []
            if not isinstance(fields, list):
                continue

            tableCells: list[PanelCell] = []
            for field in fields:
                if not isinstance(field, dict):
                    continue
                commentFlag = str(field.get("comment") or "0")
                if isCommentGroup:
                    if commentFlag != "1":
                        continue
                elif commentFlag == "1":
                    continue

                cell = self.getFormatedString(tableName, field, record, prevRecord)
                if cell is _sameAsPrevious:
                    hasSameAsPrevious = True
                    continue
                if cell is _becameHidden:
                    hasBecameHidden = True
                    continue
                if cell is not None:
                    tableCells.append(cell)

            if showFlag and tableCells:
                cells.append(PanelCell(text=tableName, isShotLink=False))
            cells.extend(tableCells)

        if not cells:
            # 変化なしだけなら同上。値が消えた、または元から空なら "-"。
            marker = (
                SAME_MARKER
                if hasSameAsPrevious and not hasBecameHidden
                else EMPTY_MARKER
            )
            cells.append(PanelCell(text=marker, isShotLink=False))
        return PanelGroup(cells=cells)

    def getFormatedString(
        self,
        tableName: str,
        field: dict[str, Any],
        record: dict[str, Any],
        prevRecord: dict[str, Any] | None,
    ) -> PanelCell | _FieldMark | None:
        """フィールド 1 つを表示用セルに整形する。

        Args:
            tableName: テーブル名。
            field: TableList のフィールド定義。
            record: この行の mainview レコード。
            prevRecord: 直前の行。先頭行では None。

        Returns:
            表示セル。非表示で前行も無いときは None。
            前行と同じときは ``_sameAsPrevious``。
            見えていた値が消えたときは ``_becameHidden``。
        """
        fieldName = str(field.get("fieldName") or "")
        value = self._recordValue(tableName, fieldName, record)
        hideValue = field.get("hideValue")
        hidden = self._isHideValue(value, hideValue)

        if prevRecord is not None:
            prevValue = self._recordValue(tableName, fieldName, prevRecord)
            prevHidden = self._isHideValue(prevValue, hideValue)
            if hidden and prevHidden:
                return _sameAsPrevious
            if hidden:
                return _becameHidden
            if self._valuesEqual(value, prevValue):
                return _sameAsPrevious
        elif hidden:
            return None

        otherInf = str(field.get("otherInf") or "")
        if fieldName == "shotno":
            try:
                shotNo = int(value)  # type: ignore[arg-type]
            except (TypeError, ValueError):
                shotNo = None
            return PanelCell(text=str(value), isShotLink=True, shotNo=shotNo)

        if otherInf == "status":
            text = self._formatStatus(value)
            return PanelCell(text=text, isShotLink=False) if text else None

        if otherInf == "ONOFF":
            text = self._formatOnoff(value)
            return PanelCell(text=text, isShotLink=False) if text else None

        if otherInf == "fg":
            text = self._formatFg(value)
            return PanelCell(text=text, isShotLink=False) if text else None

        body = self._formatByType(value, field)
        if body == "":
            return None
        header = str(field.get("header") or "")
        footer = str(field.get("footer") or "")
        return PanelCell(text=f"{header}{body}{footer}", isShotLink=False)

    def _recordValue(
        self,
        tableName: str,
        fieldName: str,
        record: dict[str, Any],
    ) -> Any:
        """レコードからフィールド値を取る。

        datetime 列が無く date と time があるときは、それらを空白で結ぶ。

        Args:
            tableName: テーブル名。
            fieldName: フィールド名。
            record: mainview の 1 行。

        Returns:
            生の値。datetime の代替があるときは ``YYYY-MM-DD HH:MM:SS`` 相当。
            どちらも無ければ None。
        """
        fullKey = f"{tableName}__{fieldName}"
        value = record.get(fullKey)
        if value is None and fieldName == "datetime":
            datePart = record.get("main__date")
            timePart = record.get("main__time")
            if datePart is not None or timePart is not None:
                return f"{datePart or ''} {timePart or ''}".strip()
        return value

    def _formatStatus(self, value: Any) -> str:
        try:
            code = int(float(value))
        except (TypeError, ValueError):
            return str(value)
        if code == 0:
            return STATUS_OFF
        if code == 1:
            return STATUS_ON
        if code == 2:
            return STATUS_PARTIAL
        return str(value)

    def _formatOnoff(self, value: Any) -> str:
        try:
            code = int(float(value))
        except (TypeError, ValueError):
            return str(value)
        if code == 0:
            return STATUS_OFF
        if code == 1:
            return STATUS_ON
        return str(value)

    def _formatFg(self, value: Any) -> str:
        try:
            code = int(float(value))
        except (TypeError, ValueError):
            return str(value) if value not in (None, "") else ""
        if code == 0:
            return ""
        return STATUS_ON

    def _formatByType(self, value: Any, field: dict[str, Any]) -> str:
        if value is None:
            return ""
        fmt = str(field.get("format") or "")
        fieldType = str(field.get("fieldType") or "")
        if fieldType == "datetime":
            return formatShotDateTime(value)
        if fieldType in {"Float", "Integer", "Short"} or fmt != "":
            try:
                number = float(value)
            except (TypeError, ValueError):
                return str(value)
            if fmt.isdigit():
                return f"{number:.{int(fmt)}f}"
            if fieldType == "Integer" or fieldType == "Short":
                return str(int(number))
            return str(value)
        return str(value)

    def _isHideValue(self, value: Any, hideValue: Any) -> bool:
        if value is None:
            return True
        if hideValue is None:
            return False
        hideStr = str(hideValue)
        valueStr = str(value)
        if valueStr == hideStr:
            return True
        try:
            return float(value) == float(hideValue)
        except (TypeError, ValueError):
            return False

    def _valuesEqual(self, left: Any, right: Any) -> bool:
        if left is None and right is None:
            return True
        if left is None or right is None:
            return False
        if str(left) == str(right):
            return True
        try:
            return float(left) == float(right)
        except (TypeError, ValueError):
            return False


def formatShotDateTime(value: Any) -> str:
    """Main の実験日時を日付と時分の2行にする。秒は出さない。

    Args:
        value: timestamp、または ``YYYY-MM-DD HH:MM:SS`` 形式の文字列。

    Returns:
        ``YYYY-MM-DD\\nHH:MM``。解釈できない値はそのまま文字列化する。
    """
    if isinstance(value, datetime):
        return f"{value:%Y-%m-%d}\n{value:%H:%M}"

    text = str(value).strip().replace("T", " ")
    if "." in text:
        text = text.split(".", 1)[0]
    parts = text.split()
    if len(parts) < 2:
        return text
    hourMinute = parts[1].split(":")
    if len(hourMinute) < 2:
        return text
    return f"{parts[0]}\n{hourMinute[0]}:{hourMinute[1]}"


def buildPanelsForRows(
    rows: list[dict[str, Any]],
) -> tuple[list[str], list[list[PanelGroup]]]:
    """複数行から (groupNames, panels) を生成する。"""
    converter = ViewPanelConverter()
    groupNames = converter.groupNames()
    panels: list[list[PanelGroup]] = []
    prev: dict[str, Any] | None = None
    for row in rows:
        panels.append(converter.getViewPanelArray(row, prev))
        prev = row
    return groupNames, panels

"""PHP DataConverter.php（ViewPanelConverter）のポート。

ShowTable 用に mainview 行をグループ列パネルへ変換する。

主な仕様:
    前行と同じ実データだけのグループは同上記号 "〃" を 1 つ出す。
    データが無い列、状態 OFF の "-"、前行の表示が "-" だった列は
    次の行も "-" のままにする。 "-" を "〃" に置き換えない。

制限:
    比較相手は同じ検索結果の直前の行だけ。ページ外のショットとは比べない。
    グループ内に変化した項目があるときは、その項目だけを出し、
    変化しない項目へ項目ごとの "〃" は付けない。
    旧 PHP はテーブル単位で空欄を "〃" にするが、ここでは "-" の継続を優先する。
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

        繰り返しているのが実データだけのときは ``〃`` を 1 つ返す。
        データが無い、値が消えた、または前行の表示が ``-`` のときは ``-``。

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
            # 実データの繰り返しだけ同上。空欄や "-" の継続は "-"。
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
            表示セル。非表示、または "-" の継続では None。
            前行と同じ実データのときは ``_sameAsPrevious``。
            見えていた値が消えたときは ``_becameHidden``。
        """
        fieldName = str(field.get("fieldName") or "")
        value = self._recordValue(tableName, fieldName, record)
        text = self._renderText(fieldName, value, field)

        if prevRecord is not None:
            prevValue = self._recordValue(tableName, fieldName, prevRecord)
            prevText = self._renderText(fieldName, prevValue, field)
            if text == prevText:
                # 空欄と OFF の "-" は同上にしない。次の行も "-" のままにする。
                if text == "" or text == STATUS_OFF:
                    return None
                return _sameAsPrevious
            if text == "" and prevText != "":
                return _becameHidden

        if text == "":
            return None
        return self._cellFromText(fieldName, value, text)

    def _renderText(
        self,
        fieldName: str,
        value: Any,
        field: dict[str, Any],
    ) -> str:
        """フィールドの表示文字列を返す。出さない値は空文字。

        Args:
            fieldName: フィールド名。
            value: レコード上の生の値。
            field: TableList のフィールド定義。

        Returns:
            画面に出す文字列。非表示・空は ``""``。状態 OFF は ``-``。
        """
        if self._isHideValue(value, field.get("hideValue")):
            return ""

        otherInf = str(field.get("otherInf") or "")
        if fieldName == "shotno":
            return str(value)
        if otherInf == "status":
            return self._formatStatus(value)
        if otherInf == "ONOFF":
            return self._formatOnoff(value)
        if otherInf == "fg":
            return self._formatFg(value)

        body = self._formatByType(value, field)
        if body == "":
            return ""
        header = str(field.get("header") or "")
        footer = str(field.get("footer") or "")
        return f"{header}{body}{footer}"

    def _cellFromText(self, fieldName: str, value: Any, text: str) -> PanelCell:
        """表示文字列からセルを作る。ショット番号はリンクにする。

        Args:
            fieldName: フィールド名。
            value: レコード上の生の値。ショット番号の解釈に使う。
            text: 画面に出す文字列。

        Returns:
            テーブルに積むセル。
        """
        if fieldName == "shotno":
            try:
                shotNo = int(value)  # type: ignore[arg-type]
            except (TypeError, ValueError):
                shotNo = None
            return PanelCell(text=text, isShotLink=True, shotNo=shotNo)
        return PanelCell(text=text, isShotLink=False)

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

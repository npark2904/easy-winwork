"""엑셀 COM 객체 모양을 흉내 낸 가짜(시험용). 이 PC에는 엑셀이 없어서 실제 엑셀 없이 도구 논리를 시험한다.

흉내 내는 것: Window.Parent → Workbook, Workbook.Worksheets(번호/이름)·.Count, Range(주소 또는 시작·끝 칸), Cells(행, 열), UsedRange,
Range.Value·Formula(읽기·쓰기), Address, Rows.Count, Columns.Count, Row, Column, ProtectContents, SaveCopyAs·Save, Application.
실제 엑셀과 다를 수 있는 부분(앞 작은따옴표 처리 등)은 doc/USER_CHECKLIST A9에서 실제 엑셀로 확인한다.
"""
from __future__ import annotations

import re
from pathlib import Path


class FakeComError(Exception):
    def __init__(self, hresult: int, msg: str = "com error"):
        super().__init__(hresult, msg)
        self.hresult = hresult


def col_name(n: int) -> str:
    s = ""
    while n > 0:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def col_num(s: str) -> int:
    n = 0
    for ch in s.upper():
        n = n * 26 + ord(ch) - 64
    return n


class _Count:
    def __init__(self, n):
        self.Count = n


class FakeRange:
    def __init__(self, ws: "FakeSheet", r1: int, c1: int, r2: int, c2: int):
        self.ws, self.r1, self.c1, self.r2, self.c2 = ws, min(r1, r2), min(c1, c2), max(r1, r2), max(c1, c2)

    @property
    def Row(self):
        return self.r1

    @property
    def Column(self):
        return self.c1

    @property
    def Rows(self):
        return _Count(self.r2 - self.r1 + 1)

    @property
    def Columns(self):
        return _Count(self.c2 - self.c1 + 1)

    @property
    def Worksheet(self):
        return self.ws

    @property
    def Address(self):
        a = "$%s$%d" % (col_name(self.c1), self.r1)
        if (self.r1, self.c1) == (self.r2, self.c2):
            return a
        return a + ":$%s$%d" % (col_name(self.c2), self.r2)

    def _grid(self, kind):
        self.ws.wb.app._maybe_busy()
        rows = []
        for r in range(self.r1, self.r2 + 1):
            rows.append(tuple(self.ws._get(r, c, kind) for c in range(self.c1, self.c2 + 1)))
        if len(rows) == 1 and len(rows[0]) == 1:
            return rows[0][0]
        return tuple(rows)

    def _set(self, data, kind):
        self.ws.wb.app._maybe_busy()
        if self.ws.protected:
            raise FakeComError(-2146827284, "시트가 보호되어 있습니다")
        if not isinstance(data, tuple):
            data = ((data,),)
        for i, row in enumerate(data):
            for j, v in enumerate(row if isinstance(row, tuple) else (row,)):
                self.ws._put(self.r1 + i, self.c1 + j, v, kind)
        self.ws.wb.saved = False
        self.ws.wb.app.edits += 1

    @property
    def Value(self):
        return self._grid("v")

    @Value.setter
    def Value(self, data):
        self._set(data, "v")

    @property
    def Formula(self):
        return self._grid("f")

    @Formula.setter
    def Formula(self, data):
        self._set(data, "f")


class FakeSheet:
    def __init__(self, wb, name: str):
        self.wb, self.Name, self.cells, self.protected = wb, name, {}, False

    @property
    def ProtectContents(self):
        return self.protected

    def _get(self, r, c, kind):
        cell = self.cells.get((r, c))
        if cell is None:
            return None
        text, formula = cell
        if kind == "f":
            return formula if formula is not None else text
        return text if formula is None else 0  # 수식 결과는 가짜라 0

    def _put(self, r, c, v, kind):
        if kind == "f" and isinstance(v, str) and v.startswith("="):
            self.cells[(r, c)] = (0, v)
        elif isinstance(v, str) and v.startswith("'"):
            self.cells[(r, c)] = (v[1:], None)  # 앞 작은따옴표는 글자 표시(저장 값에는 없음)
        elif v is None or v == "":
            self.cells.pop((r, c), None)
        else:
            self.cells[(r, c)] = (v, None)

    @property
    def UsedRange(self):
        if not self.cells:
            return FakeRange(self, 1, 1, 1, 1)
        rs = [k[0] for k in self.cells]
        cs = [k[1] for k in self.cells]
        return FakeRange(self, min(1, min(rs)), min(1, min(cs)), max(rs), max(cs))

    def Range(self, a, b=None):
        if isinstance(a, FakeRange):
            return FakeRange(self, a.r1, a.c1, b.r2 if b else a.r2, b.c2 if b else a.c2)
        m = re.fullmatch(r"\$?([A-Za-z]+)\$?(\d+)(?::\$?([A-Za-z]+)\$?(\d+))?", str(a).strip())
        if not m:
            raise FakeComError(-2146827284, "범위 주소가 잘못됐습니다: %s" % a)
        c1, r1 = col_num(m.group(1)), int(m.group(2))
        c2, r2 = (col_num(m.group(3)), int(m.group(4))) if m.group(3) else (c1, r1)
        return FakeRange(self, r1, c1, r2, c2)

    def Cells(self, r, c):
        return FakeRange(self, r, c, r, c)


class _Sheets:
    def __init__(self, wb):
        self.wb = wb

    @property
    def Count(self):
        return len(self.wb.sheets)

    def __call__(self, key):
        self.wb.app._maybe_busy()
        if isinstance(key, int):
            return self.wb.sheets[key - 1]
        for s in self.wb.sheets:
            if s.Name == key:
                return s
        raise FakeComError(-2147352567, "첨자가 범위를 벗어났습니다")


class FakeApp:
    def __init__(self):
        self.busy = 0
        self.edits = 0
        self.protected_views = 0
        self.ProtectedViewWindows = _Count(0)
        self.selection = None

    def _maybe_busy(self):
        if self.busy > 0:
            self.busy -= 1
            raise FakeComError(-2147418111, "호출이 거절되었습니다")

    @property
    def ActiveWindow(self):
        return None if self.ProtectedViewWindows.Count else object()

    @property
    def Selection(self):
        return self.selection


class FakeBook:
    def __init__(self, name="시험.xlsx", sheets=("Sheet1",), app: FakeApp | None = None, read_only=False):
        self.app = app or FakeApp()
        self.Name, self.Path, self.saved, self.ReadOnly = name, "C:\\가상", True, read_only
        self.sheets = [FakeSheet(self, n) for n in sheets]
        self.Worksheets = _Sheets(self)
        self.copies: list[Path] = []
        self.save_calls = 0
        self.app.selection = self.sheets[0].Cells(1, 1)

    @property
    def Saved(self):
        return self.saved

    @property
    def ActiveSheet(self):
        return self.sheets[0]

    @property
    def Application(self):
        return self.app

    def SaveCopyAs(self, path):
        p = Path(path)
        p.write_text("사본:" + self.Name, encoding="utf-8")
        self.copies.append(p)

    def Save(self):
        self.save_calls += 1
        self.saved = True

    def fill(self, sheet, top_left: str, grid):
        ws = next(s for s in self.sheets if s.Name == sheet)
        m = re.fullmatch(r"([A-Z]+)(\d+)", top_left)
        c0, r0 = col_num(m.group(1)), int(m.group(2))
        for i, row in enumerate(grid):
            for j, v in enumerate(row):
                ws._put(r0 + i, c0 + j, v, "v")
        self.saved = True


class FakeWindow:
    """엑셀 Window 객체: .Parent가 통합 문서"""

    def __init__(self, book: FakeBook):
        self.Parent = book

"""엑셀 COM 객체 모양을 흉내 낸 가짜(시험용). 이 PC에는 엑셀이 없어서 실제 엑셀 없이 도구 논리를 시험한다.

흉내 내는 것: Window.Parent → Workbook, Workbook.Worksheets(번호/이름)·.Count, Range(주소 또는 시작·끝 칸), Cells(행, 열), UsedRange,
Range.Value·Formula(읽기·쓰기), Address, Rows.Count, Columns.Count, Row, Column, ProtectContents, SaveCopyAs·Save, Application.
4차(원본 그대로 옮기기 측정): 테두리(Borders·BorderAround), 열 너비·행 높이, 병합(Merge·MergeArea), 그림(Shapes), 범위·시트 복사
(Range.Copy·PasteSpecial·Worksheet.Copy·Paste), Application.Workbooks. 범위 복사는 실제 엑셀처럼 **열 너비·행 높이를 옮기지 않는다**
(PasteSpecial 열 너비 8이나 시트 복사에서만).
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

    def ClearContents(self):
        self.ws.wb.app._maybe_busy()
        for r in range(self.r1, self.r2 + 1):
            for c in range(self.c1, self.c2 + 1):
                self.ws.cells.pop((r, c), None)
        self.ws.wb.saved = False

    # ---- 4차: 테두리·크기·병합·복사
    def cells_iter(self):
        for r in range(self.r1, self.r2 + 1):
            for c in range(self.c1, self.c2 + 1):
                yield r, c

    @property
    def Borders(self):
        return _Borders(self)

    def BorderAround(self, LineStyle=1, Weight=2, ColorIndex=None, Color=None):
        for e in (7, 8, 9, 10):
            _Border(self, e).LineStyle = LineStyle

    @property
    def ColumnWidth(self):
        ws = self.ws
        vals = {ws.widths.get(c, 8.43) for c in range(self.c1, min(self.c2, self.c1 + 200) + 1)}
        return vals.pop() if len(vals) == 1 else None

    @ColumnWidth.setter
    def ColumnWidth(self, v):
        for c in range(self.c1, min(self.c2, 16384) + 1):
            self.ws.widths[c] = float(v)
        self.ws.wb.saved = False

    @property
    def RowHeight(self):
        ws = self.ws
        vals = {ws.heights.get(r, 15.0) for r in range(self.r1, min(self.r2, self.r1 + 2000) + 1)}
        return vals.pop() if len(vals) == 1 else None

    @RowHeight.setter
    def RowHeight(self, v):
        for r in range(self.r1, min(self.r2, 1048576) + 1):
            self.ws.heights[r] = float(v)
        self.ws.wb.saved = False

    @property
    def Left(self):
        return sum(_pt(self.ws.widths.get(c, 8.43)) for c in range(1, self.c1))

    @property
    def Top(self):
        return sum(self.ws.heights.get(r, 15.0) for r in range(1, self.r1))

    @property
    def Width(self):
        return sum(_pt(self.ws.widths.get(c, 8.43)) for c in range(self.c1, self.c2 + 1))

    @property
    def Height(self):
        return sum(self.ws.heights.get(r, 15.0) for r in range(self.r1, self.r2 + 1))

    def Merge(self, Across=False):
        if self.ws.protected:
            raise FakeComError(-2146827284, "시트가 보호되어 있습니다")
        self.UnMerge()
        self.ws.merges.append((self.r1, self.c1, self.r2, self.c2))
        self.ws.wb.saved = False

    def UnMerge(self):
        self.ws.merges = [m for m in self.ws.merges if not _overlap(m, (self.r1, self.c1, self.r2, self.c2))]

    @property
    def MergeCells(self):
        m = self.ws._merge_at(self.r1, self.c1)
        if m and m == (self.r1, self.c1, self.r2, self.c2):
            return True
        if any(_overlap(x, (self.r1, self.c1, self.r2, self.c2)) for x in self.ws.merges):
            return None if (self.r1, self.c1) != (self.r2, self.c2) else True
        return False

    @MergeCells.setter
    def MergeCells(self, v):
        self.Merge() if v else self.UnMerge()

    @property
    def MergeArea(self):
        m = self.ws._merge_at(self.r1, self.c1)
        return FakeRange(self.ws, *m) if m else self

    def Copy(self, Destination=None):
        if Destination is None:
            self.ws.wb.app.clip = ("range", self)
            return True
        _paste_range(self, Destination, "all")
        return True

    def PasteSpecial(self, Paste=-4104, Operation=None, SkipBlanks=False, Transpose=False):
        clip = self.ws.wb.app.clip
        if not clip or clip[0] != "range":
            raise FakeComError(-2146827284, "복사한 범위가 없습니다")
        what = {-4104: "all", -4163: "values", -4122: "formats", 8: "widths", 12: "values", 13: "all"}.get(Paste, "all")
        _paste_range(clip[1], self, what)
        return True

    def Select(self):
        self.ws.wb.app.selection = self
        self.ws.wb.win_selection = self  # 통합 문서(창)마다 따로 있는 선택
        return True

    # 서식: 칸마다 저장. 읽을 때 칸마다 값이 다르면 None(실제 엑셀처럼)
    def _fmt(self, key):
        vals = {self.ws.fmt.get((r, c), {}).get(key, FMT_DEFAULT[key]) for r in range(self.r1, self.r2 + 1) for c in range(self.c1, self.c2 + 1)}
        return vals.pop() if len(vals) == 1 else None

    def _setfmt(self, key, v):
        if self.ws.protected:
            raise FakeComError(-2146827284, "시트가 보호되어 있습니다")
        for r in range(self.r1, self.r2 + 1):
            for c in range(self.c1, self.c2 + 1):
                self.ws.fmt.setdefault((r, c), {})[key] = v

    @property
    def Font(self):
        return _Props(self, {"Bold": "bold", "Italic": "italic", "Size": "size", "Color": "color"})

    @property
    def Interior(self):
        return _Props(self, {"Color": "fill"})

    NumberFormat = property(lambda self: self._fmt("numfmt"), lambda self, v: self._setfmt("numfmt", v))
    HorizontalAlignment = property(lambda self: self._fmt("align"), lambda self, v: self._setfmt("align", v))
    WrapText = property(lambda self: self._fmt("wrap"), lambda self, v: self._setfmt("wrap", v))

    @property
    def EntireRow(self):
        return _Shift(self.ws, "row", self.r1, self.r2)

    @property
    def EntireColumn(self):
        return _Shift(self.ws, "col", self.c1, self.c2)


FMT_DEFAULT = {"bold": False, "italic": False, "size": 11.0, "color": 0, "fill": 16777215, "numfmt": "General", "align": 1, "wrap": False}


def _pt(width_chars: float) -> float:
    """열 너비(글자 수) → 포인트(대략, 기본 글꼴)."""
    return round(width_chars * 5.25 + 3.75, 2)


def _overlap(a, b) -> bool:
    return not (a[2] < b[0] or b[2] < a[0] or a[3] < b[1] or b[3] < a[1])


EDGE = {7: "L", 8: "T", 9: "B", 10: "R"}


class _Border:
    def __init__(self, rng, idx):
        object.__setattr__(self, "_r", rng)
        object.__setattr__(self, "_i", idx)

    def _targets(self):
        r = self._r
        for row, col in r.cells_iter():
            i = self._i
            if i == 7 and col == r.c1:
                yield row, col, "L"
            elif i == 8 and row == r.r1:
                yield row, col, "T"
            elif i == 9 and row == r.r2:
                yield row, col, "B"
            elif i == 10 and col == r.c2:
                yield row, col, "R"
            elif i == 11:
                if col < r.c2:
                    yield row, col, "R"
                if col > r.c1:
                    yield row, col, "L"
            elif i == 12:
                if row < r.r2:
                    yield row, col, "B"
                if row > r.r1:
                    yield row, col, "T"

    @property
    def LineStyle(self):
        got = {e in self._r.ws.borders.get((row, col), set()) for row, col, e in self._targets()}
        if not got:
            return -4142
        return 1 if got == {True} else (-4142 if got == {False} else None)

    @LineStyle.setter
    def LineStyle(self, v):
        ws = self._r.ws
        if ws.protected:
            raise FakeComError(-2146827284, "시트가 보호되어 있습니다")
        for row, col, e in list(self._targets()):
            cell = ws.borders.setdefault((row, col), set())
            if v in (None, -4142, 0):
                cell.discard(e)
            else:
                cell.add(e)
        ws.wb.saved = False

    def __getattr__(self, k):
        if k in ("Weight", "Color", "ColorIndex", "TintAndShade"):
            return 2 if k == "Weight" else 0
        raise AttributeError(k)

    def __setattr__(self, k, v):
        if k == "LineStyle":
            _Border.LineStyle.fset(self, v)
        elif k in ("Weight", "Color", "ColorIndex", "TintAndShade"):
            if v not in (None, -4142):  # 굵기·색만 정해도 실제 엑셀은 선을 그린다
                _Border.LineStyle.fset(self, 1)
        else:
            raise AttributeError(k)


class _Borders:
    def __init__(self, rng):
        object.__setattr__(self, "_r", rng)

    def __call__(self, idx):
        return _Border(self._r, int(idx))

    Item = __call__

    @property
    def Count(self):
        return 6

    def __iter__(self):
        return iter([_Border(self._r, i) for i in (7, 8, 9, 10, 11, 12)])

    def __getattr__(self, k):
        if k == "LineStyle":
            styles = {_Border(self._r, i).LineStyle for i in (7, 8, 9, 10)}
            return styles.pop() if len(styles) == 1 else None
        if k in ("Weight", "Color", "ColorIndex"):
            return 2 if k == "Weight" else 0
        raise AttributeError(k)

    def __setattr__(self, k, v):
        for i in (7, 8, 9, 10, 11, 12):
            setattr(_Border(self._r, i), k, v)


def _paste_range(src: "FakeRange", dst: "FakeRange", what: str):
    """범위 복사(실제 엑셀 흉내): 값·서식·테두리·병합·그 안의 그림. 열 너비·행 높이는 what=='widths'일 때만."""
    sws, dws = src.ws, dst.ws
    if dws.protected:
        raise FakeComError(-2146827284, "시트가 보호되어 있습니다")
    dr, dc = dst.r1 - src.r1, dst.c1 - src.c1
    if what == "widths":
        for c in range(src.c1, src.c2 + 1):
            if c in sws.widths:
                dws.widths[c + dc] = sws.widths[c]
        return
    for r, c in src.cells_iter():
        if what in ("all", "values"):
            cell = sws.cells.get((r, c))
            if cell is None:
                dws.cells.pop((r + dr, c + dc), None)
            else:
                dws.cells[(r + dr, c + dc)] = cell
        if what in ("all", "formats"):
            if (r, c) in sws.fmt:
                dws.fmt[(r + dr, c + dc)] = dict(sws.fmt[(r, c)])
            else:
                dws.fmt.pop((r + dr, c + dc), None)
            dws.borders[(r + dr, c + dc)] = set(sws.borders.get((r, c), set()))
    if what in ("all", "formats"):
        for m in sws.merges:
            if src.r1 <= m[0] and m[2] <= src.r2 and src.c1 <= m[1] and m[3] <= src.c2:
                nm = (m[0] + dr, m[1] + dc, m[2] + dr, m[3] + dc)
                dws.merges = [x for x in dws.merges if not _overlap(x, nm)] + [nm]
    if what == "all":
        for sh in list(sws.shapes):
            tl = sh.TopLeftCell
            if src.r1 <= tl.r1 <= src.r2 and src.c1 <= tl.c1 <= src.c2:
                dws.shapes.append(sh._clone(dws, tl.r1 + dr, tl.c1 + dc))
    dws.wb.saved = False
    dws.wb.app.edits += 1


class FakeShape:
    """그림(Type 13 = msoPicture). 위치는 왼쪽 위 칸에 붙어 있다."""

    def __init__(self, ws, name, row, col, width=120.0, height=60.0, kind=13, data="그림"):
        self.ws, self.Name, self.row, self.col = ws, name, row, col
        self.Width, self.Height, self.Type, self.data = width, height, kind, data
        self.Placement = 2

    @property
    def TopLeftCell(self):
        return FakeRange(self.ws, self.row, self.col, self.row, self.col)

    @property
    def Left(self):
        return self.TopLeftCell.Left

    @Left.setter
    def Left(self, v):
        x, c = 0.0, 1
        while x + _pt(self.ws.widths.get(c, 8.43)) <= float(v) and c < 16384:
            x += _pt(self.ws.widths.get(c, 8.43))
            c += 1
        self.col = c

    @property
    def Top(self):
        return self.TopLeftCell.Top

    @Top.setter
    def Top(self, v):
        y, r = 0.0, 1
        while y + self.ws.heights.get(r, 15.0) <= float(v) and r < 1048576:
            y += self.ws.heights.get(r, 15.0)
            r += 1
        self.row = r

    @property
    def BottomRightCell(self):
        return self.TopLeftCell

    def _clone(self, ws, row, col):
        name = self.Name
        if any(s.Name == name for s in ws.shapes):
            name = "%s %d" % (name, len(ws.shapes) + 1)
        return FakeShape(ws, name, row, col, self.Width, self.Height, self.Type, self.data)

    def Copy(self):
        self.ws.wb.app.clip = ("shape", self)
        return True

    CopyPicture = lambda self, Appearance=1, Format=-4147: self.Copy()  # noqa: E731

    def Duplicate(self):
        d = self._clone(self.ws, self.row, self.col)
        self.ws.shapes.append(d)
        return d

    def Delete(self):
        self.ws.shapes.remove(self)


class _Shapes:
    def __init__(self, ws):
        self.ws = ws

    @property
    def Count(self):
        return len(self.ws.shapes)

    def __call__(self, key):
        if isinstance(key, int):
            return self.ws.shapes[key - 1]
        for s in self.ws.shapes:
            if s.Name == key:
                return s
        raise FakeComError(-2147024809, "그런 이름의 개체가 없습니다")

    Item = __call__

    def __iter__(self):
        return iter(list(self.ws.shapes))

    def AddPicture(self, Filename, LinkToFile=False, SaveWithDocument=True, Left=0, Top=0, Width=-1, Height=-1):
        if not Path(str(Filename)).is_file():
            raise FakeComError(-2146827284, "그림 파일을 찾을 수 없습니다")
        sh = FakeShape(self.ws, "그림 %d" % (len(self.ws.shapes) + 1), 1, 1, 120.0 if Width in (-1, None) else float(Width),
                       60.0 if Height in (-1, None) else float(Height), data=Path(str(Filename)).name)
        sh.Left, sh.Top = Left, Top
        self.ws.shapes.append(sh)
        self.ws.wb.saved = False
        self.ws.wb.app.edits += 1
        return sh


class _Props:
    def __init__(self, rng, names):
        object.__setattr__(self, "_rng", rng)
        object.__setattr__(self, "_names", names)

    def __getattr__(self, k):
        return self._rng._fmt(self._names[k])

    def __setattr__(self, k, v):
        self._rng._setfmt(self._names[k], v)


class _Shift:
    """행·열 넣기·삭제: 아래(오른쪽) 칸을 민다."""

    def __init__(self, ws, kind, a, b):
        self.ws, self.kind, self.a, self.b = ws, kind, a, b

    def _move(self, delta, drop):
        i = 0 if self.kind == "row" else 1
        new = {}
        for key, v in self.ws.cells.items():
            if drop and self.a <= key[i] <= self.b:
                continue
            if key[i] >= self.a and not (drop and key[i] <= self.b):
                key = (key[0] + delta, key[1]) if i == 0 else (key[0], key[1] + delta)
            new[key] = v
        self.ws.cells = new
        self.ws.wb.saved = False

    def Insert(self):
        self._move(self.b - self.a + 1, False)

    def Delete(self):
        self._move(-(self.b - self.a + 1), True)


class FakeSheet:
    def __init__(self, wb, name: str):
        self.wb, self.Name, self.cells, self.protected = wb, name, {}, False
        self.fmt: dict = {}
        self.borders: dict = {}  # (행, 열) → {"L","T","R","B"}
        self.widths: dict = {}  # 열 → 너비(글자 수)
        self.heights: dict = {}  # 행 → 높이(포인트)
        self.merges: list = []  # (r1, c1, r2, c2)
        self.shapes: list = []

    def _merge_at(self, r, c):
        return next((m for m in self.merges if m[0] <= r <= m[2] and m[1] <= c <= m[3]), None)

    @property
    def Shapes(self):
        return _Shapes(self)

    @property
    def Parent(self):
        return self.wb

    def Columns(self, key):
        c = col_num(key) if isinstance(key, str) and key.isalpha() else None
        if isinstance(key, str) and ":" in key:
            a, b = key.split(":")
            return FakeRange(self, 1, col_num(a), 1048576, col_num(b))
        c = c if c is not None else int(key)
        return FakeRange(self, 1, c, 1048576, c)

    def Rows(self, key):
        if isinstance(key, str) and ":" in key:
            a, b = key.split(":")
            return FakeRange(self, int(a), 1, int(b), 16384)
        return FakeRange(self, int(key), 1, int(key), 16384)

    def Paste(self, Destination=None, Link=False):
        clip = self.wb.app.clip
        if not clip:
            raise FakeComError(-2146827284, "붙여 넣을 것이 없습니다")
        dest = Destination or self.wb.app.selection
        if clip[0] == "range":
            _paste_range(clip[1], dest, "all")
        else:
            self.shapes.append(clip[1]._clone(self, dest.r1, dest.c1))
            self.wb.saved = False
            self.wb.app.edits += 1
        return True

    def Copy(self, Before=None, After=None):
        """시트 복사(값·서식·테두리·크기·병합·그림 모두). 다른 통합 문서의 시트를 주면 그 문서로."""
        ref = After if After is not None else Before
        wb = ref.wb if ref is not None else self.wb
        name, n = self.Name, 2
        while any(s.Name == name for s in wb.sheets):
            name, n = "%s (%d)" % (self.Name, n), n + 1
        ws = FakeSheet(wb, name)
        ws.cells, ws.fmt = dict(self.cells), {k: dict(v) for k, v in self.fmt.items()}
        ws.borders = {k: set(v) for k, v in self.borders.items()}
        ws.widths, ws.heights, ws.merges = dict(self.widths), dict(self.heights), list(self.merges)
        ws.shapes = [s._clone(ws, s.row, s.col) for s in self.shapes]
        i = wb.sheets.index(After) + 1 if After is not None else (wb.sheets.index(Before) if Before is not None else len(wb.sheets))
        wb.sheets.insert(i, ws)
        wb.saved = False
        wb.app.edits += 1
        return True

    def Delete(self):
        if self.wb.app.DisplayAlerts:
            raise FakeComError(-2147418111, "삭제 확인 창이 떠 있습니다(DisplayAlerts)")
        self.wb.sheets.remove(self)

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
        t = str(a).strip()
        mr = re.fullmatch(r"(\d+):(\d+)", t)
        if mr:  # 행 전체
            return FakeRange(self, int(mr.group(1)), 1, int(mr.group(2)), 16384)
        mc = re.fullmatch(r"([A-Za-z]+):([A-Za-z]+)", t)
        if mc:  # 열 전체
            return FakeRange(self, 1, col_num(mc.group(1)), 1048576, col_num(mc.group(2)))
        m = re.fullmatch(r"\$?([A-Za-z]+)\$?(\d+)(?::\$?([A-Za-z]+)\$?(\d+))?", t)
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

    def Add(self, before=None, after=None):
        n = len(self.wb.sheets) + 1
        while any(s.Name == "Sheet%d" % n for s in self.wb.sheets):
            n += 1
        ws = FakeSheet(self.wb, "Sheet%d" % n)
        i = self.wb.sheets.index(after) + 1 if after is not None else (self.wb.sheets.index(before) if before is not None else 0)
        self.wb.sheets.insert(i, ws)
        return ws


class _Books:
    def __init__(self, app):
        self.app = app

    @property
    def Count(self):
        return len(self.app.books)

    def __call__(self, key):
        if isinstance(key, int):
            return self.app.books[key - 1]
        for b in self.app.books:
            if b.Name == key or b.Name.rsplit(".", 1)[0] == key:
                return b
        raise FakeComError(-2147352565, "첨자가 범위를 벗어났습니다")

    Item = __call__

    def __iter__(self):
        return iter(list(self.app.books))


class FakeApp:
    def __init__(self):
        self.books: list = []
        self.clip = None
        self.CutCopyMode = False
        self.busy = 0
        self.edits = 0
        self.protected_views = 0
        self.DisplayAlerts = True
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

    @property
    def Workbooks(self):
        return _Books(self)

    @property
    def ActiveWorkbook(self):
        return self.books[0] if self.books else None


class FakeBook:
    def __init__(self, name="시험.xlsx", sheets=("Sheet1",), app: FakeApp | None = None, read_only=False):
        self.app = app or FakeApp()
        self.Name, self.Path, self.saved, self.ReadOnly = name, "C:\\가상", True, read_only
        self.sheets = [FakeSheet(self, n) for n in sheets]
        self.Worksheets = _Sheets(self)
        self.copies: list[Path] = []
        self.save_calls = 0
        self.app.selection = self.sheets[0].Cells(1, 1)
        self.win_selection = self.app.selection  # 이 통합 문서 창의 선택(Window.Selection). Application.Selection은 '활성 창'의 선택
        self.app.books.append(self)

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

    @property
    def Selection(self):
        return self.Parent.win_selection

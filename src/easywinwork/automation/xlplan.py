"""열린 엑셀 창의 '변경 목록' 방식(T1, 2026-12-15 사용자 결정). 명세: doc/specs/tools.md 엑셀 도구.

AI 코드는 엑셀 객체를 받지 않고 **정해진 도우미 함수**만 받는다.
- 읽기(read·formulas·used_range·sheets·…)는 열린 창에서 바로 읽어 파이썬 값(목록·글자·숫자)으로 돌려준다.
- 쓰기(write·write_formulas·clear·set_format·add_sheet·rename_sheet·delete_sheet·insert/delete_rows/columns)는 실행하지 않고 **변경 목록**에 적기만 한다.
코드가 끝나면 우리 코드가 변경 목록을 열린 문서와 비교해 요약을 만들고(AI의 설명은 근거로 쓰지 않음), 위험 기준에 걸리는 것만 승인을 받은 뒤
열린 창에 바로 적용하고 다시 읽어 확인한다. 되돌림 자료는 파일 전체가 아니라 **바뀌는 칸의 이전 값·서식만** 남긴다(구조를 바꾸는 동작만 파일 사본).

코드 검사는 문법 트리(AST)로 한다: import, 밑줄(_)로 시작하는 이름·속성, 프레임·형식 문자열 속성(format 등)을 막아 도우미 너머의 엑셀 객체에 닿지 못하게 한다.
도우미는 엑셀 객체를 돌려주지 않는다. 그래도 완전한 격리는 아니므로 위험한 변경은 승인을 받고, 적용은 언제나 우리 코드가 한다.
"""
from __future__ import annotations

import ast
import hashlib
import json
import math
import re

MAX_OPS = 200
MAX_PLAN_CELLS = 100_000  # 한 계획에서 바꿀 수 있는 칸
MAX_READ_CELLS = 200_000  # 코드 안에서 한 번에 읽는 칸(토큰과 무관, 속도 보호)
UNDO_KEEP = 20
UNDO_FMT_CELLS = 2000  # 서식 되돌림 자료를 칸별로 남기는 상한
DENY_ATTR = {"format", "format_map", "gi_frame", "gi_code", "gi_yieldfrom", "cr_frame", "cr_code", "ag_frame", "ag_code",
             "f_back", "f_globals", "f_locals", "f_builtins", "f_code", "tb_frame", "tb_next", "mro", "func_globals"}
ALIGN = {"left": -4131, "center": -4108, "right": -4152, "general": 1}
FMT_KEYS = ("bold", "italic", "font_size", "color", "fill", "number_format", "align", "wrap")
EDGES = {"left": 7, "top": 8, "bottom": 9, "right": 10, "inside_v": 11, "inside_h": 12}
EDGE_SETS = {"all": (7, 8, 9, 10, 11, 12), "outline": (7, 8, 9, 10), "inside": (11, 12), "none": (7, 8, 9, 10, 11, 12)}
XL_NONE, XL_CONTINUOUS, XL_THIN = -4142, 1, 2
MAX_LAYOUT_CELLS = 2000  # layout()이 칸마다 서식·테두리를 읽는 상한(엑셀 호출이 칸마다 생김)
PIC_EXT = (".png", ".jpg", ".jpeg", ".gif", ".bmp")


class PlanError(ValueError):
    """코드의 도우미 사용이 잘못됨(주소·모양·이름). 메시지는 AI에게 그대로 간다."""


def check_code(code: str) -> str | None:
    """막힌 것이 있으면 그 설명, 없으면 None."""
    try:
        tree = ast.parse(code, "<xl_plan>")
    except SyntaxError as e:
        return "문법 오류(%d줄): %s" % (e.lineno or 0, e.msg)
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            return "import는 쓸 수 없습니다"
        if isinstance(node, ast.Attribute) and (node.attr.startswith("_") or node.attr in DENY_ATTR):
            return "쓸 수 없는 속성: .%s" % node.attr
        if isinstance(node, ast.Name) and node.id.startswith("_"):
            return "밑줄로 시작하는 이름은 쓸 수 없습니다: %s" % node.id
        if isinstance(node, ast.ExceptHandler) and node.type is None:
            return "모든 예외를 삼키는 except:는 쓸 수 없습니다(except Exception은 됨)"
    return None


def _hex_to_bgr(v) -> int:
    if isinstance(v, int):
        return v
    m = re.fullmatch(r"#?([0-9a-fA-F]{6})", str(v).strip())
    if not m:
        raise PlanError("색은 '#RRGGBB' 형식입니다: %r" % (v,))
    h = m.group(1)
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return r + g * 256 + b * 65536


def _plain(v):
    """도우미가 돌려주는 값은 파이썬 기본 값만(엑셀 객체·날짜 객체를 넘기지 않는다)."""
    if v is None or isinstance(v, (bool, int, str)):
        return v
    if isinstance(v, float):
        return int(v) if v.is_integer() and abs(v) < 1e15 else v
    if hasattr(v, "isoformat"):
        return v.isoformat()
    return str(v)


class _Addr:
    """계획 안에서 새로 만들 시트의 범위(아직 엑셀에 없으므로 주소만 푼다). COM 범위와 같은 이름의 속성을 가진다."""

    def __init__(self, a: str):
        m = re.fullmatch(r"\$?([A-Za-z]{1,3})\$?(\d+)(?::\$?([A-Za-z]{1,3})\$?(\d+))?", str(a).strip())
        if not m:
            raise PlanError("범위 주소가 잘못됐습니다: %r (예: 'A1:C10')" % (a,))
        c1, r1 = _colindex(m.group(1)), int(m.group(2))
        c2, r2 = (_colindex(m.group(3)), int(m.group(4))) if m.group(3) else (c1, r1)
        self.Row, self.Column = min(r1, r2), min(c1, c2)
        self.Rows = type("N", (), {"Count": abs(r2 - r1) + 1})()
        self.Columns = type("N", (), {"Count": abs(c2 - c1) + 1})()
        from .excel import _col
        a1 = "%s%d" % (_col(self.Column), self.Row)
        last = "%s%d" % (_col(self.Column + self.Columns.Count - 1), self.Row + self.Rows.Count - 1)
        self.Address = a1 if a1 == last else a1 + ":" + last


class Planner:
    """AI 코드에 줄 도우미와 변경 목록. tb는 ExcelToolbox(엑셀 접근·검증 도우미를 빌려 쓴다)."""

    def __init__(self, tb, books: list[str] | None = None, files_dir: str | None = None):
        self._tb = tb
        self.ops: list[dict] = []
        self._cells = 0
        self._new: set[str] = set()  # 이 계획에서 새로 만들 시트(아직 엑셀에 없음)
        self._books = [str(b) for b in (books or [])]  # 읽을 수 있는 다른 통합 문서(사용자가 고른 엑셀 창만, 실행층이 정함)
        self._files = files_dir  # 그림 파일을 찾는 대화 작업 폴더(실행층이 정함)
        self.notes: list[str] = []  # 적용 결과에 함께 알릴 말(빠지는 그림 등)

    # ---- 다른 통합 문서(같은 엑셀에서 열린, 사용자가 고른 창만)
    def _book(self, workbook):
        """workbook 이름 → 통합 문서 객체. None이면 이 문서."""
        if workbook is None:
            return self._tb.wb()
        want = str(workbook).strip()
        stem = want.rsplit(".", 1)[0] if want.lower().endswith((".xlsx", ".xlsm", ".xls", ".xlsb", ".csv")) else want
        if not any(stem == b or want == b or b.startswith(stem + ".") or b.rsplit(".", 1)[0] == stem for b in self._books):
            raise PlanError("통합 문서 '%s'는 사용 중인 창이 아닙니다. 읽을 수 있는 문서: %s (필요하면 사용자에게 그 엑셀 창을 추가해 달라고 하세요)"
                            % (want, ", ".join(self._books) or "없음"))
        c = self._tb._com
        app = self._tb.app()
        for i in range(1, int(c(lambda: app.Workbooks.Count)) + 1):
            b = c(lambda i=i: app.Workbooks(i))
            name = str(c(lambda b=b: b.Name))
            if name == want or name.rsplit(".", 1)[0] == stem:
                return b
        raise PlanError("열린 통합 문서 중에 '%s'가 없습니다(같은 엑셀 프로그램에서 열려 있어야 합니다)." % want)

    def _ext_sheet(self, workbook, sheet):
        """다른 문서(또는 이 문서)의 시트 객체와 (문서 이름, 시트 이름)."""
        if workbook is None:
            name, ws = self._sheet_name(sheet)
            if ws is None:
                raise PlanError("시트 '%s'는 이 계획에서 새로 만들 시트라 아직 읽을 수 없습니다." % name)
            return ws, None, name
        c = self._tb._com
        wb = self._book(workbook)
        try:
            ws = c(lambda: wb.Worksheets(sheet) if sheet else wb.ActiveSheet)
        except Exception:  # noqa: BLE001
            raise PlanError("통합 문서 '%s'에 시트 '%s'가 없습니다." % (workbook, sheet)) from None
        return ws, str(c(lambda: wb.Name)), str(c(lambda: ws.Name))

    # ---- 주소 도우미
    def _sheet_name(self, sheet):
        if sheet is not None and str(sheet) in self._new:
            return str(sheet), None
        ws = self._tb._sheet(sheet)
        return str(self._tb._com(lambda: ws.Name)), ws

    def _rng(self, range_, sheet):
        name, ws = self._sheet_name(sheet)
        if ws is None:
            return name, None, _Addr(range_)
        try:
            rng = self._tb._com(lambda: ws.Range(str(range_)))
        except Exception:  # noqa: BLE001
            raise PlanError("범위 주소가 잘못됐습니다: %r (예: 'A1:C10')" % (range_,)) from None
        return name, ws, rng

    def _shape(self, rng):
        c = self._tb._com
        return int(c(lambda: rng.Rows.Count)), int(c(lambda: rng.Columns.Count))

    # ---- 읽기(열린 창에서 바로)
    def read(self, range_=None, sheet=None, what="values", workbook=None):
        ws, _, _ = self._ext_sheet(workbook, sheet)
        c = self._tb._com
        rng = c(lambda: ws.Range(str(range_)) if range_ else ws.UsedRange)
        rows, cols = self._shape(rng)
        if rows * cols > MAX_READ_CELLS:
            raise PlanError("한 번에 읽을 수 있는 칸은 %d개까지입니다(%d칸)." % (MAX_READ_CELLS, rows * cols))
        raw = c(lambda: rng.Formula if what == "formulas" else rng.Value)
        return [[_plain(v) for v in r] for r in self._tb._grid(raw)]

    def formulas(self, range_=None, sheet=None, workbook=None):
        return self.read(range_, sheet, "formulas", workbook)

    def layout(self, range_=None, sheet=None, workbook=None):
        """원본 모양: 열 너비·행 높이·병합·그림 위치·테두리(칸마다 L·T·R·B)·기본과 다른 서식. 원본을 그대로 옮길 때 먼저 본다."""
        ws, book, sname = self._ext_sheet(workbook, sheet)
        c = self._tb._com
        tb = self._tb
        rng = c(lambda: ws.Range(str(range_)) if range_ else ws.UsedRange)
        r0, c0 = int(c(lambda: rng.Row)), int(c(lambda: rng.Column))
        rows, cols = self._shape(rng)
        from .excel import _col
        out = {"workbook": book or str(c(lambda: tb.wb().Name)), "sheet": sname, "range": tb._addr(rng),
               "col_widths": {}, "row_heights": {}, "merges": [], "pictures": [], "borders": {}, "formats": {}}
        for j in range(min(cols, 200)):
            out["col_widths"][_col(c0 + j)] = round(float(c(lambda j=j: ws.Cells(r0, c0 + j).ColumnWidth)), 2)
        for i in range(min(rows, 500)):
            h = round(float(c(lambda i=i: ws.Cells(r0 + i, c0).RowHeight)), 2)
            out["row_heights"][str(r0 + i)] = h
        hs = list(out["row_heights"].values())
        if hs:  # 흔한 높이는 빼고 다른 행만(글이 길어지지 않게)
            common = max(set(hs), key=hs.count)
            out["row_heights"] = {k: v for k, v in out["row_heights"].items() if v != common}
            out["row_height_default"] = common
        seen = set()
        n = 0
        for i in range(rows):
            for j in range(cols):
                n += 1
                if n > MAX_LAYOUT_CELLS:
                    out["cut"] = "칸이 %d개를 넘어 테두리·서식·병합은 앞부분만 읽었습니다. range를 나눠 읽으세요." % MAX_LAYOUT_CELLS
                    break
                cell = c(lambda i=i, j=j: ws.Cells(r0 + i, c0 + j))
                a = "%s%d" % (_col(c0 + j), r0 + i)
                if c(lambda cell=cell: cell.MergeCells):
                    m = tb._addr(c(lambda cell=cell: cell.MergeArea))
                    if m not in seen:
                        seen.add(m)
                        out["merges"].append(m)
                edges = "".join(k for k, e in (("L", 7), ("T", 8), ("R", 10), ("B", 9))
                                if c(lambda cell=cell, e=e: cell.Borders(e).LineStyle) not in (XL_NONE, None, 0))
                if edges:
                    out["borders"][a] = edges
                f = {}
                for key in FMT_KEYS:
                    v = _fmt_get(tb, cell, key)
                    if v is not None and v != _FMT_PLAIN.get(key):
                        f[key] = _bgr_to_hex(v) if key in ("color", "fill") else v
                if f:
                    out["formats"][a] = f
            else:
                continue
            break
        try:
            for k in range(1, int(c(lambda: ws.Shapes.Count)) + 1):
                sh = c(lambda k=k: ws.Shapes(k))
                out["pictures"].append({"name": str(c(lambda: sh.Name)), "cell": tb._addr(c(lambda: sh.TopLeftCell)),
                                        "width": round(float(c(lambda: sh.Width)), 1), "height": round(float(c(lambda: sh.Height)), 1)})
        except Exception:  # noqa: BLE001 그림 목록을 못 읽으면 비워 둔다
            pass
        return out

    def used_range(self, sheet=None):
        name, ws = self._sheet_name(sheet)
        if ws is None:
            return ""
        return self._tb._addr(self._tb._com(lambda: ws.UsedRange))

    def sheets(self):
        wb = self._tb.wb()
        c = self._tb._com
        have = [str(c(lambda i=i: wb.Worksheets(i).Name)) for i in range(1, int(c(lambda: wb.Worksheets.Count)) + 1)]
        return have + sorted(self._new - set(have))

    def active_sheet(self):
        return str(self._tb._com(lambda: self._tb.wb().ActiveSheet.Name))

    def selection(self):
        try:
            sel = self._tb._com(lambda: self._tb.app().Selection)
            return {"sheet": str(self._tb._com(lambda: sel.Worksheet.Name)), "range": self._tb._addr(sel)}
        except Exception:  # noqa: BLE001
            return None

    # ---- 쓰기(기록만)
    def _add(self, op: dict, cells: int = 0):
        if len(self.ops) >= MAX_OPS:
            raise PlanError("한 번에 %d개 동작까지 계획할 수 있습니다. 나눠서 하세요." % MAX_OPS)
        self._cells += cells
        if self._cells > MAX_PLAN_CELLS:
            raise PlanError("한 번에 바꿀 수 있는 칸은 %d개까지입니다." % MAX_PLAN_CELLS)
        self.ops.append(op)

    def _grid_for(self, rng, values, range_):
        rows, cols = self._shape(rng)
        if isinstance(values, (list, tuple)) and values and isinstance(values[0], (list, tuple)):
            grid = [list(r) for r in values]
        elif isinstance(values, (list, tuple)):
            grid = [list(values)] if rows == 1 else [[v] for v in values]
        else:
            grid = [[values] * cols for _ in range(rows)]  # 값 하나를 범위 전체에
        if len(grid) != rows or any(len(r) != cols for r in grid):
            raise PlanError("범위 %s는 %d행 %d열인데 값은 %d행 %s열입니다." % (range_, rows, cols, len(grid), max((len(r) for r in grid), default=0)))
        for r in grid:
            for v in r:
                if not (v is None or isinstance(v, (bool, int, float, str))):
                    raise PlanError("칸에 넣을 수 있는 값은 글자·숫자·참거짓·None입니다: %r" % (v,))
                if isinstance(v, float) and not math.isfinite(v):
                    raise PlanError("무한대·NaN은 넣을 수 없습니다.")
        return grid, rows * cols

    def write(self, range_, values, sheet=None):
        name, ws, rng = self._rng(range_, sheet)
        grid, n = self._grid_for(rng, values, range_)
        self._add({"op": "write", "sheet": name, "range": _addr_of(self._tb, rng), "values": grid}, n)

    def write_formulas(self, range_, formulas, sheet=None):
        name, ws, rng = self._rng(range_, sheet)
        grid, n = self._grid_for(rng, formulas, range_)
        self._add({"op": "write_formulas", "sheet": name, "range": _addr_of(self._tb, rng), "values": grid}, n)

    def clear(self, range_, sheet=None):
        name, ws, rng = self._rng(range_, sheet)
        r, c = self._shape(rng)
        self._add({"op": "clear", "sheet": name, "range": _addr_of(self._tb, rng)}, r * c)

    def set_format(self, range_, sheet=None, bold=None, italic=None, font_size=None, color=None, fill=None,
                   number_format=None, align=None, wrap=None):
        name, ws, rng = self._rng(range_, sheet)
        props = {}
        if bold is not None:
            props["bold"] = bool(bold)
        if italic is not None:
            props["italic"] = bool(italic)
        if font_size is not None:
            props["font_size"] = float(font_size)
        if color is not None:
            props["color"] = _hex_to_bgr(color)
        if fill is not None:
            props["fill"] = _hex_to_bgr(fill)
        if number_format is not None:
            props["number_format"] = str(number_format)
        if align is not None:
            if str(align) not in ALIGN:
                raise PlanError("align은 left·center·right·general 중 하나입니다.")
            props["align"] = str(align)
        if wrap is not None:
            props["wrap"] = bool(wrap)
        if not props:
            raise PlanError("set_format에 바꿀 서식이 없습니다.")
        r, c = self._shape(rng)
        self._add({"op": "format", "sheet": name, "range": _addr_of(self._tb, rng), "props": props}, r * c)

    def add_sheet(self, name):
        name = str(name).strip()
        if not name or len(name) > 31 or re.search(r"[\\/?*\[\]:]", name):
            raise PlanError("시트 이름이 잘못됐습니다: %r" % name)
        if name in self.sheets():
            raise PlanError("이미 있는 시트입니다: %s" % name)
        self._add({"op": "add_sheet", "name": name})
        self._new.add(name)

    def rename_sheet(self, old, new):
        if str(old) not in self.sheets():
            raise PlanError("시트 '%s'가 없습니다." % old)
        self._add({"op": "rename_sheet", "sheet": str(old), "new": str(new).strip()})

    def delete_sheet(self, name):
        if str(name) not in self.sheets():
            raise PlanError("시트 '%s'가 없습니다." % name)
        self._add({"op": "delete_sheet", "sheet": str(name)})

    def _rows_cols(self, op, sheet, start, count):
        name, _ = self._sheet_name(sheet)
        start, count = int(start), int(count)
        if start < 1 or count < 1 or count > 10000:
            raise PlanError("시작은 1 이상, 개수는 1~10000입니다.")
        self._add({"op": op, "sheet": name, "start": start, "count": count})

    # ---- 모양(4차 F2): 테두리·크기·병합·그림·다른 문서에서 복사
    def set_border(self, range_, sheet=None, edges="all"):
        if edges not in EDGE_SETS:
            raise PlanError("edges는 all(모든 칸)·outline(바깥)·inside(안쪽)·none(지움) 중 하나입니다.")
        name, ws, rng = self._rng(range_, sheet)
        r, c = self._shape(rng)
        self._add({"op": "border", "sheet": name, "range": _addr_of(self._tb, rng), "edges": edges}, r * c)

    def set_column_width(self, columns, width, sheet=None):
        cols = _col_span(columns)
        w = float(width)
        if not 0 <= w <= 255:
            raise PlanError("열 너비는 0~255(글자 수)입니다.")
        name, _ = self._sheet_name(sheet)
        self._add({"op": "col_width", "sheet": name, "columns": cols, "width": w})

    def set_row_height(self, rows, height, sheet=None):
        a, b = _row_span(rows)
        h = float(height)
        if not 0 <= h <= 409:
            raise PlanError("행 높이는 0~409(포인트)입니다.")
        name, _ = self._sheet_name(sheet)
        self._add({"op": "row_height", "sheet": name, "rows": [a, b], "height": h})

    def merge(self, range_, sheet=None):
        name, ws, rng = self._rng(range_, sheet)
        self._add({"op": "merge", "sheet": name, "range": _addr_of(self._tb, rng)})

    def unmerge(self, range_, sheet=None):
        name, ws, rng = self._rng(range_, sheet)
        self._add({"op": "unmerge", "sheet": name, "range": _addr_of(self._tb, rng)})

    def copy_from(self, workbook, sheet, range_=None, to="A1", to_sheet=None, what="all", sizes=True):
        """다른 통합 문서(또는 이 문서)의 범위를 이 문서의 to(왼쪽 위 칸)로 복사. what=all이면 값·수식·서식·테두리·병합·그림,
        values면 값만, formats면 서식만. sizes=True면 열 너비·행 높이도 원본과 같게. 사용자 클립보드는 쓰지 않는다.
        range를 생략하면 사용 범위에 시트의 그림까지 들어가게 넓힌다. 범위 밖에 남는 그림은 결과 notes로 알린다."""
        if what not in ("all", "values", "formats"):
            raise PlanError("what은 all·values·formats 중 하나입니다.")
        ws, book, sname = self._ext_sheet(workbook, sheet)
        c = self._tb._com
        pics = []
        try:
            for k in range(1, int(c(lambda: ws.Shapes.Count)) + 1):
                sh = c(lambda k=k: ws.Shapes(k))
                tl, br = c(lambda: sh.TopLeftCell), c(lambda: sh.BottomRightCell)
                pics.append((str(c(lambda: sh.Name)), int(c(lambda: tl.Row)), int(c(lambda: tl.Column)),
                             int(c(lambda: br.Row)), int(c(lambda: br.Column)), self._tb._addr(tl)))
        except Exception:  # noqa: BLE001 그림을 못 세면 범위만으로
            pics = []
        try:
            if range_ is None:
                u = c(lambda: ws.UsedRange)
                r1, c1 = int(c(lambda: u.Row)), int(c(lambda: u.Column))
                r2, c2 = r1 + int(c(lambda: u.Rows.Count)) - 1, c1 + int(c(lambda: u.Columns.Count)) - 1
                for _n, pr1, pc1, pr2, pc2, _a in pics:
                    r1, c1, r2, c2 = min(r1, pr1), min(c1, pc1), max(r2, pr2), max(c2, pc2)
                src = c(lambda: ws.Range(ws.Cells(r1, c1), ws.Cells(r2, c2)))
            else:
                src = c(lambda: ws.Range(str(range_)))
        except Exception:  # noqa: BLE001
            raise PlanError("범위 주소가 잘못됐습니다: %r" % (range_,)) from None
        sr, sc = int(c(lambda: src.Row)), int(c(lambda: src.Column))
        sr2, sc2 = sr + int(c(lambda: src.Rows.Count)) - 1, sc + int(c(lambda: src.Columns.Count)) - 1
        outside = ["%s(%s)" % (n, a) for n, pr1, pc1, _r2, _c2, a in pics if not (sr <= pr1 <= sr2 and sc <= pc1 <= sc2)]
        if outside and what == "all":
            self.notes.append("원본 시트의 그림 %d개가 복사 범위 밖이라 빠집니다: %s. 넣으려면 범위를 넓히거나 range를 생략하세요."
                              % (len(outside), ", ".join(outside[:5])))
        rows, cols = self._shape(src)
        dname, dws, dst = self._rng(to, to_sheet)
        if dws is not None:
            r0, c0 = int(c(lambda: dst.Row)), int(c(lambda: dst.Column))
            dst = c(lambda: dws.Range(dws.Cells(r0, c0), dws.Cells(r0 + rows - 1, c0 + cols - 1)))
            daddr = self._tb._addr(dst)
        else:
            a = _Addr(str(to).split(":")[0])
            from .excel import _col
            daddr = "%s%d:%s%d" % (_col(a.Column), a.Row, _col(a.Column + cols - 1), a.Row + rows - 1)
        self._add({"op": "copy", "sheet": dname, "range": daddr, "src_book": book or str(c(lambda: self._tb.wb().Name)),
                   "src_sheet": sname, "src_range": self._tb._addr(src), "what": what, "sizes": bool(sizes)}, rows * cols)

    def insert_picture(self, file, cell, sheet=None, width=None, height=None):
        """대화 작업 폴더의 그림 파일(첨부 사본·out/ 아래)을 cell 위치에 넣는다."""
        if not self._files:
            raise PlanError("이 대화에는 작업 폴더가 없어 그림 파일을 넣을 수 없습니다.")
        from pathlib import Path

        root = Path(self._files).resolve()
        p = (root / str(file)).resolve()
        if root not in p.parents or not p.is_file():
            raise PlanError("작업 폴더 안의 그림 파일이 아닙니다: %s" % file)
        if p.suffix.lower() not in PIC_EXT:
            raise PlanError("그림 파일(png·jpg·gif·bmp)만 넣을 수 있습니다.")
        name, ws, rng = self._rng(cell, sheet)
        self._add({"op": "picture", "sheet": name, "range": _addr_of(self._tb, rng).split(":")[0], "file": str(p),
                   "width": None if width is None else float(width), "height": None if height is None else float(height)})

    def insert_rows(self, row, count=1, sheet=None):
        self._rows_cols("insert_rows", sheet, row, count)

    def delete_rows(self, row, count=1, sheet=None):
        self._rows_cols("delete_rows", sheet, row, count)

    def insert_columns(self, column, count=1, sheet=None):
        self._rows_cols("insert_columns", sheet, _colindex(column), count)

    def delete_columns(self, column, count=1, sheet=None):
        self._rows_cols("delete_columns", sheet, _colindex(column), count)

    def namespace(self) -> dict:
        """AI 코드에 줄 이름들(함수만). 엑셀 객체는 넣지 않는다."""
        names = ("read", "formulas", "layout", "used_range", "sheets", "active_sheet", "selection", "write", "write_formulas", "clear",
                 "set_format", "set_border", "set_column_width", "set_row_height", "merge", "unmerge", "copy_from", "insert_picture",
                 "add_sheet", "rename_sheet", "delete_sheet", "insert_rows", "delete_rows", "insert_columns", "delete_columns")
        ns = {}
        for n in names:
            fn = getattr(self, n)

            def wrap(*a, _fn=fn, **k):  # 밑줄 인자는 코드에서 쓸 수 없다(AST 검사)
                if "range" in k:  # read(range="A1:B2")처럼 써도 된다
                    k["range_"] = k.pop("range")
                return _fn(*a, **k)
            ns[n] = wrap
        ns["math"] = math
        ns["result"] = None
        return ns


_FMT_PLAIN = {"bold": False, "italic": False, "font_size": 11.0, "color": 0, "fill": 16777215, "number_format": "General",
              "align": 1, "wrap": False}


def _bgr_to_hex(v) -> str:
    try:
        v = int(v)
    except (TypeError, ValueError):
        return str(v)
    return "#%02X%02X%02X" % (v & 0xFF, (v >> 8) & 0xFF, (v >> 16) & 0xFF)


def _col_span(columns) -> list[int]:
    """'A', 'A:D', 3, ['A','C'] → [첫 열, 끝 열]."""
    if isinstance(columns, (list, tuple)) and len(columns) == 2:
        a, b = _colindex(columns[0]), _colindex(columns[1])
    else:
        t = str(columns).strip() if not isinstance(columns, int) else columns
        if isinstance(t, str) and ":" in t:
            a, b = (_colindex(x.strip()) for x in t.split(":", 1))
        else:
            a = b = _colindex(t)
    if a < 1 or b < a or b > 16384:
        raise PlanError("열 범위가 잘못됐습니다: %r" % (columns,))
    return [a, b]


def _row_span(rows) -> tuple[int, int]:
    t = str(rows).strip()
    try:
        a, b = (int(x) for x in t.split(":", 1)) if ":" in t else (int(t), int(t))
    except ValueError:
        raise PlanError("행은 3이나 '1:5'처럼 줍니다: %r" % (rows,)) from None
    if a < 1 or b < a or b > 1048576:
        raise PlanError("행 범위가 잘못됐습니다: %r" % (rows,))
    return a, b


def _addr_of(tb, rng) -> str:
    return rng.Address if isinstance(rng, _Addr) else tb._addr(rng)


def _colindex(column) -> int:
    if isinstance(column, int):
        return column
    s = str(column).strip().upper()
    if not re.fullmatch(r"[A-Z]{1,3}", s):
        raise PlanError("열은 'C' 같은 글자나 번호입니다: %r" % (column,))
    n = 0
    for ch in s:
        n = n * 26 + ord(ch) - 64
    return n


def plan_digest(ops: list[dict]) -> str:
    return hashlib.sha1(json.dumps(ops, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:10]


# ------------------------------------------------------------------ 요약·위험 판정
def _blank(v) -> bool:
    return v is None or v == ""


def _is_formula(v) -> bool:
    return isinstance(v, str) and v.startswith("=")


def analyze(tb, ops: list[dict], auto_cells: int) -> dict:
    """변경 목록을 열린 문서와 비교해 요약과 위험 이유를 만든다(우리 코드가 센다)."""
    from .excel import _col, _differs, _show

    lines, risks, changed_total, sample = [], [], 0, []  # noqa: F841
    over = form_before = form_new = 0
    new_sheets = set()
    for op in ops:
        k = op["op"]
        if k == "add_sheet":
            new_sheets.add(op["name"])
        if k in ("write", "write_formulas", "clear"):
            if op["sheet"] in new_sheets:  # 이 계획에서 만들 시트: 지금은 비어 있다
                a = _Addr(op["range"])
                before = [[None] * a.Columns.Count for _ in range(a.Rows.Count)]
                r0, c0 = a.Row, a.Column
            else:
                ws = tb._sheet(op["sheet"])
                rng = tb._com(lambda: ws.Range(op["range"]))
                before = tb._grid(tb._com(lambda: rng.Formula))
                r0, c0 = int(tb._com(lambda: rng.Row)), int(tb._com(lambda: rng.Column))
            new = op.get("values") or [[None] * len(before[0]) for _ in before]
            n = 0
            for i, row in enumerate(before):
                for j, b in enumerate(row):
                    v = new[i][j]
                    if k == "clear":
                        if _blank(b):
                            continue
                    elif not _differs(b, tb._prepare_value(v, k == "write_formulas")):
                        continue
                    n += 1
                    if not _blank(b):
                        over += 1
                    if _is_formula(b):
                        form_before += 1
                    if k == "write_formulas" and _is_formula(v):
                        form_new += 1
                    if len(sample) < 20:
                        sample.append("  %s!%s%d: %s → %s" % (op["sheet"], _col(c0 + j), r0 + i, _show(b),
                                                              "(지움)" if k == "clear" else _show(v)))
            changed_total += n
            verb = {"write": "값 쓰기", "write_formulas": "수식 쓰기", "clear": "내용 지우기"}[k]
            lines.append("시트 '%s' %s: %s (바뀌는 칸 %d개)" % (op["sheet"], op["range"], verb, n))
        elif k == "format":
            lines.append("시트 '%s' %s: 서식 바꾸기(%s)" % (op["sheet"], op["range"], ", ".join(_fmt_names(op["props"]))))
        elif k == "border":
            lines.append("시트 '%s' %s: 테두리(%s)" % (op["sheet"], op["range"], {"all": "모든 칸", "outline": "바깥", "inside": "안쪽",
                                                                              "none": "지움"}[op["edges"]]))
        elif k == "col_width":
            a, b = op["columns"]
            lines.append("시트 '%s' 열 %s 너비 %g" % (op["sheet"], _col(a) if a == b else "%s:%s" % (_col(a), _col(b)), op["width"]))
        elif k == "row_height":
            a, b = op["rows"]
            lines.append("시트 '%s' 행 %s 높이 %g" % (op["sheet"], a if a == b else "%d:%d" % (a, b), op["height"]))
        elif k == "merge":
            lines.append("시트 '%s' %s: 칸 병합" % (op["sheet"], op["range"]))
            if op["sheet"] not in new_sheets:
                ws = tb._sheet(op["sheet"])
                grid = tb._grid(tb._com(lambda: ws.Range(op["range"]).Formula))
                lost = sum(1 for i, row in enumerate(grid) for j, v in enumerate(row) if (i or j) and not _blank(v))
                if lost:
                    risks.append("병합으로 왼쪽 위 칸 말고 %d칸의 값이 사라짐" % lost)
        elif k == "unmerge":
            lines.append("시트 '%s' %s: 병합 풀기" % (op["sheet"], op["range"]))
        elif k == "picture":
            lines.append("시트 '%s' %s: 그림 넣기(%s)" % (op["sheet"], op["range"], op["file"].replace("\\", "/").rsplit("/", 1)[-1]))
        elif k == "copy":
            src = _src_range(tb, op)
            sf = tb._grid(tb._com(lambda: src.Formula))
            if op["sheet"] in new_sheets:
                before = [[None] * len(sf[0]) for _ in sf]
            else:
                ws = tb._sheet(op["sheet"])
                before = tb._grid(tb._com(lambda: ws.Range(op["range"]).Formula))
            n = nf = 0
            for i, row in enumerate(sf):
                for j, v in enumerate(row):
                    b = before[i][j]
                    if op["what"] == "formats":
                        continue
                    if _differs(b, v) and not (_blank(b) and _blank(v)):
                        n += 1
                        if not _blank(b):
                            over += 1
                        if _is_formula(b):
                            form_before += 1
                    if op["what"] == "all" and _is_formula(v):
                        nf += 1
            changed_total += n
            what = {"all": "값·수식·서식·테두리·병합·그림", "values": "값만", "formats": "서식만"}[op["what"]]
            lines.append("'%s' %s!%s → 시트 '%s' %s: %s 복사%s (바뀌는 칸 %d개)" % (
                op["src_book"], op["src_sheet"], op["src_range"], op["sheet"], op["range"], what,
                ", 열 너비·행 높이 맞춤" if op["sizes"] else "", n))
            if nf:
                risks.append("수식 %d개를 복사(다른 문서를 가리킬 수 있음)" % nf)
        elif k == "add_sheet":
            lines.append("새 시트 '%s' 추가" % op["name"])
        elif k == "rename_sheet":
            lines.append("시트 이름 '%s' → '%s'" % (op["sheet"], op["new"]))
            risks.append("시트 이름 바꿈")
        elif k == "delete_sheet":
            lines.append("시트 '%s' 삭제" % op["sheet"])
            risks.append("시트 삭제")
        else:
            what = {"insert_rows": "행 %d부터 %d개 넣기", "delete_rows": "행 %d부터 %d개 삭제",
                    "insert_columns": "열 %s부터 %d개 넣기", "delete_columns": "열 %s부터 %d개 삭제"}[k]
            start = op["start"] if "rows" in k else _col(op["start"])
            lines.append("시트 '%s' %s" % (op["sheet"], what % (start, op["count"])))
            risks.append("행·열 삭제" if k.startswith("delete") else "행·열 넣기(아래·오른쪽 칸이 밀림)")
    if over:
        risks.append("기존 값 %d칸을 덮어쓰거나 지움" % over)
    if form_before:
        risks.append("수식이 든 칸 %d개가 바뀜" % form_before)
    if form_new:
        risks.append("수식 %d개를 넣음(수식은 외부 연결·계산을 할 수 있음)" % form_new)
    if changed_total > auto_cells:
        risks.append("바뀌는 칸이 %d개(기준 %d칸 초과)" % (changed_total, auto_cells))
    return {"lines": lines, "sample": sample, "risks": sorted(set(risks), key=risks.index), "cells": changed_total,
            "structural": any(op["op"] in ("delete_sheet", "insert_rows", "delete_rows", "insert_columns", "delete_columns")
                              for op in ops)}


def _fmt_names(props: dict) -> list[str]:
    names = {"bold": "굵게", "italic": "기울임", "font_size": "글자 크기", "color": "글자색", "fill": "채우기색",
             "number_format": "표시 형식", "align": "맞춤", "wrap": "줄 바꿈"}
    return [names[k] for k in props]


# ------------------------------------------------------------------ 적용·되돌림
def _fmt_get(tb, rng, key):
    get = {"bold": lambda: rng.Font.Bold, "italic": lambda: rng.Font.Italic, "font_size": lambda: rng.Font.Size,
           "color": lambda: rng.Font.Color, "fill": lambda: rng.Interior.Color, "number_format": lambda: rng.NumberFormat,
           "align": lambda: rng.HorizontalAlignment, "wrap": lambda: rng.WrapText}[key]
    return _plain(tb._com(get))


def _fmt_set(tb, rng, key, v):
    c = tb._com
    if key == "align" and isinstance(v, str):
        v = ALIGN[v]
    target = {"bold": (lambda: rng.Font, "Bold"), "italic": (lambda: rng.Font, "Italic"), "font_size": (lambda: rng.Font, "Size"),
              "color": (lambda: rng.Font, "Color"), "fill": (lambda: rng.Interior, "Color"),
              "number_format": (lambda: rng, "NumberFormat"), "align": (lambda: rng, "HorizontalAlignment"),
              "wrap": (lambda: rng, "WrapText")}[key]
    obj = c(target[0])
    c(lambda: setattr(obj, target[1], v))


def apply(tb, ops: list[dict]) -> tuple[list[dict], list[str]]:
    """변경 목록을 열린 창에 적용한다. (되돌림 자료, 검증 실패 칸). 적용은 엑셀 객체를 쓰는 우리 코드만 한다."""
    from .excel import _col, _differs_loose, _expect

    c = tb._com
    wb = tb.wb()
    undo, bad = [], []
    for op in ops:
        k = op["op"]
        if k in ("write", "write_formulas", "clear", "format"):
            ws = tb._sheet(op["sheet"])
            rng = c(lambda: ws.Range(op["range"]))
            r0, c0 = int(c(lambda: rng.Row)), int(c(lambda: rng.Column))
            if k == "format":
                n = int(c(lambda: rng.Rows.Count)) * int(c(lambda: rng.Columns.Count))
                prev = None
                if n <= UNDO_FMT_CELLS:
                    prev = {}
                    for i in range(int(c(lambda: rng.Rows.Count))):
                        for j in range(int(c(lambda: rng.Columns.Count))):
                            cell = c(lambda i=i, j=j: ws.Cells(r0 + i, c0 + j))
                            prev["%d,%d" % (i, j)] = {key: _fmt_get(tb, cell, key) for key in op["props"]}
                undo.append({"op": "format", "sheet": op["sheet"], "range": op["range"], "prev": prev})
                for key, v in op["props"].items():
                    _fmt_set(tb, rng, key, v)
                continue
            before_f = tb._grid(c(lambda: rng.Formula))
            before_v = tb._grid(c(lambda: rng.Value))
            undo.append({"op": "cells", "sheet": op["sheet"], "range": op["range"], "formula": before_f, "value": before_v})
            if k == "clear":
                c(lambda: rng.ClearContents())
                continue
            prepared = [[tb._prepare_value(v, k == "write_formulas") for v in row] for row in op["values"]]
            data = tuple(tuple(r) for r in prepared)
            c(lambda: setattr(rng, "Formula" if k == "write_formulas" else "Value", data))
            after = tb._grid(c(lambda: rng.Formula if k == "write_formulas" else rng.Value))
            for i, row in enumerate(prepared):
                for j, v in enumerate(row):
                    if _differs_loose(after[i][j], _expect(v)):
                        bad.append("%s!%s%d" % (op["sheet"], _col(c0 + j), r0 + i))
        elif k == "add_sheet":
            last = c(lambda: wb.Worksheets(int(c(lambda: wb.Worksheets.Count))))
            new = c(lambda: wb.Worksheets.Add(None, last))
            c(lambda: setattr(new, "Name", op["name"]))
            undo.append({"op": "add_sheet", "name": op["name"]})
        elif k in SHAPE_OPS:
            undo.append(_apply_shape(tb, op, bad))
        elif k == "rename_sheet":
            ws = tb._sheet(op["sheet"])
            c(lambda: setattr(ws, "Name", op["new"]))
            undo.append({"op": "rename_sheet", "sheet": op["new"], "new": op["sheet"]})
        elif k == "delete_sheet":
            _delete_sheet(tb, op["sheet"])
            undo.append({"op": "structural", "what": "시트 삭제"})
        else:
            ws = tb._sheet(op["sheet"])
            a, b = op["start"], op["start"] + op["count"] - 1
            addr = ("%d:%d" % (a, b)) if "rows" in k else ("%s:%s" % (_col(a), _col(b)))
            whole = c(lambda: ws.Range(addr))
            part = c(lambda: whole.EntireRow if "rows" in k else whole.EntireColumn)
            c(lambda: part.Insert() if k.startswith("insert") else part.Delete())
            undo.append({"op": "structural", "what": "행·열 넣기/삭제"})
    return undo, bad


SHAPE_OPS = ("border", "col_width", "row_height", "merge", "unmerge", "copy", "picture")


def _src_range(tb, op):
    c = tb._com
    app = tb.app()
    wb = None
    for i in range(1, int(c(lambda: app.Workbooks.Count)) + 1):
        b = c(lambda i=i: app.Workbooks(i))
        if str(c(lambda b=b: b.Name)) == op["src_book"]:
            wb = b
            break
    if wb is None:
        raise PlanError("원본 통합 문서 '%s'가 닫혔습니다." % op["src_book"])
    ws = c(lambda: wb.Worksheets(op["src_sheet"]))
    return c(lambda: ws.Range(op["src_range"]))


def _region_of(op):
    """되돌림 자료를 남길 범위(r1, c1, r2, c2)."""
    if op["op"] == "col_width":
        return None
    if op["op"] == "row_height":
        return None
    a = _Addr(op["range"])
    return a.Row, a.Column, a.Row + a.Rows.Count - 1, a.Column + a.Columns.Count - 1


def _snapshot(tb, ws, op) -> dict:
    """모양을 바꾸기 전 상태: 칸 값·서식·테두리·병합·열 너비·행 높이·그림 이름(되돌림용, 칸이 많으면 일부만)."""
    c = tb._com
    snap: dict = {"op": "shape", "sheet": op["sheet"], "what": op["op"]}
    if op["op"] == "col_width":
        a, b = op["columns"]
        snap["widths"] = {str(j): float(c(lambda j=j: ws.Cells(1, j).ColumnWidth)) for j in range(a, min(b, a + 255) + 1)}
        return snap
    if op["op"] == "row_height":
        a, b = op["rows"]
        snap["heights"] = {str(i): float(c(lambda i=i: ws.Cells(i, 1).RowHeight)) for i in range(a, min(b, a + 2000) + 1)}
        return snap
    r1, c1, r2, c2 = _region_of(op)
    snap["range"] = op["range"]
    rng = c(lambda: ws.Range(op["range"]))
    if op["op"] in ("copy", "merge"):
        snap["formula"] = tb._grid(c(lambda: rng.Formula))
        snap["value"] = tb._grid(c(lambda: rng.Value))
    n = (r2 - r1 + 1) * (c2 - c1 + 1)
    if op["op"] in ("copy", "border") and n <= UNDO_FMT_CELLS:
        cells = {}
        for i in range(r1, r2 + 1):
            for j in range(c1, c2 + 1):
                cell = c(lambda i=i, j=j: ws.Cells(i, j))
                d = {"b": [e for e in (7, 8, 9, 10) if c(lambda cell=cell, e=e: cell.Borders(e).LineStyle) not in (XL_NONE, None, 0)]}
                if op["op"] == "copy":
                    d["f"] = {key: _fmt_get(tb, cell, key) for key in FMT_KEYS}
                cells["%d,%d" % (i, j)] = d
        snap["cells"] = cells
    elif op["op"] in ("copy", "border"):
        snap["cells"] = None  # 너무 많아 서식·테두리는 되돌리지 못함
    merges = set()
    if op["op"] in ("copy", "merge", "unmerge") and n <= UNDO_FMT_CELLS:
        for i in range(r1, r2 + 1):
            for j in range(c1, c2 + 1):
                cell = c(lambda i=i, j=j: ws.Cells(i, j))
                if c(lambda cell=cell: cell.MergeCells):
                    merges.add(tb._addr(c(lambda cell=cell: cell.MergeArea)))
        snap["merges"] = sorted(merges)
    if op["op"] == "copy" and op["sizes"]:
        snap["widths"] = {str(j): float(c(lambda j=j: ws.Cells(1, j).ColumnWidth)) for j in range(c1, c2 + 1)}
        snap["heights"] = {str(i): float(c(lambda i=i: ws.Cells(i, 1).RowHeight)) for i in range(r1, r2 + 1)}
    if op["op"] in ("copy", "picture"):
        snap["shapes"] = [str(c(lambda k=k: ws.Shapes(k).Name)) for k in range(1, int(c(lambda: ws.Shapes.Count)) + 1)]
    return snap


def _no_alerts(tb, fn):
    """병합 경고 같은 엑셀 확인 창 없이(승인은 우리 카드가 받았다)."""
    c = tb._com
    app = tb.app()
    old = c(lambda: app.DisplayAlerts)
    c(lambda: setattr(app, "DisplayAlerts", False))
    try:
        return fn()
    finally:
        c(lambda: setattr(app, "DisplayAlerts", old))


def _apply_shape(tb, op, bad: list) -> dict:
    from .excel import _col, _differs_loose, _expect

    c = tb._com
    ws = tb._sheet(op["sheet"])
    undo = _snapshot(tb, ws, op)
    k = op["op"]
    if k == "border":
        rng = c(lambda: ws.Range(op["range"]))
        for e in EDGE_SETS[op["edges"]]:
            try:
                b = c(lambda e=e: rng.Borders(e))
                if op["edges"] == "none":
                    c(lambda b=b: setattr(b, "LineStyle", XL_NONE))
                else:
                    c(lambda b=b: setattr(b, "LineStyle", XL_CONTINUOUS))
                    c(lambda b=b: setattr(b, "Weight", XL_THIN))
            except Exception:  # noqa: BLE001 한 칸 범위의 안쪽 선처럼 엑셀이 받지 않는 선은 건너뛴다
                pass
    elif k == "col_width":
        a, b = op["columns"]
        rng = c(lambda: ws.Range("%s:%s" % (_col(a), _col(b))))
        c(lambda: setattr(rng, "ColumnWidth", op["width"]))
    elif k == "row_height":
        a, b = op["rows"]
        rng = c(lambda: ws.Range("%d:%d" % (a, b)))
        c(lambda: setattr(rng, "RowHeight", op["height"]))
    elif k == "merge":
        rng = c(lambda: ws.Range(op["range"]))
        _no_alerts(tb, lambda: c(lambda: rng.Merge()))
        if not c(lambda: rng.MergeCells):
            bad.append("%s!%s(병합 안 됨)" % (op["sheet"], op["range"]))
    elif k == "unmerge":
        rng = c(lambda: ws.Range(op["range"]))
        c(lambda: rng.UnMerge())
    elif k == "picture":
        cell = c(lambda: ws.Range(op["range"]))
        sh = c(lambda: ws.Shapes.AddPicture(op["file"], False, True, float(c(lambda: cell.Left)), float(c(lambda: cell.Top)), -1, -1))
        if op.get("width"):
            c(lambda: setattr(sh, "Width", op["width"]))
        if op.get("height"):
            c(lambda: setattr(sh, "Height", op["height"]))
    elif k == "copy":
        src = _src_range(tb, op)
        dst = c(lambda: ws.Range(op["range"]))
        r0, c0 = int(c(lambda: dst.Row)), int(c(lambda: dst.Column))
        sr0, sc0 = int(c(lambda: src.Row)), int(c(lambda: src.Column))
        sws = c(lambda: src.Worksheet)
        rows, cols = int(c(lambda: src.Rows.Count)), int(c(lambda: src.Columns.Count))
        before_pics = int(c(lambda: ws.Shapes.Count))
        if op["what"] == "values":
            data = c(lambda: src.Value)
            c(lambda: setattr(dst, "Value", data))
        else:
            c(lambda: src.Copy(c(lambda: ws.Cells(r0, c0))))  # Destination을 주면 사용자 클립보드를 쓰지 않는다
            if op["what"] == "formats":
                keep = tuple(tuple(r) for r in undo["formula"]) if undo.get("formula") else None
                if keep is not None:
                    c(lambda: setattr(dst, "Formula", keep))
        if op["sizes"]:
            for j in range(cols):
                w = c(lambda j=j: sws.Cells(sr0, sc0 + j).ColumnWidth)
                cell = c(lambda j=j: ws.Cells(r0, c0 + j))
                c(lambda cell=cell, w=w: setattr(cell, "ColumnWidth", w))
            for i in range(rows):
                h = c(lambda i=i: sws.Cells(sr0 + i, sc0).RowHeight)
                cell = c(lambda i=i: ws.Cells(r0 + i, c0))
                c(lambda cell=cell, h=h: setattr(cell, "RowHeight", h))
        if op["what"] in ("all", "values"):
            want = tb._grid(c(lambda: src.Value))
            got = tb._grid(c(lambda: dst.Value))
            for i, row in enumerate(want):
                for j, v in enumerate(row):
                    if _differs_loose(got[i][j], _expect(v)):
                        bad.append("%s!%s%d" % (op["sheet"], _col(c0 + j), r0 + i))
        if op["what"] == "all":
            src_pics = 0
            for n in range(1, int(c(lambda: sws.Shapes.Count)) + 1):
                tl = c(lambda n=n: sws.Shapes(n).TopLeftCell)
                if sr0 <= int(c(lambda: tl.Row)) < sr0 + rows and sc0 <= int(c(lambda: tl.Column)) < sc0 + cols:
                    src_pics += 1
            got_pics = int(c(lambda: ws.Shapes.Count)) - before_pics
            if got_pics < src_pics:
                bad.append("그림 %d개 중 %d개만 복사됨" % (src_pics, max(0, got_pics)))
    return undo


def _revert_shape(tb, u, left: list):
    c = tb._com
    ws = tb._sheet(u["sheet"])
    for j, w in (u.get("widths") or {}).items():
        cell = c(lambda j=j: ws.Cells(1, int(j)))
        c(lambda cell=cell, w=w: setattr(cell, "ColumnWidth", w))
    for i, h in (u.get("heights") or {}).items():
        cell = c(lambda i=i: ws.Cells(int(i), 1))
        c(lambda cell=cell, h=h: setattr(cell, "RowHeight", h))
    if "range" not in u:
        return
    rng = c(lambda: ws.Range(u["range"]))
    if "shapes" in u:
        keep = set(u["shapes"])
        for k in range(int(c(lambda: ws.Shapes.Count)), 0, -1):
            sh = c(lambda k=k: ws.Shapes(k))
            if str(c(lambda: sh.Name)) not in keep:
                c(lambda: sh.Delete())
    if "merges" in u:
        c(lambda: rng.UnMerge())
        for m in u["merges"]:
            mr = c(lambda m=m: ws.Range(m))
            _no_alerts(tb, lambda mr=mr: c(lambda: mr.Merge()))
    elif u["what"] in ("copy", "merge", "unmerge"):
        left.append("시트 '%s' %s 병합(범위가 커서 되돌림 자료 없음)" % (u["sheet"], u["range"]))
    if u.get("formula") is not None:
        data = []
        for frow, vrow in zip(u["formula"], u["value"]):
            data.append(tuple(f if _is_formula(f) and not (isinstance(v, str) and v == f) else
                              ("'" + v if isinstance(v, str) and v[:1] in "=+-@" else v) for f, v in zip(frow, vrow)))
        c(lambda: setattr(rng, "Formula", tuple(data)))
    if "cells" in u:
        if u["cells"] is None:
            left.append("시트 '%s' %s 서식·테두리(범위가 커서 되돌림 자료 없음)" % (u["sheet"], u["range"]))
            return
        for key_ij, d in u["cells"].items():
            i, j = (int(x) for x in key_ij.split(","))
            cell = c(lambda i=i, j=j: ws.Cells(i, j))
            for e in (7, 8, 9, 10):
                b = c(lambda cell=cell, e=e: cell.Borders(e))
                c(lambda b=b, e=e: setattr(b, "LineStyle", XL_CONTINUOUS if e in d["b"] else XL_NONE))
            for key, v in (d.get("f") or {}).items():
                if v is not None:
                    _fmt_set(tb, cell, key, v)


def _delete_sheet(tb, name):
    c = tb._com
    app = tb.app()
    ws = tb._sheet(name)
    old = c(lambda: app.DisplayAlerts)
    c(lambda: setattr(app, "DisplayAlerts", False))  # 삭제 확인 창 대신 우리 승인 카드로 확인했다
    try:
        c(lambda: ws.Delete())
    finally:
        c(lambda: setattr(app, "DisplayAlerts", old))


def revert(tb, undo: list[dict]) -> list[str]:
    """되돌림 자료를 거꾸로 적용한다. 되돌리지 못한 것의 설명 목록을 돌려준다."""
    c = tb._com
    left = []
    for u in reversed(undo):
        k = u["op"]
        if k == "cells":
            ws = tb._sheet(u["sheet"])
            rng = c(lambda: ws.Range(u["range"]))
            data = []
            for frow, vrow in zip(u["formula"], u["value"]):
                out = []
                for f, v in zip(frow, vrow):
                    if _is_formula(f) and not (isinstance(v, str) and v == f):
                        out.append(f)  # 수식이었던 칸
                    elif isinstance(v, str) and v[:1] in "=+-@":
                        out.append("'" + v)  # 글자였던 칸이 수식으로 바뀌지 않게
                    else:
                        out.append(v)
                data.append(tuple(out))
            c(lambda: setattr(rng, "Formula", tuple(data)))
        elif k == "format":
            if u["prev"] is None:
                left.append("시트 '%s' %s 서식(범위가 커서 되돌림 자료 없음)" % (u["sheet"], u["range"]))
                continue
            ws = tb._sheet(u["sheet"])
            rng = c(lambda: ws.Range(u["range"]))
            r0, c0 = int(c(lambda: rng.Row)), int(c(lambda: rng.Column))
            for key_ij, props in u["prev"].items():
                i, j = (int(x) for x in key_ij.split(","))
                cell = c(lambda i=i, j=j: ws.Cells(r0 + i, c0 + j))
                for key, v in props.items():
                    if v is not None:
                        _fmt_set(tb, cell, key, v)
        elif k == "shape":
            _revert_shape(tb, u, left)
        elif k == "add_sheet":
            _delete_sheet(tb, u["name"])
        elif k == "rename_sheet":
            ws = tb._sheet(u["sheet"])
            c(lambda: setattr(ws, "Name", u["new"]))
        else:
            left.append(u["what"] + "(파일 사본에서 복구)")
    return left

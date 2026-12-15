"""열린 워드·파워포인트 창의 '변경 목록' 방식(T2, 엑셀 xl_plan과 같은 틀). 명세: doc/specs/tools.md "COM 코드 실행".

AI 코드는 문서 객체를 받지 않고 정해진 도우미만 받는다. 읽기는 열린 문서에서 바로, 고치기는 목록에 적기만 한다.
우리 코드가 목록을 문서와 비교해 요약하고, 위험한 것(기존 글 바꾸기·지우기, 도형 삭제, 많은 문단)만 승인을 받아 적용·검증한다.
되돌림 자료는 바뀌는 문단·표 칸·도형 글의 이전 내용만(도형 삭제처럼 되돌릴 수 없는 것만 파일 사본).
"""
from __future__ import annotations

import hashlib
import json
import math

from .xlplan import PlanError, _hex_to_bgr, _plain, check_code

MAX_OPS = 300
UNDO_KEEP = 20
AUTO_PARAGRAPHS = 20  # 승인 없이 넣는 새 문단 수 상한


def _strip_cell(t: str) -> str:
    return str(t or "").replace("\r\x07", "").replace("\x07", "").rstrip("\r")


def _para_text(p) -> str:
    return str(p.Range.Text or "").rstrip("\r")


def _lines(text) -> str:
    return str(text).replace("\r\n", "\n").replace("\r", "\n")


# ------------------------------------------------------------------ 워드
class WordPlanner:
    def __init__(self, doc, sel=None):
        self._doc, self._sel = doc, sel
        self.ops: list[dict] = []

    def _n(self):
        return int(self._doc.Paragraphs.Count)

    def _check_i(self, i, allow_zero=False):
        i = int(i)
        if not ((allow_zero and i == 0) or 1 <= i <= self._n()):
            raise PlanError("문단 번호는 1~%d입니다: %d" % (self._n(), i))
        return i

    def _add(self, op):
        if len(self.ops) >= MAX_OPS:
            raise PlanError("한 번에 %d개 동작까지 계획할 수 있습니다." % MAX_OPS)
        self.ops.append(op)

    # 읽기
    def paragraphs(self, start=1, end=None):
        n = self._n()
        end = n if end is None else min(int(end), n)
        out = []
        for i in range(max(1, int(start)), end + 1):
            p = self._doc.Paragraphs(i)
            style = ""
            try:
                style = str(p.Style.NameLocal)
            except Exception:  # noqa: BLE001
                style = str(getattr(p, "Style", "") or "")
            out.append({"i": i, "text": _para_text(p), "style": style})
        return out

    def text(self):
        return _lines(self._doc.Content.Text)

    def tables(self):
        out = []
        for t in range(1, int(self._doc.Tables.Count) + 1):
            tb = self._doc.Tables(t)
            rows = []
            for r in range(1, int(tb.Rows.Count) + 1):
                rows.append([_strip_cell(tb.Cell(r, c).Range.Text) for c in range(1, int(tb.Columns.Count) + 1)])
            out.append(rows)
        return out

    def selection(self):
        if self._sel is None:
            return None
        try:
            start = int(self._sel.Range.Start)
            para = int(self._doc.Range(0, start).Paragraphs.Count)
            return {"paragraph": para, "text": _lines(self._sel.Range.Text or "")}
        except Exception:  # noqa: BLE001
            return None

    # 고치기(기록만)
    def set_paragraph(self, i, text):
        self._add({"op": "set_paragraph", "i": self._check_i(i), "text": _lines(text)})

    def insert_after(self, i, text, style=None):
        self._add({"op": "insert_after", "i": self._check_i(i, allow_zero=True), "text": _lines(text), "style": style})

    def delete_paragraph(self, i):
        self._add({"op": "delete_paragraph", "i": self._check_i(i)})

    def set_style(self, i, style):
        self._add({"op": "set_style", "i": self._check_i(i), "style": str(style)})

    def format_paragraph(self, i, bold=None, italic=None, size=None, color=None):
        props = {k: v for k, v in (("bold", bold), ("italic", italic), ("size", size)) if v is not None}
        if color is not None:
            props["color"] = _hex_to_bgr(color)
        if not props:
            raise PlanError("format_paragraph에 바꿀 서식이 없습니다.")
        self._add({"op": "format", "i": self._check_i(i), "props": props})

    def set_cell(self, table, row, col, text):
        if "\n" in str(text) or "\r" in str(text):
            raise PlanError("표 칸 글에는 줄바꿈을 넣을 수 없습니다.")
        t = int(table)
        if not 1 <= t <= int(self._doc.Tables.Count):
            raise PlanError("표 번호는 1~%d입니다." % int(self._doc.Tables.Count))
        self._add({"op": "set_cell", "table": t, "row": int(row), "col": int(col), "text": str(text)})

    def namespace(self):
        return _ns(self, ("paragraphs", "text", "tables", "selection", "set_paragraph", "insert_after", "delete_paragraph",
                          "set_style", "format_paragraph", "set_cell"))


def _ns(obj, names):
    ns = {}
    for n in names:
        fn = getattr(obj, n)

        def wrap(*a, _fn=fn, **k):
            return _fn(*a, **k)
        ns[n] = wrap
    ns.update(math=math, json=json, result=None)
    return ns


def word_analyze(doc, ops) -> dict:
    lines, risks, sample = [], [], []
    over = new_paras = 0
    for op in ops:
        k = op["op"]
        if k == "set_paragraph":
            old = _para_text(doc.Paragraphs(op["i"]))
            if old != op["text"]:
                lines.append("문단 %d 글 바꾸기" % op["i"])
                sample.append("  문단 %d: %s → %s" % (op["i"], _short(old), _short(op["text"])))
                if old.strip():
                    over += 1
                new_paras += op["text"].count("\n")
        elif k == "insert_after":
            n = op["text"].count("\n") + 1
            new_paras += n
            lines.append("문단 %d 뒤에 새 문단 %d개" % (op["i"], n))
            sample.append("  + %s" % _short(op["text"]))
        elif k == "delete_paragraph":
            old = _para_text(doc.Paragraphs(op["i"]))
            lines.append("문단 %d 삭제" % op["i"])
            sample.append("  문단 %d 지움: %s" % (op["i"], _short(old)))
            risks.append("문단 삭제")
        elif k == "set_style":
            lines.append("문단 %d 스타일 → %s" % (op["i"], op["style"]))
        elif k == "format":
            lines.append("문단 %d 글자 서식" % op["i"])
        elif k == "set_cell":
            old = _strip_cell(doc.Tables(op["table"]).Cell(op["row"], op["col"]).Range.Text)
            if old != op["text"]:
                lines.append("표 %d (%d행 %d열) 글 바꾸기" % (op["table"], op["row"], op["col"]))
                sample.append("  표 %d (%d,%d): %s → %s" % (op["table"], op["row"], op["col"], _short(old), _short(op["text"])))
                if old.strip():
                    over += 1
    if over:
        risks.append("기존 글 %d곳을 바꿈" % over)
    if new_paras > AUTO_PARAGRAPHS:
        risks.append("새 문단 %d개(기준 %d개 초과)" % (new_paras, AUTO_PARAGRAPHS))
    return {"lines": lines, "sample": sample[:20], "risks": sorted(set(risks), key=risks.index), "structural": False}


def _short(t, n=40):
    t = str(t).replace("\n", " ⏎ ")
    return "(빈 칸)" if not t else (t if len(t) <= n else t[: n - 1] + "…")


def _word_range_without_mark(doc, i, count=1):
    first = doc.Paragraphs(i)
    last = doc.Paragraphs(i + count - 1)
    return doc.Range(int(first.Range.Start), int(last.Range.End) - 1)


def word_apply(doc, ops) -> tuple[list[dict], list[str]]:
    undo, bad = [], []
    cells = [op for op in ops if op["op"] == "set_cell"]
    paras = [op for op in ops if op["op"] != "set_cell"]
    for op in cells:  # 표 칸은 문단 수를 바꾸지 않으므로 먼저
        cell = doc.Tables(op["table"]).Cell(op["row"], op["col"])
        undo.append({"op": "set_cell", **{k: op[k] for k in ("table", "row", "col")}, "text": _strip_cell(cell.Range.Text)})
        cell.Range.Text = op["text"]
        if _strip_cell(cell.Range.Text) != op["text"]:
            bad.append("표 %d (%d,%d)" % (op["table"], op["row"], op["col"]))
    prio = {"insert_after": 0, "set_paragraph": 1, "set_style": 1, "format": 1, "delete_paragraph": 2}
    # 문단 번호는 계획할 때의 번호다: 뒤 문단부터 적용하면 앞 번호가 바뀌지 않는다
    for op in sorted(paras, key=lambda o: (-o["i"], prio[o["op"]])):
        k, i = op["op"], op["i"]
        if k == "insert_after":
            n = op["text"].count("\n") + 1
            if i == 0:
                doc.Range(0, 0).InsertBefore(op["text"].replace("\n", "\r") + "\r")
            else:
                doc.Paragraphs(i).Range.InsertParagraphAfter()
                _word_range_without_mark(doc, i + 1).Text = op["text"].replace("\n", "\r")
            first = i + 1
            if op.get("style"):
                for j in range(first, first + n):
                    doc.Paragraphs(j).Style = op["style"]
            got = "\n".join(_para_text(doc.Paragraphs(j)) for j in range(first, first + n))
            if got != op["text"]:
                bad.append("문단 %d 뒤" % i)
            undo.append({"op": "remove_paragraphs", "i": first, "count": n})
        elif k == "set_paragraph":
            old = _para_text(doc.Paragraphs(i))
            _word_range_without_mark(doc, i).Text = op["text"].replace("\n", "\r")
            n = op["text"].count("\n") + 1
            got = "\n".join(_para_text(doc.Paragraphs(j)) for j in range(i, i + n))
            if got != op["text"]:
                bad.append("문단 %d" % i)
            undo.append({"op": "restore_text", "i": i, "count": n, "text": old})
        elif k == "set_style":
            p = doc.Paragraphs(i)
            try:
                old = str(p.Style.NameLocal)
            except Exception:  # noqa: BLE001
                old = str(p.Style)
            p.Style = op["style"]
            undo.append({"op": "set_style", "i": i, "style": old})
        elif k == "format":
            f = doc.Paragraphs(i).Range.Font
            names = {"bold": "Bold", "italic": "Italic", "size": "Size", "color": "Color"}
            old = {key: _plain(getattr(f, names[key])) for key in op["props"]}
            for key, v in op["props"].items():
                setattr(f, names[key], v)
            undo.append({"op": "format", "i": i, "props": old})
        elif k == "delete_paragraph":
            p = doc.Paragraphs(i)
            old = _para_text(p)
            p.Range.Delete()
            undo.append({"op": "reinsert", "i": i - 1, "text": old})
    return undo, bad


def word_revert(doc, undo) -> list[str]:
    left = []
    names = {"bold": "Bold", "italic": "Italic", "size": "Size", "color": "Color"}
    for u in reversed(undo):
        k = u["op"]
        if k == "set_cell":
            doc.Tables(u["table"]).Cell(u["row"], u["col"]).Range.Text = u["text"]
        elif k == "remove_paragraphs":
            first, last = doc.Paragraphs(u["i"]), doc.Paragraphs(u["i"] + u["count"] - 1)
            doc.Range(int(first.Range.Start), int(last.Range.End)).Delete()
        elif k == "restore_text":
            _word_range_without_mark(doc, u["i"], u["count"]).Text = u["text"]
        elif k == "set_style":
            doc.Paragraphs(u["i"]).Style = u["style"]
        elif k == "format":
            f = doc.Paragraphs(u["i"]).Range.Font
            for key, v in u["props"].items():
                if v is not None and v != 9999999:  # wdUndefined(섞여 있음)는 되돌리지 않는다
                    setattr(f, names[key], v)
        elif k == "reinsert":
            if u["i"] == 0:
                doc.Range(0, 0).InsertBefore(u["text"] + "\r")
            else:
                doc.Paragraphs(u["i"]).Range.InsertParagraphAfter()
                _word_range_without_mark(doc, u["i"] + 1).Text = u["text"]
            left.append("지운 문단 %d은 글만 되살렸습니다(서식은 원래와 다를 수 있음)" % (u["i"] + 1))
    return left


# ------------------------------------------------------------------ 파워포인트
class PptPlanner:
    def __init__(self, pres, current=None):
        self._pres, self._cur = pres, current
        self.ops: list[dict] = []

    def _shape(self, slide, shape):
        s = int(slide)
        if not 1 <= s <= int(self._pres.Slides.Count):
            raise PlanError("슬라이드 번호는 1~%d입니다." % int(self._pres.Slides.Count))
        try:
            return self._pres.Slides(s).Shapes(str(shape))
        except Exception:  # noqa: BLE001
            raise PlanError("슬라이드 %d에 도형 '%s'가 없습니다. slides()로 이름을 확인하세요." % (s, shape)) from None

    def _add(self, op):
        if len(self.ops) >= MAX_OPS:
            raise PlanError("한 번에 %d개 동작까지 계획할 수 있습니다." % MAX_OPS)
        self.ops.append(op)

    def slides(self):
        out = []
        for i in range(1, int(self._pres.Slides.Count) + 1):
            sl = self._pres.Slides(i)
            shapes = []
            for j in range(1, int(sl.Shapes.Count) + 1):
                sh = sl.Shapes(j)
                t = _lines(sh.TextFrame.TextRange.Text) if bool(sh.HasTextFrame) else None
                shapes.append({"name": str(sh.Name), "text": t})
            out.append({"i": i, "shapes": shapes})
        return out

    def current_slide(self):
        return self._cur

    def set_text(self, slide, shape, text):
        sh = self._shape(slide, shape)
        if not bool(sh.HasTextFrame):
            raise PlanError("도형 '%s'에는 글을 넣을 수 없습니다." % shape)
        self._add({"op": "set_text", "slide": int(slide), "shape": str(shape), "text": _lines(text)})

    def add_textbox(self, slide, text, left=60, top=60, width=500, height=60):
        self._shape_slide_ok(slide)
        self._add({"op": "add_textbox", "slide": int(slide), "text": _lines(text),
                   "box": [float(left), float(top), float(width), float(height)]})

    def _shape_slide_ok(self, slide):
        if not 1 <= int(slide) <= int(self._pres.Slides.Count):
            raise PlanError("슬라이드 번호는 1~%d입니다." % int(self._pres.Slides.Count))

    def delete_shape(self, slide, shape):
        self._shape(slide, shape)
        self._add({"op": "delete_shape", "slide": int(slide), "shape": str(shape)})

    def namespace(self):
        return _ns(self, ("slides", "current_slide", "set_text", "add_textbox", "delete_shape"))


def ppt_analyze(pres, ops) -> dict:
    lines, risks, sample, over = [], [], [], 0
    for op in ops:
        if op["op"] == "set_text":
            old = _lines(pres.Slides(op["slide"]).Shapes(op["shape"]).TextFrame.TextRange.Text)
            if old != op["text"]:
                lines.append("슬라이드 %d '%s' 글 바꾸기" % (op["slide"], op["shape"]))
                sample.append("  %d/%s: %s → %s" % (op["slide"], op["shape"], _short(old), _short(op["text"])))
                if old.strip():
                    over += 1
        elif op["op"] == "add_textbox":
            lines.append("슬라이드 %d에 글상자 추가" % op["slide"])
            sample.append("  + %s" % _short(op["text"]))
        else:
            lines.append("슬라이드 %d 도형 '%s' 삭제" % (op["slide"], op["shape"]))
            risks.append("도형 삭제")
    if over:
        risks.append("기존 글 %d곳을 바꿈" % over)
    return {"lines": lines, "sample": sample[:20], "risks": sorted(set(risks), key=risks.index),
            "structural": any(op["op"] == "delete_shape" for op in ops)}


def ppt_apply(pres, ops) -> tuple[list[dict], list[str]]:
    undo, bad = [], []
    for op in ops:
        sl = pres.Slides(op["slide"])
        if op["op"] == "set_text":
            tr = sl.Shapes(op["shape"]).TextFrame.TextRange
            undo.append({"op": "set_text", "slide": op["slide"], "shape": op["shape"], "text": _lines(tr.Text)})
            tr.Text = op["text"].replace("\n", "\r")
            if _lines(sl.Shapes(op["shape"]).TextFrame.TextRange.Text) != op["text"]:
                bad.append("%d/%s" % (op["slide"], op["shape"]))
        elif op["op"] == "add_textbox":
            sh = sl.Shapes.AddTextbox(1, *op["box"])  # msoTextOrientationHorizontal
            sh.TextFrame.TextRange.Text = op["text"].replace("\n", "\r")
            undo.append({"op": "remove_shape", "slide": op["slide"], "shape": str(sh.Name)})
        else:
            sl.Shapes(op["shape"]).Delete()
            undo.append({"op": "structural", "what": "도형 삭제"})
    return undo, bad


def ppt_revert(pres, undo) -> list[str]:
    left = []
    for u in reversed(undo):
        if u["op"] == "set_text":
            pres.Slides(u["slide"]).Shapes(u["shape"]).TextFrame.TextRange.Text = u["text"].replace("\n", "\r")
        elif u["op"] == "remove_shape":
            pres.Slides(u["slide"]).Shapes(u["shape"]).Delete()
        else:
            left.append(u["what"] + "(파일 사본에서 복구)")
    return left


def digest(ops) -> str:
    return hashlib.sha1(json.dumps(ops, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:10]


__all__ = ["WordPlanner", "PptPlanner", "word_analyze", "word_apply", "word_revert", "ppt_analyze", "ppt_apply", "ppt_revert",
           "check_code", "PlanError", "digest"]

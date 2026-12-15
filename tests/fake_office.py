"""워드·파워포인트 COM 객체 모양을 흉내 낸 가짜(T2 com_plan 시험용). 이 PC에는 오피스가 없다. 문서 내용은 모두 가상이다.

워드: 문서 = 문단 목록(글자 + 스타일 + 글꼴). Range(시작, 끝)은 글자 위치로 다룬다(문단 끝마다 '\\r' 하나).
파워포인트: 슬라이드마다 이름 있는 도형(글 상자) 목록.
실제 오피스와 다를 수 있는 부분은 USER_CHECKLIST에서 실제 프로그램으로 확인한다.
"""
from __future__ import annotations

from pathlib import Path


# ------------------------------------------------------------------ 워드
class _Font:
    def __init__(self, para):
        object.__setattr__(self, "_p", para)

    def __getattr__(self, k):
        return self._p.font.get(k, {"Bold": False, "Italic": False, "Size": 11.0, "Color": 0}[k])

    def __setattr__(self, k, v):
        self._p.font[k] = v


class _Para:
    def __init__(self, text, style="표준"):
        self.text, self.style, self.font = text, style, {}


class WRange:
    def __init__(self, doc, start, end):
        self.doc, self.Start, self.End = doc, start, end

    @property
    def Text(self):
        return self.doc._full()[self.Start:self.End]

    @Text.setter
    def Text(self, v):
        self.doc._replace(self.Start, self.End, str(v))

    def InsertBefore(self, t):
        self.doc._replace(self.Start, self.Start, str(t))

    def InsertParagraphAfter(self):
        self.doc._replace(self.End, self.End, "\r")

    def Delete(self):
        self.doc._replace(self.Start, self.End, "")

    @property
    def Paragraphs(self):
        n = self.doc._full()[: self.End].count("\r") + (0 if self.doc._full()[: self.End].endswith("\r") else 1)
        return type("C", (), {"Count": max(1, n)})()

    @property
    def Font(self):
        i = self.doc._index_at(self.Start)
        return _Font(self.doc.paras[i])


class WPara:
    def __init__(self, doc, i):
        self.doc, self.i = doc, i

    @property
    def Range(self):
        s = sum(len(p.text) + 1 for p in self.doc.paras[: self.i])
        return WRange(self.doc, s, s + len(self.doc.paras[self.i].text) + 1)

    @property
    def Style(self):
        return type("S", (), {"NameLocal": self.doc.paras[self.i].style})()

    @Style.setter
    def Style(self, v):
        self.doc.paras[self.i].style = str(v)


class _Paras:
    def __init__(self, doc):
        self.doc = doc

    @property
    def Count(self):
        return len(self.doc.paras)

    def __call__(self, i):
        if not 1 <= i <= len(self.doc.paras):
            raise IndexError("문단 번호 범위 밖")
        return WPara(self.doc, i - 1)


class _Cell:
    def __init__(self, t, r, c):
        self.t, self.r, self.c = t, r, c

    @property
    def Range(self):
        cell = self

        class R:
            @property
            def Text(self):
                return cell.t.rows[cell.r - 1][cell.c - 1] + "\r\x07"

            @Text.setter
            def Text(self, v):
                cell.t.rows[cell.r - 1][cell.c - 1] = str(v)
        return R()


class WTable:
    def __init__(self, rows):
        self.rows = [list(r) for r in rows]
        self.Rows = type("C", (), {"Count": len(rows)})()
        self.Columns = type("C", (), {"Count": len(rows[0])})()

    def Cell(self, r, c):
        return _Cell(self, r, c)


class WordDoc:
    def __init__(self, paras, tables=()):
        self.Name, self.Path, self.Saved = "주간보고.docx", "C:\\가상", True
        self.paras = [_Para(t) for t in paras]
        self.Paragraphs = _Paras(self)
        self.tables = [WTable(t) for t in tables]
        self.Tables = type("T", (), {"Count": len(self.tables), "__call__": lambda s, i: self.tables[i - 1]})()
        self.Content = type("Ct", (), {})()
        self.exported = []
        doc = self

        class Content:
            @property
            def Text(self):
                return doc._full()

            def ExportFragment(self, path, fmt):
                Path(path).write_text("사본:" + doc._full(), encoding="utf-8")
                doc.exported.append(path)
        self.Content = Content()

    def ComputeStatistics(self, what):
        return 1

    def Range(self, a, b):
        return WRange(self, a, b)

    def _full(self):
        return "".join(p.text + "\r" for p in self.paras)

    def _index_at(self, pos):
        acc = 0
        for i, p in enumerate(self.paras):
            acc += len(p.text) + 1
            if pos < acc:
                return i
        return len(self.paras) - 1

    def _replace(self, a, b, new):
        """글자 위치 [a, b)를 new로. 문단은 '\\r'로 다시 나누고, 스타일·글꼴은 시작 문단 것을 물려준다."""
        full = self._full()
        base = self.paras[self._index_at(a)] if self.paras else _Para("")
        styles = []
        acc = 0
        for p in self.paras:  # 각 글자 위치가 속한 문단의 서식
            styles += [p] * (len(p.text) + 1)
            acc += len(p.text) + 1
        text = full[:a] + new + full[b:]
        owners = styles[:a] + [base] * len(new) + styles[b:]
        paras, cur, start = [], "", 0
        for k, ch in enumerate(text):
            if ch == "\r":
                src = owners[start] if start < len(owners) else base
                np_ = _Para(cur, src.style)
                np_.font = dict(src.font)
                paras.append(np_)
                cur, start = "", k + 1
            else:
                cur += ch
        if cur:
            np_ = _Para(cur, base.style)
            paras.append(np_)
        self.paras = paras
        self.Saved = False

    def texts(self):
        return [p.text for p in self.paras]


class WordApp:
    def __init__(self, doc):
        self.ActiveDocument = doc
        self.Selection = type("Sel", (), {"Range": WRange(doc, 0, 0)})()


class WordWin:
    def __init__(self, doc, app):
        self.Document, self.Application = doc, app


# ------------------------------------------------------------------ 파워포인트
class _TR:
    def __init__(self, shape):
        self.s = shape

    @property
    def Text(self):
        return self.s.text

    @Text.setter
    def Text(self, v):
        self.s.text = str(v)


class PShape:
    def __init__(self, slide, name, text, has_text=True):
        self.slide, self.Name, self.text, self.HasTextFrame = slide, name, text, has_text
        self.TextFrame = type("TF", (), {})()
        self.TextFrame.TextRange = _TR(self)

    def Delete(self):
        self.slide.shapes.remove(self)


class _Shapes:
    def __init__(self, slide):
        self.slide = slide

    @property
    def Count(self):
        return len(self.slide.shapes)

    def __call__(self, key):
        if isinstance(key, int):
            return self.slide.shapes[key - 1]
        for s in self.slide.shapes:
            if s.Name == key:
                return s
        raise KeyError(key)

    def AddTextbox(self, orient, left, top, width, height):
        sh = PShape(self.slide, "TextBox %d" % (len(self.slide.shapes) + 10), "")
        self.slide.shapes.append(sh)
        return sh


class PSlide:
    def __init__(self, shapes):
        self.shapes = [PShape(self, n, t) for n, t in shapes]
        self.Shapes = _Shapes(self)


class Pres:
    def __init__(self, slides):
        self.Name, self.Path, self.Saved = "발표.pptx", "C:\\가상", True
        self.slides = [PSlide(s) for s in slides]
        self.Slides = type("S", (), {"Count": property(lambda s: len(self.slides)), "__call__": lambda s, i: self.slides[i - 1]})()
        self.copies = []

    def SaveCopyAs(self, path):
        Path(path).write_text("사본", encoding="utf-8")
        self.copies.append(path)


class PptApp:
    def __init__(self, pres):
        self.ActivePresentation = pres


class PptWin:
    def __init__(self, pres, app, current=1):
        self.Presentation, self.Application = pres, app
        self.View = type("V", (), {"Slide": type("Sl", (), {"SlideIndex": current})()})()

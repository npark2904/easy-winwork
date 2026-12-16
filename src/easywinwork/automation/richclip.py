"""서식 있는 글을 클립보드 형식으로 바꾼다(5차 G12). 창을 건드리지 않는 순수 코드.

AI가 준 HTML을 허용한 태그만 남기고(스크립트·스타일·이벤트 속성·바깥 그림 주소는 버림) 세 가지로 만든다:
- 브라우저·오피스·크롬 엔진 편집기가 받는 "HTML Format"(머리말에 바이트 위치를 적는 Windows 형식)
- 워드패드·리치 에디트 컨트롤이 받는 "Rich Text Format"
- 서식을 받지 않는 칸이 받는 일반 글

표준 라이브러리만 쓴다.
"""
from __future__ import annotations

import html as _html
import re
from html.parser import HTMLParser

BLOCKS = {"p", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "li", "table", "thead", "tbody", "tr", "th", "td", "pre", "blockquote", "hr", "br"}
INLINE = {"strong", "b", "em", "i", "u", "s", "code", "a", "span", "sub", "sup"}
ALLOWED = BLOCKS | INLINE | {"img"}
DROP_WITH_TEXT = {"script", "style", "iframe", "object", "embed", "noscript", "template", "svg", "math", "head", "title",
                  "button", "select", "textarea", "input", "video", "audio", "canvas", "link", "meta", "source", "track", "param"}
DROP_VOID = ("input", "link", "meta", "embed", "source", "track", "param")  # 닫는 태그가 없는 것: 뒤따르는 글까지 버리지 않는다
VOID = {"br", "hr", "img"}
# 닫는 태그를 생략한 표·목록(HTML에서 허용): 새 칸·줄·항목이 오면 앞의 것을 닫는다. 둘째 묶음은 넘어가지 않는 벽
_IMPLIED = {"td": ({"td", "th"}, {"tr", "table"}), "th": ({"td", "th"}, {"tr", "table"}), "tr": ({"tr"}, {"table"}),
            "li": ({"li"}, {"ul", "ol"})}
_LINK_OK = re.compile(r"^(https?://|mailto:)", re.I)
_IMG_OK = re.compile(r"^data:image/(png|jpeg|gif);base64,[A-Za-z0-9+/=\s]+$", re.I)
_WEB_IMG = re.compile(r"^https?://[^\s\"'<>]+$", re.I)
MAX_CHARS = 200_000


class _Cleaner(HTMLParser):
    """허용한 태그·속성만 남긴 HTML과, 구조를 센 숫자를 만든다."""

    def __init__(self, web_images: bool = False):
        super().__init__(convert_charrefs=True)
        self.web_images = web_images  # 그림의 http·https 주소도 남기나(편집 전 백업을 복사할 때: 사용자의 원래 그림 주소)
        self.out: list[str] = []
        self.skip = 0  # 버리는 태그 안에 있는 깊이
        self.open: list[str] = []
        self.count = {"headings": 0, "items": 0, "tables": 0, "cells": 0, "links": 0, "images": 0, "bold": 0, "paragraphs": 0}
        self.dropped = {"images": 0, "links": 0, "tags": 0}

    def handle_starttag(self, tag, attrs):
        if tag in DROP_WITH_TEXT:
            if tag not in DROP_VOID:
                self.skip += 1
            self.dropped["tags"] += 1
            return
        if self.skip:
            return
        if tag == "div":  # 덩어리 상자는 문단으로
            tag = "p"
        if tag not in ALLOWED:
            return
        if tag in _IMPLIED:
            ends, walls = _IMPLIED[tag]
            for i in range(len(self.open) - 1, -1, -1):
                if self.open[i] in walls:
                    break
                if self.open[i] in ends:
                    while len(self.open) > i:
                        self.out.append("</%s>" % self.open.pop())
                    break
        a = dict(attrs)
        keep = ""
        if tag == "a":
            href = (a.get("href") or "").strip()
            if not _LINK_OK.match(href):
                self.dropped["links"] += 1
                return  # 글만 남긴다
            keep = ' href="%s"' % _html.escape(href, quote=True)
            self.count["links"] += 1
        elif tag == "img":
            src = (a.get("src") or "").strip()
            if not (_IMG_OK.match(src) or (self.web_images and _WEB_IMG.match(src))):
                self.dropped["images"] += 1
                alt = (a.get("alt") or "").strip()
                if alt:
                    self.out.append(_html.escape("[그림: %s]" % alt[:80]))
                return
            keep = ' src="%s"' % _html.escape(re.sub(r"\s+", "", src), quote=True)
            if a.get("alt"):
                keep += ' alt="%s"' % _html.escape(a["alt"][:200], quote=True)
            self.count["images"] += 1
        elif tag in ("td", "th"):
            for k in ("colspan", "rowspan"):
                if re.fullmatch(r"[0-9]{1,2}", str(a.get(k) or "")) and 1 < int(a[k]) <= 50:
                    keep += ' %s="%d"' % (k, int(a[k]))
            self.count["cells"] += 1
        elif tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self.count["headings"] += 1
        elif tag == "li":
            self.count["items"] += 1
        elif tag == "table":
            self.count["tables"] += 1
        elif tag in ("strong", "b"):
            self.count["bold"] += 1
        elif tag == "p":
            self.count["paragraphs"] += 1
        self.out.append("<%s%s>" % (tag, keep))
        if tag not in VOID:
            self.open.append(tag)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if tag in DROP_WITH_TEXT:
            if tag not in DROP_VOID and self.skip:
                self.skip -= 1
            return
        if self.skip:
            return
        if tag == "div":
            tag = "p"
        if tag in VOID or tag not in self.open:
            return
        while self.open:  # 닫지 않은 안쪽 태그를 함께 닫는다
            t = self.open.pop()
            self.out.append("</%s>" % t)
            if t == tag:
                break

    def handle_data(self, data):
        if not self.skip:
            self.out.append(_html.escape(data, quote=False))

    def result(self) -> str:
        while self.open:
            self.out.append("</%s>" % self.open.pop())
        return "".join(self.out)


def clean_html(src: str, web_images: bool = False, limit: int = MAX_CHARS) -> tuple[str, dict, dict]:
    """→ (허용한 것만 남긴 HTML, 구조 수, 버린 것의 수). web_images면 그림의 http·https 주소도 남긴다(기본은 버림).
    limit: 읽을 원문 글자 수 상한(편집 전 백업은 더 길게)."""
    c = _Cleaner(web_images)
    c.feed(str(src or "")[:limit])
    c.close()
    return c.result(), c.count, {k: v for k, v in c.dropped.items() if v}


class _Walker(HTMLParser):
    """정리한 HTML을 줄 단위 글(일반 글·RTF)로 바꾼다."""

    def __init__(self, rtf: bool):
        super().__init__(convert_charrefs=True)
        self.rtf = rtf
        self.lines: list[str] = []
        self.cur: list[str] = []
        self.lists: list[list] = []  # [종류, 지금 번호]
        self.marks: list[str] = []  # 열려 있는 목록 항목의 기호(한 번 쓰면 비운다)
        self.pre = 0
        self.row: list[str] | None = None
        self.cell: list[str] | None = None
        self.href = ""
        self.head = 0

    # RTF 글자: 아스키 밖은 \uN?, 중괄호·역슬래시는 막는다
    def _t(self, s: str) -> str:
        if not self.rtf:
            return s
        out = []
        for ch in s:
            o = ord(ch)
            if ch in "\\{}":
                out.append("\\" + ch)
            elif o < 128:
                out.append(ch)
            elif o < 0x10000:
                out.append("\\u%d?" % (o if o < 32768 else o - 65536))
            else:  # 이모지 등: 대리 쌍 두 개로
                o -= 0x10000
                for part in (0xD800 + (o >> 10), 0xDC00 + (o & 0x3FF)):
                    out.append("\\u%d?" % (part - 65536))
        return "".join(out)

    def _put(self, s: str) -> None:
        (self.cell if self.cell is not None else self.cur).append(s)

    def _flush(self, prefix: str = "", suffix: str = "") -> None:
        text = "".join(self.cur)
        if not self.pre:
            text = re.sub(r"[ \t\r\n]+", " ", text).strip() if not self.rtf else text.strip()
        self.cur = []
        if text:
            self.lines.append(prefix + text + suffix)

    def _flush_item(self) -> None:
        """목록 항목의 글을 기호와 함께 낸다(항목 안에 문단이나 안쪽 목록이 있어도 기호는 첫 줄에 한 번)."""
        n = len(self.lines)
        self._flush(self._t(self.marks[-1]) if self.marks else "")
        if self.marks and len(self.lines) > n:
            self.marks[-1] = "  " * len(self.lists)

    def handle_starttag(self, tag, attrs):
        if tag in ("p", "blockquote", "ul", "ol", "table", "pre", "hr") or tag[0] == "h" and len(tag) == 2:
            if self.cell is None:
                self._flush_item() if self.marks else self._flush()
        if tag in ("ul", "ol"):
            self.lists.append([tag, 0])
        elif tag == "li":
            self._flush()
            mark = ""
            if self.lists:
                self.lists[-1][1] += 1
                kind, n = self.lists[-1]
                mark = "  " * (len(self.lists) - 1) + ("%d. " % n if kind == "ol" else "• ")
            self.marks.append(mark)
        elif tag == "br":
            if self.cell is not None:
                self.cell.append(" ")
            elif self.rtf:
                self.cur.append("\\line ")
            else:
                self._flush()
        elif tag == "pre":
            self.pre += 1
            if self.rtf:
                self.cur.append("{\\f1 ")
        elif tag == "tr":
            self.row = []
        elif tag in ("td", "th"):
            self.cell = []
        elif tag == "a":
            self.href = dict(attrs).get("href", "")
        elif tag == "hr":
            self.lines.append(self._t("――――――――") if self.rtf else "――――――――")
        elif tag == "img":
            self._put(self._t("[그림]"))
        elif self.rtf:
            if tag in ("strong", "b"):
                self._put("{\\b ")
            elif tag in ("em", "i"):
                self._put("{\\i ")
            elif tag == "u":
                self._put("{\\ul ")
            elif tag == "s":
                self._put("{\\strike ")
            elif tag == "code" and not self.pre:
                self._put("{\\f1 ")
            elif tag == "sub":
                self._put("{\\sub ")
            elif tag == "sup":
                self._put("{\\super ")
        if tag[0] == "h" and len(tag) == 2 and tag[1].isdigit():
            self.head = int(tag[1])

    def handle_endtag(self, tag):
        if tag[0] == "h" and len(tag) == 2 and tag[1].isdigit():
            if self.rtf:
                size = {1: 36, 2: 30, 3: 26}.get(self.head, 24)
                self._flush("{\\b\\fs%d " % size, "}")
            else:
                self._flush()
            self.head = 0
        elif tag in ("p", "blockquote"):
            if self.cell is None:
                self._flush_item() if self.marks else self._flush()
        elif tag == "li":
            self._flush_item()
            if self.marks:
                self.marks.pop()
        elif tag in ("ul", "ol"):
            self._flush()
            if self.lists:
                self.lists.pop()
        elif tag == "pre":
            if self.rtf:
                self.cur.append("}")
                text = "".join(self.cur).strip("\n").replace("\n", "\\line ")
                self.cur = []
                if text:
                    self.lines.append(text)
            else:
                for ln in "".join(self.cur).strip("\n").split("\n"):
                    self.lines.append(ln)
                self.cur = []
            self.pre = max(0, self.pre - 1)
        elif tag in ("td", "th"):
            if self.row is not None and self.cell is not None:
                self.row.append(re.sub(r"\s+", " ", "".join(self.cell)).strip())
            self.cell = None
        elif tag == "tr":
            if self.row:
                self.lines.append(("\\tab " if self.rtf else "\t").join(self.row))
            self.row = None
        elif tag == "a":
            if self.href and self.rtf is False and self.cell is None:
                pass  # 일반 글에는 주소를 덧붙이지 않는다(보이는 글만)
            self.href = ""
        elif self.rtf and tag in ("strong", "b", "em", "i", "u", "s", "sub", "sup") or self.rtf and tag == "code" and not self.pre:
            self._put("}")

    def handle_data(self, data):
        if self.pre:
            self._put(self._t(data))
        else:
            self._put(self._t(re.sub(r"[ \t\r\n]+", " ", data)))

    def done(self) -> list[str]:
        self._flush()
        return self.lines


def to_text(clean: str) -> str:
    """정리한 HTML의 보이는 글(문단·항목·표의 줄마다 한 줄, 표의 칸은 탭)."""
    wk = _Walker(False)
    wk.feed(clean)
    wk.close()
    return "\n".join(wk.done())


def to_rtf(clean: str) -> bytes:
    """정리한 HTML을 간단한 RTF로: 제목(굵고 크게), 굵게·기울임·밑줄, 목록(기호·번호), 표(탭으로 나눈 줄), 코드(고정폭)."""
    wk = _Walker(True)
    wk.feed(clean)
    wk.close()
    body = "\\par\n".join(wk.done())
    head = "{\\rtf1\\ansi\\ansicpg949\\deff0\\uc1{\\fonttbl{\\f0\\fnil Malgun Gothic;}{\\f1\\fmodern Consolas;}}\\f0\\fs22 "
    return (head + body + "\\par}").encode("ascii", "replace") + b"\0"


def cf_html(clean: str) -> bytes:
    """Windows "HTML Format": 머리말에 전체·조각의 바이트 위치를 적는다."""
    pre = "<html><body>\r\n<!--StartFragment-->"
    post = "<!--EndFragment-->\r\n</body></html>"
    head = "Version:0.9\r\nStartHTML:%010d\r\nEndHTML:%010d\r\nStartFragment:%010d\r\nEndFragment:%010d\r\n"
    n = len(head % (0, 0, 0, 0))
    b_pre, b_frag, b_post = pre.encode("utf-8"), clean.encode("utf-8"), post.encode("utf-8")
    start_frag = n + len(b_pre)
    end_frag = start_frag + len(b_frag)
    return (head % (n, end_frag + len(b_post), start_frag, end_frag)).encode("ascii") + b_pre + b_frag + b_post + b"\0"


def chunks(clean: str) -> list[str]:
    """확인용: 줄·표의 칸마다의 글(공백 없이). 목록 기호·구분선·그림 자리는 뺀다(편집기마다 달리 보인다)."""
    out = []
    for line in to_text(clean).split("\n"):
        line = re.sub(r"^\s*(?:•|\d+\.)\s", "", line).replace("[그림]", "")
        if not line.strip("― \t"):
            continue
        out += [s for s in (squash(part) for part in line.split("\t")) if s]
    return out


def in_order(hay: str, parts: list[str]) -> bool:
    """parts가 hay 안에 차례대로 다 있는가."""
    pos = 0
    for p in parts:
        i = hay.find(p, pos)
        if i < 0:
            return False
        pos = i + len(p)
    return True


def squash(s: str) -> str:
    """비교용: 공백·줄바꿈·목록 기호 차이를 없앤다."""
    return re.sub(r"[\s\u00a0\u200b•·\-–]+", "", s or "")

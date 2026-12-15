"""AI 글(마크다운)을 블록(문단·목록·표·코드·인용·제목·구분선)으로 나눈다. 명세: doc/specs/chat-ui.md 5-2.

화면은 블록마다 따로 그린다(코드·표를 꾸미려고). 글자가 늘어나는 중에는 `final=False`로 부르고,
**끝나지 않은 마지막 블록**(닫히지 않은 코드 울타리, 아직 이어질 수 있는 표)은 `raw`로 돌려
원문 그대로 보여 준다. 말이 끝나면(`final=True`) 모두 완성 블록이 된다.

화면이 마크다운으로 그리는 블록(문단·목록·인용·제목·표 칸)의 글은 `safe_inline`을 거친다(그림 문법·HTML 태그 제거, 5차 G1).
코드·원문(raw) 블록은 화면이 글자 그대로 그리므로 건드리지 않는다.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

_FENCE = re.compile(r"^\s{0,3}(`{3,}|~{3,})\s*([\w+-]*)\s*$")
_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$")
_LIST = re.compile(r"^\s*([-*+]|\d+[.)])\s+")
_HEADING = re.compile(r"^\s{0,3}#{1,6}\s+")
_HR = re.compile(r"^\s{0,3}([-*_])(\s*\1){2,}\s*$")
_IMAGE = re.compile(r"!\[([^\]\n]*)\]")
_TAG = re.compile(r"<(?=[A-Za-z/!?])(?!https?://[^\s<>]+>)")


@dataclass
class Block:
    type: str  # para | list | quote | heading | hr | code | table | raw
    text: str = ""
    complete: bool = True
    lang: str = ""
    rows: list[list[str]] = field(default_factory=list)  # table: 첫 줄이 머리글

    def key(self) -> tuple:
        return (self.type, self.text, self.complete, self.lang, tuple(map(tuple, self.rows)))

    def as_dict(self) -> dict:
        return {"type": self.type, "text": self.text, "complete": self.complete, "lang": self.lang,
                "rows": self.rows}


ZW = "\u200b"  # 폭이 없는 글자: 문법을 끊되 보이는 글은 그대로 둔다


def safe_inline(text: str) -> str:
    """화면이 마크다운으로 그리는 글에서 그림 문법과 HTML 태그를 없앤다(5차 G1).

    AI 글은 데이터다. `![이름](주소)`와 `<img …>`를 그대로 그리면 화면 부품이 그 주소로 스스로 요청을 보내고
    그림을 원래 크기로 그린다(주소가 `file://서버/…`면 그 서버에 접속한다). 그래서
    - 모양이 반듯한 그림 문법은 링크(`[그림: 이름](주소)`)로 바꿔 누를 때만 확인 창을 거치게 하고,
    - 그래도 남는 `![`와 태그를 여는 `<` 뒤에는 **폭이 없는 글자**를 끼워 문법이 되지 못하게 한다.
    코드 표시(`…`)의 경계를 따지지 않고 글 전체에 똑같이 한다: 경계를 화면 부품과 다르게 읽으면 그 틈으로
    그림이 살아남는다(독립 검토에서 여섯 가지 모양으로 확인). 끼운 글자는 보이지 않는다. `<https://…>` 자동 링크는 둔다."""
    if "<" not in text and "![" not in text:
        return text
    text = _IMAGE.sub(lambda m: "[그림: %s]" % m.group(1).strip() if m.group(1).strip() else "[그림]", text)
    text = text.replace("![", "!" + ZW + "[")
    return _TAG.sub("<" + ZW, text)


def _cells(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith("\\|"):
        s = s[:-1]
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", s)]


def _is_table_start(lines: list[str], i: int) -> bool:
    return "|" in lines[i] and i + 1 < len(lines) and "|" in lines[i + 1] and bool(_TABLE_SEP.match(lines[i + 1]))  # 구분줄에도 | 필요


def split_blocks(text: str, final: bool = True) -> list[Block]:
    lines = text.replace("\r\n", "\n").split("\n")
    out: list[Block] = []
    i, n = 0, len(lines)
    while i < n:
        ln = lines[i]
        if not ln.strip():
            i += 1
            continue
        m = _FENCE.match(ln)
        if m:  # 코드 울타리
            fence, lang = m.group(1), m.group(2)
            j = i + 1
            body: list[str] = []
            closed = False
            while j < n:
                if re.match(r"^\s{0,3}" + re.escape(fence[0]) + "{%d,}\\s*$" % len(fence), lines[j]):
                    closed = True
                    break
                body.append(lines[j])
                j += 1
            if closed:
                out.append(Block("code", "\n".join(body), True, lang))
                i = j + 1
            else:  # 아직 닫히지 않음(스트리밍 중이거나 AI가 닫지 않음)
                out.append(Block("code" if final else "raw", "\n".join(body) if final else "\n".join(lines[i:]),
                                 final, lang))
                i = n
            continue
        if _is_table_start(lines, i):
            j = i + 2
            rows = [_cells(lines[i])]
            while j < n and lines[j].strip() and "|" in lines[j]:
                rows.append(_cells(lines[j]))
                j += 1
            # 마지막 블록이고 아직 말이 안 끝났으면 표가 더 이어질 수 있다 → 원문으로
            if j >= n and not final:
                out.append(Block("raw", "\n".join(lines[i:j]), False))
            else:
                w = len(rows[0])
                rows = [[safe_inline(c) for c in (r + [""] * w)[:w]] for r in rows]
                out.append(Block("table", "\n".join(lines[i:j]), True, rows=rows))
            i = j
            continue
        if _HEADING.match(ln):
            out.append(Block("heading", safe_inline(ln.strip())))
            i += 1
            continue
        if _HR.match(ln):
            out.append(Block("hr"))
            i += 1
            continue
        if ln.lstrip().startswith(">"):
            j = i
            while j < n and lines[j].lstrip().startswith(">"):
                j += 1
            out.append(Block("quote", safe_inline("\n".join(lines[i:j]))))
            i = j
            continue
        if _LIST.match(ln):
            j = i
            while j < n and lines[j].strip() and (_LIST.match(lines[j]) or lines[j].startswith(("  ", "\t"))):
                j += 1
            out.append(Block("list", safe_inline("\n".join(lines[i:j]))))
            i = j
            continue
        j = i  # 문단: 빈 줄이나 다른 블록이 시작되기 전까지
        while j < n and lines[j].strip() and not (
                j > i and (_FENCE.match(lines[j]) or _HEADING.match(lines[j]) or _is_table_start(lines, j)
                           or _LIST.match(lines[j]) or lines[j].lstrip().startswith(">") or _HR.match(lines[j]))):
            j += 1
        out.append(Block("para", safe_inline("\n".join(lines[i:j]))))
        i = j
    return out

"""AI 글(마크다운)을 블록(문단·목록·표·코드·인용·제목·구분선)으로 나눈다. 명세: doc/specs/chat-ui.md 5-2.

화면은 블록마다 따로 그린다(코드·표를 꾸미려고). 글자가 늘어나는 중에는 `final=False`로 부르고,
**끝나지 않은 마지막 블록**(닫히지 않은 코드 울타리, 아직 이어질 수 있는 표)은 `raw`로 돌려
원문 그대로 보여 준다. 말이 끝나면(`final=True`) 모두 완성 블록이 된다.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

_FENCE = re.compile(r"^\s{0,3}(`{3,}|~{3,})\s*([\w+-]*)\s*$")
_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$")
_LIST = re.compile(r"^\s*([-*+]|\d+[.)])\s+")
_HEADING = re.compile(r"^\s{0,3}#{1,6}\s+")
_HR = re.compile(r"^\s{0,3}([-*_])(\s*\1){2,}\s*$")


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
                rows = [(r + [""] * w)[:w] for r in rows]
                out.append(Block("table", "\n".join(lines[i:j]), True, rows=rows))
            i = j
            continue
        if _HEADING.match(ln):
            out.append(Block("heading", ln.strip()))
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
            out.append(Block("quote", "\n".join(lines[i:j])))
            i = j
            continue
        if _LIST.match(ln):
            j = i
            while j < n and lines[j].strip() and (_LIST.match(lines[j]) or lines[j].startswith(("  ", "\t"))):
                j += 1
            out.append(Block("list", "\n".join(lines[i:j])))
            i = j
            continue
        j = i  # 문단: 빈 줄이나 다른 블록이 시작되기 전까지
        while j < n and lines[j].strip() and not (
                j > i and (_FENCE.match(lines[j]) or _HEADING.match(lines[j]) or _is_table_start(lines, j)
                           or _LIST.match(lines[j]) or lines[j].lstrip().startswith(">") or _HR.match(lines[j]))):
            j += 1
        out.append(Block("para", "\n".join(lines[i:j])))
        i = j
    return out

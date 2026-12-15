"""답변 글에 늘어놓은 보기를 단추로 바꾸기(4차 F19 안전망, 두 CLI 공통·화면 쪽 처리).

AI가 `ask_user`를 부르지 않고 답변 글에 "어느 것으로 할까요?\n1. …\n2. …"처럼 보기를 늘어놓고 요청을 끝내면,
화면이 같은 질문을 단추 카드로 보여 주고 누르면 그 보기 글을 사용자의 다음 말로 보낸다.
오인식(일반 목록을 보기로 착각)을 줄이려고 **물음표로 끝나는 문장 바로 뒤의 짧은 번호·글머리 목록(2~6개)**이
글의 끝에 있을 때만 잡는다(목록 뒤에 "번호로 답해 주세요" 같은 짧은 한 줄은 허용).
"""
from __future__ import annotations

import re

ITEM = re.compile(r"^\s*(?:(\d{1,2})[.)]|[-*•]|[①-⑥]|\((\d)\))\s+(.+?)\s*$")
TAIL_OK = re.compile(r"(번호|숫자|골라|선택|알려|말씀|답해|입력)", re.I)
MAX_OPT_LEN = 80


def _strip_md(t: str) -> str:
    return re.sub(r"\*\*|__|`", "", t).strip()


def find_choices(text: str) -> tuple[str, list[str]] | None:
    """(질문, 보기 목록) 또는 None."""
    lines = [ln.rstrip() for ln in (text or "").strip().splitlines()]
    while lines and not lines[-1].strip():
        lines.pop()
    if len(lines) < 3:
        return None
    # 끝의 짧은 안내 한 줄("번호로 답해 주세요")은 건너뛴다
    if not ITEM.match(lines[-1]) and len(lines[-1]) <= 40 and TAIL_OK.search(lines[-1]):
        lines = lines[:-1]
        while lines and not lines[-1].strip():
            lines.pop()
    opts: list[str] = []
    i = len(lines) - 1
    while i >= 0 and ITEM.match(lines[i]):
        opts.append(_strip_md(ITEM.match(lines[i]).group(3)))
        i -= 1
    opts.reverse()
    while i >= 0 and not lines[i].strip():
        i -= 1
    if not (2 <= len(opts) <= 6) or i < 0:
        return None
    if any(len(o) > MAX_OPT_LEN or not o for o in opts):
        return None
    q = _strip_md(lines[i])
    if not q.rstrip(" :").endswith(("?", "？")) or ITEM.match(lines[i]):
        return None
    nums = [ITEM.match(lines[k]).group(1) for k in range(i + 1, i + 1 + len(opts))]
    if all(n for n in nums) and [int(n) for n in nums] != list(range(1, len(opts) + 1)):
        return None  # 번호가 1부터 차례가 아니면 보기가 아니라 다른 목록일 가능성
    return q.rstrip(" :"), opts

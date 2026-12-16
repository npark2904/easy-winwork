"""일반 모드의 찾기(5차 G6): 창 안의 컨트롤(창 메시지)과 접근성 요소를 한 목록으로 보고, 찾는 말로 고른다.

- 항목(Item)은 통로(via: win = 자식 창, uia = 접근성 요소)에 상관없이 같은 모양이다: 종류·이름·값·짝이 된 라벨·위치.
- 라벨 짝짓기: 입력칸류는 같은 줄 왼쪽의 라벨 → 바로 위의 라벨 순서로 짝을 짓는다.
- 고르기(pick): **이름이 같은** 항목이 하나일 때만 돌려준다. 여럿이거나 비슷하기만 하면 후보를 돌려주고 추측하지 않는다(엉뚱한 곳에
  넣거나 누르지 않으려고). 읽기처럼 틀려도 바뀌는 것이 없는 동작만 비슷한 것 하나를 받아들인다(loose).

이 모듈은 창을 건드리지 않는다(순수 계산). 창에서 항목을 모으는 일은 generic_actions.py가 한다.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# 라벨과 짝을 짓는 종류(값을 넣거나 고르는 것)
INPUT_KINDS = {"edit", "combo", "list", "date", "table", "tree", "document", "spinner", "slider"}
LABEL_KINDS = {"label", "text"}
# 동작별로 대상이 될 수 있는 종류
TYPE_KINDS = {"edit", "document", "combo", "spinner", "date"}
CLICK_KINDS = {"button", "checkbox", "radio", "tabitem", "link", "menuitem", "listitem", "treeitem", "splitbutton", "dataitem",
               "tab", "custom", "image", "headeritem"}
SELECT_KINDS = {"combo", "list", "tab", "tree", "checkbox", "radio", "date", "table", "spinner", "tabitem", "listitem", "treeitem"}
TABLE_KINDS = {"table", "list", "datagrid", "tree"}

# 찾는 말 끝에 붙는 군말("거래처 칸", "조회 단추") → 그 말이 뜻하는 종류. 떼고 맞춰 볼 때는 그 종류만 맞는 것으로 본다
# ('발주목록'을 찾는데 '발주' 단추를 누르지 않게). None은 종류를 가리지 않는다.
_BUTTONS = {"button", "splitbutton", "link", "menuitem", "custom", "image"}
_LISTS = {"list", "table", "datagrid", "tree", "combo"}
_SUFFIX = {"입력칸": INPUT_KINDS, "입력란": INPUT_KINDS, "입력 칸": INPUT_KINDS, "텍스트박스": INPUT_KINDS, "텍스트 상자": INPUT_KINDS,
           "콤보박스": {"combo"}, "콤보 상자": {"combo"}, "콤보": {"combo"}, "드롭다운": {"combo"}, "목록 상자": _LISTS, "목록상자": _LISTS,
           "리스트": _LISTS, "체크박스": {"checkbox"}, "체크 상자": {"checkbox"}, "체크상자": {"checkbox"}, "체크": {"checkbox"},
           "라디오": {"radio"}, "단추": _BUTTONS, "버튼": _BUTTONS, "항목": None, "필드": INPUT_KINDS, "칸": INPUT_KINDS, "란": INPUT_KINDS,
           "탭": {"tab", "tabitem"}, "표": {"table", "datagrid", "list", "tree"}, "목록": _LISTS}
_ACCEL = re.compile(r"\(\s*[&_]?[A-Za-z0-9]\s*\)")  # 단축키 표시 "(F)", "(&F)", "(_F)"
# 이름에 덧붙는 표시: 필수·단위·단축키. 떼고 같으면 같은 이름으로 본다("수량(EA)" = "수량", "저장(F9)" = "저장", "* 거래처" = "거래처")
_DECOR = re.compile(r"\(\s*(?:필수|선택|단위[^)]*|[A-Za-z0-9+%/ ]{1,12}|원|개|건|매|명|장)\s*\)|\[\s*(?:필수|선택|F\d{1,2})\s*\]|(?<![A-Za-z0-9])F\d{1,2}(?![A-Za-z0-9])|[*※★]")
EXACT, WORDED, DECORATED, PREFIX, PARTIAL, VALUE = range(6)  # _rank의 값: 작을수록 잘 맞음
SURE = DECORATED  # 여기까지만 '같은 이름'이다


@dataclass
class Item:
    via: str  # "win" | "uia"
    kind: str
    name: str = ""  # 자기 글자(단추·체크·라벨의 글, 접근성 이름)
    value: str = ""  # 지금 값(입력칸의 글, 콤보의 선택). 비밀번호 칸은 비운다
    label: str = ""  # 짝이 된 라벨
    ident: str = ""  # 프로그램이 붙인 이름(접근성 AutomationId 등)
    rect: tuple = (0, 0, 0, 0)  # 화면 좌표 (x, y, 너비, 높이)
    enabled: bool = True
    secret: bool = False
    h: int = 0  # via == "win": 창 핸들
    elem: object = None  # via == "uia": 접근성 요소
    key: tuple = ()  # 번호를 그대로 유지하려고 쓰는 식별값
    extra: dict = field(default_factory=dict)

    def title(self) -> str:
        """사람이 알아볼 이름: 라벨이 있으면 라벨, 없으면 자기 글자."""
        return self.label or self.name or self.ident


def norm(s: str) -> str:
    """비교용: 단축키 표시·기호·공백을 떼고 소문자로."""
    s = _ACCEL.sub("", s or "")
    s = s.replace("&", "").replace("_", "")
    s = re.sub(r"(?<=\d)\s*([.\-:])\s*(?=\d)", lambda m: "\x01\x02\x03"[".-:".index(m.group(1))], s)  # 숫자 사이의 기호는 뜻이 있다(1.0과 10)
    s = re.sub(r"[\s:：*·.…>\-\[\]()'\"‘’“”]+", "", s)
    return s.casefold()


def core(s: str) -> str:
    """필수 표시·단위·단축키 표시까지 뗀 비교용 글자."""
    return norm(_DECOR.sub(" ", s or ""))


def split_query(q: str) -> tuple[str, set | None]:
    """찾는 말 → (끝의 군말을 뗀 말, 그 군말이 뜻하는 종류). 군말이 없으면 종류는 None."""
    q = (q or "").strip()
    for suf in sorted(_SUFFIX, key=len, reverse=True):
        if q.endswith(suf) and len(q) > len(suf) + 1:
            return q[: -len(suf)].rstrip(), _SUFFIX[suf]
    return q, None


def norm_query(q: str) -> str:
    """찾는 말에서 끝의 군말(칸·단추 등)을 뗀 뒤 norm."""
    return norm(split_query(q)[0])


def pair_labels(items: list[Item]) -> None:
    """입력칸류에 라벨을 짝짓는다(제자리에서 item.label을 채움). 같은 줄 왼쪽에서 가장 가까운 라벨 → 바로 위의 라벨."""
    labels = [it for it in items if it.kind in LABEL_KINDS and it.name.strip() and it.rect[2] > 0]
    if not labels:
        return
    for it in items:
        if it.kind not in INPUT_KINDS or it.label:
            continue
        x, y, cw, ch = it.rect
        if cw <= 0 or ch <= 0:
            continue
        best, best_gap = None, 10 ** 9
        line = min(ch, 40)  # 여러 줄 칸·목록은 첫 줄 높이로 본다(라벨은 보통 첫 줄 옆에 있다)
        for lb in labels:
            lx, ly, lw, lh = lb.rect
            mid = ly + lh / 2
            if not (y - 4 <= mid <= y + line + 4):
                continue
            gap = x - (lx + lw)
            if -6 <= gap < min(best_gap, 320):
                best, best_gap = lb, gap
        if best is None:  # 바로 위
            for lb in labels:
                lx, ly, lw, lh = lb.rect
                gap = y - (ly + lh)
                overlap = min(x + cw, lx + lw) - max(x, lx)
                if -2 <= gap < min(best_gap, 30) and overlap >= min(lw, cw) * 0.5 and abs(lx - x) <= 24:
                    best, best_gap = lb, gap
        if best is not None:
            it.label = best.name.strip()


def _rank(it: Item, query: str) -> int | None:
    """작을수록 잘 맞음: 같음 · 군말을 떼면 같음 · 표시를 떼면 같음 · 앞부분 같음 · 들어 있음 · 값에 들어 있음. 안 맞으면 None."""
    raw = [s for s in (it.label, it.name, it.ident) if s]
    names = [norm(s) for s in raw]
    full = norm(query)
    if not full:
        return EXACT
    if full in names:
        return EXACT
    short, kinds = split_query(query)
    q = norm(short)
    fits = kinds is None or it.kind in kinds or it.kind in LABEL_KINDS
    if q and q in names and fits:
        return WORDED
    cores = [c for c in map(core, raw) if c]
    if core(query) in cores or (fits and core(short) in cores and core(short)):
        return DECORATED
    if any(n.startswith(q) for n in names):
        return PREFIX
    if any(q in n or (len(n) >= 2 and n in q) for n in names):
        return PARTIAL
    if it.value and not it.secret and q in norm(it.value):
        return VALUE
    return None


def is_same(it: Item, query: str) -> bool:
    """이름이 같다고 볼 수 있는가(비슷하기만 한 것은 아니다)."""
    r = _rank(it, query)
    return r is not None and r <= SURE


def search(items: list[Item], query: str, kinds=None) -> list[tuple[int, Item]]:
    """맞는 항목을 (순위, 항목)으로. 순위가 같으면 값을 넣는 종류가 라벨·글보다 앞, 그다음 화면 위→아래·왼→오른쪽."""
    out = []
    for it in items:
        if kinds and it.kind not in kinds:
            continue
        r = _rank(it, query)
        if r is not None:
            out.append((r, it))
    out.sort(key=lambda p: (p[0], p[1].kind in LABEL_KINDS, p[1].rect[1], p[1].rect[0]))
    return out


def pick(items: list[Item], query: str, kinds=None, loose: bool = False) -> tuple[Item | None, list[Item]]:
    """이름이 같은 항목이 하나면 (항목, []), 여럿이거나 비슷하기만 하면 (None, 후보들), 없으면 (None, []).
    loose=True(읽기)면 비슷한 것이라도 하나뿐이면 돌려준다. 값에만 맞는 것은 어느 쪽에서도 고르지 않는다
    (메모에 '품명'이라는 글이 있다고 메모를 '품명' 칸으로 보면 안 된다)."""
    hits = [p for p in search(items, query, kinds) if p[0] < VALUE]
    hits = [(r, it) for r, it in hits if it.kind not in LABEL_KINDS] or hits  # 라벨 자체보다 짝이 된 칸이 먼저
    if not hits:
        return None, []
    best = hits[0][0]
    top = [it for r, it in hits if r == best]
    if len(top) > 1:  # '저장'과 '저 장'이 함께 있으면 준 글자 그대로인 것
        raw = [it for it in top if query.strip() in (it.label.strip(), it.name.strip())]
        top = raw if len(raw) == 1 else top
    if len(top) == 1 and (best <= SURE or loose):
        return top[0], []
    return None, top if best <= SURE else [it for _, it in hits]


def brief(it: Item, n: int, origin=(0, 0)) -> dict:
    """결과에 싣는 한 줄(토큰을 아끼려고 있는 것만)."""
    d: dict = {"n": n, "kind": it.kind}
    if it.label:
        d["label"] = it.label[:60]
    if it.name and it.name != it.label:
        d["name"] = it.name[:60]
    if it.secret:
        d["secret"] = True
    elif it.value:
        d["value"] = it.value[:80]
    if it.ident and not it.label and not it.name:
        d["id"] = it.ident[:40]
    if not it.enabled:
        d["enabled"] = False
    if "checked" in it.extra:
        d["checked"] = it.extra["checked"]
    x, y, cw, ch = it.rect
    d["pos"] = [int(x - origin[0]), int(y - origin[1]), int(cw), int(ch)]
    if it.via == "uia":
        d["via"] = "uia"
    return d

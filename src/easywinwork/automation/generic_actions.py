"""일반 모드의 의미 단위 동작(5차 G5~G7): 이름으로 찾기, 대상을 정해 넣기·누르기, 고르기, 표 읽기, 메뉴, 기다리기.

GenericToolbox에 섞어 쓰는 묶음이다(상태는 GenericToolbox가 가진다). 원칙:
- 대상은 **번호(control)나 찾는 말(target)**로 정한다. 찾는 말에 가장 잘 맞는 것이 하나일 때만 하고, 여럿이면 후보를 돌려준다(추측하지 않는다).
- 번호는 창 메시지 컨트롤과 접근성 요소가 함께 쓰고, 같은 컨트롤은 다시 훑어도 같은 번호다.
- 통로는 창 메시지 → 접근성 → (허용된 경우) 실제 입력 순서로 쓰고, 결과에 쓴 통로(via)를 적는다.
- 넣거나 고른 뒤에는 다시 읽어 확인한 값(verified)을 돌려준다.
- 통로 사다리(5차 G10): 넣기는 창이 있는 표준 입력칸이면 창 메시지 → (사용자가 설정에서 실제 입력을 켜 두었을 때만) 실제 입력이고,
  접근성 항목이면 접근성 값 쓰기 → (같은 조건) 실제 입력이다. **값 쓰기로 자동으로 넘어가지 않는다**('값이 그대로'는 전달 실패의 증거가
  아니다: 글자 수 제한·자동 형식·입력 검사로 되돌림). 다음 통로로 가기 직전에 새 창이 떴는지, 늦게라도 값이 바뀌었는지 다시 본다.
  고르기는 고른 항목이 고르기 전과 같을 때만 다음 통로로 간다. 누르기는 통로가 전달 자체에 실패했을 때만 다음 통로로 간다.
  실행층이 준 힌트(channel_hints, 프로그램별 기억)는 순서만 바꾸고, 그 종류에서 통한 적이 있는 통로만 앞으로 온다. 결과에 via·tried를 적는다.
"""
from __future__ import annotations

import ctypes
import datetime as dt
import re
import time

from . import win32 as w
from .finder import (INPUT_KINDS, LABEL_KINDS, TABLE_KINDS, TYPE_KINDS, VALUE, Item, brief, is_same, norm, pair_labels, pick,
                     search)
from .uia import CHROME, E_NOT_ENABLED, E_NOTHING_DONE, error_code

FIND_PAGE = 20
RICH_KINDS = {"edit", "combo", "button", "checkbox", "radio", "list", "tree", "tab", "date"}  # 이것이 3개 이상이면 창 메시지로 충분한 창
LEAF_KINDS = {"edit", "combo", "button", "checkbox", "radio", "label", "date"}  # 이 종류의 자식 창 안쪽 요소는 훑지 않는다(소음)
UIA_KEEP = {"button", "checkbox", "combo", "edit", "link", "listitem", "list", "menuitem", "radio", "slider", "spinner", "tab",
            "tabitem", "text", "tree", "treeitem", "datagrid", "dataitem", "document", "splitbutton", "table", "calendar",
            "image", "custom", "headeritem"}
UIA_NEED_NAME = {"text", "image", "custom", "link", "menuitem", "listitem", "treeitem", "tabitem", "dataitem", "headeritem"}
UIA_ROWS = {"listitem", "dataitem", "treeitem"}
DANGER_HIT_KINDS = {"button", "menuitem", "link", "splitbutton", "tabitem", "listitem", "treeitem", "checkbox", "radio", "dataitem"}
UIA_PRESS_KINDS = {"button", "checkbox", "radio", "tabitem", "link", "menuitem", "splitbutton"}  # 좌표로 짚었을 때 접근성으로 누를 종류
ITEM_KINDS = {"listitem", "treeitem", "dataitem"}  # 누르기 = 고르기인 항목
VIA = {"pattern": "uia", "default": "uia", "click": "message"}
PRESS_FIRST = {"button", "checkbox", "radio", "tabitem", "link", "menuitem", "listitem", "treeitem", "splitbutton", "dataitem",
               "headeritem", "custom", "image", "tab"}
KIND_WORDS = {
    "input": TYPE_KINDS, "입력": TYPE_KINDS, "입력칸": TYPE_KINDS, "edit": {"edit", "document"}, "button": {"button", "splitbutton"},
    "단추": {"button", "splitbutton"}, "버튼": {"button", "splitbutton"}, "combo": {"combo"}, "콤보": {"combo"},
    "list": {"list"}, "목록": {"list"}, "checkbox": {"checkbox"}, "체크": {"checkbox"}, "radio": {"radio"}, "tab": {"tab", "tabitem"},
    "탭": {"tab", "tabitem"}, "table": {"table", "datagrid", "list"}, "표": {"table", "datagrid", "list"}, "tree": {"tree", "treeitem"},
    "menu": {"menuitem"}, "메뉴": {"menuitem"}, "label": LABEL_KINDS, "글": LABEL_KINDS, "link": {"link"}, "date": {"date"}, "날짜": {"date"},
    "item": {"listitem", "treeitem", "dataitem", "tabitem"}, "항목": {"listitem", "treeitem", "dataitem", "tabitem"},
}
WM_COMMAND, WM_CHAR, WM_CANCELMODE = 0x0111, 0x0102, 0x001F
CB_SETCURSEL, CB_GETCURSEL = 0x014E, 0x0147
LB_GETCURSEL, LB_SETCURSEL, LB_GETTEXT, LB_GETTEXTLEN, LB_GETCOUNT = 0x0188, 0x0186, 0x0189, 0x018A, 0x018B
LB_SETSEL, LB_GETSEL = 0x0185, 0x0187
LBS_MULTI = 0x0008 | 0x0800  # 여러 개를 고르는 목록 상자(MULTIPLESEL·EXTENDEDSEL): '지금 줄' 대신 줄마다 골라짐을 둔다
LIST_MAX = 5000  # 고를 때 훑는 목록 상자 줄 수
NOTIFY_MS = 8000  # '골랐다' 통지를 받은 프로그램이 일을 마칠 때까지 기다리는 시간
BM_GETCHECK, BM_CLICK = 0x00F0, 0x00F5
MF_BYPOSITION, MF_GRAYED, MF_DISABLED, MF_POPUP = 0x0400, 0x0001, 0x0002, 0x0010
VK_RIGHT, VK_ESCAPE = 0x27, 0x1B
COMMAND_KINDS = {"list", "tree", "tab", "menuitem", "custom", "other", "button", "splitbutton", "listitem", "treeitem", "tabitem",
                 "dataitem", "link", "table", "datagrid", "image"}  # 고르는 것이 곧 명령일 수 있는 종류(콤보·체크·날짜는 값을 정할 뿐이다)
_CODE_HEAD = re.compile(r"^\s*[\[(]?[A-Za-z0-9]{1,12}[\])]?(?:\s*[:.\-]\s*|\s+)(?=\S)")  # 항목 앞의 코드: "001 서울창고", "A-서울창고"
MENU_SPLIT = re.compile(r"\s*(?:>|→|▶|/|\\|\|)\s*")
WAIT_MAX = 60.0
# 같은 메뉴 항목을 이 시간(초) 안에 다시 실행하면 한 번 멈추고 알린다. 근거: 5차 G4 평가에서 되풀이 실행은 첫 실행 8~30초 뒤(화면 확인을
# 거친 뒤)에 나왔다. 정말 한 번 더 실행할 일은 드물고, 멈춰도 같은 호출을 다시 하면 되므로(한 번만 멈춤) 비용은 호출 한 번이다.
MENU_REPEAT_SECS = 60.0
MENU_SETTLE_SECS = 1.5  # 메뉴를 실행한 뒤 우리가 연 메뉴 창이 사라지기를 기다리는 상한(Qt는 실행 뒤에도 메뉴 창이 잠깐 남는다)
ONE_LINE_MAX = 44  # 접근성 입력칸이 이 높이(픽셀)보다 낮으면 한 줄 칸으로 본다


def _menu_norm(s: str) -> str:
    """메뉴 글 비교용: 단축키 안내(탭 뒤)·말줄임을 떼고 norm."""
    return norm((s or "").split("\t")[0].replace("...", "").replace("…", ""))


CHANNELS = ("message", "uia", "real")
# 넣은 뒤 값이 그대로일 때(5차 G10). 그대로는 '안 들어감'의 증거가 아니라서 값 쓰기로 바꿔 넣지 않는다(프로그램의 입력 검사를 건너뛰지 않게)
KNOWN_NOTE = "값이 그대로입니다(칸이 받지 않았거나 같은 값으로 고쳤을 수 있음). 같은 종류의 칸에 통한 통로라 다시 넣지 않았습니다. 칸을 확인하세요."
UNCHANGED_NOTE = ("값이 그대로입니다(칸이 받지 않았거나 같은 값으로 고쳤을 수 있음). 다시 넣으려면 real=true, 또는 win_uia_do(set): "
                  "입력 검사를 건너뛸 수 있어 다시 읽은 값과 저장 결과를 확인.")
UNCHANGED_UIA_NOTE = "값이 그대로입니다(칸이 받지 않았거나 같은 값으로 고쳤을 수 있음). 다시 넣으려면 real=true."
WINDOW_NOTE = "넣은 뒤 새 창이 떴거나 창이 입력을 받지 않아 다른 통로로 다시 넣지 않았습니다. 떠 있는 창을 먼저 보세요."


def class_key(cls: str) -> str:
    """통로 기억에 쓰는 창 클래스 이름: 실행마다 달라지는 뒷부분을 뗀다(윈폼 'WindowsForms10.EDIT.app.0.…' → 'WindowsForms10.EDIT',
    'Afx:00400000:8:…' → 'Afx', 'HwndWrapper[…]' → 'HwndWrapper')."""
    if cls.startswith("WindowsForms10."):
        return ".".join(cls.split(".")[:2])
    return re.split(r"[:\[]", cls or "", maxsplit=1)[0][:80] or "?"


def put_tried(res: dict, tried: list[str]) -> dict:
    """시도한 통로(5차 G10)는 둘 이상 시도했거나 끝내 되지 않았을 때만 싣는다(결과를 불리지 않게)."""
    if len(tried) > 1 or (tried and not tried[-1].endswith((":ok", ":sent"))):
        res["tried"] = list(tried)
    return res


class ActionsMixin:
    """GenericToolbox에 섞는 동작 묶음. self.cur·self.uia·self.pid 등은 GenericToolbox의 것."""

    def _reset_items(self) -> None:
        self._nums: dict[tuple, int] = {}  # 식별값 → 번호(같은 컨트롤은 같은 번호)
        self._items: dict[int, Item] = {}
        self._seq = 0
        self._scan_uia_done = False
        self._chrome_of, self._chrome, self._chrome_waited, self._chrome_body = 0, False, False, False
        self.ctrls = {}
        self._last_item = None  # 마지막으로 정한 대상(_item_of)
        G._asked.clear()  # 물어서 안 컨트롤 종류는 창을 새로 붙일 때 버린다(창 번호는 다시 쓰인다)

    # ------------------------------------------------------------ 모으기
    def _scan_win(self) -> list[Item]:
        by_h: dict[int, Item] = {}
        order: list[Item] = []
        for h in w.children(self.cur):
            if not w.IsWindowVisible(h):
                continue
            rect = w.rect(h)
            if rect[2] < 4 or rect[3] < 4:
                continue
            cls = w.class_name(h)
            kind = G._kind(cls, h)
            if kind == "custom" and w.children(h):
                continue  # 자체 그림 컨테이너(안에 또 창이 있음)는 소음
            cap = w.caption(h)
            if kind in ("custom", "other") and not cap:
                kind = "custom"
            secret = G._is_password(h)
            it = Item("win", kind, rect=rect, enabled=bool(w.IsWindowEnabled(h)), secret=secret, h=h, key=("win", h))
            it.extra["class"] = cls
            if not secret:
                text = ""
                if kind in ("edit", "combo", "button", "checkbox", "radio", "label", "tab", "date"):
                    try:
                        text = w.get_text(h, 500)
                    except w.TargetHung:
                        text = cap
                elif kind in ("custom", "other"):
                    text = cap
                if kind in ("edit", "combo", "date"):
                    it.value = text
                else:
                    it.name = text
            if kind in ("checkbox", "radio"):
                try:
                    it.extra["checked"] = w.send(h, BM_GETCHECK, 0, 0, 500) == 1
                except w.TargetHung:
                    pass
            by_h[h] = it
            order.append(it)
        out = []
        for it in order:
            if it.kind == "edit":  # 콤보 안의 입력칸은 콤보에 딸린 것(따로 세면 같은 라벨에 둘이 걸린다)
                par = by_h.get(w.hv(w.GetParent(it.h)))
                if par is not None and par.kind == "combo":
                    par.extra["edit"] = it.h
                    continue
            out.append(it)
        return out

    def _scan_uia(self, win_items: list[Item]) -> list[Item]:
        by_h = {it.h: it for it in win_items}
        leaf = {it.h for it in win_items if it.kind in LEAF_KINDS}
        try:
            raws, _ = self.uia.scan(self.cur, budget=4.0, leaf_hwnds=leaf)
        except Exception:  # noqa: BLE001 - 접근성을 못 쓰는 창
            return []
        if self._chromium() and not any(d.get("fw") == CHROME and d["kind"] == "document" for d in raws) and not self._chrome_waited:
            # 접근성을 처음 물으면 크롬 엔진이 그때부터 화면 구조를 만든다: 한 번만 잠깐 기다렸다가 다시 훑는다
            self._chrome_waited = True
            time.sleep(0.7)
            try:
                raws, _ = self.uia.scan(self.cur, budget=4.0, leaf_hwnds=leaf)
            except Exception:  # noqa: BLE001
                return []
        self._chrome_body = any(d.get("fw") == CHROME and d["kind"] == "document" for d in raws)
        out: list[Item] = []
        for d in raws:
            hit = by_h.get(d["hwnd"]) if d["hwnd"] else None
            if hit is not None:  # 이미 창 메시지 컨트롤로 있는 것: 접근성 쪽 정보만 보탠다
                hit.elem = d["elem"]
                if d["ident"] and not d["ident"].isdigit():
                    hit.ident = d["ident"]
                if d["name"] and not hit.name and hit.kind not in LABEL_KINDS:
                    hit.extra["uia_name"] = d["name"]
                continue
            kind = d["kind"]
            rich = False
            if d.get("fw") == CHROME and kind in ("group", "custom", "pane") and d.get("multiline") and d.get("focusable"):
                kind, rich = "edit", True  # 역할을 적지 않은 서식 편집 영역(contenteditable)
            if kind not in UIA_KEEP or (kind in UIA_NEED_NAME and not d["name"]):
                continue
            if d["off"] and (kind in UIA_ROWS or kind == "text"):
                continue  # 화면 밖의 줄·글은 목록을 불릴 뿐이다(표는 win_table로 읽는다)
            ident = d["ident"] if d["ident"] and not d["ident"].isdigit() else ""
            it = Item("uia", kind, name=d["name"], ident=ident, rect=self._logical(d["rect"]), enabled=d["enabled"], secret=d["secret"],
                      elem=d["elem"], key=("uia", d["rid"] or id(d["elem"])))
            if kind in ("edit", "combo", "document", "spinner", "slider") and not d["secret"]:
                it.value = d["value"][:200]
            if kind in ("combo", "list") and not it.value:
                try:
                    it.value = ", ".join(self.uia.state(d["elem"]).get("selection") or [])[:200]
                except Exception:  # noqa: BLE001
                    pass
            if "toggle" in d:
                it.extra["checked"] = d["toggle"] == 1
            elif kind == "radio" and "selected" in d:
                it.extra["checked"] = d["selected"]
            if d.get("selected") and kind in ("listitem", "tabitem", "treeitem", "dataitem"):
                it.extra["selected"] = True
            if d["off"]:
                it.extra["offscreen"] = True
            if d["focused"]:
                it.extra["focused"] = True
            it.extra["has"] = d["has"]
            it.extra["fw"] = d.get("fw") or ""  # 통로 기억의 컨트롤 종류(5차 G10)
            if d.get("fw") == CHROME:
                it.extra["chrome"] = True
                if rich:
                    it.extra["rich"] = True
                elif kind == "edit" and d.get("multiline"):
                    it.extra["multiline"] = True
            out.append(it)
        return out

    # 크롬 엔진으로 만든 창(브라우저 앱 창·일렉트론·웹뷰, 5차 G11): 화면이 접근성 요소로만 보인다
    def _chromium(self) -> bool:
        if self._chrome_of != self.cur:
            # 숨은 웹뷰 하나 품은 보통 프로그램을 크롬 엔진 창으로 보지 않게: 창 자체이거나 '보이는' 자식만 센다
            self._chrome_root = w.class_name(w.root_of(self.cur)).startswith("Chrome_")
            kids = [h for h in w.children(self.cur)[:300] if w.IsWindowVisible(h)]
            self._chrome_of = self.cur
            self._chrome = self._chrome_root or any(w.class_name(h).startswith("Chrome_") for h in kids)
            self._chrome_waited, self._chrome_body = False, False
        return self._chrome

    def _not_shown(self) -> dict | None:
        """크롬 엔진 창인데 본문이 접근성에 없다: 한 번도 화면에 보인 적이 없는 창이다(실측: 가려진 채 막 뜬 창은 창틀만 보인다)."""
        if self._chromium() and self._chrome_root and self._scan_uia_done and not self._chrome_body:
            return G._err("not_shown", "이 창은 아직 한 번도 화면에 보인 적이 없어(다른 창에 가려진 채 열림) 안의 내용을 읽을 수 없습니다. "
                                       "사용자에게 그 창을 한 번 앞으로 가져와 달라고 하세요. 한 번 보이면 그 뒤에는 다른 창에 가려져 있어도 읽힙니다.")
        return None

    def _rich(self, it: Item, e=None):
        """서식 편집 영역인가. True, False, 또는 None(크롬 엔진의 빈 여러 줄 칸: 접근성으로는 입력칸과 구별되지 않는다)."""
        if it.extra.get("rich"):
            return True
        if it.via != "uia" or not it.extra.get("chrome") or it.kind not in ("edit", "document"):
            return False
        if self.uia.has_inner(e if e is not None else it.elem):  # 입력칸·여러 줄 입력칸은 글이 있어도 안쪽 요소가 없다(실측)
            it.extra["rich"] = True
            return True
        return None if it.extra.get("multiline") else False  # 빈 칸: 여러 줄이면 모름, 한 줄이면 입력칸으로 보되 넣은 뒤 한 번 더 본다

    def _scan(self, uia=None) -> list[Item]:
        """지금 창의 항목을 모아 번호를 매긴다. uia=None이면 표준 컨트롤이 적을 때만 접근성 요소를 더한다."""
        items = self._scan_win()
        want = (sum(1 for it in items if it.kind in RICH_KINDS) < 3) if uia is None else bool(uia)
        if want:
            items = items + self._scan_uia(items)
        pair_labels(items)
        for it in items:
            if not it.label and it.extra.get("uia_name") and it.kind in INPUT_KINDS:
                it.label = it.extra["uia_name"]  # 위치로 라벨을 못 찾은 칸: 프로그램이 접근성에 알려 준 이름
        for it in items:
            it.extra["win"] = self.cur
            n = self._nums.get(it.key)
            if n is None:
                self._seq += 1
                n = self._nums[it.key] = self._seq
            it.extra["n"] = n
            self._items[n] = it
        self.ctrls = {n: it.h for n, it in self._items.items() if it.via == "win" and it.extra.get("win") == self.cur}
        self._scan_uia_done = want
        return items

    # 좌표: 워커는 논리 좌표(배율 적용 전)로 일하고 접근성은 물리 화면 픽셀로 말한다. 배율 100%에서는 같다.
    def _scale(self):
        """(논리 사각형, 물리 사각형) — 같으면 None."""
        a = w.rect(self.cur)
        with w.dpi_aware():
            b = w.rect(self.cur)
        return None if tuple(a) == tuple(b) or not a[2] or not a[3] or not b[2] or not b[3] else (a, b)

    def _to_physical(self, x: int, y: int) -> tuple[int, int]:
        s = self._scale()
        if s is None:
            return int(x), int(y)
        (lx, ly, lw, lh), (px, py, pw, ph) = s
        return round(px + (x - lx) * pw / lw), round(py + (y - ly) * ph / lh)

    def _logical(self, rect) -> tuple[int, int, int, int]:
        x, y, cw, ch = (int(v) for v in rect)
        s = self._scale()
        if s is None or (cw <= 0 and ch <= 0):
            return x, y, cw, ch
        (lx, ly, lw, lh), (px, py, pw, ph) = s
        return round(lx + (x - px) * lw / pw), round(ly + (y - py) * lh / ph), round(cw * lw / pw), round(ch * lh / ph)

    def _origin(self):
        return w.rect(self.cur)[:2]

    def _b(self, it: Item) -> dict:
        return brief(it, it.extra.get("n", 0), self._origin())

    def _alive(self, it: Item) -> bool:
        return bool(w.IsWindow(it.h)) if it.via == "win" else self.uia.alive(it.elem)

    # ------------------------------------------------------------ 대상 정하기
    def _item_of(self, control=None, target=None, kinds=None, loose: bool = False) -> Item | None:
        """번호나 찾는 말로 항목 하나. 둘 다 없으면 None. 못 정하면 이유와 후보를 담아 _Bad. loose는 읽기용(비슷한 것 하나도 받는다)."""
        if control is not None:
            try:
                n = int(control)
            except (TypeError, ValueError):
                raise G._Bad(G._err("bad_args", "control은 win_find·win_controls가 준 번호입니다. 이름으로 정하려면 target을 쓰세요.")) from None
            it = self._items.get(n)
            if it is None or it.extra.get("win") != self.cur or not self._alive(it):
                raise G._Bad(G._err("not_found", "그 번호의 컨트롤이 없습니다. win_find나 win_controls로 다시 확인하세요"
                                                 "(창이 바뀌면 번호가 달라집니다)."))
            self._last_item = it  # 동작 목록(G9)의 내부 토큰은 승인 검사에 걸린 대상이 미리 볼 때와 같은지 이것으로 본다
            return it
        t = ("" if target is None else str(target)).strip()
        if not t:
            return None
        items: list[Item] = []
        for force in (None, True):
            if force and self._scan_uia_done:
                break
            items = self._scan(uia=force)
            it, cands = pick(items, t, kinds, loose)
            if it is not None:
                self._last_item = it
                return it
            if cands and not is_same(cands[0], t):
                if not force and not self._scan_uia_done:
                    continue  # 접근성 요소까지 보면 이름이 같은 것이 있을 수 있다
                raise G._Bad(G._err("ambiguous", "이름이 '%s'인 것은 없고 비슷한 것만 있습니다. 추측하지 않습니다: 아래 후보 가운데 맞는 것이 있으면 "
                                                 "번호(control)로 정하고, 없으면 사용자에게 알리세요." % t,
                                    candidates=[self._b(c) for c in cands[:8]]))
            if cands:
                raise G._Bad(G._err("ambiguous", "'%s'에 맞는 것이 %d개입니다. 추측하지 않습니다: 아래 후보의 번호(control)로 정하거나 더 정확한 "
                                                 "이름을 주세요." % (t, len(cands)), candidates=[self._b(c) for c in cands[:8]]))
        if kinds:
            other, oc = pick(items, t, None)
            found = ([other] if other else oc)[:5]
            if found:
                raise G._Bad(G._err("wrong_kind", "'%s'은(는) 있지만 이 동작을 할 수 있는 종류가 아닙니다. 후보를 보고 맞는 도구를 쓰세요"
                                                  "(고르기는 win_select, 누르기는 win_click)." % t, candidates=[self._b(c) for c in found]))
        num = " 번호로 정하려면 target이 아니라 control=%s로 주세요." % t if t.isdigit() else ""
        if self._not_shown():
            raise G._Bad(self._not_shown())
        raise G._Bad(G._err("not_found", "'%s'을(를) 이 창에서 찾지 못했습니다. win_find로 다른 말(화면에 보이는 라벨·단추 글)로 찾아보거나 "
                                         "win_screenshot으로 화면을 확인하세요.%s" % (t, num)))

    def _live_names(self, it: Item) -> list[str]:
        """지금 화면의 이름(단추 글이 그때그때 바뀌는 프로그램이 있다)과 훑을 때의 이름."""
        if it.secret:
            return [it.title()]
        live = G._caption_of(it.h) if it.via == "win" else ""
        if it.elem is not None:
            try:
                live = live or str(it.elem.CurrentName or "").strip()
            except Exception:  # noqa: BLE001
                pass
        return [s for s in (live, it.name, it.extra.get("uia_name", "")) if s]

    def _same_name(self, it: Item) -> None:
        """번호로 누를 때: 훑은 뒤 그 자리의 글이 바뀌었으면('편집'이 '저장'으로) 누르지 않고 알린다. 숫자만 바뀐 것(건수 등)은 같은 것으로 본다."""
        if it.kind in INPUT_KINDS or it.secret or not it.name:
            return
        live = (self._live_names(it) or [""])[0]

        def plain(s):
            return re.sub(r"\d+", "", norm(s))

        if live and plain(live) != plain(it.name):
            old, it.name = it.name, live
            raise G._Bad(G._err("changed", "이 번호의 글이 '%s'에서 '%s'(으)로 바뀌어 누르지 않았습니다. 바뀐 것을 누르려던 것이면 같은 번호로 다시 "
                                           "하세요." % (old[:40], live[:40]), target=self._b(it)))

    def _ctl(self, n):
        it = self._item_of(control=n)
        if it.via != "win":
            raise G._Bad(G._err("unsupported", "이 번호는 접근성 요소입니다. 이 도구는 표준 컨트롤 번호만 받습니다."))
        return it.h

    def _kinds_of(self, kind):
        if not kind:
            return None
        k = str(kind).strip().lower()
        return KIND_WORDS.get(k) or {k}

    def _live_rect(self, it: Item):
        if it.via == "win":
            return w.rect(it.h)
        try:
            r = it.elem.CurrentBoundingRectangle
            return self._logical((r.left, r.top, r.right - r.left, r.bottom - r.top))
        except Exception:  # noqa: BLE001
            return it.rect

    # ------------------------------------------------------------ 통로(5차 G10)
    def _ctl_name(self, h: int = 0, it: Item | None = None, e=None, kind: str = "") -> str:
        """통로 기억에 쓰는 컨트롤 종류: 창이 있는 컨트롤은 창 클래스(class_key), 접근성 항목은 'uia:종류/프레임워크'.
        창 제목·칸의 값은 넣지 않는다."""
        if it is not None and it.via == "win":
            h = it.h
        if h and (it is None or it.via == "win"):
            try:
                return class_key(w.class_name(h))
            except Exception:  # noqa: BLE001
                return "?"
        fw = None
        if it is not None:
            kind, fw, e = it.kind, it.extra.get("fw"), it.elem
        if fw is None and e is not None:
            try:
                fw = str(e.CurrentFrameworkId or "")
            except Exception:  # noqa: BLE001
                fw = ""
        return ("uia:%s/%s" % (kind or "other", fw or "?"))[:80]

    def _ladder(self, kind: str, ctl: str, default: list[str]) -> tuple[list[str], set[str]]:
        """통로 순서: 기본 순서에 실행층이 준 프로그램별 힌트(channel_hints)를 입힌다. 힌트는 **순서만** 바꾼다.
        first는 앞으로(실제 입력은 사용자 설정이 켜져 있을 때만), last는 뒤로. 다만 맨 앞에 오는 통로가 그 종류에서 통한 적이 없으면
        기본 순서 그대로다(실패만으로 틀의 기본 순서를 뒤집지 않는다). 실제 입력은 first에 없으면 늘 맨 끝이다.
        → (순서, 이 컨트롤 종류에서 전에 통한 통로: 기억의 known + 이번 실행에서 통한 것). 통한 통로로 넣었는데 값이 그대로면
        프로그램이 받지 않았거나 고친 것일 수 있어 다른 통로로 바꾸지 않는다."""
        h = ((getattr(self, "channel_hints", None) or {}).get(kind) or {}).get(ctl) or {}
        known = {c for c in set(h.get("known") or ()) | self._worked.get((kind, ctl), set()) if c in default}
        real_first = "real" in default and "real" in (h.get("first") or ()) and self._real_auto()
        pref = [c for c in h.get("first") or () if c in default and c != "real"]
        last = [c for c in h.get("last") or () if c in default and c not in pref and c != "real"]
        soft = [c for c in default if c != "real"]
        order = pref + [c for c in soft if c not in pref and c not in last] + last
        if order and order[0] != soft[0] and order[0] not in known:
            order = soft
        if "real" in default:
            order = ["real"] + order if real_first else order + ["real"]
        return order, known

    def _wins_now(self) -> set | None:
        """이 프로그램의 지금 창들(통로를 바꾸기 전에 견줄 것). 읽지 못하면 None."""
        try:
            return set(self._raw_windows())
        except Exception:  # noqa: BLE001
            return None

    def _blocked_since(self, wins0: set | None) -> bool:
        """다른 통로로 가기 직전(5차 G10 검토 2): 넣은·고른 뒤 이 프로그램의 새 창이 떴거나 이 창이 입력을 받지 않는가(모달 창)."""
        try:
            if wins0 is not None and any(x not in wins0 for x in self._raw_windows()):
                return True
            return bool(self.cur) and not w.IsWindowEnabled(w.root_of(self.cur))
        except Exception:  # noqa: BLE001 - 모르면 멈춘다
            return True

    # ------------------------------------------------------------ 찾기·목록
    def t_find(self, query: str = "", kind=None, page: int = 1) -> dict:
        kinds = self._kinds_of(kind)
        q = (query or "").strip()
        items = self._scan()
        hits = search(items, q, kinds)
        if not hits and not self._scan_uia_done:
            items = self._scan(uia=True)
            hits = search(items, q, kinds)
        if q:
            hits = [p for p in hits if p[0] < VALUE] or hits  # 이름에 맞는 것이 있으면 값에만 맞는 것은 뺀다
        else:
            used = {it.label for it in items if it.label and it.kind not in LABEL_KINDS}
            hits = [p for p in hits if not (p[1].kind in LABEL_KINDS and p[1].name.strip() in used)]  # 칸의 라벨로 쓰인 글은 뺀다
        page = max(1, int(page or 1))
        start = (page - 1) * FIND_PAGE
        part = hits[start:start + FIND_PAGE]
        res: dict = {"found": len(hits), "items": [self._b(it) for _, it in part]}
        if start + FIND_PAGE < len(hits):
            res["has_more"], res["next_page"] = True, page + 1
        if not q:
            counts: dict[str, int] = {}
            for it in items:
                counts[it.kind] = counts.get(it.kind, 0) + 1
            res["counts"] = counts
        if not hits:
            if self._not_shown():
                return self._not_shown()
            res["hint"] = ("찾지 못했습니다. 화면에 보이는 다른 말로 찾거나 query 없이 불러 전체를 보세요. 자체 그림으로 그린 화면이면 "
                           "win_screenshot으로 보고 좌표로 누릅니다.")
        elif self._chromium() and any(it.extra.get("rich") or it.extra.get("multiline") for _, it in part):
            res["hint"] = "서식 편집 영역에 제목·목록·표·굵게가 든 글을 넣을 때는 win_paste_rich를 씁니다(win_type은 글자만)."
        return res

    def t_controls(self) -> dict:
        items = [it for it in self._scan(uia=False) if it.via == "win"]
        wx, wy = self._origin()
        out = []
        for it in items[:G.MAX_CONTROLS]:
            x, y, cw, ch = it.rect
            d: dict = {"n": it.extra["n"], "kind": it.kind, "pos": [x - wx, y - wy, cw, ch]}
            if not it.enabled:
                d["enabled"] = False
            if it.kind in ("custom", "other"):
                d["class"] = it.extra.get("class", "")  # 종류를 모를 때만 클래스 이름이 도움이 된다
            if it.label:
                d["label"] = it.label[:60]
            if it.secret:
                d["secret"] = True
            elif it.name or it.value:
                d["text"] = (it.name or it.value)[:120]
            out.append(d)
        res: dict = {"controls": out, "truncated": len(items) > G.MAX_CONTROLS}
        if res["truncated"]:
            counts: dict[str, int] = {}
            for it in items:
                counts[it.kind] = counts.get(it.kind, 0) + 1
            res["total"], res["counts"] = len(items), counts
            res["hint"] = ("컨트롤이 많아 앞의 %d개만 실었습니다. 전체를 넘겨 보지 말고 win_find(query=라벨이나 단추 글)로 찾으세요."
                           % G.MAX_CONTROLS)
        elif sum(1 for it in items if it.kind in RICH_KINDS) < 3:
            res["hint"] = ("표준 컨트롤이 거의 없는 창입니다(WPF·Qt·웹 화면 등). win_find로 찾으면 접근성 요소까지 이름·라벨로 찾습니다.")
        return res

    # ------------------------------------------------------------ 읽기
    def t_read(self, control=None, target=None) -> dict:
        it = self._item_of(control, target, loose=True)
        if it is None:
            return G._err("bad_args", "control(번호)이나 target(이름)을 주세요.")
        if it.secret:
            return G._err("secret", "비밀번호 칸은 읽지 않습니다.")
        res = self._read_win(it) if it.via == "win" else self._read_uia(it)
        if it.label and "ok" not in res:
            res["label"] = it.label[:60]
        return res

    def _listbox_items(self, h, limit: int = 300) -> list[str]:
        n = w.send(h, LB_GETCOUNT)
        out = []
        for i in range(max(0, min(int(n), limit))):
            ln = w.send(h, LB_GETTEXTLEN, i)
            if ln < 0 or ln > 10000:
                out.append("")
                continue
            buf = ctypes.create_unicode_buffer(ln + 2)
            w.send(h, LB_GETTEXT, i, ctypes.addressof(buf))
            out.append(buf.value)
        return out

    @staticmethod
    def _listbox_selected(h, items: list[str]) -> list[str]:
        """여러 개를 고르는 목록 상자에서 지금 골라진 줄들."""
        return [t for i, t in enumerate(items) if ctypes.c_int32(w.send(h, LB_GETSEL, i) & 0xFFFFFFFF).value > 0]

    def _is_listbox(self, it: Item) -> bool:
        # 창 메시지로 다루는 목록 가운데 목록 보기(ListView)가 아닌 것 = 목록 상자
        return it.via == "win" and it.kind == "list" and "listview" not in G._norm_class(it.extra.get("class", "")).lower()

    def _read_win(self, it: Item) -> dict:
        h = it.h
        if G._is_password(h):
            return G._err("secret", "비밀번호 칸은 읽지 않습니다.")
        kind = it.kind
        res: dict = {"kind": kind}
        if kind in ("checkbox", "radio"):
            res["checked"] = w.send(h, BM_GETCHECK, 0, 0) == 1
            res["text"] = w.caption(h)
        elif kind == "combo":
            res["text"] = w.get_text(h)
            res["selected"] = w.combo_index(h)
            res["items"] = w.combo_items(h)[:60]
        elif self._is_listbox(it):
            items = self._listbox_items(h)
            i = ctypes.c_int32(w.send(h, LB_GETCURSEL) & 0xFFFFFFFF).value
            res["items"], res["selected"] = items[:60], i
            res["text"] = items[i] if 0 <= i < len(items) else ""
            if w.style(h) & LBS_MULTI:
                res["selection"] = self._listbox_selected(h, items)
                res["text"] = ", ".join(res["selection"])
        elif kind in ("list", "tree", "tab", "table"):
            st = self.uia.state(self.uia.from_handle(h))
            res["selection"] = st.get("selection", [])
            res["text"] = ", ".join(res["selection"])
            res["hint"] = "줄과 칸으로 읽으려면 win_table을 쓰세요."
        else:
            text = w.get_text(h)
            res["text"] = text[:G.EDIT_MAX]
            if len(text) > G.EDIT_MAX:
                res["truncated"], res["total_chars"] = True, len(text)
        return res

    def _read_uia(self, it: Item) -> dict:
        try:
            st = self.uia.state(it.elem)
        except Exception as e:  # noqa: BLE001
            return G._err("not_found", "요소를 읽지 못했습니다(사라졌을 수 있음): %s. win_find로 다시 찾으세요." % type(e).__name__)
        if st.get("secret"):
            return G._err("secret", "비밀번호 칸은 읽지 않습니다.")
        res: dict = {"kind": it.kind, "via": "uia"}
        if st.get("name"):
            res["name"] = st["name"][:200]
        if "value" in st:
            res["text"] = st["value"][:G.EDIT_MAX]
            if len(st["value"]) > G.EDIT_MAX:
                res["truncated"], res["total_chars"] = True, len(st["value"])
        for k in ("checked", "selected", "selection"):
            if k in st:
                res[k] = st[k]
        if "text" not in res and "selection" in st:
            res["text"] = ", ".join(st["selection"])
        if not st.get("enabled", True):
            res["enabled"] = False
        return res

    # ------------------------------------------------------------ 넣기
    def _focused_target(self):
        """대상을 주지 않은 넣기: (창 핸들, 접근성 항목, 설명). 어디에 들어갈지 알 수 없으면 거절한다(엉뚱한 곳에 넣지 않으려고)."""
        refuse = G._Bad(G._err("secret", "비밀번호 칸입니다. 넣지 않았습니다. 사용자가 직접 입력해야 합니다."))
        if self.last_point and self._last_point_win == self.cur:
            h, _, _ = self._point_target(*self.last_point)
            if self._secret_at(*self.last_point, h):
                raise refuse
            if not self._chromium():
                return h, None, {"by": "last_click", "class": w.class_name(h)}
            # 크롬 엔진 화면: 창 메시지로 보낸 글자는 창이 맨 앞이고 그 칸에 커서가 있을 때만 들어간다(실측). 누른 자리의 요소로 넣는다
            sx, sy = self.last_point
            under = [it for it in self._scan(uia=True) if it.via == "uia" and it.kind in TYPE_KINDS and not it.secret
                     and it.rect[0] <= sx < it.rect[0] + it.rect[2] and it.rect[1] <= sy < it.rect[1] + it.rect[3]]
            under = [it for it in under if it.kind != "document"] or []
            if under:
                best = min(under, key=lambda it: it.rect[2] * it.rect[3])
                return 0, best, dict(self._b(best), by="last_click")
        f = 0
        try:
            f = w.focused_in(self.cur)
        except Exception:  # noqa: BLE001
            f = 0
        if f and (f == self.cur or w.root_of(f) == w.root_of(self.cur)) and f != self.cur and not w.class_name(f).startswith("Chrome_"):
            info = {"by": "focus", "class": w.class_name(f)}
            hit = next((it for it in self._scan(uia=False) if it.h == f or it.extra.get("edit") == f), None)
            if hit is None or hit.kind in TYPE_KINDS or hit.kind in ("custom", "other"):
                if hit is not None:
                    info.update(self._b(hit))
                return f, None, info
            # 지금 골라진 것이 단추·목록이면 글을 받는 곳이 아니다
        fields = [it for it in self._scan(uia=True) if it.via == "uia" and (it.kind in TYPE_KINDS or it.secret)]
        if any(it.secret and it.extra.get("focused") for it in fields):
            raise refuse
        inputs = [it for it in fields if not it.secret]
        for it in inputs:
            if it.extra.get("focused"):
                return 0, it, {"by": "focus"}
        if not any(it.kind in TYPE_KINDS for it in self._items.values() if it.extra.get("win") == self.cur and it.via == "win"):
            if len(inputs) == len(fields) and (not inputs or (len(inputs) == 1 and inputs[0].kind == "document")):
                # 글 받을 곳이 창 자신뿐이거나 문서 하나뿐인 프로그램(터미널·편집기): 그 창에 보낸다
                return (f if f and w.root_of(f) == w.root_of(self.cur) else self.cur), None, {
                    "by": "window", "class": w.class_name(self.cur)}
        extra = {}
        if self._chromium():  # 단축키로 연 입력 상자(VS Code의 줄 이동 등)는 접근성에 칸으로 나오지 않는다
            extra["hint"] = ("이 창(크롬 엔진)은 단축키로 연 입력 상자를 접근성 칸으로 알려 주지 않습니다. 설정에서 실제 입력이 허용돼 있으면 "
                             "win_type(text, real=true)으로 한 번에 넣고, 아니면 win_find_text·win_click으로 넣을 자리를 정한 뒤 win_type으로 넣어 "
                             "화면으로 확인하세요. 한 글자씩 win_key로 보내지 마세요(호출이 늘고 입력 상자가 닫혔으면 문서에 들어갑니다).")
        raise G._Bad(G._err("no_target", "어느 칸에 넣을지 알 수 없어 넣지 않았습니다. target(칸 이름이나 라벨)이나 control(번호)을 주세요. "
                                         "번호 없는 화면(자체 그림)이면 넣을 자리를 win_click으로 먼저 누른 뒤 다시 하세요.", **extra))

    def _own_window(self, e) -> int:
        """요소가 들어 있는 창(자식 창일 수 있음). 우리가 다뤄도 되는 창이 아니면 0."""
        h = self.uia.window_of(e)
        root = w.root_of(h) if h else 0
        return h if root and (root == w.root_of(self.cur) or self.permitted(root)) else 0

    def _secret_at(self, sx: int, sy: int, h: int) -> bool:
        """그 자리가 비밀번호 칸인가. 창 하나짜리 프로그램(WPF·Qt·웹)은 접근성으로 본다."""
        if G._is_password(h):
            return True
        if h and h != self.cur and G._kind(w.class_name(h), h) == "edit":
            return False
        d = self._hit(sx, sy, h)
        return bool(d and d.get("secret"))

    def _secret_target(self, h: int) -> bool:
        """글자·키를 받을 곳이 비밀번호 칸인가(창 메시지 칸은 그 칸을, 그 밖은 직전에 누른 자리를 본다)."""
        if G._is_password(h):
            return True
        if h and h != self.cur and G._kind(w.class_name(h), h) == "edit":
            return False
        if self.last_point and self._last_point_win == self.cur and self._secret_at(*self.last_point, h):
            return True
        return self.uia.focused_secret(self.pid)

    def _type_uia(self, it: Item, text: str, replace, real: bool, paste: bool, newline: str, approval,
                  explicit: bool = True) -> dict:
        """접근성 항목에 넣기. 통로는 접근성 값 쓰기 → (허용됐을 때만) 실제 입력(5차 G10). 창 손잡이가 있는 컨트롤은 _scan_uia가 이미
        창 메시지 항목으로 합쳐 두므로, 접근성 항목에는 창 메시지 통로가 없다."""
        if it.secret:
            return G._err("secret", "비밀번호 칸에는 입력하지 않습니다. 사용자가 직접 입력해야 합니다.")
        if it.kind == "combo" and "value" not in it.extra.get("has", ()):
            return G._err("wrong_kind", "글을 치는 콤보가 아니라 고르는 콤보입니다. win_select(item=...)를 쓰세요.", target=self._b(it))
        if real:
            self._require_real()
        gate = self._session_gate(approval)
        if gate:
            return gate
        e = it.elem
        ctl = self._ctl_name(it=it)
        res: dict = {"typed": len(text), "target": self._b(it), "ctl": ctl}
        want, before = None, None
        try:
            e = self.uia.value_owner(e)
            st = self.uia.state(e)
            if st.get("secret"):
                return G._err("secret", "비밀번호 칸에는 입력하지 않습니다. 사용자가 직접 입력해야 합니다.")
            before = G._lines(st["value"]) if "value" in st else None
        except Exception:  # noqa: BLE001 - 아래에서 다시 시도하며 알린다
            pass
        rich = self._rich(it, e)
        if replace is None:  # 정해 준 한 줄 칸에 '넣는다' = 값을 바꾼다. 문서·여러 줄 칸(높이나 줄바꿈으로 본다)에는 이어 넣는다
            replace = (explicit and it.kind != "document" and it.rect[3] < ONE_LINE_MAX and "\n" not in (before or "")
                       and rich is False)
        if rich and not real:
            # 서식 편집 영역에 값 쓰기를 하면 서식 없는 글로 통째로 바뀌고 프로그램은 바뀐 줄 모른다(실측): 실제 입력으로만 넣는다
            if not self.allow_real:
                return G._err("needs_foreground", "서식 편집 영역입니다. 서식을 지키고 프로그램이 알아채게 하려면 실제 키보드 입력이 필요합니다.",
                              setting="allow_real_input", retry_real=True, target=self._b(it), ctl=ctl)
            real = True
        order, known = (["real"], set()) if real else self._ladder("type", ctl, ["uia", "real"])
        tried: list[str] = []
        wins0 = self._wins_now() if order[0] != "real" else set()
        for way in order:
            if way == "real":
                break
            want = text if replace else (before or "") + text
            try:
                got = self.uia.set_value(e, want.replace("\n", "\r\n") if "\n" in want else want)
            except Exception as ex:  # noqa: BLE001
                got, res["uia_error"] = None, "%s" % type(ex).__name__
            if got is not None and rich is not True and it.extra.get("chrome") and text and self.uia.has_inner(e):
                # 비어 있어 입력칸인지 몰랐는데 넣고 보니 서식 편집 영역이다: 프로그램이 알아채지 못한 글을 지우고 실제 입력으로 다시 넣는다
                it.extra["rich"] = rich = True
                try:
                    self.uia.set_value(e, "")
                except Exception:  # noqa: BLE001
                    pass
                if not self.allow_real:
                    return G._err("needs_foreground", "서식 편집 영역입니다. 프로그램이 알아채게 하려면 실제 키보드 입력이 필요합니다.",
                                  setting="allow_real_input", retry_real=True, target=self._b(it), ctl=ctl)
                break
            if got is not None:
                got = G._lines(got)
                if got != want and before is not None and got == before:
                    got = self._settle_uia(e, before)  # 늦게 반영하는 프로그램: 아무것도 안 들어갔다고 보기 전에 조금 더 본다
                out = "ok" if got == want else "unchanged" if before is not None and got == before else "partial"
            else:
                out = "failed"
                if before is not None:  # 쓰다가 오류(시간 초과 등): 늦게라도 바뀌었으면 다른 통로로 다시 넣지 않는다(검토 10)
                    now = self._settle_uia(e, before)
                    if now != before:
                        got, out = now, "ok" if now == want else "partial"
            note = ""
            if (out == "unchanged" and "uia" not in known and self._real_auto()) or (out == "failed" and self.allow_real):
                if not self._blocked_since(wins0):
                    tried.append("uia:" + out)
                    continue  # 실제 입력으로(설정이 켜져 있거나, 값 쓰기를 못 하는 칸이라 예전처럼 허용된 실제 입력으로)
                out, note = "window", WINDOW_NOTE
            tried.append("uia:" + out)
            if out == "failed":
                continue  # 값 쓰기를 못 하는 칸: 아래에서 예전처럼 실제 입력이 필요하다고 알린다
            if out == "window":
                got = self._settle_uia(e, before) if before is not None else got
            if got is None:
                res.update(via="uia", verified=None)
            else:
                res.update(via="uia", value=got[:G.EDIT_MAX], verified=out == "ok")
                self._note_previous(res, before, bool(replace))
            if out == "ok":
                self._worked.setdefault(("type", ctl), set()).add("uia")
            elif res.get("verified") is False:
                res["warning"] = "넣은 뒤 읽은 값이 기대와 다릅니다(프로그램이 값을 고쳤을 수 있음). 값을 보고 판단하세요."
            if out == "unchanged":
                note = KNOWN_NOTE if "uia" in known else UNCHANGED_UIA_NOTE
            if note:
                res["channel_note"] = note
            if out == "window" and wins0 is not None:
                self._after_click(wins0, res)
            return put_tried(res, tried)
        if not self.allow_real:
            return G._err("needs_foreground", "이 칸은 접근성으로 값을 쓸 수 없습니다. 실제 키보드 입력이 필요합니다.", setting="allow_real_input",
                          retry_real=True, target=self._b(it), ctl=ctl, **({"tried": tried} if tried else {}))
        if rich:  # 가운데를 누르면 글 한가운데에 커서가 놓인다: 요소에 커서를 두고 끝으로 보낸다(바꿀 때는 아래에서 전체 선택)
            with self._real_input():
                if not self.uia.focus(e):
                    raise G._Bad(G._err("failed", "편집 영역에 커서를 두지 못했습니다. win_click으로 그 자리를 누른 뒤 대상 없이 다시 하세요.",
                                        target=self._b(it)))
                self._refuse_secret_focus()
                if not replace:
                    w.chord(w.VK_CONTROL, w.VK_END)
                    w.hands_down()
                time.sleep(0.1)
        else:
            x, y, cw, ch = self._live_rect(it)
            self._real_click_at(x + cw // 2, y + ch // 2, False)
        saved = None
        if paste and self.allow_paste and ("\n" in text or len(text) >= G.PASTE_MIN) and not self._paste_blocked_here():
            saved = w.clipboard_snapshot()
        self._real_type(0, text, bool(replace), saved, newline)
        time.sleep(0.3)
        res.update(via="real", real=True)
        try:
            st = self.uia.state(e)
        except Exception:  # noqa: BLE001
            st = {}
        if "value" in st:
            got = G._lines(st["value"])
            res["value"] = got[:G.EDIT_MAX]
            res["verified"] = got == text if replace else self._added(before, got, text)
            self._note_previous(res, before, bool(replace))
            tried.append("real:" + ("ok" if res["verified"] else "unchanged" if got == before else "partial"))
            if res["verified"]:
                self._worked.setdefault(("type", ctl), set()).add("real")
        else:
            res["verified"] = None
            res["hint"] = "넣은 값을 읽을 수 없는 칸입니다. win_screenshot으로 확인하세요."
            tried.append("real:unreadable")
        return put_tried(res, tried)

    def _settle_uia(self, e, before: str) -> str:
        """값 쓰기 뒤 값이 그대로면 잠깐 더 읽어 본다(늦게 반영하는 프로그램). 끝내 그대로면 before."""
        got = before
        for _ in range(3):
            time.sleep(0.15)
            try:
                st = self.uia.state(e)
            except Exception:  # noqa: BLE001
                return got
            if "value" in st:
                got = G._lines(st["value"])
                if got != before:
                    return got
        return got

    # ------------------------------------------------------------ 누르기
    def _hit(self, sx: int, sy: int, h: int) -> dict | None:
        """좌표로 누를 때 그 자리에 실제로 무엇이 있는지(종류·이름). 모르면 None."""
        if h and h != self.cur:
            kind = G._kind(w.class_name(h), h)
            if kind not in ("custom", "other"):
                d = {"kind": kind}
                name = G._caption_of(h) if kind in ("button", "checkbox", "radio", "label", "tab") else ""
                if name:
                    d["name"] = name[:60]
                return d
        d = self.uia.at_point(*self._to_physical(sx, sy))
        if d and d["pid"] == self.pid and w.root_of(self.uia.window_of(d["elem"]) or 0) == w.root_of(self.cur):
            # 같은 프로그램의 다른 창(대화 상자 뒤의 본 창 등)이 그 점을 덮고 있으면 그 창의 것이지 우리가 보는 것이 아니다
            out = {"kind": d["kind"], "via": "uia", "_elem": d["elem"], "secret": d["secret"]}
            if d["name"] and not d["secret"]:
                out["name"] = d["name"][:60]
            return out
        # 다른 창에 가려져 있으면 화면의 점으로는 알 수 없다: 우리가 훑은 요소 가운데 그 점을 품은 가장 작은 것
        best, area = None, 0
        over = [it for it in self._scan(uia=True) if it.via == "uia" and not it.extra.get("offscreen") and it.rect[2] > 0 and it.rect[3] > 0
                and it.rect[0] <= sx < it.rect[0] + it.rect[2] and it.rect[1] <= sy < it.rect[1] + it.rect[3]]
        for it in [c for c in over if c.kind in DANGER_HIT_KINDS] or over:  # 누를 수 있는 것을 먼저(단추 안의 글보다 단추)
            if best is None or it.rect[2] * it.rect[3] < area:
                best, area = it, it.rect[2] * it.rect[3]
        if best is None:
            return None
        out = {"kind": best.kind, "via": "uia", "_elem": best.elem, "secret": best.secret}
        if best.name and not best.secret:
            out["name"] = best.name[:60]
        return out

    def _after_click(self, before: set, res: dict) -> dict:
        new = [h2 for h2 in self._raw_windows() if h2 not in before]
        if any(not w.caption(h2) for h2 in new):  # 펼친 목록처럼 곧 사라지는 이름 없는 창
            time.sleep(0.25)
            new = [h2 for h2 in new if w.caption(h2) or (w.IsWindow(h2) and w.IsWindowVisible(h2))]
        self._adopt(new)
        new = [h2 for h2 in new if self.permitted(h2)]
        if new:
            self.t_windows()
            res["new_windows"] = [{"n": n, "title": w.caption(h2)} for n, h2 in self.wins.items() if h2 in new]
            res["hint"] = "새 창이 열렸습니다. win_use_window로 바꿔서 조작하세요."
            menu = self._popup_menu_names(new)
            if menu:
                res["menu"] = menu
                res["hint"] = "메뉴가 열렸습니다. win_menu(path=항목 이름)로 고르세요."
        return res

    def _press(self, e) -> tuple[bool, str]:
        """접근성으로 누른다. → (눌렸는가, 확실하지 않은 까닭). 까닭이 있으면 눌렸을 수도 있으니 다른 통로로 다시 누르지 않는다."""
        try:
            return bool(self.uia.press(e)), ""
        except Exception as ex:  # noqa: BLE001
            code = error_code(ex)
            if code == E_NOT_ENABLED:
                raise G._Bad(G._err("disabled", "지금 꺼져 있는(회색) 요소라 누르지 못했습니다.")) from None
            return False, "" if code in E_NOTHING_DONE else type(ex).__name__

    def _unsure_press(self, label: str, why: str, before: set) -> dict:
        """눌렀는데 응답을 받지 못한 경우(누르자마자 대화 상자가 떠서 프로그램이 붙잡힌 때 등)."""
        time.sleep(0.4)
        res = self._after_click(before, {"clicked": label, "via": "uia", "uncertain": why})
        tell = ("눌렀지만 응답을 받지 못했습니다(대화 상자가 떴거나 프로그램이 일하는 중일 수 있음). 결과를 화면에서 확인하고, 확인하기 전에는 "
                "다시 누르지 마세요.")
        res["hint"] = tell + (" " + res["hint"] if res.get("hint") else "")
        return res

    def _click_uia(self, it: Item, label: str, double: bool, real: bool, button: str, approval, asked: str = "") -> dict:
        gate = self._session_gate(approval)
        if gate:
            return gate
        label = label or it.title() or asked
        try:
            if not it.elem.CurrentIsEnabled:
                return G._err("disabled", "'%s'은(는) 지금 꺼져 있어(회색) 누르지 않았습니다." % label, target=self._b(it))
        except Exception:  # noqa: BLE001
            return G._err("not_found", "요소가 사라졌습니다. win_find로 다시 찾으세요.", target=self._b(it))
        has_sub = it.kind == "menuitem" and ("expand" in it.extra.get("has", ()) or self.uia.has_popup(it.elem))  # 누르기 전에(누른 뒤엔 요소가 사라진다)
        item_names = [n for n in (it.name, asked) if n]  # 기준은 AI가 준 label이 아니라 실제 항목 이름(과 부른 이름)
        if it.kind == "menuitem" and not real and not double and button == "left" and item_names:
            stop = self._menu_repeat_stop(item_names[0], item_names[-1])  # win_menu로 방금 실행한 항목을 눌러서 다시 실행하는 것을 막는다(승인 전에 본다)
            if stop:
                return stop
        shown = G._danger_label(label, asked, *self._live_names(it))
        own = self.uia.window_of(it.elem)
        fd = self._fd_of(own)
        if fd and own != fd[1] and (own == fd[2] or double or button == "right"):  # 파일 대화상자의 확정(G19 검토 1)
            need = self._confirm_need(fd, approval, "두 번 누르기" if double else "오른쪽 누르기" if button == "right" else "누르기")
            if need:
                return need
            shown = ""
        if shown:
            action = "win_click:'%s' 클릭" % shown.replace(":", " ")
            need = self._need(approval, action, "'%s'은(는) 되돌릴 수 없는 동작일 수 있어 그때마다 승인이 필요합니다." % shown)
            if need:
                return need
        x, y, cw, ch = self._live_rect(it)
        sx, sy = x + cw // 2, y + ch // 2
        before = set(self._raw_windows())
        via = ""
        ctl = self._ctl_name(it=it)
        tried: list[str] = []
        if real:
            self._real_click_at(sx, sy, double, button)
            via = "real"
        else:
            self._defer_if_user_active()
            if button == "left" and not double and it.kind in ITEM_KINDS:
                via, _, _ = self._choose({"elem": it.elem, "rect": (x, y, cw, ch), "off": bool(it.extra.get("offscreen"))}, None,
                                         it.name, False)
            elif button == "left" and not double and it.kind in PRESS_FIRST and self._ladder("click", ctl, ["uia", "message"])[0][0] == "uia":
                # 접근성 누르기 → 전달 자체가 안 됐을 때만(지원 안 함) 창 메시지 클릭. 눌렸는지 모르면(unsure) 다시 누르지 않는다.
                # 프로그램별 기억이 접근성 누르기를 뒤로 미뤘으면(그 종류에서 한 번도 전달되지 않음) 바로 창 메시지로 누른다(5차 G10)
                done, unsure = self._press(it.elem)
                if unsure:
                    return {**self._unsure_press(label, unsure, before), "target": self._b(it), "ctl": ctl}
                via = "uia" if done else ""
                if not done:
                    tried.append("uia:failed")
            if not via:
                if cw <= 0 or ch <= 0 or it.extra.get("offscreen"):
                    return G._err("not_visible", "화면에 보이지 않는 요소라 누르지 못했습니다. win_scroll로 보이게 한 뒤 다시 하세요.",
                                  target=self._b(it), ctl=ctl, **({"tried": tried} if tried else {}))
                self._post_click(*self._elem_point(it.elem, sx, sy), double, button)
                via = "message"
                if tried:
                    tried.append("message:sent")
        self.last_point, self._last_point_win = (sx, sy), self.cur
        time.sleep(0.4)
        res: dict = {"clicked": label, "via": via, "target": self._b(it), "ctl": ctl}
        put_tried(res, tried)
        if real:
            res["real"] = True
        try:
            st = self.uia.state(it.elem)
            for k in ("checked", "selected"):
                if k in st:
                    res[k] = st[k]
        except Exception:  # noqa: BLE001 - 누른 뒤 요소가 사라짐(창이 닫힘 등)
            pass
        res = self._after_click(before, res)
        if it.kind == "menuitem" and not real and not double and button == "left" and "menu" not in res and item_names and not has_sub:
            self._menu_ran(*item_names)  # 메뉴를 여는 항목('파일' 등)은 실행이 아니니 기록하지 않는다
        return res

    def _post_click(self, h, cx, cy, double: bool, button: str = "left") -> None:
        if button == "left" and not double and h != self.cur and "BUTTON" in w.class_name(h) and w.class_name(h).startswith("WindowsForms"):
            # 윈폼 단추는 놓는 순간 그 화면 점에 자기가 보이는지 확인해, 다른 창에 가려져 있으면 눌림을 버린다(실측 2026-12-16)
            sx, sy, cw, ch = w.rect(h)
            if w.hv(w.WindowFromPoint(w.POINT(sx + cw // 2, sy + ch // 2))) != w.hv(h):
                w.post(h, BM_CLICK, 0, 0)
                return
        if button == "right":
            lp = w.makelparam(cx, cy)
            w.post(h, 0x0200, 0, lp)  # WM_MOUSEMOVE
            w.post(h, 0x0204, 2, lp)  # WM_RBUTTONDOWN
            w.post(h, 0x0205, 0, lp)  # WM_RBUTTONUP
        else:
            w.post_click(h, cx, cy, double=bool(double))

    def _popup_menu_names(self, hwnds) -> list[str]:
        out: list[str] = []
        for h in hwnds:
            try:
                if w.class_name(h) != "#32768" and "DropDown" not in w.class_name(h) and "Popup" not in w.class_name(h):
                    continue
                for d in self.uia.options(self.uia.from_handle(h), kinds=("menuitem",), budget=1.5):
                    out.append(d["name"][:40])
            except Exception:  # noqa: BLE001
                continue
        return out[:30]

    # ------------------------------------------------------------ 고르기
    def t_select(self, control=None, target=None, item=None, checked=None, date=None, approval=None) -> dict:
        it = self._item_of(control, target)
        if it is None:
            return G._err("bad_args", "control(번호)이나 target(이름)을 주세요.")
        gate = self._session_gate(approval)
        if gate:
            return gate
        kind = it.kind
        if control is not None:
            self._same_name(it)
        if item is None and kind in COMMAND_KINDS and (checked is not None or kind in ("listitem", "treeitem", "tabitem", "dataitem")):
            need = self._select_need(it, "", approval)
            if need:
                return need
        self._defer_if_user_active()
        before = set(self._raw_windows())
        try:
            if kind in ("checkbox", "radio") or (checked is not None and item is None and date is None):
                res = self._select_check(it, True if checked is None else bool(checked))
            elif date is not None or kind == "date":
                res = self._select_date(it, date if date is not None else item)
            elif item is None or str(item).strip() == "":
                if kind in ("listitem", "treeitem", "tabitem", "dataitem"):
                    res = self._select_self(it)
                else:
                    return G._err("bad_args", "무엇을 고를지 item(항목 글자)을 주세요. 지금 값과 항목은 win_read로 봅니다.",
                                  target=self._b(it))
            elif kind == "combo" and it.via == "win":
                res = self._select_combo_win(it, str(item))
            elif self._is_listbox(it):
                res = self._select_listbox_win(it, str(item), checked is not False, approval)
            elif kind in ("combo", "list", "tab", "tree", "table", "datagrid", "menuitem", "custom", "other", "spinner"):
                res = self._select_child(it, str(item), approval)
            else:
                return G._err("wrong_kind", "고를 수 있는 종류가 아닙니다(%s). 글을 넣으려면 win_type, 누르려면 win_click을 쓰세요." % kind,
                              target=self._b(it))
        except G._Bad:
            raise
        except w.TargetHung:
            raise
        except Exception as e:  # noqa: BLE001 - 접근성 호출 실패 등
            return G._err("failed", "고르지 못했습니다(%s). win_click으로 직접 눌러 고르는 방법을 쓰세요." % type(e).__name__,
                          target=self._b(it))
        if "ok" not in res:
            res.setdefault("target", self._b(it))
            res.setdefault("ctl", self._ctl_name(it=it))  # 통로 기억(5차 G10)의 컨트롤 종류
            res = self._after_click(before, res)  # 고르자마자 물음 창이 뜨는 프로그램이 있다
        return res

    def _select_need(self, it: Item, name: str, approval):
        """고르는 것이 곧 명령일 수 있는 곳(트리·목록·메뉴 모양)에서 위험한 이름이면 승인을 받는다. 콤보·체크·날짜는 값을 정할 뿐이라 묻지 않는다."""
        if it.kind not in COMMAND_KINDS:
            return None
        shown = G._danger_label(name, *([] if name else [it.label, *self._live_names(it)]))
        if not shown:
            return None
        action = "win_select:'%s' 고르기" % shown.replace(":", " ")
        return self._need(approval, action, "'%s'은(는) 고르는 순간 실행되는 명령일 수 있어 승인이 필요합니다." % shown)

    @staticmethod
    def _match_option(options: list[str], want: str) -> tuple[int, list[int]]:
        """항목 글자에서 want와 같은 자리. (자리, []) 또는 (-1, 후보 자리들). 앞의 코드('001 서울창고')는 떼고도 본다.
        비슷하기만 한 것은 하나뿐이어도 고르지 않고 후보로 돌려준다('완료'를 찾는데 '미완료'를 고르지 않게)."""
        if options.count(want) == 1:
            return options.index(want), []
        q = norm(want)
        if not q:
            return -1, []
        for test in (lambda t: norm(t) == q, lambda t: norm(_CODE_HEAD.sub("", t, count=1)) == q):
            hits = [i for i, t in enumerate(options) if test(t)]
            if hits:
                return (hits[0], []) if len(hits) == 1 else (-1, hits)
        return -1, [i for i, t in enumerate(options) if q in norm(t)]

    def _no_option(self, it: Item, want: str, options: list[str], hits: list[int]):
        if hits:
            return G._err("ambiguous", "'%s'와(과) 글자가 같은 항목을 하나로 정하지 못했습니다(같은 글자가 여럿이거나 비슷한 것만 있음). 아래 후보의 "
                                       "글자 그대로 다시 주세요." % want, candidates=[options[i] for i in hits[:10]], target=self._b(it))
        return G._err("not_found", "'%s' 항목이 없습니다. 있는 항목(items)에서 고르세요." % want, items=options[:40],
                      target=self._b(it))

    def _select_combo_win(self, it: Item, want: str) -> dict:
        """창이 있는 콤보: 창 메시지(CB_SETCURSEL) → 골라지지 않았으면(자리 그대로) 접근성으로 고르기(5차 G10). 꺼진 콤보는 사다리를 타지 않는다."""
        h = it.h
        options = w.combo_items(h)
        i, hits = self._match_option(options, want)
        if i < 0:
            return self._no_option(it, want, options, hits)
        ctl = self._ctl_name(it=it)
        old = w.combo_index(h)
        order, known = self._ladder("select", ctl, ["message", "uia"] if w.IsWindowEnabled(h) and old != i else ["message"])
        tried: list[str] = []
        for n, way in enumerate(order):
            if way == "uia":
                r = self._select_combo_uia(it, options[i])  # 창 목록에서 맞춘 그 항목의 글로 찾는다(AI가 준 말이 아니라)
                if r is not None:
                    sub = r.pop("tried", None) or [r["via"] + (":ok" if r.get("verified") else ":unchanged")]
                    return put_tried({**r, "ctl": ctl}, tried + sub)
                if w.combo_index(h) != old:  # 고르다 오류가 났지만 골라졌다: 다시 고르거나 알림을 또 보내지 않는다(검토 9)
                    tried.append("uia:" + ("ok" if w.combo_index(h) == i else "partial"))
                    return put_tried({"selected": options[i], "via": "uia", "ctl": ctl, "verified": w.combo_index(h) == i,
                                      "value": w.get_text(h)}, tried)
                tried.append("uia:failed")
                continue
            w.send(h, CB_SETCURSEL, i)
            if len(order) > 1:
                if w.combo_index(h) == old:  # 자리가 그대로: 프로그램이 받지 않았다(알림을 보내기 전에 본다)
                    tried.append("message:unchanged")
                    if "message" not in known and n + 1 < len(order):
                        continue
                    break  # 통한 적이 있는 통로인데 그대로이거나 마지막 통로: 알림 없이 끝낸다
                tried.append("message:ok" if w.combo_index(h) == i else "message:partial")
            res: dict = {"selected": options[i], "via": "message", "ctl": ctl}
            self._tell_chosen(h, res, lambda: res.update(verified=w.combo_index(h) == i, value=w.get_text(h)))  # CBN_SELCHANGE
            if res.get("verified"):
                self._worked.setdefault(("select", ctl), set()).add("message")
            return put_tried(res, tried)
        # 두 통로 모두 골라지지 않았다: '골랐다' 알림은 보내지 않는다(바뀌지 않은 선택을 바뀌었다고 알리면 프로그램이 옛 항목으로 다시 일한다)
        return put_tried({"selected": options[i], "via": "message", "ctl": ctl, "verified": False, "value": w.get_text(h),
                          "warning": "골라지지 않았습니다(자리 그대로). win_click으로 펼쳐 직접 고르세요."}, tried)

    def _select_combo_uia(self, it: Item, want: str) -> dict | None:
        """창이 있는 콤보를 접근성으로 고른다. 고르지 못했으면 None(목록을 접근성으로 내놓지 않는 콤보가 많다: 실측 윈폼)."""
        try:
            r = self._select_child(it, want)
        except (G._Bad, w.TargetHung):
            raise
        except Exception:  # noqa: BLE001
            return None
        return r if r.get("ok", True) and r.get("via") else None

    def _tell_chosen(self, h: int, res: dict, check) -> dict:
        """'골랐다'(SELCHANGE)를 주인 창에 알리고 다시 읽는다. 프로그램이 그 자리에서 조회하거나 물음 창을 띄우면 답이 늦다: 이미 골라진 것이니
        실패가 아니라 busy로 알린다(실패로 알리면 같은 것을 다시 고르게 된다)."""
        parent, cid = w.hv(w.GetParent(h)), w.GetDlgCtrlID(h)
        try:
            w.send(parent, WM_COMMAND, (1 << 16) | (cid & 0xFFFF), h, NOTIFY_MS)
            time.sleep(0.15)
            check()
        except w.TargetHung:
            res["busy"] = True
            res["hint"] = "골랐고 프로그램이 일하는 중입니다(조회 중이거나 물음 창이 떴을 수 있음). win_wait로 기다리고, 다시 고르지 마세요."
        return res

    def _select_listbox_win(self, it: Item, want: str, on: bool = True, approval=None) -> dict:
        h = it.h
        options = self._listbox_items(h, LIST_MAX)
        i, hits = self._match_option(options, want)
        if i < 0:
            return self._no_option(it, want, options, hits)
        need = self._select_need(it, options[i], approval)
        if need:
            return need
        multi = bool(w.style(h) & LBS_MULTI)
        if not on and not multi:
            return G._err("bad_args", "하나만 고르는 목록이라 선택을 풀 수 없습니다. 다른 항목을 고르세요.", target=self._b(it))
        if multi:  # 이미 골라진 다른 줄은 그대로 두고 이 줄만 바꾼다
            w.send(h, LB_SETSEL, 1 if on else 0, i)
        else:
            w.send(h, LB_SETCURSEL, i)
        res: dict = {"selected" if on else "unselected": options[i], "via": "message"}

        def check():
            if multi:
                now = self._listbox_selected(h, options)
                res.update(verified=(ctypes.c_int32(w.send(h, LB_GETSEL, i) & 0xFFFFFFFF).value > 0) == on, selection=now[:40])
                if len(now) > 1:
                    res["hint"] = "여러 개를 고르는 목록입니다. 지금 골라진 것 모두는 selection이고, 풀려면 같은 item에 checked=false를 주세요."
            else:
                res["verified"] = ctypes.c_int32(w.send(h, LB_GETCURSEL) & 0xFFFFFFFF).value == i

        return self._tell_chosen(h, res, check)

    def _elem(self, it: Item):
        return it.elem if it.elem is not None else self.uia.from_handle(it.h)

    def _is_qt(self) -> bool:
        if getattr(self, "_fw", (0, ""))[0] != self.cur:
            self._fw = (self.cur, self.uia.framework(self.cur) or "")
        return self._fw[1] == "Qt" or w.class_name(self.cur).startswith("Qt")

    def _chosen(self, owner, opt: dict, name: str) -> bool:
        """골라졌는가: 주인(콤보·목록)의 지금 값으로 본다. 주인이 값을 알려 주지 않으면 그 항목의 선택 상태로 본다."""
        st: dict = {}
        if owner is not None:
            try:
                st = self.uia.state(owner)
            except Exception:  # noqa: BLE001
                st = {}
        if st.get("value"):
            return norm(st["value"]) == norm(name)
        if "selection" in st and st["selection"]:
            return name in st["selection"]
        try:
            return bool(self.uia.state(opt["elem"]).get("selected"))
        except Exception:  # noqa: BLE001 - 고른 뒤 목록이 닫혀 항목이 사라짐
            return False

    def _elem_point(self, e, sx: int, sy: int) -> tuple[int, int, int]:
        """요소의 화면 자리 → (클릭을 받을 창, 그 창 안 좌표). 요소가 들어 있는 창을 먼저 정하고 그 안에서만 찾는다: 같은 자리에
        같은 프로그램의 다른 창(대화 상자 뒤의 본 창)이 있어도 그쪽을 누르지 않는다."""
        own = self._own_window(e)
        if not own:
            return self._point_target(sx, sy)
        h, cx, cy = self._point_target(sx, sy, w.root_of(own))
        if h != own and own != w.root_of(own) and not w.is_inside(h, own):
            return (own, *self._client_point(own, sx, sy))
        return h, cx, cy

    def _msg_click_elem(self, opt: dict) -> bool:
        """요소의 한가운데를 창 메시지로 누른다(사용자가 누른 것과 같은 길). 보이지 않거나 사라졌으면 누르지 않고 False."""
        e = opt["elem"]
        if opt.get("off"):
            self.uia.scroll_into_view(e)
            time.sleep(0.15)
        try:
            r = e.CurrentBoundingRectangle
            x, y, cw, ch = self._logical((r.left, r.top, r.right - r.left, r.bottom - r.top))
            if e.CurrentIsOffscreen:
                return False
        except Exception:  # noqa: BLE001 - 요소가 사라짐: 옛 자리에는 이제 다른 것이 있을 수 있다
            return False
        if cw <= 0 or ch <= 0:
            return False
        w.post_click(*self._elem_point(e, x + cw // 2, y + ch // 2))
        return True

    def _choose(self, opt: dict, owner, name: str, in_popup: bool, ctl: str = "") -> tuple[str, bool, list[str]]:
        """항목 하나를 고른다. 통로를 차례로 쓰고 그때마다 골라졌는지 확인한다. → (쓴 통로, 확인됨, 시도한 통로).

        Qt는 접근성의 '선택'이 화면의 선택만 바꾸고 프로그램이 보는 '지금 줄'은 그대로 두므로(실측) 사용자가 누르는 길(창 메시지 클릭)을 먼저 쓴다.
        콤보의 펼친 목록은 접근성 선택 → 옛 접근성의 기본 동작 → 클릭 순서다. ctl을 주면 펼친 목록이 아닐 때 프로그램별 기억(5차 G10)으로
        두 통로의 순서를 바꾼다(순서만).
        """
        if in_popup:
            order = ["pattern", "default", "click"]
        elif self._is_qt():
            order = ["click", "pattern"]
        else:
            order = ["pattern", "click"]
        if ctl and not in_popup:
            lad, _ = self._ladder("select", ctl, [VIA[c] for c in order])  # 통한 적이 있는 통로만 앞으로 온다
            order = [{"uia": "pattern", "message": "click"}[c] for c in lad]
        last, tried = "", []
        snap0, wins0 = self._sel_snap(owner, opt), self._wins_now()
        for ch in order:
            try:
                if ch == "pattern":
                    done = self.uia.select_item(opt["elem"]) is not None
                elif ch == "default":
                    done = self.uia.default_action(opt["elem"])
                else:
                    done = self._msg_click_elem(opt)
            except Exception:  # noqa: BLE001 - 이 통로는 안 됨: 다음 통로로
                done = False
            if not done:
                tried.append(VIA[ch] + ":failed")
                continue
            last = VIA[ch]
            time.sleep(0.25)
            if self._chosen(owner, opt, name):
                tried.append(last + ":ok")
                return last, True, tried
            if self._sel_snap(owner, opt) != snap0:  # 다른 항목이 골라졌다(스크롤·다시 배치): 다시 고르지 않는다(검토 7)
                tried.append(last + ":other")
                return last, False, tried
            if self._blocked_since(wins0):  # 고른 뒤 창이 떴다: 다른 통로로 다시 고르지 않는다
                tried.append(last + ":window")
                return last, False, tried
            tried.append(last + ":unchanged")
        return last, False, tried

    def _sel_snap(self, owner, opt: dict) -> tuple:
        """지금 골라진 것(다른 통로로 다시 고르기 전에 고르기 전과 같은지 보려고): 주인(콤보·목록)의 값과 선택. 주인을 모르면 그 항목의
        부모 목록의 선택. 읽지 못하면 빈 값(같다고 본다: 예전처럼 다음 통로로)."""
        try:
            box = owner if owner is not None else self.uia.parent(opt["elem"])
            st = self.uia.state(box) if box is not None else {}
        except Exception:  # noqa: BLE001
            st = {}
        return st.get("value"), tuple(st.get("selection") or ())

    def _popup_options(self, before: set) -> list[dict]:
        out: list[dict] = []
        for h in self._raw_windows():
            if h in before or not w.IsWindowVisible(h):
                continue
            try:
                out += self.uia.options(self.uia.from_handle(h))
            except Exception:  # noqa: BLE001
                continue
        return out

    def _select_child(self, it: Item, want: str, approval=None) -> dict:
        """그 아래 항목을 이름으로 찾아 고른다(콤보는 펼쳤다가 닫는다). 'A > B'는 트리를 차례로 펼친다."""
        e = self._elem(it)
        ctl = self._ctl_name(it=it)
        parts = [p for p in MENU_SPLIT.split(want.strip()) if p] if it.kind == "tree" else [want]
        combo = it.kind == "combo"
        before = set(self._raw_windows())
        opened = combo and self.uia.expand(e, True)
        if opened:
            time.sleep(0.3)
        via, ok, name = "", False, want
        try:
            cur = e
            for depth, part in enumerate(parts):
                opts = self.uia.options(cur)
                if not opts and combo:
                    opts = self._popup_options(before)  # 목록이 다른 창으로 뜨는 콤보
                names = [d["name"] for d in opts]
                i, hits = self._match_option(names, part)
                if i < 0:
                    return self._no_option(it, part, names, hits)
                opt, name = opts[i], names[i]
                if depth < len(parts) - 1:
                    self.uia.expand(opt["elem"], True)
                    time.sleep(0.2)
                    cur = opt["elem"]
            need = self._select_need(it, name, approval)
            if need:
                return need
            via, ok, tried = self._choose(opt, e, name, combo, ctl)
        finally:
            if opened:
                self.uia.expand(e, False)
        if not via:
            return G._err("failed", "'%s' 항목을 찾았지만 고르는 통로가 모두 안 됐습니다. win_click으로 직접 눌러 보세요." % name,
                          target=self._b(it), ctl=ctl, tried=tried)
        res: dict = put_tried({"selected": name, "via": via, "verified": ok, "ctl": ctl}, tried)
        try:
            st = self.uia.state(e)
            if st.get("value"):
                res["value"] = st["value"][:200]
            elif st.get("selection"):
                res["value"] = ", ".join(st["selection"])
        except Exception:  # noqa: BLE001
            pass
        if not ok:
            res["warning"] = "골랐지만 프로그램의 값이 바뀐 것을 확인하지 못했습니다. win_read로 지금 값을 확인하세요."
        return res

    def _select_self(self, it: Item) -> dict:
        x, y, cw, ch = self._live_rect(it)
        ctl = self._ctl_name(it=it)
        via, ok, tried = self._choose({"elem": self._elem(it), "rect": (x, y, cw, ch), "off": bool(it.extra.get("offscreen"))}, None,
                                      it.name, False, ctl)
        if not via:
            return G._err("wrong_kind", "선택할 수 없는 항목입니다. win_click으로 누르세요.", target=self._b(it))
        return put_tried({"selected": it.title(), "via": via, "verified": ok, "ctl": ctl}, tried)

    def _select_check(self, it: Item, on: bool) -> dict:
        if it.via == "win" and it.kind in ("checkbox", "radio"):
            h = it.h
            now = w.send(h, BM_GETCHECK, 0, 0) == 1
            if now != on:
                if it.kind == "radio" and not on:
                    return G._err("bad_args", "라디오 단추는 끌 수 없습니다. 같은 묶음의 다른 것을 고르세요.", target=self._b(it))
                _, _, _, ch = w.rect(h)

                def there():
                    return (w.send(h, BM_GETCHECK, 0, 0) == 1) == on

                w.post_click(h, 8, max(2, ch // 2))  # 사용자가 누른 것과 같은 길: 프로그램이 '눌렸다'를 안다
                try:
                    # 넉넉히 기다린 뒤에만 다른 길로 다시 누른다(늦게 바뀌는 것을 두 번 누르면 도로 풀린다)
                    if not w.wait(there, 1.5, 0.1):
                        w.post(h, BM_CLICK, 0, 0)
                        w.wait(there, 1.0, 0.1)
                except w.TargetHung:
                    return {"checked": on, "via": "message", "verified": None, "busy": True,
                            "hint": "눌렀고 프로그램이 일하는 중입니다. win_wait로 기다린 뒤 win_read로 확인하고, 다시 누르지 마세요."}
            got = w.send(h, BM_GETCHECK, 0, 0) == 1
            return {"checked": got, "via": "message", "verified": got == on, "changed": now != got}
        e = self._elem(it)
        if it.kind == "radio":
            if not on:
                return G._err("bad_args", "라디오 단추는 끌 수 없습니다. 같은 묶음의 다른 것을 고르세요.", target=self._b(it))
            ok = self.uia.select_item(e)
            if ok is None:
                ok = bool(self.uia.press(e))
            return {"checked": bool(ok), "via": "uia", "verified": bool(ok)}
        got = self.uia.toggle_to(e, on)
        if got is None:
            return G._err("wrong_kind", "체크할 수 있는 종류가 아닙니다.", target=self._b(it))
        return {"checked": got, "via": "uia", "verified": got == on}

    @staticmethod
    def _parse_date(value) -> dt.date:
        s = str(value or "").strip().replace(".", "-").replace("/", "-")
        s = re.sub(r"\s*(년|월)\s*", "-", s).replace("일", "").strip("- ")
        if len(s) == 8 and s.isdigit():
            s = "%s-%s-%s" % (s[:4], s[4:6], s[6:])
        try:
            y, m, d = (int(p) for p in s.split("-"))
            return dt.date(y, m, d)
        except (ValueError, TypeError):
            raise G._Bad(G._err("bad_args", "날짜 형식 오류: %r (예: 2026-12-31)" % (value,))) from None

    @staticmethod
    def _date_fields(text: str) -> list[str] | None:
        """날짜 칸에 보이는 글에서 숫자 칸의 차례(y·m·d). 알 수 없으면 None."""
        toks = re.findall(r"\d+", text or "")
        if len(toks) != 3:
            return None
        if len(toks[0]) == 4:
            return ["y", "m", "d"]
        if len(toks[2]) == 4:
            buf = ctypes.create_unicode_buffer(4)
            ctypes.windll.kernel32.GetLocaleInfoW(0x0400, 0x21, buf, 4)  # LOCALE_IDATE: 0 월-일-연, 1 일-월-연
            return ["d", "m", "y"] if buf.value == "1" else ["m", "d", "y"]
        return None

    @staticmethod
    def _date_shown(text: str, order: list[str]) -> dt.date | None:
        toks = re.findall(r"\d+", text or "")
        if len(toks) != 3:
            return None
        v = dict(zip(order, (int(t) for t in toks)))
        try:
            return dt.date(v["y"], v["m"], v["d"])
        except (ValueError, KeyError):
            return None

    def _select_date(self, it: Item, value) -> dict:
        d = self._parse_date(value)
        iso = d.isoformat()
        if it.via == "win" and it.kind == "date":
            h = it.h
            order = self._date_fields(w.get_text(h))
            if order is None:
                return G._err("unsupported", "이 날짜 칸은 칸 차례를 알 수 없어 창 메시지로 넣지 못합니다. win_click으로 누른 뒤 "
                                             "실제 입력(real=true)으로 넣으세요.", target=self._b(it), value=w.get_text(h))
            _, _, _, ch = w.rect(h)
            w.post_click(h, 6, max(2, ch // 2))  # 첫 칸을 고른다
            time.sleep(0.2)
            part = {"y": "%04d" % d.year, "m": "%02d" % d.month, "d": "%02d" % d.day}
            for i, f in enumerate(order):
                for c in part[f]:
                    w.post(h, WM_CHAR, ord(c), 1)
                time.sleep(0.08)
                if i < len(order) - 1:
                    self._post_key(h, VK_RIGHT, None)
                    time.sleep(0.08)
            self._post_key(h, VK_RIGHT, None)  # 칸을 옮기면 친 값이 확정된다
            time.sleep(0.25)
            shown = w.get_text(h)
            return {"date": iso, "via": "message", "value": shown, "verified": self._date_shown(shown, order) == d}
        e = self.uia.value_owner(self._elem(it))
        try:
            old = self.uia.state(e).get("value", "")
        except Exception:  # noqa: BLE001
            old = ""
        got = self.uia.set_value(e, iso)
        try:
            ok = got is not None and self._parse_date(got) == d
        except G._Bad:
            ok = bool(got) and iso in got
        if got is None or (not ok and got == old):  # 쓰기를 받지 않는 날짜 칸(실측: Qt): 넣은 척하지 않는다
            return G._err("unsupported", "이 날짜 칸은 창 메시지·접근성으로 값을 넣을 수 없습니다(지금 값 %s 그대로). win_click으로 칸을 누른 뒤 "
                                         "win_type(real=true)으로 넣으세요." % (old or "?"), target=self._b(it))
        return {"date": iso, "via": "uia", "value": got, "verified": ok}

    # ------------------------------------------------------------ 표
    def t_table(self, control=None, target=None, offset: int = 0, max_rows: int = 50) -> dict:
        it = self._item_of(control, target, loose=True)
        if it is None:
            cands = [c for c in self._scan(uia=True) if c.kind in ("table", "datagrid")]
            if not cands:
                cands = [c for c in self._items.values() if c.extra.get("win") == self.cur and c.kind in TABLE_KINDS
                         and not self._is_listbox(c)]
            if len(cands) != 1:
                return G._err("ambiguous" if cands else "not_found",
                              "표가 %d개입니다. control(번호)이나 target(이름)으로 정하세요." % len(cands) if cands else
                              "이 창에서 표를 찾지 못했습니다. 자체 그림으로 그린 표면 win_screenshot으로 읽습니다.",
                              candidates=[self._b(c) for c in cands[:8]])
            it = cands[0]
        if self._is_listbox(it):
            items = self._listbox_items(it.h, 2000)
            o, m = max(0, int(offset)), max(1, min(int(max_rows), 200))
            return {"columns": [], "rows": [[t] for t in items[o:o + m]], "total_rows": len(items), "offset": o,
                    "has_more": o + m < len(items), "target": self._b(it)}
        try:
            res = self.uia.grid(self._elem(it), offset, max_rows)
        except Exception as e:  # noqa: BLE001
            return G._err("failed", "표를 읽지 못했습니다(%s). win_uia_text나 win_screenshot으로 읽어 보세요." % type(e).__name__,
                          target=self._b(it))
        res.pop("by", None)
        if not res["rows"] and not res["total_rows"]:
            res["hint"] = "줄이 없습니다(빈 표이거나 접근성으로 줄을 알려 주지 않는 표). 화면에 줄이 보이면 win_screenshot으로 읽으세요."
        res["target"] = self._b(it)
        return res

    # ------------------------------------------------------------ 메뉴
    def _hmenu_level(self, hmenu) -> list[dict]:
        out = []
        for i, (text, sep) in enumerate(w.menu_items(hmenu)):
            if sep or not text.strip():
                continue
            st = w.GetMenuState(hmenu, i, MF_BYPOSITION)
            sub = w.GetSubMenu(hmenu, i)
            out.append({"i": i, "text": text, "name": text.split("\t")[0].strip(), "sub": sub,
                        "enabled": st != 0xFFFFFFFF and not st & (MF_GRAYED | MF_DISABLED),
                        "id": 0 if sub else w.GetMenuItemID(hmenu, i)})
        return out

    def _menu_hmenu(self, hmenu, parts: list[str], list_only: bool, approval) -> dict:
        level, trail = self._hmenu_level(hmenu), []
        for depth, part in enumerate(parts):
            names = [m["name"] for m in level]
            i, hits = self._match_option(names, part)
            if i < 0:
                i, hits = self._match_option([_menu_norm(n) for n in names], _menu_norm(part))
            if i < 0:
                return G._err("ambiguous" if hits else "not_found", "메뉴 '%s'을(를) 찾지 못했습니다. 있는 항목(items)에서 고르세요." % part,
                              items=names[:40], path=" > ".join(trail))
            m = level[i]
            trail.append(m["name"])
            if m["sub"]:
                level = self._hmenu_level(m["sub"])
                continue
            if depth < len(parts) - 1:
                return G._err("not_found", "'%s'은(는) 하위 메뉴가 없습니다." % m["name"], path=" > ".join(trail))
            if list_only:
                return {"path": " > ".join(trail), "items": [], "leaf": True}
            if not m["enabled"]:
                return G._err("disabled", "메뉴 '%s'이(가) 지금은 꺼져 있습니다(회색)." % " > ".join(trail))
            stop = self._menu_repeat_stop(parts[-1], m["name"])  # 승인을 받기 전에 본다(받은 승인을 헛되이 쓰지 않게)
            if stop:
                return stop
            need = self._menu_gate(parts[-1], m["name"], approval)
            if need:
                return need
            w.post(self.cur, WM_COMMAND, m["id"] & 0xFFFF, 0)  # 보내 놓고 기다리지 않는다(대화 상자가 떠도 워커가 멈추지 않게)
            time.sleep(0.4)
            return {"invoked": " > ".join(trail), "via": "message", "executed": "sent"}  # 받았는지는 알 수 없다(보내기만 함)
        return {"path": " > ".join(trail), "items": [m["name"] + ("" if m["enabled"] else " (꺼짐)") + (" >" if m["sub"] else "")
                                                      for m in level]}

    def _menu_gate(self, asked: str, actual: str, approval):
        gate = self._session_gate(approval)
        if gate:
            return gate
        shown = G._danger_label(asked, actual.split("\t")[0])
        if shown:
            action = "win_menu:'%s' 메뉴 실행" % shown.replace(":", " ")
            return self._need(approval, action, "'%s'은(는) 되돌릴 수 없는 동작일 수 있어 그때마다 승인이 필요합니다." % shown)
        return None

    def _menu_roots(self) -> list[dict]:
        """접근성으로 본 메뉴의 맨 위 항목들: 열려 있는 팝업 메뉴가 있으면 그것을 먼저, 없으면 메뉴 줄."""
        roots: list[dict] = []
        for h in self._raw_windows():
            if h != self.cur and self.permitted(h) and w.IsWindowVisible(h) and (
                    w.class_name(h) == "#32768" or "DropDown" in w.class_name(h)):
                roots += self.uia.options(self.uia.from_handle(h), kinds=("menuitem",), budget=1.5, depth=3)
        if roots:
            return roots
        raws, _ = self.uia.scan(self.cur, budget=3.0, max_nodes=1500, depth=6,
                                leaf_hwnds={it.h for it in self._scan_win() if it.kind in LEAF_KINDS})
        bars = [d for d in raws if d["kind"] in ("menubar", "menu")]
        out: list[dict] = []
        for bar in bars:
            out += [d for d in self.uia.options(bar["elem"], kinds=("menuitem",), budget=1.5, depth=1)]
        return out

    def _menu_children(self, parent: dict, before: set) -> list[dict]:
        """펼친 메뉴 항목의 아래 항목들: 요소 아래 → 새로 뜬 팝업 창 순서로 찾는다."""
        end = time.time() + 1.5
        while True:
            kids = [d for d in self.uia.options(parent["elem"], kinds=("menuitem",), budget=1.0, depth=3) if d["name"]]
            if kids:
                return kids
            for h in self._raw_windows():
                if h in before or not w.IsWindowVisible(h):
                    continue
                try:
                    kids = self.uia.options(self.uia.from_handle(h), kinds=("menuitem",), budget=1.0, depth=4)
                except Exception:  # noqa: BLE001
                    kids = []
                if kids:
                    return kids
            if time.time() > end:
                return []
            time.sleep(0.15)

    def _menu_uia(self, parts: list[str], list_only: bool, approval) -> dict:
        level = self._menu_roots()
        if not level:
            return G._err("not_found", "이 창에서 메뉴를 찾지 못했습니다. 단추·리본이면 win_find로 찾아 win_click으로 누르세요.")
        if not parts:
            return {"path": "", "items": [d["name"] for d in level][:60]}
        gate = self._session_gate(approval)
        if gate:
            return gate
        before = set(self._raw_windows())
        opened: list = []
        trail: list[str] = []
        try:
            for depth, part in enumerate(parts):
                names = [d["name"] for d in level]
                i, hits = self._match_option([_menu_norm(n) for n in names], _menu_norm(part))
                if i < 0:
                    return G._err("ambiguous" if hits else "not_found", "메뉴 '%s'을(를) 찾지 못했습니다. 있는 항목(items)에서 고르세요." % part,
                                  items=names[:40], path=" > ".join(trail))
                d = level[i]
                trail.append(d["name"])
                last = depth == len(parts) - 1
                has_sub = "expand" in d["has"] or self.uia.has_popup(d["elem"])  # 하위 메뉴가 있는 항목은 누르지 않고 아래 목록을 보여 준다(실행이 아님)
                if last and not list_only and not has_sub:
                    if not d["enabled"]:
                        return G._err("disabled", "메뉴 '%s'이(가) 지금은 꺼져 있습니다." % " > ".join(trail))
                    stop = self._menu_repeat_stop(part, d["name"])  # 승인을 받기 전에 본다(받은 승인을 헛되이 쓰지 않게)
                    if stop:
                        return stop
                    need = self._menu_gate(part, d["name"], approval)
                    if need:
                        return need
                    opened_now = opened[:]
                    opened.clear()  # 실행하면 메뉴가 스스로 닫힌다
                    self.__dict__["_menu_ours"] = set(self._menu_popups(before))  # 우리가 펼쳐 둔 메뉴 창(실행 뒤 이것만 정리한다)
                    try:
                        done = self.uia.press(d["elem"])
                    except Exception as e:  # noqa: BLE001 - 대화 상자가 떠서 응답이 늦는 경우 등: 실행은 시작됐을 수 있다
                        time.sleep(0.3)
                        return {"invoked": " > ".join(trail), "via": "uia", "uncertain": type(e).__name__, "executed": "unknown",
                                "hint": "실행을 보냈지만 응답을 받지 못했습니다(대화 상자가 떴을 수 있음). win_windows나 win_screenshot으로 결과를 "
                                        "확인하고, 같은 메뉴를 다시 실행하지 마세요."}
                    if not done:
                        opened.extend(opened_now)
                        return G._err("failed", "메뉴 '%s'을(를) 실행하지 못했습니다." % " > ".join(trail))
                    if done == "expand":  # 실행이 아니라 하위 메뉴를 펼쳤다: 실행으로 알리거나 기록하지 않고 목록을 준다
                        self.__dict__.pop("_menu_ours", None)
                        opened.extend(opened_now)
                        opened.append(d["elem"])
                        level = self._menu_children(d, before)
                        return {"path": " > ".join(trail), "items": [x["name"] + ("" if x["enabled"] else " (꺼짐)") for x in level][:60],
                                "note": "하위 메뉴가 있는 항목이라 실행하지 않고 펼쳤습니다."}
                    time.sleep(0.4)
                    res = {"invoked": " > ".join(trail), "via": "uia", "executed": True if done == "invoke" else "unknown"}
                    if done != "invoke":  # 선택·체크 바꾸기로 처리됐다: 받았다고 말할 수 없다
                        res["hint"] = "이 항목은 실행(Invoke)이 아니라 %s로 처리됐습니다. 결과를 화면으로 확인하고 다시 누르지 마세요." % (
                            "선택" if done == "select" else "체크 바꾸기")
                    return res  # executed=True: 프로그램이 실행 요청을 받았다고 답했다
                if not self.uia.expand(d["elem"], True):
                    known = self.uia.has_popup(d["elem"])
                    if not known and depth == 0 and not self._menus_tell(level):
                        # 하위 메뉴가 있는지 알려 주지 않는 방식(윈폼)의 메뉴 줄: 누르기와 같은 기준(위험한 이름은 승인)으로 눌러 연다
                        need = self._menu_gate(part, d["name"], approval)
                        if need:
                            return need
                        known = True
                    if not known:
                        if last:
                            return {"path": " > ".join(trail), "items": [], "leaf": True,
                                    "note": "하위 메뉴가 있는지 알 수 없는 항목이라 열어 보지 않았습니다(누르면 실행될 수 있음)."}
                        return G._err("not_found", "'%s'에 하위 메뉴가 있는지 알 수 없어 누르지 않았습니다(누르면 바로 실행될 수 있음). 화면을 보고 "
                                                   "열어야 하는 메뉴가 맞으면 win_click으로 누른 뒤 win_menu(path=항목 이름)로 고르세요."
                                      % " > ".join(trail))
                    self._press(d["elem"])
                opened.append(d["elem"])
                level = self._menu_children(d, before)
                if not level:
                    if last:
                        return {"path": " > ".join(trail), "items": [], "leaf": True,
                                "note": "누른 뒤 아래 메뉴가 나오지 않았습니다. 하위 메뉴가 없는 항목이면 이미 실행된 것이니 결과를 확인하고 다시 누르지 마세요."}
                    return G._err("not_found", "'%s' 아래 메뉴가 열리지 않았습니다." % " > ".join(trail))
            return {"path": " > ".join(trail), "items": [x["name"] + ("" if x["enabled"] else " (꺼짐)") for x in level][:60]}
        finally:
            for e in reversed(opened):
                self.uia.expand(e, False)
            if opened:
                self._close_menus(before)

    def _menus_tell(self, level: list[dict]) -> bool:
        """이 프로그램의 메뉴가 '하위 메뉴 있음'을 알려 주는가. 알려 주는데 표시가 없으면 바로 실행되는 항목이다."""
        return any("expand" in d["has"] for d in level) or any(self.uia.has_popup(d["elem"]) for d in level) or (
            self.uia.framework(self.cur) in ("WPF", "Qt", "Win32", "XAML"))

    def _close_menus(self, before: set) -> None:
        """우리가 연 메뉴가 남아 있으면 닫는다(메뉴 창에 Esc, 주인 창에 취소 알림)."""
        for h in self._raw_windows():
            if h not in before and w.IsWindowVisible(h) and (w.class_name(h) == "#32768" or "DropDown" in w.class_name(h)
                                                             or "Popup" in w.class_name(h)):
                self._post_key(h, VK_ESCAPE, None)
        w.post(self.cur, WM_CANCELMODE, 0, 0)

    def t_menu(self, path: str = "", list: bool = False, approval=None) -> dict:  # noqa: A002 - 도구 인자 이름
        parts = [p.strip() for p in MENU_SPLIT.split(str(path or "").strip()) if p.strip()]
        if not parts:
            list = True  # noqa: A001
        if not list:
            self._defer_if_user_active()
        before = set(self._raw_windows())
        popup_open = any(h != self.cur and w.IsWindowVisible(h) and w.class_name(h) == "#32768" for h in self._raw_windows())
        hmenu = 0 if popup_open else w.GetMenu(self.cur)
        if hmenu and w.GetMenuItemCount(hmenu) > 0:
            res = self._menu_hmenu(hmenu, parts, bool(list), approval)
        else:
            res = self._menu_uia(parts, bool(list), approval)
        if "invoked" in res:
            if res.get("executed") is not False:
                self._menu_ran(parts[-1], res["invoked"].split(" > ")[-1])
            ours = self.__dict__.pop("_menu_ours", set())
            left = self._settle_menu_popups(ours)  # 실행 뒤에도 잠깐 남는 우리 메뉴 창을 '새 창'으로 알리지 않는다(닫지 못한 것은 아래에서 따로 알림)
            self._after_click(before | set(ours), res)
            self._executed_hint(res)
            if left:
                res["menu_left_open"] = self._popup_menu_names(left)
                res["hint"] = (res.get("hint", "") + " 메뉴 창이 닫히지 않고 남아 있습니다: 다음 메뉴 동작이 엉뚱한 단계에서 찾을 수 있으니 "
                               "win_key(escape)로 닫으세요.").strip()
        return res

    # --- 메뉴 되풀이 실행 막기(5차 G4 평가: 같은 내보내기가 2~3번 실행됨)
    def _menu_key(self, name: str) -> tuple:
        return (w.root_of(self.cur) if self.cur else 0, _menu_norm(name))

    def _menu_repeat_stop(self, asked: str, actual: str = "") -> dict | None:
        """같은 메뉴 항목을 MENU_REPEAT_SECS 안에 다시 실행하려 하면 한 번 멈추고 알린다(같은 호출을 다시 하면 실행된다)."""
        if getattr(self, "_steps", None):  # 동작 목록 안: 사용자가 그 목록을 승인했다. 같은 메뉴를 일부러 두 번 넣었을 수 있어 막지 않는다
            return None
        runs = self.__dict__.setdefault("_menu_runs", {})
        now = time.time()
        for name in (asked, actual):
            rec = runs.get(self._menu_key(name)) if name else None
            if rec and now - rec["t"] < MENU_REPEAT_SECS and not rec["warned"]:
                rec["warned"] = True
                return G._err("repeat", "'%s'은(는) %d초 전에 이미 실행했습니다. 되풀이로 실행되는 것을 막으려고 이번에는 실행하지 않았습니다. "
                                        "새 창·파일·화면에서 결과를 먼저 확인하세요. 결과가 없어 정말 한 번 더 실행해야 하면 같은 호출을 다시 하세요(이번에는 "
                                        "실행됩니다)." % ((actual or asked).split("\t")[0].strip(), int(now - rec["t"])),
                              already_run=True)
        return None

    def _menu_ran(self, *names: str) -> None:
        runs = self.__dict__.setdefault("_menu_runs", {})
        for name in names:
            if name:
                runs[self._menu_key(name)] = {"t": time.time(), "warned": False}

    @staticmethod
    def _is_menu_class(cls: str) -> bool:
        return cls == "#32768" or "DropDown" in cls or "Popup" in cls

    def _menu_popups(self, before: set) -> list[int]:
        return [h for h in self._raw_windows() if h not in before and w.IsWindow(h) and w.IsWindowVisible(h) and self._is_menu_class(w.class_name(h))]

    def _close_menu_windows(self, hs: list[int]) -> None:
        """우리가 펼친 메뉴 창만 닫는다(메뉴 창에 Esc, 주인 창에 취소 알림). 같은 프로그램의 창만."""
        for h in hs:
            if w.IsWindow(h) and (w.pid_of(h) == self.pid or self.permitted(h)):
                self._post_key(h, VK_ESCAPE, None)
        w.post(self.cur, WM_CANCELMODE, 0, 0)

    def _settle_menu_popups(self, ours: set) -> list[int]:
        """메뉴를 실행한 뒤 **우리가 펼쳐 둔** 메뉴 창이 사라지기를 기다린다(Qt는 실행 뒤에도 메뉴 창이 잠깐 남아, 그대로 '메뉴가 열렸습니다'라고
        알리면 AI가 같은 항목을 다시 눌렀다). 끝까지 남으면 그 창만 닫는다. 새로 뜬 다른 창(결과 창·팝업)은 건드리지 않는다.
        돌려주는 것: 닫지 못하고 남은 우리 메뉴 창."""
        def alive() -> list[int]:
            return [h for h in ours if w.IsWindow(h) and w.IsWindowVisible(h)]

        end = time.time() + MENU_SETTLE_SECS
        while alive():
            if time.time() >= end:
                self._close_menu_windows(alive())
                time.sleep(0.25)
                break
            time.sleep(0.1)
        return alive()

    @staticmethod
    def _executed_hint(res: dict) -> None:
        ex = res.get("executed")
        if ex is True:
            tell = "실행했습니다(1번). 같은 항목을 다시 누르지 말고 결과(새 창·파일·화면)를 확인하세요."
        elif ex == "sent":
            tell = "실행 명령을 보냈습니다(프로그램이 받았는지는 알 수 없음). 실행됐을 수 있으니 다시 누르지 말고 결과를 확인하세요."
        else:
            return  # unknown: 이미 까닭과 안내가 들어 있다
        res["hint"] = tell + (" " + res["hint"] if res.get("hint") else "")

    # ------------------------------------------------------------ 기다리기
    def _texts_win(self) -> tuple[str, bool]:
        """(창 메시지로 읽은 글, 다 읽었는가). 응답이 없으면 거기서 그만둔다."""
        out = [w.caption(self.cur)]
        for h in w.children(self.cur)[:1500]:
            if not w.IsWindowVisible(h) or G._is_password(h):
                continue
            try:
                t = w.get_text(h, 300)
            except w.TargetHung:
                return "\n".join(out), False
            if t:
                out.append(t)
        return "\n".join(out), True

    def _texts_uia(self) -> tuple[str, bool]:
        """(접근성으로 읽은 글, 읽기는 했는가). 큰 창은 앞부분만 읽을 수 있다(그래도 읽은 것으로 본다)."""
        try:
            raws, _ = self.uia.scan(self.cur, budget=2.0, max_nodes=2000)
        except Exception:  # noqa: BLE001
            return "", False
        return "\n".join(s for d in raws if not d["secret"] for s in (d["name"], d["value"]) if s), True

    def t_wait(self, text=None, gone=None, window=None, control=None, target=None, timeout: float = 10) -> dict:
        conds = [c for c in (text, gone, window) if c] + ([1] if (control is not None or target) else [])
        if not conds:
            return G._err("bad_args", "무엇을 기다릴지 주세요: text(나타날 글), gone(사라질 글), window(뜰 창 제목), "
                                      "control/target(쓸 수 있게 될 컨트롤).")
        limit = max(0.3, min(float(timeout or 10), WAIT_MAX))
        it = self._item_of(control, target, loose=True) if (control is not None or target) else None
        t0 = time.time()
        hung_seen, tick = False, 0
        uia_text, uia_ok = "", False
        while True:
            hung = bool(w.IsHungAppWindow(self.cur))
            hung_seen = hung_seen or hung
            met: dict = {}
            if not hung:
                if text or gone:
                    seen, win_ok = self._texts_win()
                    fresh = win_ok and (tick % 3 == 0 or not uia_text)
                    if fresh:
                        uia_text, uia_ok = self._texts_uia()  # 접근성 훑기는 무거워 세 번에 한 번
                    whole = seen + "\n" + uia_text
                    if text and norm(str(text)) in norm(whole):
                        met["text"] = self._line_with(whole, str(text))
                    # 사라졌다고 하려면 이번에 실제로 다 읽었어야 한다(답이 없어 못 읽은 것을 사라진 것으로 보지 않는다)
                    if gone and win_ok and uia_ok and fresh and norm(str(gone)) not in norm(whole):
                        met["gone"] = True
                if window:
                    self._sweep_new()
                    for h in self._raw_windows():
                        if w.IsWindowVisible(h) and self.permitted(h) and norm(str(window)) in norm(w.caption(h)):
                            self.t_windows()
                            n = next((k for k, v in self.wins.items() if v == h), None)
                            met["window"] = {"n": n, "title": w.caption(h)}
                            break
                if it is not None and self._alive(it):
                    enabled = bool(w.IsWindowEnabled(it.h)) if it.via == "win" else bool(self.uia.state(it.elem).get("enabled"))
                    if enabled:
                        met["target"] = self._b(it)
            waited = round(time.time() - t0, 1)
            want = (1 if text else 0) + (1 if gone else 0) + (1 if window else 0) + (1 if it is not None else 0)
            if len(met) >= want:
                return {"met": True, "waited": waited, **met}
            if self.stop.stopped:
                return G._err("stopped", "비상정지 상태입니다. 사용자가 재개해야 합니다.")
            if time.time() - t0 >= limit:
                res = {"met": False, "waited": waited, **met}
                if hung:
                    res["hung"] = True
                    res["hint"] = "대상 프로그램이 응답하지 않습니다(멈춤). 더 기다릴지 사용자에게 알리세요. 같은 동작을 다시 보내지 마세요."
                else:
                    res["hint"] = ("기다린 조건이 아직 채워지지 않았습니다. 화면을 한 번 확인하고(win_find·win_screenshot), 필요하면 더 기다리세요. "
                                   "같은 단추를 다시 누르지 마세요.")
                if hung_seen and not hung:
                    res["was_hung"] = True
                return res
            tick += 1
            time.sleep(0.3)

    @staticmethod
    def _line_with(whole: str, text: str) -> str:
        q = norm(text)
        for line in whole.splitlines():
            if q in norm(line):
                return line.strip()[:160]
        return text


from . import generic as G  # noqa: E402 - 서로 불러 쓰므로 맨 끝에서 부른다(generic.py가 이 모듈의 ActionsMixin을 쓴다)

"""UI Automation(접근성) 보조: 최신 앱(WPF·.NET·UWP·브라우저 등)의 요소를 이름·값으로 읽고 패턴으로 조작한다.

마우스·키보드·포커스를 쓰지 않는다(Invoke/Value/Toggle/SelectionItem 패턴 호출). 명세: doc/specs/adapters.md 4번 방식.
comtypes로 UIAutomationCore를 쓴다. 요소 참조는 `UiaSession.tree()`가 번호를 매겨 보관한다(다시 훑으면 번호가 바뀜).
"""
from __future__ import annotations

import time

CONTROL_TYPES = {
    50000: "button", 50001: "calendar", 50002: "checkbox", 50003: "combo", 50004: "edit", 50005: "link", 50006: "image",
    50007: "listitem", 50008: "list", 50009: "menu", 50010: "menubar", 50011: "menuitem", 50012: "progress",
    50013: "radio", 50014: "scrollbar", 50015: "slider", 50016: "spinner", 50017: "statusbar", 50018: "tab",
    50019: "tabitem", 50020: "text", 50021: "toolbar", 50022: "tooltip", 50023: "tree", 50024: "treeitem",
    50025: "custom", 50026: "group", 50027: "thumb", 50028: "datagrid", 50029: "dataitem", 50030: "document",
    50031: "splitbutton", 50032: "window", 50033: "pane", 50034: "header", 50035: "headeritem", 50036: "table",
    50037: "titlebar", 50038: "separator",
}
INTERACTIVE = {"button", "checkbox", "combo", "edit", "link", "listitem", "menuitem", "radio", "slider", "spinner",
               "tabitem", "treeitem", "splitbutton", "dataitem"}
P_INVOKE, P_VALUE, P_TOGGLE, P_SELITEM, P_EXPAND = 10000, 10002, 10015, 10010, 10005
P_TEXT, P_SCROLL = 10014, 10004
P_GRID, P_TABLE, P_SELECTION = 10006, 10012, 10001
# 미리 받아 두는 속성(훑기 scan): 요소마다 여러 번 묻지 않고 한 번에 받는다
PR_RUNTIME, PR_TYPE, PR_NAME, PR_FOCUS, PR_ENABLED, PR_AUTOID, PR_CLASS, PR_PASSWORD, PR_HWND, PR_OFFSCREEN = (
    30000, 30003, 30005, 30008, 30010, 30011, 30012, 30019, 30020, 30022)
PR_RECT, PR_VALUE, PR_EXPAND, PR_SELECTED, PR_TOGGLE = 30001, 30045, 30070, 30079, 30086
PR_KEYFOCUS, PR_FRAMEWORK, PR_ARIAROLE, PR_ARIAPROPS = 30009, 30024, 30101, 30102
CHROME = "Chrome"  # 크롬 엔진(브라우저·일렉트론·웹뷰)이 접근성에 알리는 프레임워크 이름
PR_HAS = {"click": 30031, "value": 30043, "toggle": 30041, "select": 30036, "expand": 30028, "grid": 30029}
CALL_TIMEOUT_MS = 6000  # 접근성 호출 하나가 대답을 기다리는 시간(정하지 않으면 Windows 기본값 20초)
STATE_HASPOPUP = 0x40000000  # 옛 접근성(MSAA)의 '누르면 아래 메뉴가 열린다'
# 접근성 오류 번호: 확실히 아무 일도 하지 않은 것만 다른 통로로 다시 해도 된다
E_NOT_ENABLED = 0x80040200
E_NOTHING_DONE = {0x80040202, 0x80040204, 0x80131509}  # 누를 점 없음 · 지원하지 않음 · 지금은 할 수 없는 동작
SKIP_SUBTREE = {"titlebar", "scrollbar", "tooltip"}  # 제목 표시줄의 닫기·최소화 단추, 스크롤 막대 조각은 찾기 대상이 아니다
ROW_KINDS = {"dataitem", "listitem", "treeitem", "custom"}


class UiaError(RuntimeError):
    pass


def error_code(ex: BaseException) -> int:
    """접근성 호출 오류의 번호(모르면 0)."""
    code = getattr(ex, "hresult", None)
    if code is None and ex.args and isinstance(ex.args[0], int):
        code = ex.args[0]
    return (code or 0) & 0xFFFFFFFF


class UiaSession:
    def __init__(self):
        self._ui = None
        self._U = None
        self.elems: dict[int, object] = {}

    def _init(self):
        if self._ui is not None:
            return
        import comtypes
        import comtypes.client

        comtypes.client.GetModule("UIAutomationCore.dll")
        from comtypes.gen import UIAutomationClient as U

        self._U = U
        self._ui = None
        try:  # Windows 8 이상: 멈춘 프로그램을 오래 기다리지 않게 시간 제한을 정한다
            ui = comtypes.CoCreateInstance(U.CUIAutomation8._reg_clsid_, interface=U.IUIAutomation2, clsctx=comtypes.CLSCTX_INPROC_SERVER)
            ui.ConnectionTimeout, ui.TransactionTimeout = 3000, CALL_TIMEOUT_MS
            self._ui = ui
        except Exception:  # noqa: BLE001
            self._ui = comtypes.CoCreateInstance(U.CUIAutomation._reg_clsid_, interface=U.IUIAutomation,
                                                 clsctx=comtypes.CLSCTX_INPROC_SERVER)

    def _pattern(self, e, pid, iface):
        try:
            p = e.GetCurrentPattern(pid)
            return p.QueryInterface(iface) if p else None
        except Exception:  # noqa: BLE001
            return None

    def _actions(self, e) -> list[str]:
        U = self._U
        acts = []
        if self._pattern(e, P_INVOKE, U.IUIAutomationInvokePattern):
            acts.append("click")
        if self._pattern(e, P_TOGGLE, U.IUIAutomationTogglePattern):
            acts.append("toggle")
        if self._pattern(e, P_SELITEM, U.IUIAutomationSelectionItemPattern):
            acts.append("select")
        v = self._pattern(e, P_VALUE, U.IUIAutomationValuePattern)
        if v is not None:
            acts.append("set" if not v.CurrentIsReadOnly else "value")
        return acts

    def tree(self, hwnd: int, query: str | None = None, limit: int = 150, budget: float = 6.0,
             only_interactive: bool = False, include_offscreen: bool = False) -> dict:
        self._init()
        U = self._U
        root = self._ui.ElementFromHandle(hwnd)
        walker = self._ui.ControlViewWalker
        self.elems = {}
        out: list[dict] = []
        q = (query or "").lower().strip()
        t0, visited = time.time(), 0
        stack = [root]
        stopped, offscreen, clipped = "", 0, 0  # 다 못 본 이유, 화면 밖이라 뺀 수, 글이 잘린 항목 수
        while stack:
            if time.time() - t0 > budget:
                stopped = "time"
                break
            if visited > 4000:
                stopped = "too_many"
                break
            e = stack.pop()
            visited += 1
            try:
                kids = []
                c = walker.GetFirstChildElement(e)
                while c:
                    kids.append(c)
                    c = walker.GetNextSiblingElement(c)
                stack.extend(reversed(kids))
                if e is root:
                    continue
                off = bool(e.CurrentIsOffscreen)
                kind = CONTROL_TYPES.get(e.CurrentControlType, "other")
                name = (e.CurrentName or "").strip()
                if only_interactive and kind not in INTERACTIVE:
                    continue
                if not name and kind not in INTERACTIVE:
                    continue
                if q and q not in name.lower():
                    continue
                if off and not include_offscreen:
                    offscreen += 1
                    continue
                item = {"kind": kind, "name": name[:100]}
                cut = len(name) > 100
                if not e.CurrentIsEnabled:
                    item["enabled"] = False
                if off:
                    item["offscreen"] = True
                secret = bool(e.CurrentIsPassword)
                if secret:
                    item["secret"] = True
                else:
                    v = self._pattern(e, P_VALUE, U.IUIAutomationValuePattern)
                    if v is not None and v.CurrentValue:
                        item["value"] = v.CurrentValue[:100]
                        cut = cut or len(v.CurrentValue) > 100
                if cut:
                    item["cut"] = True
                acts = self._actions(e)
                if acts:
                    item["actions"] = acts
                if kind in INTERACTIVE or acts or name:
                    n = len(out) + 1
                    item["n"] = n
                    self.elems[n] = e
                    out.append(item)
                    clipped += cut
                    if len(out) >= limit:
                        stopped = "limit" if stack else ""
                        break
            except Exception:  # noqa: BLE001 - 요소가 사라지는 경우 등
                continue
        res = {"elements": out, "truncated": bool(stopped)}
        if stopped:
            res["truncated_reason"] = stopped
        if offscreen:
            res["offscreen_skipped"] = offscreen
        if clipped:
            res["cut_texts"] = clipped
        return res

    def scroll(self, hwnd: int, element=None, direction: str = "down", pages: int = 1, budget: float = 4.0) -> dict | None:
        """요소(없으면 창) 안에서 가장 큰 스크롤 영역을 pages쪽 넘긴다. 접근성 스크롤을 지원하는 곳이 없으면 None."""
        self._init()
        iface = getattr(self._U, "IUIAutomationScrollPattern", None)
        if iface is None:
            return None
        root = self.get(element) if element is not None else self._ui.ElementFromHandle(hwnd)
        walker = self._ui.ControlViewWalker
        vertical = direction in ("up", "down")
        best, best_area = None, -1
        t0, visited, stack = time.time(), 0, [root]
        while stack and visited < 3000 and time.time() - t0 < budget:
            e = stack.pop()
            visited += 1
            try:
                p = self._pattern(e, P_SCROLL, iface)
                if p is not None and (p.CurrentVerticallyScrollable if vertical else p.CurrentHorizontallyScrollable):
                    r = e.CurrentBoundingRectangle
                    area = max(0, r.right - r.left) * max(0, r.bottom - r.top)
                    if area > best_area:
                        best, best_area = p, area
                c = walker.GetFirstChildElement(e)
                while c:
                    stack.append(c)
                    c = walker.GetNextSiblingElement(c)
            except Exception:  # noqa: BLE001
                continue
        if best is None:
            return None
        step = 0 if direction in ("up", "left") else 3  # ScrollAmount: 0 큰 폭 뒤로, 2 그대로, 3 큰 폭 앞으로
        try:
            for _ in range(pages):
                best.Scroll(2, step) if vertical else best.Scroll(step, 2)
            percent = best.CurrentVerticalScrollPercent if vertical else best.CurrentHorizontalScrollPercent
        except Exception as ex:  # noqa: BLE001 - 끝에 닿았거나 지원하지 않는 방향
            raise UiaError("스크롤하지 못했습니다: %s" % ex) from None
        return {"scrolled": direction, "by": "uia", "percent": round(float(percent), 1)}

    def text(self, hwnd: int, element=None, offset: int = 0, max_chars: int = 6000, budget: float = 8.0) -> dict:
        """창(또는 요소)의 글을 화면 밖까지 이어 붙여 읽고 offset부터 max_chars만큼 돌려준다. 비밀번호 칸은 건너뛴다."""
        self._init()
        root = self.get(element) if element is not None else self._ui.ElementFromHandle(hwnd)
        if element is not None and root.CurrentIsPassword:
            raise UiaError("비밀번호 칸은 읽지 않습니다.")
        full, complete = self._full_text(root, budget)
        offset = max(0, int(offset))
        part = full[offset:offset + max_chars]
        return {"text": part, "offset": offset, "total_chars": len(full), "has_more": offset + len(part) < len(full),
                "complete": complete}

    def input_kind(self, hwnd: int, budget: float = 1.5) -> dict:
        """창(또는 그 아래)의 글 넣는 곳이 문서(여러 줄 편집, 글 읽기 지원)인지 본다. 사용자 문서를 건드리지 않는 읽기만 한다."""
        self._init()
        U = self._U
        root = self._ui.ElementFromHandle(hwnd)
        iface = getattr(U, "IUIAutomationTextPattern", None)
        end = time.time() + budget
        walker = self._ui.ControlViewWalker
        stack, seen = [root], 0
        while stack and time.time() < end and seen < 300:
            e = stack.pop()
            seen += 1
            try:
                kind = CONTROL_TYPES.get(e.CurrentControlType, "other")
            except Exception:  # noqa: BLE001
                continue
            if kind == "document" and iface is not None and self._pattern(e, P_TEXT, iface) is not None:
                return {"document": True, "name": e.CurrentName or ""}
            try:
                c = walker.GetFirstChildElement(e)
                while c is not None and len(stack) < 400:
                    stack.append(c)
                    c = walker.GetNextSiblingElement(c)
            except Exception:  # noqa: BLE001
                pass
        return {"document": False}

    def _text_pattern(self, e) -> str | None:
        iface = getattr(self._U, "IUIAutomationTextPattern", None)
        p = self._pattern(e, P_TEXT, iface) if iface is not None else None
        if p is None:
            return None
        try:
            return p.DocumentRange.GetText(-1) or None
        except Exception:  # noqa: BLE001
            return None

    def _full_text(self, root, budget: float) -> tuple[str, bool]:
        """(글, 끝까지 훑었는가). 문서·입력칸이 글 읽기(TextPattern)를 지원하면 그 글을, 아니면 요소의 이름·값을 순서대로 모은다."""
        walker = self._ui.ControlViewWalker
        out: list[str] = []
        t0, visited = time.time(), 0
        stack = [root]
        complete = True
        while stack:
            if time.time() - t0 > budget or visited > 8000:
                complete = False
                break
            e = stack.pop()
            visited += 1
            try:
                if e.CurrentIsPassword:
                    continue
                kind = CONTROL_TYPES.get(e.CurrentControlType, "other")
                if kind in ("document", "edit"):
                    t = self._text_pattern(e)
                    if t and t.strip():
                        out.append(t.strip())
                        continue  # 아래 요소의 글은 이미 들어 있다
                if e is not root:
                    name = (e.CurrentName or "").strip()
                    v = self._pattern(e, P_VALUE, self._U.IUIAutomationValuePattern)
                    value = (v.CurrentValue or "").strip() if v is not None else ""
                    for s in (name, value):
                        if s and (not out or out[-1] != s):
                            out.append(s)
                kids = []
                c = walker.GetFirstChildElement(e)
                while c:
                    kids.append(c)
                    c = walker.GetNextSiblingElement(c)
                stack.extend(reversed(kids))
            except Exception:  # noqa: BLE001
                continue
        return "\n".join(out), complete

    def get(self, n: int):
        e = self.elems.get(int(n))
        if e is None:
            raise UiaError("그 번호의 요소가 없습니다. win_uia_tree로 다시 확인하세요.")
        return e

    def read(self, n: int) -> dict:
        e = self.get(n)
        U = self._U
        try:
            if e.CurrentIsPassword:
                raise UiaError("비밀번호 칸은 읽지 않습니다.")
        except UiaError:
            raise
        except Exception:  # noqa: BLE001
            pass
        res = {"kind": CONTROL_TYPES.get(e.CurrentControlType, "other"), "name": e.CurrentName or "",
               "enabled": bool(e.CurrentIsEnabled)}
        v = self._pattern(e, P_VALUE, U.IUIAutomationValuePattern)
        if v is not None:
            value = v.CurrentValue or ""
            res["value"] = value[:4000]
            if len(value) > 4000:
                res["truncated"], res["total_chars"] = True, len(value)
        t = self._pattern(e, P_TOGGLE, U.IUIAutomationTogglePattern)
        if t is not None:
            res["toggle_state"] = {0: "off", 1: "on", 2: "indeterminate"}.get(int(t.CurrentToggleState), "?")
        return res

    def do(self, n: int, action: str, text: str | None = None) -> dict:
        e = self.get(n)
        U = self._U
        if action == "click":
            p = self._pattern(e, P_INVOKE, U.IUIAutomationInvokePattern)
            if p is None:
                # 선택 항목·토글도 '클릭'으로 처리
                p2 = self._pattern(e, P_SELITEM, U.IUIAutomationSelectionItemPattern)
                if p2 is not None:
                    p2.Select()
                    return {"done": "select"}
                p3 = self._pattern(e, P_TOGGLE, U.IUIAutomationTogglePattern)
                if p3 is not None:
                    p3.Toggle()
                    return {"done": "toggle"}
                raise UiaError("이 요소는 클릭(Invoke)을 지원하지 않습니다. win_click 좌표 방식을 쓰세요.")
            p.Invoke()
            return {"done": "click"}
        if action == "toggle":
            p = self._pattern(e, P_TOGGLE, U.IUIAutomationTogglePattern)
            if p is None:
                raise UiaError("토글을 지원하지 않는 요소입니다.")
            p.Toggle()
            return {"done": "toggle", "state": {0: "off", 1: "on", 2: "indeterminate"}.get(int(p.CurrentToggleState), "?")}
        if action == "select":
            p = self._pattern(e, P_SELITEM, U.IUIAutomationSelectionItemPattern)
            if p is None:
                raise UiaError("선택을 지원하지 않는 요소입니다.")
            p.Select()
            return {"done": "select"}
        if action == "set":
            if e.CurrentIsPassword:
                raise UiaError("비밀번호 칸에는 입력하지 않습니다.")
            p = self._pattern(e, P_VALUE, U.IUIAutomationValuePattern)
            if p is None or p.CurrentIsReadOnly:
                raise UiaError("값을 쓸 수 없는 요소입니다(읽기 전용이거나 Value 미지원).")
            p.SetValue(text or "")
            got = p.CurrentValue or ""
            return {"done": "set", "value": got[:4000], "verified": got == (text or "")}
        raise UiaError("알 수 없는 동작: %s (click, toggle, select, set)" % action)


    # ------------------------------------------------------------ 훑기(찾기·고르기·표·메뉴의 바탕, 5차 G6~G7)
    def _cache(self):
        if getattr(self, "_cr", None) is None:
            cr = self._ui.CreateCacheRequest()
            for pid in (PR_RUNTIME, PR_TYPE, PR_NAME, PR_FOCUS, PR_ENABLED, PR_AUTOID, PR_CLASS, PR_PASSWORD, PR_HWND,
                        PR_OFFSCREEN, PR_RECT, PR_VALUE, PR_EXPAND, PR_SELECTED, PR_TOGGLE, PR_KEYFOCUS, PR_FRAMEWORK, PR_ARIAROLE,
                        PR_ARIAPROPS, *PR_HAS.values()):
                cr.AddProperty(pid)
            self._cr = cr
        return self._cr

    def _raw(self, e) -> dict | None:
        """미리 받아 둔 속성으로 요소 한 개를 사전으로. 요소가 사라졌으면 None."""
        try:
            kind = CONTROL_TYPES.get(e.CachedControlType, "other")
            r = e.CachedBoundingRectangle
            secret = bool(e.CachedIsPassword)
            has = {k for k, pid in PR_HAS.items() if e.GetCachedPropertyValue(pid) is True}
            d = {"elem": e, "kind": kind, "name": (e.CachedName or "").strip(), "ident": e.CachedAutomationId or "",
                 "cls": e.CachedClassName or "", "hwnd": int(e.CachedNativeWindowHandle or 0),
                 "rect": (int(r.left), int(r.top), int(r.right - r.left), int(r.bottom - r.top)),
                 "enabled": bool(e.CachedIsEnabled), "off": bool(e.CachedIsOffscreen), "secret": secret,
                 "focused": bool(e.CachedHasKeyboardFocus), "has": has, "value": ""}
            try:
                d["rid"] = tuple(e.GetCachedPropertyValue(PR_RUNTIME) or ())
            except Exception:  # noqa: BLE001
                d["rid"] = ()
            if "value" in has and not secret:
                d["value"] = str(e.GetCachedPropertyValue(PR_VALUE) or "")
            if "toggle" in has:
                d["toggle"] = int(e.GetCachedPropertyValue(PR_TOGGLE) or 0)
            if "select" in has:
                d["selected"] = bool(e.GetCachedPropertyValue(PR_SELECTED))
            if "expand" in has:
                d["expand"] = int(e.GetCachedPropertyValue(PR_EXPAND) or 0)
            try:  # 크롬 엔진 화면: 여러 줄 편집 영역인지, 제목인지(웹 요소의 역할이 그대로 온다)
                d["fw"] = str(e.GetCachedPropertyValue(PR_FRAMEWORK) or "")
                if d["fw"] == CHROME:
                    d["role"] = str(e.GetCachedPropertyValue(PR_ARIAROLE) or "")
                    d["multiline"] = "multiline=true" in str(e.GetCachedPropertyValue(PR_ARIAPROPS) or "")
                    d["focusable"] = bool(e.GetCachedPropertyValue(PR_KEYFOCUS))
            except Exception:  # noqa: BLE001
                d.setdefault("fw", "")
            return d
        except Exception:  # noqa: BLE001 - 훑는 사이 요소가 사라짐
            return None

    def _kids(self, e, end: float = 0.0, most: int = 0) -> tuple[list, bool]:
        """바로 아래 요소들. end(시각)나 most(개수)를 넘으면 거기까지만. → (요소들, 다 모았는가)"""
        walker, cr = self._ui.ControlViewWalker, self._cache()
        out = []
        c = walker.GetFirstChildElementBuildCache(e, cr)
        while c:
            out.append(c)
            if (most and len(out) >= most) or (end and time.time() > end):
                return out, False  # 수천 줄 목록에서 시간 제한을 크게 넘기지 않게
            c = walker.GetNextSiblingElementBuildCache(c, cr)
        return out, True

    def scan(self, root, budget: float = 4.0, max_nodes: int = 3000, leaf_hwnds=(), depth: int = 40) -> tuple[list[dict], bool]:
        """root(창 핸들 또는 요소) 아래 요소를 위에서 아래 순서로 모은다. → (요소 사전들, 끝까지 훑었는가).

        leaf_hwnds: 그 창 핸들을 가진 요소는 기록만 하고 안으로 들어가지 않는다(콤보 속 단추·입력칸 같은 소음을 뺀다).
        제목 표시줄·스크롤 막대 안도 들어가지 않는다.
        """
        self._init()
        cr = self._cache()
        top = self._ui.ElementFromHandleBuildCache(root, cr) if isinstance(root, int) else root.BuildUpdatedCache(cr)
        leaf = set(leaf_hwnds)
        out: list[dict] = []
        t0, visited, complete = time.time(), 0, True
        stack = [(top, 0, True)]
        while stack:
            if time.time() - t0 > budget or visited >= max_nodes:
                complete = False
                break
            e, lv, is_root = stack.pop()
            visited += 1
            d = None if is_root else self._raw(e)
            if d is not None:
                d["depth"] = lv
                out.append(d)
                if d["kind"] in SKIP_SUBTREE or (d["hwnd"] and d["hwnd"] in leaf):
                    if d["kind"] in SKIP_SUBTREE:
                        out.pop()
                    continue
            elif not is_root:
                continue
            if lv >= depth:
                continue
            try:
                kids, whole = self._kids(e, t0 + budget, max_nodes)
            except Exception:  # noqa: BLE001
                complete = False
                continue
            complete = complete and whole
            stack.extend((k, lv + 1, False) for k in reversed(kids))
        return out, complete

    def has_inner(self, e) -> bool:
        """요소 안에 다른 요소가 있는가(숨은 것 포함). 크롬 엔진의 서식 편집 영역은 문단이 안에 있고, 여러 줄 입력칸(textarea)은 없다."""
        self._init()
        try:
            return bool(self._ui.RawViewWalker.GetFirstChildElement(e))  # 없으면 None이 아니라 빈 포인터가 온다
        except Exception:  # noqa: BLE001
            return False

    def focus(self, e) -> bool:
        """요소에 글자 커서를 둔다(키보드 포커스). 창이 맨 앞일 때만 뜻이 있다."""
        try:
            e.SetFocus()
            return True
        except Exception:  # noqa: BLE001
            return False

    def shape(self, e, budget: float = 2.0) -> dict:
        """요소 안의 구조를 센다(서식 붙여넣기 뒤 확인용): 목록 항목·표·링크·그림·제목 수. 알려 주는 프로그램에서만 뜻이 있다."""
        out = {"items": 0, "tables": 0, "links": 0, "images": 0, "headings": 0}
        try:
            raws, whole = self.scan(e, budget=budget, max_nodes=1500)
        except Exception:  # noqa: BLE001
            return {"complete": False}
        for d in raws:
            k = d["kind"]
            if k == "listitem":
                out["items"] += 1
            elif k in ("table", "datagrid"):
                out["tables"] += 1
            elif k == "link":
                out["links"] += 1
            elif k == "image":
                out["images"] += 1
            if d.get("role") == "heading":
                out["headings"] += 1
        out["complete"] = whole
        return out

    def from_handle(self, hwnd: int):
        self._init()
        return self._ui.ElementFromHandle(hwnd)

    def window_of(self, e) -> int:
        """요소가 들어 있는 창 핸들(요소 자신이나 가장 가까운 조상의 창). 모르면 0."""
        self._init()
        walker = self._ui.ControlViewWalker
        try:
            for _ in range(60):
                h = int(e.CurrentNativeWindowHandle or 0)
                if h:
                    return h
                e = walker.GetParentElement(e)
                if e is None:
                    return 0
        except Exception:  # noqa: BLE001
            pass
        return 0

    def focused_secret(self, pid: int) -> bool:
        """지금 글을 받는 요소가 그 프로그램의 비밀번호 칸인가. 알 수 없으면 False(창 메시지 쪽 검사는 따로 한다)."""
        try:
            self._init()
            e = self._ui.GetFocusedElement()
            return e is not None and int(e.CurrentProcessId) == int(pid) and bool(e.CurrentIsPassword)
        except Exception:  # noqa: BLE001
            return False

    def has_popup(self, e) -> bool:
        """누르면 아래 메뉴가 열리는 항목인가(프로그램이 알려 준 때만 True). 모르면 False: 눌러 보지 않는다."""
        iface = getattr(self._U, "IUIAutomationLegacyIAccessiblePattern", None)
        p = self._pattern(e, 10018, iface) if iface is not None else None
        try:
            return p is not None and bool(int(p.CurrentState) & STATE_HASPOPUP)
        except Exception:  # noqa: BLE001
            return False

    def at_point(self, sx: int, sy: int) -> dict | None:
        """화면의 한 점에 있는 요소(종류·이름·프로세스). 못 읽으면 None."""
        self._init()
        import ctypes.wintypes as wt

        try:
            e = self._ui.ElementFromPoint(wt.POINT(int(sx), int(sy)))
            if e is None:
                return None
            kind, name = CONTROL_TYPES.get(e.CurrentControlType, "other"), (e.CurrentName or "").strip()
            pid = int(e.CurrentProcessId)
            if kind not in INTERACTIVE:  # 단추 안의 글·그림을 짚은 경우: 그것을 품은 단추·항목으로 본다
                p, walker = e, self._ui.ControlViewWalker
                for _ in range(3):
                    p = walker.GetParentElement(p)
                    if p is None or int(p.CurrentProcessId) != pid:
                        break
                    pk = CONTROL_TYPES.get(p.CurrentControlType, "other")
                    if pk in INTERACTIVE:
                        e, kind, name = p, pk, (p.CurrentName or "").strip() or name
                        break
                    if pk in ("window", "pane", "document", "list", "table", "datagrid", "tree", "tab", "group"):
                        break
            return {"kind": kind, "name": name, "pid": pid, "secret": bool(e.CurrentIsPassword), "elem": e}
        except Exception:  # noqa: BLE001
            return None

    def framework(self, hwnd: int) -> str:
        """창을 만든 화면 도구의 이름(WPF, WinForm, Win32, Qt, Chrome …). 모르면 빈 글자."""
        self._init()
        try:
            return str(self._ui.ElementFromHandle(hwnd).CurrentFrameworkId or "")
        except Exception:  # noqa: BLE001
            return ""

    def default_action(self, e) -> bool:
        """옛 접근성(MSAA)의 기본 동작을 한다. 지원하지 않으면 False."""
        iface = getattr(self._U, "IUIAutomationLegacyIAccessiblePattern", None)
        p = self._pattern(e, 10018, iface) if iface is not None else None
        if p is None:
            return False
        p.DoDefaultAction()
        return True

    def scroll_into_view(self, e) -> bool:
        iface = getattr(self._U, "IUIAutomationScrollItemPattern", None)
        p = self._pattern(e, 10017, iface) if iface is not None else None
        if p is None:
            return False
        try:
            p.ScrollIntoView()
        except Exception:  # noqa: BLE001
            return False
        return True

    def parent(self, e):
        """요소의 부모(보이는 컨트롤 기준). 없거나 읽지 못하면 None."""
        try:
            return self._ui.ControlViewWalker.GetParentElement(e)
        except Exception:  # noqa: BLE001
            return None

    def value_owner(self, e):
        """값을 쓸 요소: 묶음 컨트롤(날짜 고르개·글 치는 콤보·숫자 칸) 안의 입력칸이면 그 묶음을 돌려준다.

        안쪽 입력칸에만 쓰면 화면 글자는 바뀌어도 프로그램의 값은 그대로인 경우가 있다(실측: WPF 날짜 고르개).
        """
        try:
            p = self._ui.ControlViewWalker.GetParentElement(e)
            if p is None:
                return e
            kind = CONTROL_TYPES.get(p.CurrentControlType, "other")
            if kind not in ("custom", "combo", "spinner", "calendar"):
                return e
            v = self._pattern(p, P_VALUE, self._U.IUIAutomationValuePattern)
            if v is None or v.CurrentIsReadOnly:
                return e
            return p
        except Exception:  # noqa: BLE001
            return e

    def alive(self, e) -> bool:
        try:
            e.CurrentProcessId  # noqa: B018 - 사라진 요소면 여기서 오류가 난다
            return True
        except Exception:  # noqa: BLE001
            return False

    def state(self, e) -> dict:
        """요소의 지금 상태(값·체크·선택·펼침·활성). 비밀번호 칸은 값을 읽지 않는다."""
        U = self._U
        res: dict = {"kind": CONTROL_TYPES.get(e.CurrentControlType, "other"), "name": (e.CurrentName or "").strip(),
                     "enabled": bool(e.CurrentIsEnabled)}
        if e.CurrentIsPassword:
            res["secret"] = True
            return res
        v = self._pattern(e, P_VALUE, U.IUIAutomationValuePattern)
        if v is not None:
            res["value"] = v.CurrentValue or ""
            res["read_only"] = bool(v.CurrentIsReadOnly)
        t = self._pattern(e, P_TOGGLE, U.IUIAutomationTogglePattern)
        if t is not None:
            res["checked"] = int(t.CurrentToggleState) == 1
        si = self._pattern(e, P_SELITEM, U.IUIAutomationSelectionItemPattern)
        if si is not None:
            res["selected"] = bool(si.CurrentIsSelected)
        sel = self._pattern(e, P_SELECTION, U.IUIAutomationSelectionPattern)
        if sel is not None:
            try:
                arr = sel.GetCurrentSelection()
                res["selection"] = [(arr.GetElement(i).CurrentName or "").strip() for i in range(min(arr.Length, 20))]
            except Exception:  # noqa: BLE001
                pass
        return res

    def set_value(self, e, text: str) -> str | None:
        """값 쓰기(Value). 지원하지 않거나 읽기 전용이면 None, 썼으면 다시 읽은 값."""
        if e.CurrentIsPassword:
            raise UiaError("비밀번호 칸에는 입력하지 않습니다.")
        v = self._pattern(e, P_VALUE, self._U.IUIAutomationValuePattern)
        if v is None or v.CurrentIsReadOnly:
            return None
        v.SetValue(text)
        time.sleep(0.12)
        return v.CurrentValue or ""

    def press(self, e) -> str | None:
        """누르기: Invoke → (선택 항목이면) Select → (체크면) Toggle → (펼침이면) Expand. 한 것의 이름, 아무것도 못 하면 None."""
        U = self._U
        p = self._pattern(e, P_INVOKE, U.IUIAutomationInvokePattern)
        if p is not None:
            p.Invoke()
            return "invoke"
        p = self._pattern(e, P_SELITEM, U.IUIAutomationSelectionItemPattern)
        if p is not None:
            p.Select()
            return "select"
        p = self._pattern(e, P_TOGGLE, U.IUIAutomationTogglePattern)
        if p is not None:
            p.Toggle()
            return "toggle"
        p = self._pattern(e, P_EXPAND, U.IUIAutomationExpandCollapsePattern)
        if p is not None:
            p.Expand()
            return "expand"
        return None

    def toggle_to(self, e, on: bool) -> bool | None:
        """체크를 on으로 맞춘다. 체크를 지원하지 않으면 None, 아니면 맞춘 뒤의 상태."""
        p = self._pattern(e, P_TOGGLE, self._U.IUIAutomationTogglePattern)
        if p is None:
            return None
        for _ in range(3):  # 세 상태 체크는 두 번 눌러야 할 수 있다
            if (int(p.CurrentToggleState) == 1) == bool(on):
                break
            p.Toggle()
            time.sleep(0.12)
        return int(p.CurrentToggleState) == 1

    def select_item(self, e) -> bool | None:
        p = self._pattern(e, P_SELITEM, self._U.IUIAutomationSelectionItemPattern)
        if p is None:
            return None
        p.Select()
        time.sleep(0.12)
        try:
            return bool(p.CurrentIsSelected)
        except Exception:  # noqa: BLE001
            return True

    def expand(self, e, open_: bool = True) -> bool:
        p = self._pattern(e, P_EXPAND, self._U.IUIAutomationExpandCollapsePattern)
        if p is None:
            return False
        try:
            p.Expand() if open_ else p.Collapse()
        except Exception:  # noqa: BLE001 - 이미 그 상태이거나 잎 항목
            return False
        return True

    def options(self, e, kinds=("listitem", "treeitem", "tabitem", "menuitem", "dataitem", "radio"), budget: float = 2.5,
                depth: int = 4) -> list[dict]:
        """요소 아래에서 고를 수 있는 항목(이름이 있는 것)들."""
        raws, _ = self.scan(e, budget=budget, max_nodes=1500, depth=depth)
        return [d for d in raws if d["kind"] in kinds and d["name"]]

    def grid(self, e, offset: int = 0, max_rows: int = 50, budget: float = 6.0) -> dict:
        """표·목록을 줄과 칸으로 읽는다. 표 방식(Grid)을 지원하면 그것으로, 아니면 아래 요소를 줄·칸으로 본다."""
        U = self._U
        t0 = time.time()
        offset, max_rows = max(0, int(offset)), max(1, min(int(max_rows), 200))
        g = self._pattern(e, P_GRID, U.IUIAutomationGridPattern)
        cols: list[str] = []
        tp = self._pattern(e, P_TABLE, U.IUIAutomationTablePattern)
        if tp is not None:
            try:
                hs = tp.GetCurrentColumnHeaders()
                cols = [(hs.GetElement(i).CurrentName or "").strip() for i in range(hs.Length)]
            except Exception:  # noqa: BLE001
                cols = []
        if g is not None:
            try:
                nrow, ncol = int(g.CurrentRowCount), int(g.CurrentColumnCount)
            except Exception:  # noqa: BLE001
                nrow = ncol = 0
            if nrow > 0 and ncol > 0:
                rows, complete = [], True
                for r in range(offset, min(nrow, offset + max_rows)):
                    if time.time() - t0 > budget:
                        complete = False
                        break
                    row = []
                    for c in range(min(ncol, 40)):
                        try:
                            row.append(self._cell_text(g.GetItem(r, c)))
                        except Exception:  # noqa: BLE001
                            row.append("")
                    rows.append(row)
                if any(any(c for c in row) for row in rows) or not rows:
                    if not cols:
                        cols = self._header_names(e)
                    return {"columns": cols, "rows": rows, "total_rows": nrow, "offset": offset,
                            "has_more": offset + len(rows) < nrow, "complete": complete, "by": "grid"}
        # 표 방식이 없거나 칸이 비어 나옴: 아래 요소를 줄(행)·칸으로 본다
        raws, complete = self.scan(e, budget=max(1.0, budget - (time.time() - t0)), max_nodes=4000, depth=4)
        if not cols:
            cols = [d["name"] for d in raws if d["kind"] == "headeritem" and d["name"]]
        rows_all: list[list[str]] = []
        cur, row_depth = None, None
        for d in raws:
            if d["kind"] in ("header", "headeritem"):
                continue
            if row_depth is None and d["kind"] in ROW_KINDS and d["depth"] == 1:
                row_depth = 1
            if row_depth is not None and d["depth"] == row_depth and d["kind"] in ROW_KINDS:
                cur = {"name": d["name"], "cells": []}
                rows_all.append(cur)
            elif cur is not None and d["depth"] == row_depth + 1:
                cur["cells"].append(d["value"] or d["name"])
        table = [r["cells"] if r["cells"] else [r["name"]] for r in rows_all]
        return {"columns": cols, "rows": table[offset:offset + max_rows], "total_rows": len(table), "offset": offset,
                "has_more": offset + max_rows < len(table), "complete": complete, "by": "tree"}

    def _cell_text(self, cell) -> str:
        if cell is None:
            return ""
        v = self._pattern(cell, P_VALUE, self._U.IUIAutomationValuePattern)
        if v is not None:
            try:
                val = v.CurrentValue
                if val:
                    return str(val)
            except Exception:  # noqa: BLE001
                pass
        return (cell.CurrentName or "").strip()

    def _header_names(self, e) -> list[str]:
        raws, _ = self.scan(e, budget=1.5, max_nodes=300, depth=2)
        return [d["name"] for d in raws if d["kind"] == "headeritem" and d["name"]]

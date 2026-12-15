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


class UiaError(RuntimeError):
    pass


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

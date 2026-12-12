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
             only_interactive: bool = False) -> dict:
        self._init()
        U = self._U
        root = self._ui.ElementFromHandle(hwnd)
        walker = self._ui.ControlViewWalker
        self.elems = {}
        out: list[dict] = []
        q = (query or "").lower().strip()
        t0, visited = time.time(), 0
        stack = [root]
        capped = False
        while stack:
            if time.time() - t0 > budget or visited > 4000:
                capped = True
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
                if e.CurrentIsOffscreen:
                    continue
                kind = CONTROL_TYPES.get(e.CurrentControlType, "other")
                name = (e.CurrentName or "").strip()
                if only_interactive and kind not in INTERACTIVE:
                    continue
                if not name and kind not in INTERACTIVE:
                    continue
                if q and q not in name.lower():
                    continue
                item = {"kind": kind, "name": name[:100], "enabled": bool(e.CurrentIsEnabled)}
                secret = bool(e.CurrentIsPassword)
                if secret:
                    item["secret"] = True
                else:
                    v = self._pattern(e, P_VALUE, U.IUIAutomationValuePattern)
                    if v is not None and v.CurrentValue:
                        item["value"] = v.CurrentValue[:100]
                acts = self._actions(e)
                if acts:
                    item["actions"] = acts
                if kind in INTERACTIVE or acts or name:
                    n = len(out) + 1
                    item["n"] = n
                    self.elems[n] = e
                    out.append(item)
                    if len(out) >= limit:
                        capped = True
                        break
            except Exception:  # noqa: BLE001 - 요소가 사라지는 경우 등
                continue
        return {"elements": out, "truncated": capped, "visited": visited}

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
            res["value"] = (v.CurrentValue or "")[:4000]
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

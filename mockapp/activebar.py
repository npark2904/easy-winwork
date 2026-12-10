"""ActiveBar 흉내: 메뉴줄과 툴바를 직접 그리는 도킹 창(ABSActiveBarDockWnd). 자식 창이 없다."""
from __future__ import annotations

import ctypes

from . import core
from . import win32 as w

MENUS = ["코드관리", "Pool관리", "접수관리", "시험실", "수납관리", "성적서관리", "통계관리", "미수금관리", "Tool", "Help"]
MENU_ITEMS = {"접수관리": [(101, "접수_일반검사"), (102, "접수_IL_GENERAL"), (0, ""), (103, "접수조회(준비중)")]}
# (이름, 활성) — None은 구분선
TOOLS = [("등록", True), ("수정", False), ("삭제", False), ("조회", True), None,
         ("엑셀", True), ("인쇄", True), ("지움", True), None,
         ("특수문자", True), ("일일실적", True), ("종료", True), None,
         ("QR", True), ("QR2", True), ("QR현황", True)]

MENU_H = 20
TOOL_Y, TOOL_W, TOOL_H = 24, 58, 60
BAR_BG = w.RGB(176, 196, 240)


class DockBar(core.Win):
    kind = "bar"

    def __init__(self, app, name):
        self.app = app
        self.name = name
        self.items = []  # (kind, label, x, y, w, h, enabled, data)
        self.pressed = None
        if name == "DockTop":
            x = 4
            for m in MENUS:
                tw = sum(12 if ord(c) > 127 else 7 for c in m) + 14
                self.items.append(("menu", m, x, 0, tw, MENU_H, True, None))
                x += tw
            x = 8
            for t in TOOLS:
                if t is None:
                    x += 14
                    continue
                self.items.append(("tool", t[0], x, TOOL_Y, TOOL_W, TOOL_H, t[1], None))
                x += TOOL_W

    def item_rect(self, label):
        for it in self.items:
            if it[1] == label:
                return it[2:6]
        return None

    def hit(self, x, y):
        for i, it in enumerate(self.items):
            _, _, ix, iy, iw, ih, _, _ = it
            if ix <= x < ix + iw and iy <= y < iy + ih:
                return i
        return None

    def wndproc(self, msg, wp, lp):
        if msg == w.WM_PAINT:
            self.paint()
            return 0
        if msg == w.WM_ERASEBKGND:
            return 1
        if msg == w.WM_LBUTTONDOWN:
            x, y = w.get_xy(lp)
            self.pressed = self.hit(x, y)
            w.SetCapture(self.hwnd)
            self.invalidate()
            return 0
        if msg == w.WM_LBUTTONUP:
            w.ReleaseCapture()
            if self.app.options.strict_hittest:
                pt = w.POINT()
                w.GetCursorPos(ctypes.byref(pt))
                w.ScreenToClient(self.hwnd, ctypes.byref(pt))
                x, y = pt.x, pt.y
            else:
                x, y = w.get_xy(lp)
            idx = self.hit(x, y)
            pressed, self.pressed = self.pressed, None
            self.invalidate()
            if idx is not None and idx == pressed:
                it = self.items[idx]
                if it[6]:
                    self.activate(it)
            return 0
        return None

    def activate(self, it):
        kind, label, x, y, iw, ih = it[:6]
        if kind == "tool":
            self.app.on_tool(label)
        elif kind == "menu":
            items = MENU_ITEMS.get(label)
            if not items:
                return
            menu = w.CreatePopupMenu()
            for cid, text in items:
                if cid == 0:
                    w.AppendMenuW(menu, w.MF_SEPARATOR, 0, None)
                else:
                    w.AppendMenuW(menu, w.MF_STRING | (w.MF_GRAYED if cid == 103 else 0), cid, text)
            pt = w.POINT(x, y + ih)
            w.ClientToScreen(self.hwnd, ctypes.byref(pt))
            w.SetForegroundWindow(self.app.frame.hwnd)
            cmd = w.TrackPopupMenu(menu, w.TPM_RETURNCMD | w.TPM_LEFTALIGN | w.TPM_TOPALIGN, pt.x, pt.y, 0,
                                   self.app.frame.hwnd, None)
            w.DestroyMenu(menu)
            if cmd == 101:
                self.app.open_screen("general")
            elif cmd == 102:
                self.app.open_screen("il_general")
        elif kind == "mditab":
            self.app.activate_form(it[7])

    def paint(self):
        with w.Paint(self.hwnd) as (hdc, ps):
            cx, cy = w.client_size(self.hwnd)
            w.fill(hdc, 0, 0, cx, cy, BAR_BG, sys=False)
            w.SelectObject(hdc, core.font())
            if self.name == "DockTop":
                self.paint_top(hdc, cx, cy)
            elif self.name == "DockBottom":
                self.paint_bottom(hdc, cx, cy)

    def paint_top(self, hdc, cx, cy):
        w.line(hdc, 0, MENU_H + 1, cx, MENU_H + 1, w.RGB(140, 160, 210))
        for i, (kind, label, x, y, iw, ih, enabled, _) in enumerate(self.items):
            color = None if enabled else w.RGB(128, 128, 128)
            if i == self.pressed:
                w.edge(hdc, x, y, iw, ih, w.EDGE_SUNKEN)
            if kind == "menu":
                w.text_out(hdc, label, x, y, iw, ih, w.DT_CENTER | w.DT_VCENTER | w.DT_SINGLELINE, color)
            else:
                # 아이콘(원) + 글자
                fillc = w.RGB(250, 250, 250) if enabled else w.RGB(150, 160, 190)
                br = w.CreateSolidBrush(fillc)
                old = w.SelectObject(hdc, br)
                w.Ellipse(hdc, x + 17, y + 6, x + 41, y + 30)
                w.SelectObject(hdc, old)
                w.DeleteObject(br)
                w.text_out(hdc, label, x, y + 34, iw, 18, w.DT_CENTER | w.DT_VCENTER | w.DT_SINGLELINE, color)

    def paint_bottom(self, hdc, cx, cy):
        self.items = []
        x = 4
        active = self.app.active_form()
        for f in self.app.forms:
            tw = sum(12 if ord(c) > 127 else 7 for c in f.title) + 24
            self.items.append(("mditab", f.title, x, 2, tw, 20, True, f))
            if f is active:
                w.fill(hdc, x, 2, tw, 20, w.RGB(255, 170, 80), sys=False)
            w.edge(hdc, x, 2, tw, 20, w.EDGE_RAISED)
            w.text_out(hdc, f.title, x, 2, tw, 20, w.DT_CENTER | w.DT_VCENTER | w.DT_SINGLELINE)
            x += tw + 2
        w.fill(hdc, 0, cy - 22, cx, 22, w.COLOR_BTNFACE)
        w.text_out(hdc, "Ready", 4, cy - 22, 200, 22)
        import datetime as dt

        status = "Insert   Caps Lock   Num Lock   " + dt.date.today().isoformat()
        w.text_out(hdc, status, cx - 330, cy - 22, 326, 22, w.DT_RIGHT | w.DT_VCENTER | w.DT_SINGLELINE)

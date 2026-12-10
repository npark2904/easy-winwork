"""직접 그리는 컨트롤: SSTab, Spread 그리드, DTPicker, AfxWnd40 체크, 달력 팝업.

모두 UIA 패턴이 없는 Pane으로 보인다(실제 Fiti와 같음).
"""
from __future__ import annotations

import ctypes
import datetime as dt

from . import core
from . import win32 as w

SHIFT = -5000  # VB6 SSTab: 비활성 탭 컨트롤을 x축으로 -75000 twips(= -5000px) 이동


# ---------------------------------------------------------------- SSTab
class SSTab(core.Container):
    kind = "tab"
    HEADER = 20

    def __init__(self, tabs, active=0, label=""):
        super().__init__()
        self.tabs = list(tabs)
        self.active = active
        self.label = label
        self.members: list[tuple[object, int, int, int]] = []  # (obj, tab, base_x, y)

    def add_member(self, obj, tab, base_x, y):
        self.members.append((obj, tab, base_x, y))

    def offset_for(self, tab):
        return 0 if tab == self.active else SHIFT

    def apply(self):
        for obj, tab, bx, y in self.members:
            dx = self.offset_for(tab)
            if isinstance(obj, core.Label):
                obj.dx = dx
            else:
                w.SetWindowPos(obj.hwnd, None, bx + dx, y, 0, 0, w.SWP_NOSIZE | w.SWP_NOZORDER | w.SWP_NOACTIVATE)

    def select(self, i):
        if i == self.active or not (0 <= i < len(self.tabs)):
            return
        self.active = i
        self.apply()
        w.InvalidateRect(self.hwnd, None, True)
        if self.form is not None:
            self.form.on_tab_change(self, i)

    def header_rect(self, i):
        cx, _ = w.client_size(self.hwnd)
        n = len(self.tabs)
        x0 = cx * i // n
        x1 = cx * (i + 1) // n
        return x0, 0, x1 - x0, self.HEADER

    def wndproc(self, msg, wp, lp):
        if msg == w.WM_PAINT:
            with w.Paint(self.hwnd) as (hdc, ps):
                cx, cy = w.client_size(self.hwnd)
                w.fill(hdc, 0, 0, cx, cy, w.COLOR_BTNFACE)
                w.edge(hdc, 0, self.HEADER - 1, cx, cy - self.HEADER + 1, w.EDGE_RAISED)
                w.SelectObject(hdc, core.font())
                for i, t in enumerate(self.tabs):
                    x, y, tw, th = self.header_rect(i)
                    if i == self.active:
                        w.fill(hdc, x, y, tw, th + 1, w.COLOR_BTNFACE)
                        w.edge(hdc, x, y, tw, th + 2, w.EDGE_RAISED)
                        w.fill(hdc, x + 2, th - 2, tw - 4, 4, w.COLOR_BTNFACE)
                        w.text_out(hdc, t, x, y + 1, tw, th - 2, w.DT_CENTER | w.DT_VCENTER | w.DT_SINGLELINE)
                        w.text_out(hdc, t, x + 1, y + 1, tw, th - 2, w.DT_CENTER | w.DT_VCENTER | w.DT_SINGLELINE)
                    else:
                        w.edge(hdc, x + 1, y + 2, tw - 2, th - 2, w.EDGE_RAISED)
                        w.text_out(hdc, t, x, y + 2, tw, th - 3, w.DT_CENTER | w.DT_VCENTER | w.DT_SINGLELINE)
                self.draw_labels(hdc)
            return 0
        if msg == w.WM_ERASEBKGND:
            return 1
        if msg == w.WM_LBUTTONDOWN:
            x, y = w.get_xy(lp)
            if y < self.HEADER:
                cx, _ = w.client_size(self.hwnd)
                self.select(min(len(self.tabs) - 1, max(0, x * len(self.tabs) // max(cx, 1))))
            return 0
        return self.forward(msg, wp, lp)


# ---------------------------------------------------------------- Spread 그리드
class Spread(core.Win):
    """FarPoint Spread 흉내. 자식으로 실제 ScrollBar 창을 가진다."""

    kind = "grid"
    ROW_H = 18

    def __init__(self, key=None, label="", columns=(), rows=None, rowhdr=24, header_h=20,
                 on_activate=None, on_change=None, app=None):
        self.key, self.label = key, label
        self.columns = [c if isinstance(c, tuple) else (c, 80, False) for c in columns]
        self.rows: list[list[str]] = [list(r) for r in (rows or [])]
        self.rowhdr = rowhdr
        self.header_h = header_h
        self.cur = [0, self.first_editable_col()]
        self.top = 0
        self.edit: str | None = None
        self.on_activate = on_activate
        self.on_change = on_change
        self.app = app
        self.vscroll = None

    def first_editable_col(self):
        for i, c in enumerate(self.columns):
            if c[2]:
                return i
        return 0

    # 데이터
    def set_rows(self, rows):
        self.rows = [list(r) for r in rows]
        self.cur[0] = min(self.cur[0], max(0, len(self.rows) - 1))
        self.top = 0
        self.update_scroll()
        self.invalidate()

    def tsv(self) -> str:
        return "\r\n".join("\t".join(str(v) for v in r) for r in self.rows)

    def update_scroll(self):
        if not self.vscroll:
            return
        si = w.SCROLLINFO()
        si.cbSize = ctypes.sizeof(si)
        si.fMask = w.SIF_RANGE | w.SIF_PAGE | w.SIF_POS
        si.nMin, si.nMax = 0, max(0, len(self.rows) - 1)
        si.nPage = max(1, self.visible_rows())
        si.nPos = self.top
        w.SetScrollInfo(self.vscroll.hwnd, w.SB_CTL, ctypes.byref(si), True)

    def visible_rows(self):
        _, cy = w.client_size(self.hwnd)
        return max(1, (cy - self.header_h) // self.ROW_H)

    # 좌표
    def col_x(self, c):
        x = self.rowhdr
        for i in range(c):
            x += self.columns[i][1]
        return x

    def hit(self, x, y):
        if y < self.header_h:
            return None
        r = self.top + (y - self.header_h) // self.ROW_H
        if r >= len(self.rows):
            return None
        cx = self.rowhdr
        for c, col in enumerate(self.columns):
            if cx <= x < cx + col[1]:
                return r, c
            cx += col[1]
        return r, len(self.columns) - 1

    def ensure_visible(self):
        r = self.cur[0]
        n = self.visible_rows()
        if r < self.top:
            self.top = r
        elif r >= self.top + n:
            self.top = r - n + 1
        self.update_scroll()

    def commit(self):
        if self.edit is None:
            return
        r, c = self.cur
        if r < len(self.rows):
            self.rows[r][c] = self.edit
        self.edit = None
        self.invalidate()
        if self.on_change:
            self.on_change(self, r, c)
        elif self.form is not None:
            self.form.on_custom_change(self)

    def move(self, dr, dc):
        self.commit()
        if not self.rows:
            return
        self.cur[0] = max(0, min(len(self.rows) - 1, self.cur[0] + dr))
        self.cur[1] = max(0, min(len(self.columns) - 1, self.cur[1] + dc))
        self.ensure_visible()
        self.invalidate()

    def copy(self):
        if self.app is not None and not self.app.options.grid_copy:
            w.MessageBeep(0)
            return
        w.set_clipboard_text(self.hwnd, self.tsv())

    def wndproc(self, msg, wp, lp):
        if msg == w.WM_PAINT:
            self.paint()
            return 0
        if msg == w.WM_ERASEBKGND:
            return 1
        if msg == w.WM_GETDLGCODE:
            return w.DLGC_WANTARROWS | w.DLGC_WANTCHARS
        if msg in (w.WM_SETFOCUS, w.WM_KILLFOCUS):
            if msg == w.WM_KILLFOCUS:
                self.commit()
            self.invalidate()
            return 0
        if msg == w.WM_LBUTTONDOWN:
            w.SetFocus(self.hwnd)
            x, y = w.get_xy(lp)
            h = self.hit(x, y)
            if h:
                self.commit()
                self.cur = list(h)
                self.invalidate()
            return 0
        if msg == w.WM_LBUTTONDBLCLK:
            x, y = w.get_xy(lp)
            h = self.hit(x, y)
            if h and self.on_activate:
                self.cur = list(h)
                self.on_activate(self, h[0])
            return 0
        if msg == w.WM_KEYDOWN:
            ctrl = w.GetKeyState(w.VK_CONTROL) < 0
            if ctrl and wp == ord("C"):
                self.copy()
                return 0
            moves = {w.VK_UP: (-1, 0), w.VK_DOWN: (1, 0), w.VK_LEFT: (0, -1), w.VK_RIGHT: (0, 1),
                     w.VK_PRIOR: (-self.visible_rows(), 0), w.VK_NEXT: (self.visible_rows(), 0)}
            if wp in moves:
                self.move(*moves[wp])
                return 0
            if wp == w.VK_HOME:
                self.move(-len(self.rows), 0)
                return 0
            if wp == w.VK_END:
                self.move(len(self.rows), 0)
                return 0
            if wp == w.VK_RETURN:
                if self.edit is not None:
                    self.commit()
                elif self.on_activate and self.rows:
                    self.on_activate(self, self.cur[0])
                return 0
            if wp == w.VK_ESCAPE and self.edit is not None:
                self.edit = None
                self.invalidate()
                return 0
            if wp == w.VK_F2 and self.rows and self.columns[self.cur[1]][2]:
                self.edit = self.rows[self.cur[0]][self.cur[1]]
                self.invalidate()
                return 0
            if wp == w.VK_DELETE and self.rows and self.columns[self.cur[1]][2]:
                self.edit = ""
                self.commit()
                return 0
            return None
        if msg == w.WM_CHAR:
            if not self.rows or not self.columns[self.cur[1]][2]:
                return 0
            if wp == 8:
                if self.edit:
                    self.edit = self.edit[:-1]
                    self.invalidate()
                return 0
            if wp < 32:
                return 0
            self.edit = (self.edit or "") + chr(wp)
            self.invalidate()
            return 0
        if msg == w.WM_VSCROLL:
            code = w.loword(wp)
            n = self.visible_rows()
            if code == w.SB_LINEUP:
                self.top -= 1
            elif code == w.SB_LINEDOWN:
                self.top += 1
            elif code == w.SB_PAGEUP:
                self.top -= n
            elif code == w.SB_PAGEDOWN:
                self.top += n
            elif code in (w.SB_THUMBTRACK, w.SB_THUMBPOSITION):
                self.top = w.hiword(wp)
            self.top = max(0, min(self.top, max(0, len(self.rows) - n)))
            self.update_scroll()
            self.invalidate()
            return 0
        return None

    def paint(self):
        with w.Paint(self.hwnd) as (hdc, ps):
            cx, cy = w.client_size(self.hwnd)
            w.fill(hdc, 0, 0, cx, cy, w.RGB(192, 192, 192), sys=False)
            w.SelectObject(hdc, core.font())
            grid = w.RGB(160, 160, 160)
            hh = self.header_h
            # 머리글
            w.fill(hdc, 0, 0, cx, hh, w.COLOR_BTNFACE)
            if self.rowhdr:
                w.edge(hdc, 0, 0, self.rowhdr, hh, w.EDGE_RAISED)
            for i, (title, cw, _) in enumerate(self.columns):
                x = self.col_x(i)
                w.edge(hdc, x, 0, cw, hh, w.EDGE_RAISED)
                w.text_out(hdc, title, x + 1, 0, cw - 2, hh, w.DT_CENTER | w.DT_VCENTER | w.DT_SINGLELINE | w.DT_NOPREFIX)
            focused = w.hv(w.GetFocus()) == self.hwnd
            n = self.visible_rows() + 1
            for vi in range(n):
                r = self.top + vi
                if r >= len(self.rows):
                    break
                y = hh + vi * self.ROW_H
                if self.rowhdr:
                    w.fill(hdc, 0, y, self.rowhdr, self.ROW_H, w.COLOR_BTNFACE)
                    w.edge(hdc, 0, y, self.rowhdr, self.ROW_H, w.EDGE_RAISED)
                    w.text_out(hdc, str(r + 1), 0, y, self.rowhdr, self.ROW_H, w.DT_CENTER | w.DT_VCENTER | w.DT_SINGLELINE)
                for c, (title, cw, editable) in enumerate(self.columns):
                    x = self.col_x(c)
                    w.fill(hdc, x, y, cw, self.ROW_H, w.RGB(255, 255, 255), sys=False)
                    val = self.rows[r][c] if c < len(self.rows[r]) else ""
                    if [r, c] == self.cur and self.edit is not None:
                        val = self.edit + "|"
                    w.text_out(hdc, str(val), x + 2, y, cw - 4, self.ROW_H,
                               w.DT_LEFT | w.DT_VCENTER | w.DT_SINGLELINE | w.DT_NOPREFIX | w.DT_END_ELLIPSIS)
                    w.line(hdc, x + cw - 1, y, x + cw - 1, y + self.ROW_H, grid)
                    w.line(hdc, x, y + self.ROW_H - 1, x + cw, y + self.ROW_H - 1, grid)
                    if [r, c] == self.cur:
                        rr = w.RECT(x, y, x + cw, y + self.ROW_H)
                        br = w.CreateSolidBrush(w.RGB(0, 0, 0) if focused else w.RGB(128, 128, 128))
                        w.FrameRect(hdc, ctypes.byref(rr), br)
                        w.DeleteObject(br)


# ---------------------------------------------------------------- DTPicker
class DTPicker(core.Win):
    """DTPicker20WndClass 흉내. 창 글자 = 날짜. 외부 WM_SETTEXT는 무시한다."""

    kind = "date"
    BTN = 17

    def __init__(self, key=None, label="", value: dt.date | None = None):
        self.key, self.label = key, label
        self.date = value or dt.date.today()
        self.seg = 0
        self.buf = ""
        self._internal = False

    def fmt(self):
        return self.date.strftime("%Y-%m-%d")

    def set_date(self, d: dt.date, notify=True):
        self.date = d
        self._internal = True
        try:
            w.SetWindowTextW(self.hwnd, self.fmt())
        finally:
            self._internal = False
        self.invalidate()
        if notify and self.form is not None:
            self.form.on_custom_change(self)

    def _set_part(self, part, v):
        y, m, d = self.date.year, self.date.month, self.date.day
        if part == 0:
            y = max(1900, min(2999, v))
        elif part == 1:
            m = max(1, min(12, v))
        else:
            d = v
        import calendar

        last = calendar.monthrange(y, m)[1]
        d = max(1, min(last, d))
        self.set_date(dt.date(y, m, d))

    def seg_from_x(self, x):
        return 0 if x < 34 else (1 if x < 52 else 2)

    def wndproc(self, msg, wp, lp):
        if msg == w.WM_SETTEXT and not self._internal:
            return 0  # 외부에서 글자를 바꿀 수 없음
        if msg == w.WM_PAINT:
            self.paint()
            return 0
        if msg == w.WM_ERASEBKGND:
            return 1
        if msg == w.WM_GETDLGCODE:
            return w.DLGC_WANTARROWS | w.DLGC_WANTCHARS
        if msg == w.WM_SETFOCUS:
            self.buf = ""
            self.invalidate()
            return 0
        if msg == w.WM_KILLFOCUS:
            self.buf = ""
            self.invalidate()
            if self.form is not None:
                self.form.on_lost_focus(self)
            return 0
        if msg == w.WM_LBUTTONDOWN:
            w.SetFocus(self.hwnd)
            x, y = w.get_xy(lp)
            cx, _ = w.client_size(self.hwnd)
            if x >= cx - self.BTN:
                CalendarPopup(self).show()
            else:
                self.seg = self.seg_from_x(x)
                self.buf = ""
                self.invalidate()
            return 0
        if msg == w.WM_SYSKEYDOWN and wp == w.VK_DOWN:
            CalendarPopup(self).show()
            return 0
        if msg == w.WM_KEYDOWN:
            if wp == w.VK_F4:
                CalendarPopup(self).show()
            elif wp in (w.VK_LEFT, w.VK_RIGHT, w.VK_HOME, w.VK_END):
                if wp in (w.VK_HOME, w.VK_END):
                    self.seg = 0 if wp == w.VK_HOME else 2
                else:
                    self.seg = max(0, min(2, self.seg + (1 if wp == w.VK_RIGHT else -1)))
                self.buf = ""
                self.invalidate()
            elif wp in (w.VK_UP, w.VK_DOWN):
                step = 1 if wp == w.VK_UP else -1
                cur = (self.date.year, self.date.month, self.date.day)[self.seg]
                self._set_part(self.seg, cur + step)
            else:
                return None
            return 0
        if msg == w.WM_CHAR:
            ch = chr(wp)
            if ch in "-/.":
                self.seg = min(2, self.seg + 1)
                self.buf = ""
                self.invalidate()
            elif ch.isdigit():
                self.buf += ch
                v = int(self.buf)
                if self.seg == 0:
                    if len(self.buf) == 4:
                        self._set_part(0, v)
                        self.seg, self.buf = 1, ""
                    else:
                        self.invalidate()
                elif self.seg == 1:
                    if len(self.buf) == 2 or v > 1:
                        if v >= 1:
                            self._set_part(1, v)
                        self.seg, self.buf = 2, ""
                    else:
                        self.invalidate()
                else:
                    if len(self.buf) == 2 or v > 3:
                        if v >= 1:
                            self._set_part(2, v)
                        self.buf = ""
                    else:
                        self.invalidate()
            return 0
        return None

    def paint(self):
        with w.Paint(self.hwnd) as (hdc, ps):
            cx, cy = w.client_size(self.hwnd)
            enabled = w.IsWindowEnabled(self.hwnd)
            w.fill(hdc, 0, 0, cx, cy, w.COLOR_WINDOW if enabled else w.COLOR_BTNFACE)
            w.edge(hdc, 0, 0, cx, cy, w.EDGE_SUNKEN)
            w.SelectObject(hdc, core.font())
            parts = [self.date.strftime("%Y"), self.date.strftime("%m"), self.date.strftime("%d")]
            focused = w.hv(w.GetFocus()) == self.hwnd
            if focused and self.buf:
                parts[self.seg] = self.buf
            xs = [3, 34, 52]
            ws = [28, 14, 16]
            for i, p in enumerate(parts):
                color = None
                if focused and i == self.seg:
                    w.fill(hdc, xs[i], 3, ws[i], cy - 6, w.COLOR_HIGHLIGHT)
                    color = w.GetSysColor(w.COLOR_HIGHLIGHTTEXT)
                w.text_out(hdc, p, xs[i], 2, ws[i], cy - 4, w.DT_LEFT | w.DT_VCENTER | w.DT_SINGLELINE, color)
                if i < 2:
                    w.text_out(hdc, "-", xs[i] + ws[i] - 2, 2, 6, cy - 4, w.DT_LEFT | w.DT_VCENTER | w.DT_SINGLELINE)
            r = w.RECT(cx - self.BTN - 2, 2, cx - 2, cy - 2)
            w.DrawFrameControl(hdc, ctypes.byref(r), w.DFC_SCROLL, w.DFCS_SCROLLCOMBOBOX)


class CalendarPopup(core.Win):
    """DTPicker 드롭다운 달력(SysMonthCal32를 담은 팝업)."""

    CLASS = "MockDTCalendarPopup"
    _reg = False

    def __init__(self, dtp: DTPicker):
        self.dtp = dtp
        self.cal = 0

    def show(self):
        if not CalendarPopup._reg:
            icc = w.INITCOMMONCONTROLSEX(ctypes.sizeof(w.INITCOMMONCONTROLSEX), 0x100)  # ICC_DATE_CLASSES
            w.InitCommonControlsEx(ctypes.byref(icc))
            core.register_custom(self.CLASS)
            CalendarPopup._reg = True
        x, y, cx, cy = w.window_rect(self.dtp.hwnd)
        owner = w.GetAncestor(self.dtp.hwnd, w.GA_ROOT)
        core.create(self, self.CLASS, "", w.WS_POPUP | w.WS_BORDER, x, y + cy, 230, 170, owner,
                    ex=w.WS_EX_TOOLWINDOW)
        self.cal = w.hv(w.CreateWindowExW(0, "SysMonthCal32", "", w.WS_CHILD | w.WS_VISIBLE, 0, 0, 228, 168,
                                          self.hwnd, None, core.HINST, None))
        r = w.RECT()
        w.SendMessageW(self.cal, 0x1009, 0, ctypes.addressof(r))  # MCM_GETMINREQRECT
        if r.right > 0:
            w.MoveWindow(self.cal, 0, 0, r.right, r.bottom, True)
            w.MoveWindow(self.hwnd, x, y + cy, r.right + 2, r.bottom + 2, True)
        st = w.SYSTEMTIME(self.dtp.date.year, self.dtp.date.month, 0, self.dtp.date.day, 0, 0, 0, 0)
        w.SendMessageW(self.cal, 0x1002, 0, ctypes.addressof(st))  # MCM_SETCURSEL
        w.ShowWindow(self.hwnd, w.SW_SHOW)
        w.SetFocus(self.cal)

    def close(self):
        if self.hwnd and w.IsWindow(self.hwnd):
            h = self.hwnd
            self.hwnd = 0
            w.DestroyWindow(h)
            w.SetFocus(self.dtp.hwnd)

    def wndproc(self, msg, wp, lp):
        if msg == w.WM_NOTIFY:
            nm = ctypes.cast(lp, ctypes.POINTER(w.NMHDR)).contents
            code = ctypes.c_int32(nm.code).value
            if code in (-746, -742):  # MCN_SELECT (신·구 SDK 값)
                sel = ctypes.cast(lp, ctypes.POINTER(w.NMSELCHANGE)).contents.stSelStart
                self.dtp.set_date(dt.date(sel.wYear, sel.wMonth, sel.wDay))
                self.close()
            return 0
        if msg == w.WM_ACTIVATE and w.loword(wp) == 0:
            w.PostMessageW(self.hwnd, w.WM_CLOSE, 0, 0)
            return 0
        if msg == w.WM_CLOSE:
            self.close()
            return 0
        return None


# ---------------------------------------------------------------- AfxWnd40 체크
class AfxCheck(core.Win):
    """AfxWnd40 체크 컨트롤 흉내. 창 글자 = 라벨. BM_* 메시지는 무시한다."""

    kind = "check"

    def __init__(self, key=None, label="", checked=False):
        self.key, self.label = key, label
        self.checked = checked
        self._down = False

    def toggle(self):
        if not w.IsWindowEnabled(self.hwnd):
            return
        self.checked = not self.checked
        self.invalidate()
        if self.form is not None:
            self.form.on_custom_change(self)

    def set_checked(self, v: bool):
        self.checked = bool(v)
        self.invalidate()

    def wndproc(self, msg, wp, lp):
        if msg == w.WM_PAINT:
            with w.Paint(self.hwnd) as (hdc, ps):
                cx, cy = w.client_size(self.hwnd)
                w.fill(hdc, 0, 0, cx, cy, w.COLOR_BTNFACE)
                b = min(13, cy)
                r = w.RECT(0, (cy - b) // 2, b, (cy - b) // 2 + b)
                st = w.DFCS_BUTTONCHECK | (w.DFCS_CHECKED if self.checked else 0)
                if not w.IsWindowEnabled(self.hwnd):
                    st |= w.DFCS_INACTIVE
                w.DrawFrameControl(hdc, ctypes.byref(r), w.DFC_BUTTON, st)
                w.SelectObject(hdc, core.font())
                w.text_out(hdc, self.text(), b + 3, 0, cx - b - 3, cy)
                if w.hv(w.GetFocus()) == self.hwnd:
                    fr = w.RECT(b + 2, 0, cx, cy)
                    w.DrawFocusRect(hdc, ctypes.byref(fr))
            return 0
        if msg == w.WM_ERASEBKGND:
            return 1
        if msg in (w.WM_SETFOCUS, w.WM_KILLFOCUS):
            self.invalidate()
            if msg == w.WM_KILLFOCUS and self.form is not None:
                self.form.on_lost_focus(self)
            return 0
        if msg == w.WM_LBUTTONDOWN:
            w.SetFocus(self.hwnd)
            self._down = True
            return 0
        if msg == w.WM_LBUTTONUP:
            if self._down:
                self._down = False
                x, y = w.get_xy(lp)
                cx, cy = w.client_size(self.hwnd)
                if 0 <= x < cx and 0 <= y < cy:
                    self.toggle()
            return 0
        if msg == w.WM_GETDLGCODE:
            return w.DLGC_WANTCHARS
        if msg == w.WM_KEYDOWN and wp == w.VK_SPACE:
            self.toggle()
            return 0
        return None

"""창 클래스 등록, 창 객체 매핑, 기본 컨트롤(VB6 슈퍼클래스), 라벨.

VB6처럼 표준 EDIT/COMBOBOX/BUTTON을 ThunderRT6* 이름으로 슈퍼클래싱한다.
원래 창 프로시저를 그대로 호출하므로 UIA는 이 컨트롤들을 Edit/ComboBox/Button/Group으로 인식한다.
"""
from __future__ import annotations

import ctypes
import sys
import traceback

from . import win32 as w

HINST = w.GetModuleHandleW(None)
WINDOWS: dict[int, "Win"] = {}
_PENDING: list["Win"] = []
_KEEP: list = []  # 콜백 객체가 GC되지 않게 보관
_ORIG: dict[str, int] = {}
_FONT = None


def font():
    global _FONT
    if _FONT is None:
        # VB6 한글 기본 글꼴: 굴림 9pt (96 DPI에서 높이 12px)
        _FONT = w.CreateFontW(-12, 0, 0, 0, 400, 0, 0, 0, 129, 0, 0, 0, 0, "굴림")
    return _FONT


_MEASURE_DC = None


def measure(text: str) -> int:
    """기본 글꼴로 그린 글자의 폭(px)."""
    global _MEASURE_DC
    if _MEASURE_DC is None:
        _MEASURE_DC = w.CreateCompatibleDC(None)
        w.SelectObject(_MEASURE_DC, font())
    sz = w.SIZE()
    w.GetTextExtentPoint32W(_MEASURE_DC, text, len(text), ctypes.byref(sz))
    return sz.cx


def log_exc():
    traceback.print_exc(file=sys.stderr)


# ---------------------------------------------------------------- 창 객체 기본형
class Win:
    """하나의 Win32 창에 대응하는 파이썬 객체."""

    hwnd: int = 0
    form = None  # 소속 폼(Form)
    key: str | None = None  # 내부 값(모델) 이름
    label: str = ""  # 사람이 읽는 이름(라벨 글자)
    kind: str = "other"

    # default(msg, wp, lp)를 정의하면 기본 처리 대신 그것을 부른다(MDI 프레임/자식용)
    default = None

    def wndproc(self, msg, wp, lp):  # None이면 기본 처리
        return None

    # 공통 도우미
    def text(self) -> str:
        return w.get_text(self.hwnd)

    def send(self, msg, wp=0, lp=0):
        return w.SendMessageW(self.hwnd, msg, wp, lp)

    def invalidate(self):
        w.InvalidateRect(self.hwnd, None, True)


def _dispatch(h, msg, wp, lp, fallback):
    h = w.hv(h)
    obj = WINDOWS.get(h)
    if obj is None and _PENDING:
        obj = _PENDING[-1]
        obj.hwnd = h
        WINDOWS[h] = obj
        _PENDING.pop()
    if obj is not None:
        try:
            r = obj.wndproc(msg, wp, lp)
            if r is not None:
                return r
        except Exception:
            log_exc()
        if msg == w.WM_NCDESTROY:
            WINDOWS.pop(h, None)
        if obj.default is not None:
            return obj.default(msg, wp, lp)
    return fallback(h, msg, wp, lp)


def register_custom(name: str, style=w.CS_DBLCLKS, bg=w.COLOR_BTNFACE + 1, cursor=True):
    def proc(h, msg, wp, lp):
        return _dispatch(h, msg, wp, lp, w.DefWindowProcW)

    cb = w.WNDPROC(proc)
    _KEEP.append(cb)
    wc = w.WNDCLASSEXW()
    wc.cbSize = ctypes.sizeof(wc)
    wc.style = style
    wc.lpfnWndProc = ctypes.cast(cb, ctypes.c_void_p).value
    wc.hInstance = HINST
    wc.hCursor = w.LoadCursorW(None, ctypes.c_void_p(w.IDC_ARROW)) if cursor else None
    wc.hbrBackground = bg
    wc.lpszClassName = name
    if not w.RegisterClassExW(ctypes.byref(wc)):
        raise OSError("RegisterClassExW 실패: %s (%d)" % (name, ctypes.get_last_error()))


def register_super(name: str, base: str):
    """표준 컨트롤 base를 name으로 슈퍼클래싱한다."""
    wc = w.WNDCLASSEXW()
    wc.cbSize = ctypes.sizeof(wc)
    if not w.GetClassInfoExW(None, base, ctypes.byref(wc)):
        raise OSError("GetClassInfoExW 실패: " + base)
    orig = wc.lpfnWndProc
    _ORIG[name] = orig

    def fallback(h, msg, wp, lp):
        return w.CallWindowProcW(orig, h, msg, wp, lp)

    def proc(h, msg, wp, lp):
        return _dispatch(h, msg, wp, lp, fallback)

    cb = w.WNDPROC(proc)
    _KEEP.append(cb)
    wc.lpfnWndProc = ctypes.cast(cb, ctypes.c_void_p).value
    wc.hInstance = HINST
    wc.lpszClassName = name
    wc.style &= ~w.CS_GLOBALCLASS
    if not w.RegisterClassExW(ctypes.byref(wc)):
        raise OSError("RegisterClassExW 실패: %s (%d)" % (name, ctypes.get_last_error()))


def create(obj: Win, cls: str, text: str, style: int, x: int, y: int, cx: int, cy: int,
           parent: int, cid: int = 0, ex: int = 0, param=None) -> int:
    _PENDING.append(obj)
    h = w.CreateWindowExW(ex, cls, text, style, x, y, cx, cy, parent, ctypes.c_void_p(cid) if cid else None,
                          HINST, param)
    if _PENDING and _PENDING[-1] is obj:
        _PENDING.pop()
    h = w.hv(h)
    if not h:
        raise OSError("CreateWindowExW 실패: %s (%d)" % (cls, ctypes.get_last_error()))
    obj.hwnd = h
    WINDOWS[h] = obj
    w.SendMessageW(h, w.WM_SETFONT, font(), 0)
    return h


_registered = False


def register_all():
    global _registered
    if _registered:
        return
    register_super("ThunderRT6TextBox", "EDIT")
    register_super("ThunderRT6ComboBox", "COMBOBOX")
    register_super("ThunderRT6CommandButton", "BUTTON")
    register_super("ThunderRT6Frame", "BUTTON")
    _registered = True


# ---------------------------------------------------------------- 라벨 (창이 아님)
class Label:
    """VB6 Label: 창 핸들이 없고 컨테이너가 직접 그린다."""

    def __init__(self, text, x, y, w_, h_=14, align="left", tab=None):
        self.text, self.x, self.y, self.w, self.h = text, x, y, w_, h_
        self.align = align
        self.tab = tab  # SSTab 소속이면 탭 번호
        self.dx = 0  # SSTab이 비활성일 때 -5000

    def draw(self, hdc):
        flags = {"left": w.DT_LEFT, "right": w.DT_RIGHT, "center": w.DT_CENTER}[self.align]
        w.text_out(hdc, self.text, self.x + self.dx, self.y, self.w, self.h,
                   flags | w.DT_VCENTER | w.DT_SINGLELINE | w.DT_NOPREFIX)


class Container(Win):
    """라벨을 그리고, 자식 컨트롤의 알림(WM_COMMAND 등)을 폼으로 넘기는 창."""

    def __init__(self):
        self.labels: list[Label] = []
        self.children: list[Win] = []
        self.abs = (0, 0)  # 폼 클라이언트 기준, 활성 상태일 때의 좌표

    def draw_labels(self, hdc):
        w.SelectObject(hdc, font())
        for lb in self.labels:
            lb.draw(hdc)

    def forward(self, msg, wp, lp):
        if msg == w.WM_COMMAND and lp:
            obj = WINDOWS.get(lp)
            if obj is not None and obj.form is not None:
                obj.form.on_command(obj, w.hiword(wp))
            return 0
        if msg == w.WM_DRAWITEM:
            dis = ctypes.cast(lp, ctypes.POINTER(w.DRAWITEMSTRUCT)).contents
            obj = WINDOWS.get(w.hv(dis.hwndItem))
            if obj is not None and hasattr(obj, "draw_item"):
                obj.draw_item(dis)
                return 1
        if msg in (w.WM_HSCROLL, w.WM_VSCROLL) and lp:
            return None
        return None


# ---------------------------------------------------------------- VB6 표준 컨트롤
class TextBox(Win):
    """ThunderRT6TextBox. number=True면 KeyPress에서 숫자 외 글자를 거부(타이핑일 때만)."""

    kind = "text"

    def __init__(self, key=None, label="", number=False, decimals=None, lookup=None, multiline=False):
        self.key, self.label = key, label
        self.number, self.decimals = number, decimals
        self.lookup = lookup  # dict(source=..., code_key=..., ...)
        self.multiline = multiline

    def wndproc(self, msg, wp, lp):
        if msg == w.WM_CHAR and self.number:
            ch = chr(wp) if wp < 0x110000 else ""
            if not (ch.isdigit() or ch in ".-" or wp in (8, 3, 22, 24, 1)):
                w.MessageBeep(0)
                return 0  # VB6 KeyPress에서 KeyAscii = 0
        if msg == w.WM_KEYDOWN and wp == w.VK_RETURN and self.form is not None and not self.multiline:
            self.form.on_enter(self)
        return None

    def set(self, value: str):
        w.SetWindowTextW(self.hwnd, value)


class ComboBox(Win):
    kind = "combo"

    def __init__(self, key=None, label="", options=(), default=""):
        self.key, self.label = key, label
        self.options = list(options)
        self.default_value = default

    def fill(self, options, select=""):
        self.options = list(options)
        self.send(w.CB_RESETCONTENT)
        for o in self.options:
            buf = ctypes.create_unicode_buffer(o)
            w.SendMessageW(self.hwnd, w.CB_ADDSTRING, 0, ctypes.addressof(buf))
        self.select_text(select)

    def select_text(self, value) -> bool:
        idx = self.options.index(value) if value in self.options else -1
        self.send(w.CB_SETCURSEL, idx if idx >= 0 else (2 ** (8 * ctypes.sizeof(ctypes.c_size_t)) - 1))
        return idx >= 0

    def current(self) -> str:
        i = self.send(w.CB_GETCURSEL)
        if i < 0 or i >= len(self.options):
            return ""
        return self.options[i]


class CommandButton(Win):
    """ThunderRT6CommandButton, 또는 일반 Button(cls='Button'). search=True면 돋보기(이름 없음)."""

    kind = "button"

    def __init__(self, label="", on_click=None, search=False, danger=False):
        self.label = label
        self.on_click = on_click
        self.search = search
        self.danger = danger

    def draw_item(self, dis):
        hdc = dis.hDC
        r = dis.rcItem
        x, y, cx, cy = r.left, r.top, r.right - r.left, r.bottom - r.top
        w.fill(hdc, x, y, cx, cy, w.COLOR_BTNFACE)
        pressed = dis.itemState & w.ODS_SELECTED
        w.edge(hdc, x, y, cx, cy, w.EDGE_SUNKEN if pressed else w.EDGE_RAISED)
        # 돋보기 그림
        c = w.GetSysColor(w.COLOR_BTNTEXT) if not dis.itemState & w.ODS_DISABLED else w.GetSysColor(w.COLOR_GRAYTEXT)
        pen = w.CreatePen(0, 1, c)
        old = w.SelectObject(hdc, pen)
        oldb = w.SelectObject(hdc, w.GetStockObject(w.NULL_BRUSH))
        mx, my = x + cx // 2 - 2, y + cy // 2 - 2
        w.Ellipse(hdc, mx - 4, my - 4, mx + 4, my + 4)
        w.MoveToEx(hdc, mx + 3, my + 3, None)
        w.LineTo(hdc, mx + 7, my + 7)
        w.SelectObject(hdc, oldb)
        w.SelectObject(hdc, old)
        w.DeleteObject(pen)


class Frame(Container):
    """ThunderRT6Frame (BUTTON BS_GROUPBOX 슈퍼클래스). 라벨을 그리고 알림을 폼으로 넘긴다."""

    kind = "frame"

    def __init__(self, label=""):
        super().__init__()
        self.label = label

    def wndproc(self, msg, wp, lp):
        if msg == w.WM_ERASEBKGND:
            cx, cy = w.client_size(self.hwnd)
            w.fill(wp, 0, 0, cx, cy, w.COLOR_BTNFACE)
            return 1
        if msg == w.WM_PAINT:
            w.CallWindowProcW(_ORIG["ThunderRT6Frame"], self.hwnd, msg, wp, lp)
            if self.labels:
                hdc = w.GetDC(self.hwnd)
                self.draw_labels(hdc)
                w.ReleaseDC(self.hwnd, hdc)
            return 0
        return self.forward(msg, wp, lp)


class ScrollBarWin(Win):
    kind = "scrollbar"

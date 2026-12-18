"""워커용 저수준 Win32 도우미(ctypes). 32bit/64bit Python 모두에서 동작한다.

- 대상 창에 보내는 메시지는 SendMessageTimeout을 써서, 대상이 멈춰도 워커가 멈추지 않게 한다.
- 이 모듈은 에이전트(AI)에 직접 노출하지 않는다. 의미 단위 도구(tools.py)만 이것을 쓴다.
"""
from __future__ import annotations

import ctypes
import struct
import threading
import time
import zlib
from contextlib import contextmanager
from ctypes import wintypes as wt
from dataclasses import dataclass

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

LRESULT = ctypes.c_ssize_t
WPARAM = ctypes.c_size_t
LPARAM = ctypes.c_ssize_t
HWND = wt.HWND
ULONG_PTR = ctypes.c_size_t

WM_SETTEXT, WM_GETTEXT, WM_GETTEXTLENGTH, WM_CLOSE = 0x000C, 0x000D, 0x000E, 0x0010
WM_KEYDOWN, WM_KEYUP, WM_CHAR, WM_COMMAND = 0x0100, 0x0101, 0x0102, 0x0111
WM_SYSKEYDOWN, WM_SYSKEYUP = 0x0104, 0x0105
WM_LBUTTONDOWN, WM_LBUTTONUP, WM_LBUTTONDBLCLK, WM_MOUSEMOVE = 0x0201, 0x0202, 0x0203, 0x0200
WM_KILLFOCUS, WM_SETFOCUS = 0x0008, 0x0007
BM_CLICK, BM_GETCHECK = 0x00F5, 0x00F0
CB_GETCOUNT, CB_GETCURSEL, CB_GETLBTEXT, CB_GETLBTEXTLEN = 0x0146, 0x0147, 0x0148, 0x0149
CB_SETCURSEL, CB_SHOWDROPDOWN, CB_FINDSTRINGEXACT, CB_GETDROPPEDSTATE = 0x014E, 0x014F, 0x0158, 0x0157
CBN_SELCHANGE = 1
EM_SETSEL = 0x00B1
MN_GETHMENU = 0x01E1
WM_NULL, WM_HOTKEY, WM_QUIT, WM_MDIGETACTIVE = 0x0000, 0x0312, 0x0012, 0x0229
MOD_ALT, MOD_CONTROL, MOD_NOREPEAT = 0x1, 0x2, 0x4000
MF_BYPOSITION, MF_SEPARATOR = 0x400, 0x800
SMTO_ABORTIFHUNG, SMTO_BLOCK = 0x0002, 0x0001
GWL_STYLE, GWL_EXSTYLE = -16, -20
WS_EX_LAYERED, WS_EX_TRANSPARENT, LWA_ALPHA = 0x00080000, 0x00000020, 0x2
SW_SHOWNOACTIVATE, SW_SHOWMINNOACTIVE = 4, 7
RDW_INVALIDATE, RDW_ERASE, RDW_FRAME, RDW_ALLCHILDREN = 0x1, 0x4, 0x400, 0x80
WS_DISABLED, WS_VISIBLE, ES_PASSWORD, ES_MULTILINE = 0x08000000, 0x10000000, 0x20, 0x4
GA_PARENT, GA_ROOT, GA_ROOTOWNER = 1, 2, 3
GW_OWNER = 4
VK_TAB, VK_RETURN, VK_SHIFT, VK_CONTROL, VK_MENU, VK_ESCAPE, VK_SPACE = 9, 13, 0x10, 0x11, 0x12, 0x1B, 0x20
VK_END, VK_HOME, VK_LEFT, VK_UP, VK_RIGHT, VK_DOWN, VK_DELETE, VK_BACK = 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2E, 8
VK_F4 = 0x73
CF_UNICODETEXT = 13
INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
KEYEVENTF_KEYUP, KEYEVENTF_UNICODE = 0x2, 0x4
MOUSEEVENTF_MOVE, MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP, MOUSEEVENTF_ABSOLUTE = 1, 2, 4, 0x8000
MOUSEEVENTF_VIRTUALDESK = 0x4000


class RECT(ctypes.Structure):
    _fields_ = [("left", wt.LONG), ("top", wt.LONG), ("right", wt.LONG), ("bottom", wt.LONG)]


class POINT(ctypes.Structure):
    _fields_ = [("x", wt.LONG), ("y", wt.LONG)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD), ("time", wt.DWORD),
                ("dwExtraInfo", ULONG_PTR)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("pad", ctypes.c_byte * 32)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("u", _INPUTUNION)]


class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.UINT), ("dwTime", wt.DWORD)]


class WINDOWPLACEMENT(ctypes.Structure):
    _fields_ = [("length", wt.UINT), ("flags", wt.UINT), ("showCmd", wt.UINT), ("ptMinPosition", POINT),
                ("ptMaxPosition", POINT), ("rcNormalPosition", RECT)]


def _f(dll, name, res, *args):
    fn = getattr(dll, name)
    fn.restype = res
    fn.argtypes = list(args)
    return fn


WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, HWND, LPARAM)
EnumWindows = _f(user32, "EnumWindows", wt.BOOL, WNDENUMPROC, LPARAM)
EnumChildWindows = _f(user32, "EnumChildWindows", wt.BOOL, HWND, WNDENUMPROC, LPARAM)
FindWindowW = _f(user32, "FindWindowW", HWND, wt.LPCWSTR, wt.LPCWSTR)
GetClassNameW = _f(user32, "GetClassNameW", ctypes.c_int, HWND, wt.LPWSTR, ctypes.c_int)
InternalGetWindowText = _f(user32, "InternalGetWindowText", ctypes.c_int, HWND, wt.LPWSTR, ctypes.c_int)
GetWindowRect = _f(user32, "GetWindowRect", wt.BOOL, HWND, ctypes.POINTER(RECT))
GetClientRect = _f(user32, "GetClientRect", wt.BOOL, HWND, ctypes.POINTER(RECT))
MapWindowPoints = _f(user32, "MapWindowPoints", ctypes.c_int, HWND, HWND, ctypes.POINTER(POINT), wt.UINT)
ClientToScreen = _f(user32, "ClientToScreen", wt.BOOL, HWND, ctypes.POINTER(POINT))
ScreenToClient = _f(user32, "ScreenToClient", wt.BOOL, HWND, ctypes.POINTER(POINT))
IsWindow = _f(user32, "IsWindow", wt.BOOL, HWND)
IsWindowVisible = _f(user32, "IsWindowVisible", wt.BOOL, HWND)
IsWindowEnabled = _f(user32, "IsWindowEnabled", wt.BOOL, HWND)
IsIconic = _f(user32, "IsIconic", wt.BOOL, HWND)
GetParent = _f(user32, "GetParent", HWND, HWND)
GetAncestor = _f(user32, "GetAncestor", HWND, HWND, wt.UINT)
GetWindow = _f(user32, "GetWindow", HWND, HWND, wt.UINT)
GetDlgCtrlID = _f(user32, "GetDlgCtrlID", ctypes.c_int, HWND)
GetWindowThreadProcessId = _f(user32, "GetWindowThreadProcessId", wt.DWORD, HWND, ctypes.POINTER(wt.DWORD))
GetWindowLongW = _f(user32, "GetWindowLongW", wt.LONG, HWND, ctypes.c_int)
SetWindowLongW = _f(user32, "SetWindowLongW", wt.LONG, HWND, ctypes.c_int, wt.LONG)
SetLayeredWindowAttributes = _f(user32, "SetLayeredWindowAttributes", wt.BOOL, HWND, wt.DWORD, ctypes.c_ubyte,
                                wt.DWORD)
GetLayeredWindowAttributes = _f(user32, "GetLayeredWindowAttributes", wt.BOOL, HWND, ctypes.POINTER(wt.DWORD),
                                ctypes.POINTER(ctypes.c_ubyte), ctypes.POINTER(wt.DWORD))
GetWindowPlacement = _f(user32, "GetWindowPlacement", wt.BOOL, HWND, ctypes.POINTER(WINDOWPLACEMENT))
SetWindowPlacement = _f(user32, "SetWindowPlacement", wt.BOOL, HWND, ctypes.POINTER(WINDOWPLACEMENT))
RedrawWindow = _f(user32, "RedrawWindow", wt.BOOL, HWND, ctypes.c_void_p, ctypes.c_void_p, wt.UINT)
GetLastInputInfo = _f(user32, "GetLastInputInfo", wt.BOOL, ctypes.POINTER(LASTINPUTINFO))
GetTickCount = _f(kernel32, "GetTickCount", wt.DWORD)
SendMessageTimeoutW = _f(user32, "SendMessageTimeoutW", LRESULT, HWND, wt.UINT, WPARAM, LPARAM, wt.UINT, wt.UINT,
                         ctypes.POINTER(ULONG_PTR))
PostMessageW = _f(user32, "PostMessageW", wt.BOOL, HWND, wt.UINT, WPARAM, LPARAM)
RegisterWindowMessageW = _f(user32, "RegisterWindowMessageW", wt.UINT, wt.LPCWSTR)
AttachThreadInput = _f(user32, "AttachThreadInput", wt.BOOL, wt.DWORD, wt.DWORD, wt.BOOL)
GetCurrentThreadId = _f(kernel32, "GetCurrentThreadId", wt.DWORD)
GetCurrentProcessId = _f(kernel32, "GetCurrentProcessId", wt.DWORD)
kernel32.OpenProcess.restype = wt.HANDLE
kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
kernel32.CloseHandle.argtypes = [wt.HANDLE]
SetFocus = _f(user32, "SetFocus", HWND, HWND)
GetFocus = _f(user32, "GetFocus", HWND)
SetForegroundWindow = _f(user32, "SetForegroundWindow", wt.BOOL, HWND)
GetForegroundWindow = _f(user32, "GetForegroundWindow", HWND)
BringWindowToTop = _f(user32, "BringWindowToTop", wt.BOOL, HWND)
ShowWindow = _f(user32, "ShowWindow", wt.BOOL, HWND, ctypes.c_int)
SendInput = _f(user32, "SendInput", wt.UINT, wt.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
SetCursorPos = _f(user32, "SetCursorPos", wt.BOOL, ctypes.c_int, ctypes.c_int)
GetCursorPos = _f(user32, "GetCursorPos", wt.BOOL, ctypes.POINTER(POINT))
GetAsyncKeyState = _f(user32, "GetAsyncKeyState", ctypes.c_short, ctypes.c_int)
GetSystemMetrics = _f(user32, "GetSystemMetrics", ctypes.c_int, ctypes.c_int)
VkKeyScanW = _f(user32, "VkKeyScanW", ctypes.c_short, wt.WCHAR)
MapVirtualKeyW = _f(user32, "MapVirtualKeyW", wt.UINT, wt.UINT, wt.UINT)
OpenClipboard = _f(user32, "OpenClipboard", wt.BOOL, HWND)
CloseClipboard = _f(user32, "CloseClipboard", wt.BOOL)
EmptyClipboard = _f(user32, "EmptyClipboard", wt.BOOL)
EnumClipboardFormats = _f(user32, "EnumClipboardFormats", wt.UINT, wt.UINT)
GetClipboardFormatNameW = _f(user32, "GetClipboardFormatNameW", ctypes.c_int, wt.UINT, wt.LPWSTR, ctypes.c_int)
RegisterClipboardFormatW = _f(user32, "RegisterClipboardFormatW", wt.UINT, wt.LPCWSTR)
GlobalSize = _f(kernel32, "GlobalSize", ctypes.c_size_t, wt.HGLOBAL)
GetClipboardData = _f(user32, "GetClipboardData", wt.HANDLE, wt.UINT)
SetClipboardData = _f(user32, "SetClipboardData", wt.HANDLE, wt.UINT, wt.HANDLE)
GetClipboardSequenceNumber = _f(user32, "GetClipboardSequenceNumber", wt.DWORD)
GetClipboardOwner = _f(user32, "GetClipboardOwner", HWND)
GetOpenClipboardWindow = _f(user32, "GetOpenClipboardWindow", HWND)
GlobalLock = _f(kernel32, "GlobalLock", ctypes.c_void_p, wt.HGLOBAL)
GlobalUnlock = _f(kernel32, "GlobalUnlock", wt.BOOL, wt.HGLOBAL)
GlobalAlloc = _f(kernel32, "GlobalAlloc", wt.HGLOBAL, wt.UINT, ctypes.c_size_t)
GetMenuItemCount = _f(user32, "GetMenuItemCount", ctypes.c_int, wt.HMENU)
GetMenuState = _f(user32, "GetMenuState", wt.UINT, wt.HMENU, wt.UINT, wt.UINT)
GetMenuStringW = _f(user32, "GetMenuStringW", ctypes.c_int, wt.HMENU, wt.UINT, wt.LPWSTR, ctypes.c_int, wt.UINT)
GetMenu = _f(user32, "GetMenu", wt.HMENU, HWND)
GetSubMenu = _f(user32, "GetSubMenu", wt.HMENU, wt.HMENU, ctypes.c_int)
GetMenuItemID = _f(user32, "GetMenuItemID", wt.UINT, wt.HMENU, ctypes.c_int)
IsHungAppWindow = _f(user32, "IsHungAppWindow", wt.BOOL, HWND)
RealGetWindowClassW = _f(user32, "RealGetWindowClassW", wt.UINT, HWND, wt.LPWSTR, wt.UINT)


def real_class(h) -> str:
    """표준 컨트롤을 이름만 바꿔 만든 창(델파이 TEdit, VB6 ThunderTextBox 등)의 바탕 클래스 이름. 못 얻으면 빈 글자."""
    buf = ctypes.create_unicode_buffer(128)
    try:
        n = RealGetWindowClassW(h, buf, 128)
    except Exception:  # noqa: BLE001
        return ""
    return buf.value if n else ""
PrintWindow = _f(user32, "PrintWindow", wt.BOOL, HWND, wt.HDC, wt.UINT)
GetDC = _f(user32, "GetDC", wt.HDC, HWND)
ReleaseDC = _f(user32, "ReleaseDC", ctypes.c_int, HWND, wt.HDC)
CreateCompatibleDC = _f(gdi32, "CreateCompatibleDC", wt.HDC, wt.HDC)
CreateCompatibleBitmap = _f(gdi32, "CreateCompatibleBitmap", wt.HBITMAP, wt.HDC, ctypes.c_int, ctypes.c_int)
SelectObject = _f(gdi32, "SelectObject", wt.HGDIOBJ, wt.HDC, wt.HGDIOBJ)
DeleteObject = _f(gdi32, "DeleteObject", wt.BOOL, wt.HGDIOBJ)
DeleteDC = _f(gdi32, "DeleteDC", wt.BOOL, wt.HDC)
BitBlt = _f(gdi32, "BitBlt", wt.BOOL, wt.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.HDC,
            ctypes.c_int, ctypes.c_int, wt.DWORD)
GetKeyboardState = _f(user32, "GetKeyboardState", wt.BOOL, ctypes.POINTER(ctypes.c_ubyte))
SetKeyboardState = _f(user32, "SetKeyboardState", wt.BOOL, ctypes.POINTER(ctypes.c_ubyte))
RegisterHotKey = _f(user32, "RegisterHotKey", wt.BOOL, HWND, ctypes.c_int, wt.UINT, wt.UINT)
UnregisterHotKey = _f(user32, "UnregisterHotKey", wt.BOOL, HWND, ctypes.c_int)
GetMessageW = _f(user32, "GetMessageW", wt.BOOL, ctypes.POINTER(wt.MSG), HWND, wt.UINT, wt.UINT)
PostThreadMessageW = _f(user32, "PostThreadMessageW", wt.BOOL, wt.DWORD, wt.UINT, WPARAM, LPARAM)
WindowFromPoint = _f(user32, "WindowFromPoint", HWND, POINT)
ChildWindowFromPointEx = _f(user32, "ChildWindowFromPointEx", HWND, HWND, POINT, wt.UINT)
CWP_SKIPINVISIBLE, CWP_SKIPTRANSPARENT = 0x1, 0x4
DPI_PER_MONITOR_V2 = -4  # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
try:
    SetThreadDpiAwarenessContext = _f(user32, "SetThreadDpiAwarenessContext", ctypes.c_void_p, ctypes.c_void_p)
except AttributeError:  # Windows 10 1607 이전
    SetThreadDpiAwarenessContext = None
IsChild = _f(user32, "IsChild", wt.BOOL, HWND, HWND)
IsUserAnAdmin = _f(ctypes.WinDLL("shell32"), "IsUserAnAdmin", wt.BOOL)
GetDIBits = _f(gdi32, "GetDIBits", ctypes.c_int, wt.HDC, wt.HBITMAP, wt.UINT, wt.UINT, ctypes.c_void_p,
               ctypes.c_void_p, wt.UINT)


def hv(h) -> int:
    if h is None:
        return 0
    if isinstance(h, int):
        return h
    return getattr(h, "value", None) or 0


class TargetHung(RuntimeError):
    """대상 프로그램이 응답하지 않음(SendMessageTimeout 시간 초과)."""


class AccessDenied(RuntimeError):
    """권한 차이로 메시지가 막힘(UIPI: 대상이 관리자 권한이고 워커는 일반 권한)."""


class CaptureError(RuntimeError):
    """창 그림을 얻지 못함(최소화, 캡처 차단 등). 화면 복사로 대신하지 않는다(위에 덮인 다른 창이 찍히므로)."""


class Stopped(RuntimeError):
    """사용자 중지·비상정지로 긴 대기를 그만둠(S3). 워커가 stopped 오류로 바꿔 돌려준다."""


class ForegroundLost(RuntimeError):
    """실제 키 입력(SendInput) 도중 맨 앞 창이 바뀜(사용자가 다른 창을 고름). 남은 입력은 보내지 않는다."""


def send(h, msg, wp=0, lp=0, timeout_ms=2000, flags=SMTO_ABORTIFHUNG) -> int:
    res = ULONG_PTR(0)
    ok = SendMessageTimeoutW(h, msg, wp, lp, flags, timeout_ms, ctypes.byref(res))
    if not ok:
        err = ctypes.get_last_error()
        if err == 5:  # ERROR_ACCESS_DENIED
            raise AccessDenied("권한 부족: 대상 프로그램이 관리자 권한으로 실행 중입니다. 관리자 권한 워커로 실행하세요.")
        raise TargetHung("응답 없음: msg=0x%04X hwnd=0x%X (err=%d)" % (msg, hv(h), err))
    return res.value


def is_elevated(pid: int) -> bool | None:
    """프로세스가 관리자 권한(상승됨)인지. 알 수 없으면 None."""
    k32 = kernel32
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    hp = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not hp:
        return None
    try:
        tok = wt.HANDLE()
        if not adv.OpenProcessToken(wt.HANDLE(hp), 0x0008, ctypes.byref(tok)):  # TOKEN_QUERY
            return True if ctypes.get_last_error() == 5 else None
        try:
            val, ln = wt.DWORD(0), wt.DWORD(0)
            ok = adv.GetTokenInformation(tok, 20, ctypes.byref(val), 4, ctypes.byref(ln))  # TokenElevation
            return bool(val.value) if ok else None
        finally:
            k32.CloseHandle(tok)
    finally:
        k32.CloseHandle(wt.HANDLE(hp))


def post(h, msg, wp=0, lp=0) -> bool:
    return bool(PostMessageW(h, msg, wp, lp))


def makelparam(lo, hi):
    return ((hi & 0xFFFF) << 16) | (lo & 0xFFFF)


# ---------------------------------------------------------------- 창 정보
def class_name(h) -> str:
    b = ctypes.create_unicode_buffer(256)
    GetClassNameW(h, b, 256)
    return b.value


def get_text(h, timeout_ms=2000) -> str:
    """WM_GETTEXT(SendMessageTimeout). 다른 프로세스의 Edit 내용도 읽힌다."""
    n = send(h, WM_GETTEXTLENGTH, 0, 0, timeout_ms)
    buf = ctypes.create_unicode_buffer(n + 2)
    send(h, WM_GETTEXT, n + 2, ctypes.addressof(buf), timeout_ms)
    return buf.value


def caption(h) -> str:
    """메시지를 보내지 않고 창 제목만 읽기(멈춘 창에도 안전)."""
    b = ctypes.create_unicode_buffer(512)
    InternalGetWindowText(h, b, 512)
    return b.value


def set_text(h, text: str, timeout_ms=2000) -> bool:
    buf = ctypes.create_unicode_buffer(text)
    return bool(send(h, WM_SETTEXT, 0, ctypes.addressof(buf), timeout_ms))


def replace_sel(h, text: str, timeout_ms=2000) -> None:
    """EM_REPLACESEL: 입력칸의 선택 영역(없으면 커서 자리)에 글을 넣는다. 줄바꿈이 있어도 Enter 키를 누르지 않는다."""
    buf = ctypes.create_unicode_buffer(text)
    send(h, 0x00C2, 1, ctypes.addressof(buf), timeout_ms)


def rect(h):
    r = RECT()
    GetWindowRect(h, ctypes.byref(r))
    return r.left, r.top, r.right - r.left, r.bottom - r.top


def rect_in(h, ref):
    """h의 창 사각형을 ref 클라이언트 좌표로."""
    r = RECT()
    GetWindowRect(h, ctypes.byref(r))
    pts = (POINT * 2)(POINT(r.left, r.top), POINT(r.right, r.bottom))
    MapWindowPoints(None, ref, pts, 2)
    return pts[0].x, pts[0].y, pts[1].x - pts[0].x, pts[1].y - pts[0].y


DPI_UNAWARE = -1  # DPI_AWARENESS_CONTEXT_UNAWARE
try:
    GetWindowDpiAwarenessContext = _f(user32, "GetWindowDpiAwarenessContext", ctypes.c_void_p, HWND)
    GetAwarenessFromDpiAwarenessContext = _f(user32, "GetAwarenessFromDpiAwarenessContext", ctypes.c_int,
                                             ctypes.c_void_p)
except AttributeError:
    GetWindowDpiAwarenessContext = GetAwarenessFromDpiAwarenessContext = None


@contextmanager
def _dpi_ctx(value: int):
    if SetThreadDpiAwarenessContext is None:
        yield
        return
    prev = SetThreadDpiAwarenessContext(ctypes.c_void_p(value))
    try:
        yield
    finally:
        if prev:
            SetThreadDpiAwarenessContext(ctypes.c_void_p(prev))


def dpi_aware():
    """이 스레드만 잠깐 화면 배율을 직접 처리하게 해서, 창 좌표를 실제 화면 픽셀(물리 픽셀)로 받는다.

    워커 프로세스 전체를 바꾸지 않는 이유: 기존 도구는 화면 지도의 좌표(대상 프로그램 기준)를 쓰므로 프로세스 전체를
    바꾸면 배율 125%·150%에서 위치 비교가 어긋난다. 지정 기능(좌표를 GUI와 주고받음)만 이 안에서 실행한다.
    """
    return _dpi_ctx(DPI_PER_MONITOR_V2)


def dpi_unaware():
    """dpi_aware() 안에서 잠깐 '논리 좌표'(대상 프로그램이 보는 좌표)가 필요할 때."""
    return _dpi_ctx(DPI_UNAWARE)


def window_dpi_awareness(h) -> int:
    """창(프로세스)의 배율 인식: 0=인식 안 함, 1=시스템, 2=모니터별. 알 수 없으면 -1."""
    if GetWindowDpiAwarenessContext is None:
        return -1
    try:
        return int(GetAwarenessFromDpiAwarenessContext(GetWindowDpiAwarenessContext(h)))
    except OSError:
        return -1


def screen_rect(h):
    """창 사각형 (왼쪽, 위, 오른쪽, 아래). dpi_aware() 안에서 부르면 물리 화면 픽셀."""
    r = RECT()
    GetWindowRect(h, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def client_size(h):
    r = RECT()
    GetClientRect(h, ctypes.byref(r))
    return r.right, r.bottom


def screen_to_client(h, x, y):
    p = POINT(int(x), int(y))
    ScreenToClient(h, ctypes.byref(p))
    return p.x, p.y


def is_inside(h, parent) -> bool:
    """h가 parent 창 안에 있는 자식(손자 포함) 창인가."""
    return bool(IsChild(parent, h))


def client_to_screen(h, x, y):
    p = POINT(x, y)
    ClientToScreen(h, ctypes.byref(p))
    return p.x, p.y


def style(h) -> int:
    return GetWindowLongW(h, GWL_STYLE) & 0xFFFFFFFF


def pid_of(h) -> int:
    p = wt.DWORD(0)
    GetWindowThreadProcessId(h, ctypes.byref(p))
    return p.value


def clipboard_owner_pid() -> int:
    """지금 클립보드를 마지막으로 채운 프로그램의 프로세스 번호(주인 창이 없으면 0). 복사한 것이 원본 프로그램의 것인지 가릴 때 쓴다."""
    h = GetClipboardOwner()
    return pid_of(h) if h else 0


def window_pids(h) -> set[int]:
    """창과 그 자식 창들이 속한 프로세스 번호 모음(스토어 앱은 겉 창과 내용이 다른 프로세스라 자식까지 본다)."""
    out = {pid_of(h)} if h else set()
    for c in children(h) if h else ():
        out.add(pid_of(c))
    out.discard(0)
    return out


def clipboard_busy_window() -> int:
    """지금 클립보드를 열어 두고 있는 창(없으면 0)."""
    return int(GetOpenClipboardWindow() or 0)


def thread_of(h) -> int:
    return GetWindowThreadProcessId(h, None)


def children(h) -> list[int]:
    out = []

    def cb(c, _):
        out.append(hv(c))
        return True

    EnumChildWindows(h, WNDENUMPROC(cb), 0)
    return out


def direct_children(h) -> list[int]:
    return [c for c in children(h) if hv(GetParent(c)) == hv(h)]


def top_windows(pid: int | None = None, visible_only=True) -> list[int]:
    out = []

    def cb(c, _):
        c = hv(c)
        if visible_only and not IsWindowVisible(c):
            return True
        if pid is None or pid_of(c) == pid:
            out.append(c)
        return True

    EnumWindows(WNDENUMPROC(cb), 0)
    return out


@dataclass
class WinInfo:
    hwnd: int
    cls: str
    text: str
    ctrl_id: int
    visible: bool
    enabled: bool
    x: int
    y: int
    w: int
    h: int


def info(h, ref=None, read_text=True) -> WinInfo:
    x, y, cw, ch = rect_in(h, ref) if ref else rect(h)
    try:
        t = get_text(h, 500) if read_text else caption(h)
    except TargetHung:
        t = caption(h)
    return WinInfo(hv(h), class_name(h), t, GetDlgCtrlID(h), bool(IsWindowVisible(h)), bool(IsWindowEnabled(h)),
                   x, y, cw, ch)


# ---------------------------------------------------------------- 콤보
def combo_items(h) -> list[str]:
    n = send(h, CB_GETCOUNT)
    out = []
    for i in range(max(0, n)):
        ln = send(h, CB_GETLBTEXTLEN, i)
        if ln < 0 or ln > 10000:
            out.append("")
            continue
        buf = ctypes.create_unicode_buffer(ln + 2)
        send(h, CB_GETLBTEXT, i, ctypes.addressof(buf))
        out.append(buf.value)
    return out


def combo_index(h) -> int:
    v = send(h, CB_GETCURSEL)
    return ctypes.c_ssize_t(v).value if v > 0x7FFFFFFF else v


# ---------------------------------------------------------------- 포커스 (다른 스레드 창)
@contextmanager
def attached(target_hwnd):
    """대상 창 스레드와 입력 상태를 공유해 SetFocus/GetFocus를 쓸 수 있게 한다."""
    me = GetCurrentThreadId()
    tid = thread_of(target_hwnd)
    ok = tid and tid != me and AttachThreadInput(me, tid, True)
    try:
        yield
    finally:
        if ok:
            AttachThreadInput(me, tid, False)


def focus(h) -> bool:
    with attached(h):
        SetFocus(h)
        return hv(GetFocus()) == hv(h)


def focused_in(target_hwnd) -> int:
    with attached(target_hwnd):
        return hv(GetFocus())


def force_foreground(h) -> bool:
    """대상 최상위 창을 앞으로. Windows의 전경 잠금을 Alt 키 입력으로 푸는 일반적인 방법을 쓴다."""
    root = hv(GetAncestor(h, GA_ROOT)) or h
    if hv(GetForegroundWindow()) == root:
        return True
    if IsIconic(root):
        ShowWindow(root, 9)  # SW_RESTORE
    key(VK_MENU, up=False)
    key(VK_MENU, up=True)
    SetForegroundWindow(root)
    BringWindowToTop(root)
    for _ in range(20):
        if hv(GetForegroundWindow()) == root:
            return True
        time.sleep(0.05)
    return hv(GetForegroundWindow()) == root


def fg() -> int:
    return hv(GetForegroundWindow())


def root_of(h) -> int:
    return hv(GetAncestor(h, GA_ROOT)) or hv(h)


def give_foreground(h) -> bool:
    """사용자가 쓰던 창을 다시 맨 앞으로(키 입력 없이). 지금 맨 앞 창의 스레드에 잠깐 연결해 권한을 얻는다."""
    h = hv(h)
    if not h or not IsWindow(h):
        return False
    if fg() == h:
        return True
    SetForegroundWindow(h)
    if fg() == h:
        return True
    cur = fg()
    me, tid = GetCurrentThreadId(), thread_of(cur) if cur else 0
    ok = tid and tid != me and AttachThreadInput(me, tid, True)
    try:
        SetForegroundWindow(h)
        BringWindowToTop(h)
    finally:
        if ok:
            AttachThreadInput(me, tid, False)
    return fg() == h


def parent_pid(pid: int) -> int:
    """프로세스의 부모 프로세스 번호(모르면 0). 새 창을 '우리 대상 프로그램이 실행한 프로그램'인지 볼 때 쓴다."""
    class PE(ctypes.Structure):
        _fields_ = [("dwSize", wt.DWORD), ("cntUsage", wt.DWORD), ("th32ProcessID", wt.DWORD), ("th32DefaultHeapID", ctypes.c_size_t),
                    ("th32ModuleID", wt.DWORD), ("cntThreads", wt.DWORD), ("th32ParentProcessID", wt.DWORD),
                    ("pcPriClassBase", ctypes.c_long), ("dwFlags", wt.DWORD), ("szExeFile", ctypes.c_wchar * 260)]
    k32 = ctypes.windll.kernel32
    k32.CreateToolhelp32Snapshot.restype = wt.HANDLE
    snap = k32.CreateToolhelp32Snapshot(2, 0)  # TH32CS_SNAPPROCESS
    if not snap or snap == wt.HANDLE(-1).value:
        return 0
    try:
        e = PE()
        e.dwSize = ctypes.sizeof(PE)
        ok = k32.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            if e.th32ProcessID == pid:
                return int(e.th32ParentProcessID)
            ok = k32.Process32NextW(snap, ctypes.byref(e))
    finally:
        k32.CloseHandle(snap)
    return 0


def app_windows() -> dict[int, tuple[int, str]]:
    """보이는 제목 있는 최상위 창 {hwnd: (pid, 제목)}. 작은 창·도구 창은 뺀다(새 창 알아보기용, 가벼움)."""
    out = {}
    for h in top_windows(None, visible_only=True):
        t = caption(h)
        if not t:
            continue
        x, y, cw, ch = rect(h)
        if cw < 120 or ch < 80:
            continue
        out[h] = (pid_of(h), t)
    return out


# ---------------------------------------------------------------- 사용자 입력 감지
def last_input_tick() -> int:
    """마지막 키보드·마우스 입력 시각(GetTickCount 기준 ms)."""
    li = LASTINPUTINFO(ctypes.sizeof(LASTINPUTINFO), 0)
    GetLastInputInfo(ctypes.byref(li))
    return li.dwTime


def idle_ms() -> int:
    return (GetTickCount() - last_input_tick()) & 0xFFFFFFFF


VK_PACKET = 0xE7  # 우리가 보내는 유니코드 글자(KEYEVENTF_UNICODE)가 이 키로 보인다
# 한/영·한자 등 입력기 상태 키(0x15~0x1A)는 손을 대지 않아도 '눌림'으로 보인다(한글 입력 상태의 창이 앞에 있을 때). 세지 않는다.
NOT_HANDS = frozenset({VK_PACKET, *range(0x15, 0x1B)})


def cursor_pos() -> tuple[int, int]:
    p = POINT()
    GetCursorPos(ctypes.byref(p))
    return p.x, p.y


MOUSE_BUTTONS = frozenset({1, 2, 4, 5, 6})  # 왼쪽·오른쪽·가운데·옆 단추


def pressed() -> tuple[bool, bool]:
    """(키, 마우스 단추)를 누르고 있거나 직전 확인 뒤에 눌렀는가. 마우스 이동·휠은 세지 않는다."""
    keys = buttons = False
    for vk in range(1, 255):  # 끝까지 훑어 '직전 확인 뒤 눌림' 표시를 모두 비운다
        if vk not in NOT_HANDS and GetAsyncKeyState(vk) & 0x8001:
            if vk in MOUSE_BUTTONS:
                buttons = True
            else:
                keys = True
    return keys, buttons


def hands_down() -> bool:
    """키나 마우스 단추를 썼는가."""
    return any(pressed())


def cursor_over_program(h) -> bool:
    """마우스 커서가 h와 같은 프로그램의 창 위에 있는가."""
    under = WindowFromPoint(POINT(*cursor_pos()))
    return bool(under) and pid_of(under) == pid_of(h)


class InputWatch:
    """사용자가 '손을 댔는지' 본다.

    target(실제 입력 중인 창)을 주면: 키를 누르거나 **그 프로그램 안을** 클릭한 것만 방해다. 마우스 이동·휠·바깥 클릭은
    글자가 가는 곳을 바꾸지 않는다(다른 창으로 넘어가면 맨 앞 창 검사 fg_guard가 따로 멈춘다).
    target이 없으면(입력을 시작하기 전 쉬는지 볼 때): 마우스를 움직이기만 한 것 말고는 모두 쓰는 중으로 본다.
    """

    def __init__(self, target=0):
        self.target = target
        hands_down()
        self.mark()

    def mark(self):
        """여기까지의 입력(우리가 보낸 것 포함)은 확인한 것으로 한다."""
        self.tick, self.pos = last_input_tick(), cursor_pos()

    def interrupted(self) -> bool:
        if self.target:
            keys, buttons = pressed()
            return keys or (buttons and cursor_over_program(self.target))
        if hands_down():
            return True
        if last_input_tick() == self.tick:
            return False
        moved = cursor_pos() != self.pos
        self.mark()
        return not moved


def wait_user_idle(idle=0.5, timeout=5.0) -> bool:
    """사용자가 idle초 동안 키보드·마우스 단추를 쓰지 않을 때까지 기다린다(마우스 이동은 괜찮다). timeout 안에 조용해지지 않으면 False."""
    if idle_ms() >= idle * 1000:
        return True
    watch = InputWatch()
    quiet = time.monotonic()
    end = quiet + timeout
    while True:
        time.sleep(0.05)
        now = time.monotonic()
        if watch.interrupted():
            quiet = now
        if now - quiet >= idle:
            return True
        if now >= end:
            return False


# ---------------------------------------------------------------- 최소화된 창 잠깐 펼치기
GHOST_ALPHA = 1  # 투명도(0~255). 0이면 DWM이 그리지 않을 수 있어 1을 쓴다


def exstyle(h) -> int:
    return GetWindowLongW(h, GWL_EXSTYLE) & 0xFFFFFFFF


def _set_exstyle(h, v):
    SetWindowLongW(h, GWL_EXSTYLE, ctypes.c_long(v & 0xFFFFFFFF).value)


def is_ghost(h) -> bool:
    """restored_hidden이 끝나지 못하고 남긴 '투명·클릭 통과' 상태인지."""
    ex = exstyle(h)
    if (ex & (WS_EX_LAYERED | WS_EX_TRANSPARENT)) != (WS_EX_LAYERED | WS_EX_TRANSPARENT):
        return False
    a, flags = ctypes.c_ubyte(255), wt.DWORD(0)
    if not GetLayeredWindowAttributes(h, None, ctypes.byref(a), ctypes.byref(flags)):
        return False
    return bool(flags.value & LWA_ALPHA) and a.value == GHOST_ALPHA


def unghost(h):
    """투명·클릭 통과 상태를 풀고 다시 그린다(워커가 중간에 죽었을 때 복구용)."""
    _set_exstyle(h, exstyle(h) & ~(WS_EX_LAYERED | WS_EX_TRANSPARENT))
    RedrawWindow(h, None, None, RDW_INVALIDATE | RDW_ERASE | RDW_FRAME | RDW_ALLCHILDREN)


def owned_by(x, h, depth=8) -> bool:
    """x의 주인(owner) 사슬에 h가 있는지(대화상자 → 메인 창)."""
    o = owner(x)
    for _ in range(depth):
        if not o:
            return False
        if o == h:
            return True
        o = owner(o)
    return False


class _PopupGhosts:
    """h가 주인인 팝업(메시지박스, 모달 폼)도 투명하게: 주인 창이 펼쳐지면 같이 다시 나타나기 때문.

    펼치기 전에 숨어 있는 것을 먼저 투명하게 하고, 호출 도중 새로 뜨는 것은 짧은 주기로 찾아 투명하게 한다.
    """

    def __init__(self, h):
        self.h = h
        self.pid = pid_of(h)
        self.saved: dict[int, int] = {}
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._t: threading.Thread | None = None

    def sweep(self, visible_only=False):
        for x in top_windows(self.pid, visible_only=visible_only):
            if x == self.h or x in self.saved or not owned_by(x, self.h):
                continue
            ex = exstyle(x)
            if ex & WS_EX_LAYERED:
                continue  # 원래 레이어드 창이면 건드리지 않는다
            with self._lock:
                self.saved[x] = ex
            _set_exstyle(x, ex | WS_EX_LAYERED | WS_EX_TRANSPARENT)
            SetLayeredWindowAttributes(x, 0, GHOST_ALPHA, LWA_ALPHA)

    def start(self):
        self.sweep(visible_only=False)

        def run():
            while not self._stop.wait(0.008):
                try:
                    self.sweep(visible_only=True)
                except Exception:  # noqa: BLE001 - 창이 사라지는 중 등
                    pass

        self._t = threading.Thread(target=run, daemon=True)
        self._t.start()

    def stop(self):
        self._stop.set()
        if self._t:
            self._t.join(1.0)

    def restore(self, redraw=False):
        with self._lock:
            items = list(self.saved.items())
            self.saved.clear()
        for x, ex in items:
            if IsWindow(x):
                _set_exstyle(x, ex)
                if redraw:
                    RedrawWindow(x, None, None, RDW_INVALIDATE | RDW_ERASE | RDW_FRAME | RDW_ALLCHILDREN)


@contextmanager
def restored_hidden(h):
    """최소화된 창을 '투명·클릭 통과' 상태로 잠깐 복원한다(활성화하지 않음).

    최소화된 창에서는 칸 사이 포커스 이동(LostFocus)과 창 그림 캡처가 되지 않는다. 복원해 두면 가려진 창과
    똑같이 다룰 수 있다. 사용자에게는 보이지 않고 클릭도 뒤 창으로 지나간다. 끝나면 원래 배치(최소화)와 스타일로
    돌린다. 그 사이 사용자가 직접 창을 열었으면(입력이 있었고 그 창이 맨 앞) 다시 최소화하지 않는다.
    최소화 상태가 아니면 아무것도 하지 않는다. 결과: 펼쳤으면 True.
    """
    h = hv(h)
    if not h or not IsWindow(h) or not IsIconic(h):
        yield False
        return
    pl = WINDOWPLACEMENT()
    pl.length = ctypes.sizeof(WINDOWPLACEMENT)
    GetWindowPlacement(h, ctypes.byref(pl))
    ex = exstyle(h)
    t_in = last_input_tick()
    popups = _PopupGhosts(h)
    _set_exstyle(h, ex | WS_EX_LAYERED | WS_EX_TRANSPARENT)
    SetLayeredWindowAttributes(h, 0, GHOST_ALPHA, LWA_ALPHA)
    try:
        popups.start()
        ShowWindow(h, SW_SHOWNOACTIVATE)
        wait(lambda: not IsIconic(h), 1.0, 0.02)
        time.sleep(0.12)  # 대상이 크기 변경을 처리하고 다시 그릴 시간
        yield True
    finally:
        popups.stop()
        user_opened = last_input_tick() != t_in and root_of(fg()) in (h, *popups.saved)
        if IsWindow(h):
            if not user_opened and not IsIconic(h):
                pl.showCmd = SW_SHOWMINNOACTIVE
                SetWindowPlacement(h, ctypes.byref(pl))  # 주인 창이 최소화되면 팝업도 같이 숨는다
            _set_exstyle(h, ex)
            if user_opened:
                RedrawWindow(h, None, None, RDW_INVALIDATE | RDW_ERASE | RDW_FRAME | RDW_ALLCHILDREN)
        popups.restore(redraw=user_opened)


# ---------------------------------------------------------------- SendInput (실제 키보드/마우스)
_guard = threading.local()

# 실제 입력 알림: 앱이 이 상태를 읽어 "건드리지 마세요" 띠를 띄운다(automation/worker.py m_real_input_state)
ANNOUNCE_DELAY = 0.4  # 띠가 뜬 뒤에 첫 입력이 나가도록 기다리는 시간(초). 앱은 0.15초마다 본다
_announce = {"depth": 0, "seq": 0}
_announce_lock = threading.Lock()


@contextmanager
def announce_real_input():
    """실제 입력 구간을 알린다. 이 안에서는 사용자가 키보드·마우스를 건드리지 않아야 한다."""
    with _announce_lock:
        _announce["depth"] += 1
        _announce["seq"] += 1
    try:
        time.sleep(ANNOUNCE_DELAY)
        yield
    finally:
        with _announce_lock:
            _announce["depth"] -= 1


def real_input_state() -> dict:
    """{"active": 지금 실제 입력 중인가, "seq": 구간 번호(확인 사이에 짧게 지나간 입력도 알 수 있게)}"""
    with _announce_lock:
        return {"active": _announce["depth"] > 0, "seq": _announce["seq"]}


@contextmanager
def fg_guard(h):
    """이 안에서 보내는 실제 입력은 h의 최상위 창이 맨 앞일 때만 보낸다(아니면 ForegroundLost)."""
    old = getattr(_guard, "root", 0)
    _guard.root = root_of(h)
    try:
        yield
    finally:
        _guard.root = old


def _send_inputs(items):
    root = getattr(_guard, "root", 0)
    if root and root_of(fg()) != root:
        raise ForegroundLost("맨 앞 창이 바뀌어 실제 키 입력을 멈췄습니다(사용자가 다른 창을 선택함).")
    arr = (INPUT * len(items))(*items)
    n = SendInput(len(items), arr, ctypes.sizeof(INPUT))
    return n == len(items)


def _kin(vk=0, scan=0, flags=0):
    i = INPUT(type=INPUT_KEYBOARD)
    i.u.ki = KEYBDINPUT(vk, scan, flags, 0, 0)
    return i


def key(vk, up=None):
    """up=None: 눌렀다 떼기, False: 누르기만, True: 떼기만."""
    items = []
    if up in (None, False):
        items.append(_kin(vk, MapVirtualKeyW(vk, 0), 0))
    if up in (None, True):
        items.append(_kin(vk, MapVirtualKeyW(vk, 0), KEYEVENTF_KEYUP))
    return _send_inputs(items)


def chord(*vks):
    items = [_kin(v, MapVirtualKeyW(v, 0), 0) for v in vks]
    items += [_kin(v, MapVirtualKeyW(v, 0), KEYEVENTF_KEYUP) for v in reversed(vks)]
    return _send_inputs(items)


def type_unicode(text: str, delay=0.0):
    for ch in text:
        if ch == "\n":
            key(VK_RETURN)
        else:
            code = ord(ch)
            _send_inputs([_kin(0, code, KEYEVENTF_UNICODE), _kin(0, code, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)])
        if delay:
            time.sleep(delay)


def mouse_click(sx, sy, double=False, right=False):
    vx, vy = GetSystemMetrics(76), GetSystemMetrics(77)
    vw, vh = GetSystemMetrics(78), GetSystemMetrics(79)
    ax = int((sx - vx) * 65535 / max(1, vw - 1))
    ay = int((sy - vy) * 65535 / max(1, vh - 1))
    flags = MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK

    def m(f):
        i = INPUT(type=INPUT_MOUSE)
        i.u.mi = MOUSEINPUT(ax, ay, 0, flags | f, 0, 0)
        return i

    if right:
        return _send_inputs([m(MOUSEEVENTF_MOVE), m(0x0008), m(0x0010)])  # 오른쪽 단추 누름·뗌
    items = [m(MOUSEEVENTF_MOVE), m(MOUSEEVENTF_LEFTDOWN), m(MOUSEEVENTF_LEFTUP)]
    if double:
        items += [m(MOUSEEVENTF_LEFTDOWN), m(MOUSEEVENTF_LEFTUP)]
    return _send_inputs(items)


# ---------------------------------------------------------------- 메시지 방식 입력 (포커스/전경 불필요)
def post_click(h, x, y, double=False):
    lp = makelparam(x, y)
    post(h, WM_MOUSEMOVE, 0, lp)
    post(h, WM_LBUTTONDOWN, 1, lp)
    post(h, WM_LBUTTONUP, 0, lp)
    if double:
        post(h, WM_LBUTTONDBLCLK, 1, lp)
        post(h, WM_LBUTTONUP, 0, lp)


def post_key(h, vk):
    scan = MapVirtualKeyW(vk, 0)
    post(h, WM_KEYDOWN, vk, 1 | (scan << 16))
    post(h, WM_KEYUP, vk, 1 | (scan << 16) | (0xC0 << 24))


def post_chars(h, text: str):
    for ch in text:
        post(h, WM_CHAR, ord(ch), 1)


# ---------------------------------------------------------------- 클립보드
def clipboard_text(owner=None) -> str | None:
    for _ in range(10):
        if OpenClipboard(owner):
            break
        time.sleep(0.05)
    else:
        return None
    try:
        hmem = GetClipboardData(CF_UNICODETEXT)
        if not hmem:
            return None
        p = GlobalLock(hmem)
        try:
            return ctypes.wstring_at(p)
        finally:
            GlobalUnlock(hmem)
    finally:
        CloseClipboard()


def set_clipboard_text(text: str | None) -> bool:
    for _ in range(10):
        if OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        return False
    try:
        EmptyClipboard()
        if text is None:
            return True
        data = (text + "\0").encode("utf-16-le")
        hmem = GlobalAlloc(2, len(data))
        p = GlobalLock(hmem)
        ctypes.memmove(p, data, len(data))
        GlobalUnlock(hmem)
        return bool(SetClipboardData(CF_UNICODETEXT, hmem))
    finally:
        CloseClipboard()


# 붙여넣기 뒤에 **그대로 되돌릴 수 있는** 형식(글자와 서식 있는 글). 그림·파일·엑셀 셀 등이 섞여 있으면 붙여넣기를 쓰지 않는다
_CLIP_TEXT_IDS = {1, 7, CF_UNICODETEXT, 16}  # CF_TEXT, CF_OEMTEXT, CF_UNICODETEXT, CF_LOCALE
_CLIP_TEXT_NAMES = {"HTML Format", "Rich Text Format", "text/html", "text/_moz_htmlcontext", "text/_moz_htmlinfo",
                    "text/x-moz-url-priv", "msSourceUrl", "Chromium internal source URL",
                    "Chromium internal source RFH token", "Chromium Web Custom MIME Data Format"}
_CLIP_SKIP_NAMES = {"DataObject", "Ole Private Data"}  # 복사한 프로그램의 내부 표시. 없어도 글은 붙는다
# Windows 클립보드 기록(Win+V)·클라우드 동기화·감시 프로그램에 남기지 말라는 표시
_CLIP_HIDE = ("ExcludeClipboardContentFromMonitorProcessing", "CanIncludeInClipboardHistory", "CanUploadToCloudClipboard")
_CLIP_MAX = 8 * 1024 * 1024


def _open_clipboard() -> bool:
    for _ in range(10):
        if OpenClipboard(None):
            return True
        time.sleep(0.05)
    return False


def _clip_name(fmt: int) -> str:
    buf = ctypes.create_unicode_buffer(128)
    return buf.value if GetClipboardFormatNameW(fmt, buf, 128) else ""


def clipboard_snapshot() -> list[tuple[int, bytes]] | None:
    """클립보드가 비었거나 글자(서식 있는 글 포함)뿐이면 [(형식, 내용)], 그 밖의 것이 있거나 읽지 못하면 None."""
    if not _open_clipboard():
        return None
    try:
        out, total, fmt = [], 0, 0
        while True:
            fmt = EnumClipboardFormats(fmt)
            if not fmt:
                return out
            if fmt not in _CLIP_TEXT_IDS:
                name = _clip_name(fmt)
                if name in _CLIP_SKIP_NAMES or name in _CLIP_HIDE:
                    continue
                if name not in _CLIP_TEXT_NAMES:
                    return None
            hmem = GetClipboardData(fmt)
            size = GlobalSize(hmem) if hmem else 0
            total += size
            if not size or total > _CLIP_MAX:
                return None
            p = GlobalLock(hmem)
            if not p:
                return None
            try:
                out.append((fmt, ctypes.string_at(p, size)))
            finally:
                GlobalUnlock(hmem)
    finally:
        CloseClipboard()


def clipboard_format_list() -> list[tuple[int, str]] | None:
    """클립보드에 든 형식의 [(번호, 이름)](내용은 읽지 않는다. 표준 형식은 이름이 빈 글자). 클립보드를 열지 못하면 None."""
    if not _open_clipboard():
        return None
    try:
        out, fmt = [], 0
        while True:
            fmt = EnumClipboardFormats(fmt)
            if not fmt:
                return out
            out.append((fmt, _clip_name(fmt) if fmt >= 0xC000 else ""))
    finally:
        CloseClipboard()


def _clip_put(fmt: int, data: bytes) -> bool:
    hmem = GlobalAlloc(2, len(data))
    p = GlobalLock(hmem)
    if not p:
        return False
    ctypes.memmove(p, data, len(data))
    GlobalUnlock(hmem)
    return bool(SetClipboardData(fmt, hmem))


def clipboard_put(items: list[tuple[int, bytes]]) -> bool:
    """클립보드를 items로 바꾼다(비어 있으면 비우기만). 기록·클라우드에 남기지 말라는 표시를 함께 넣는다."""
    if not _open_clipboard():
        return False
    try:
        EmptyClipboard()
        ok = all([_clip_put(fmt, data) for fmt, data in items])
        if items:
            for name in _CLIP_HIDE:
                _clip_put(RegisterClipboardFormatW(name), (0).to_bytes(4, "little"))
        return ok
    finally:
        CloseClipboard()


def png_to_dib(png: bytes) -> bytes | None:
    """PNG를 CF_DIB(BITMAPINFOHEADER + 아래에서 위로 BGR 줄, 24비트)로. 색상표·흑백·16비트·비월 PNG도 바꾼다(imgutil.png_decode).
    투명한 곳은 흰 바탕에 섞는다(24비트 DIB에는 투명이 없다). PNG가 아니거나 깨졌으면 None."""
    from ..imgutil import png_decode

    dec = png_decode(png)
    if dec is None:
        return None
    W, H, bpp, rows = dec
    pad = (4 - (W * 3) % 4) % 4
    out = bytearray()
    for line in reversed(rows):
        if bpp == 4 and min(line[3::4]) < 255:
            line = bytearray(line)
            for i in range(0, W * 4, 4):
                a = line[i + 3]
                if a < 255:
                    for c in (i, i + 1, i + 2):
                        line[c] = (line[c] * a + 255 * (255 - a) + 127) // 255
        bgr = bytearray(W * 3)
        bgr[0::3] = line[2::bpp]
        bgr[1::3] = line[1::bpp]
        bgr[2::3] = line[0::bpp]
        out += bgr + b"\x00" * pad
    return struct.pack("<IiiHHIIiiII", 40, W, H, 1, 24, 0, len(out), 2835, 2835, 0, 0) + bytes(out)


def image_clip_items(data: bytes, mime: str = "image/png") -> list[tuple[int, bytes]] | None:
    """그림을 클립보드에 올릴 [(형식, 내용)]: 'PNG'(오피스·브라우저) + CF_DIB(일반 프로그램·스토어 앱). CF_DIB를 만들지 못하면 None.
    (실행층이 모든 그림을 8비트 RGBA PNG로 바꿔 보내므로 PNG만 받는다. JPEG·GIF 바이트는 여기서 DIB로 바꿀 수 없어 None.)"""
    if mime != "image/png":
        return None
    dib = png_to_dib(data)
    if not dib:
        return None
    return [(RegisterClipboardFormatW("PNG"), data), (8, dib)]  # 8 = CF_DIB


def clipboard_put_image(data: bytes, mime: str = "image/png") -> bool:
    """그림을 클립보드에 넣는다. CF_DIB를 만들지 못하면 False(아무것도 올리지 않고, 성공으로 치지 않는다)."""
    items = image_clip_items(data, mime)
    return bool(items) and clipboard_put(items)


def clipboard_put_text(text: str) -> bool:
    return clipboard_put([(CF_UNICODETEXT, (text + "\0").encode("utf-16-le"))])


# ---------------------------------------------------------------- 캡처 (PrintWindow → PNG)
class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG), ("biPlanes", wt.WORD),
                ("biBitCount", wt.WORD), ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD),
                ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD),
                ("biClrImportant", wt.DWORD)]


def capture(h) -> tuple[int, int, bytes]:
    """창 전체를 BGRA 바이트로(PrintWindow). 가려진 창도 찍힌다.

    실패하면 CaptureError. 화면 복사(BitBlt)로 대신하지 않는다: 창이 가려져 있으면 위에 덮인 다른 창이 찍혀
    엉뚱한 화면을 대상으로 착각하게 된다. 최소화된 창은 restored_hidden 안에서 찍는다.
    """
    if IsIconic(root_of(h)):
        raise CaptureError("창이 최소화되어 있어 캡처할 수 없습니다.")
    _, _, w, hgt = rect(h)
    if w <= 0 or hgt <= 0:
        raise CaptureError("창 크기가 0이라 캡처할 수 없습니다.")
    sdc = GetDC(None)
    mdc = CreateCompatibleDC(sdc)
    bmp = CreateCompatibleBitmap(sdc, w, hgt)
    old = SelectObject(mdc, bmp)
    try:
        ok = PrintWindow(h, mdc, 2)
        bmi = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), w, -hgt, 1, 32, 0, 0, 0, 0, 0, 0)
        buf = (ctypes.c_ubyte * (w * hgt * 4))()
        GetDIBits(mdc, bmp, 0, hgt, buf, ctypes.byref(bmi), 0)
        data = bytes(buf)
        if not ok or data.count(0) == len(data):
            raise CaptureError("창 그림을 얻지 못했습니다(PrintWindow 실패).")
        return w, hgt, data
    finally:
        SelectObject(mdc, old)
        DeleteObject(bmp)
        DeleteDC(mdc)
        ReleaseDC(None, sdc)


def crop(w, h, bgra: bytes, x, y, cw, ch):
    x, y = max(0, x), max(0, y)
    cw, ch = max(0, min(cw, w - x)), max(0, min(ch, h - y))
    rows = [bgra[((y + r) * w + x) * 4:((y + r) * w + x + cw) * 4] for r in range(ch)]
    return cw, ch, b"".join(rows)


def png_bytes(w, h, bgra: bytes, scale_to: int | None = None) -> bytes:
    if scale_to and max(w, h) > scale_to:
        f = scale_to / max(w, h)
        nw, nh = max(1, int(w * f)), max(1, int(h * f))
        out = bytearray(nw * nh * 4)
        for yy in range(nh):
            sy = int(yy / f)
            for xx in range(nw):
                sx = int(xx / f)
                si = (sy * w + sx) * 4
                di = (yy * nw + xx) * 4
                out[di:di + 4] = bgra[si:si + 4]
        w, h, bgra = nw, nh, bytes(out)
    rgb = bytearray(w * h * 3)
    rgb[0::3] = bgra[2::4]
    rgb[1::3] = bgra[1::4]
    rgb[2::3] = bgra[0::4]
    stride = w * 3
    raw = b"".join(b"\x00" + bytes(rgb[i * stride:(i + 1) * stride]) for i in range(h))

    def chunk(t, d):
        c = struct.pack(">I", len(d)) + t + d
        return c + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def dark_ratio(w, h, bgra: bytes, threshold=90) -> float:
    """어두운 픽셀 비율(체크 표시 판별용)."""
    n = w * h
    if not n:
        return 0.0
    dark = 0
    for i in range(0, len(bgra), 4):
        if bgra[i] < threshold and bgra[i + 1] < threshold and bgra[i + 2] < threshold:
            dark += 1
    return dark / n


# ---------------------------------------------------------------- 메뉴
def menu_items(hmenu) -> list[tuple[str, bool]]:
    """(글자, 구분선 여부) 목록."""
    out = []
    for i in range(max(0, GetMenuItemCount(hmenu))):
        st = GetMenuState(hmenu, i, MF_BYPOSITION)
        b = ctypes.create_unicode_buffer(256)
        GetMenuStringW(hmenu, i, b, 256, MF_BYPOSITION)
        out.append((b.value, bool(st != 0xFFFFFFFF and st & MF_SEPARATOR)))
    return out


def is_password(h) -> bool:
    """비밀번호 칸(ES_PASSWORD)은 읽지 않는다."""
    c = class_name(h).casefold()  # WinForms는 'WindowsForms10.EDIT.app…'처럼 대문자
    return ("edit" in c or "textbox" in c) and bool(style(h) & ES_PASSWORD)


def owner(h) -> int:
    return hv(GetWindow(h, GW_OWNER))


_stop_event: "threading.Event | None" = None  # 워커가 StopSwitch의 이벤트를 등록한다


def set_stop_event(ev) -> None:
    global _stop_event
    _stop_event = ev


def wait(fn, timeout=2.0, step=0.05, stoppable=None):
    """fn()이 참이 될 때까지 기다린다. 긴 대기(기본: 1.5초 초과)는 중지 신호가 오면 Stopped로 그만둔다.

    뒤처리(창 되돌리기 등) 안의 짧은 대기는 중지돼도 끝까지 해야 하므로 stoppable=False(기본으로 1.5초 이하)."""
    if stoppable is None:
        stoppable = timeout > 1.5
    end = time.time() + timeout
    while True:
        if stoppable and _stop_event is not None and _stop_event.is_set():
            raise Stopped("사용자가 중지했습니다.")
        v = fn()
        if v or time.time() >= end:
            return v
        time.sleep(step)

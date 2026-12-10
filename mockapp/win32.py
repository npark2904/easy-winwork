"""MockApp용 Win32 ctypes 정의. 표준 라이브러리만 쓰며 32bit/64bit Python 모두에서 동작한다."""
from __future__ import annotations

import ctypes
from ctypes import wintypes as wt

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
comctl32 = ctypes.WinDLL("comctl32", use_last_error=True)

IS64 = ctypes.sizeof(ctypes.c_void_p) == 8
LRESULT = ctypes.c_ssize_t
WPARAM = ctypes.c_size_t
LPARAM = ctypes.c_ssize_t
HWND = wt.HWND
UINT = wt.UINT
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, HWND, UINT, WPARAM, LPARAM)

# ---------------------------------------------------------------- 상수
WM_CREATE, WM_DESTROY, WM_MOVE, WM_SIZE = 0x0001, 0x0002, 0x0003, 0x0005
WM_ACTIVATE, WM_SETFOCUS, WM_KILLFOCUS, WM_ENABLE = 0x0006, 0x0007, 0x0008, 0x000A
WM_SETTEXT, WM_GETTEXT, WM_GETTEXTLENGTH, WM_PAINT, WM_CLOSE = 0x000C, 0x000D, 0x000E, 0x000F, 0x0010
WM_ERASEBKGND, WM_SHOWWINDOW, WM_SETCURSOR, WM_MOUSEACTIVATE = 0x0014, 0x0018, 0x0020, 0x0021
WM_DRAWITEM, WM_SETFONT, WM_GETFONT, WM_NOTIFY = 0x002B, 0x0030, 0x0031, 0x004E
WM_NCCREATE, WM_NCDESTROY, WM_GETDLGCODE = 0x0081, 0x0082, 0x0087
WM_KEYDOWN, WM_KEYUP, WM_CHAR, WM_SYSKEYDOWN = 0x0100, 0x0101, 0x0102, 0x0104
WM_COMMAND, WM_SYSCOMMAND, WM_TIMER, WM_HSCROLL, WM_VSCROLL = 0x0111, 0x0112, 0x0113, 0x0114, 0x0115
WM_CTLCOLOREDIT, WM_CTLCOLORLISTBOX, WM_CTLCOLORBTN, WM_CTLCOLORSTATIC = 0x0133, 0x0134, 0x0135, 0x0138
WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP, WM_LBUTTONDBLCLK = 0x0200, 0x0201, 0x0202, 0x0203
WM_MOUSEWHEEL = 0x020A
WM_MDICREATE, WM_MDIDESTROY, WM_MDIACTIVATE, WM_MDIGETACTIVE = 0x0220, 0x0221, 0x0222, 0x0229
WM_MDINEXT, WM_MDISETMENU = 0x0224, 0x0230
WM_USER, WM_APP = 0x0400, 0x8000
WM_QUIT = 0x0012
WM_COPY = 0x0301

BM_GETCHECK, BM_SETCHECK, BM_CLICK = 0x00F0, 0x00F1, 0x00F5
BN_CLICKED = 0
EN_SETFOCUS, EN_KILLFOCUS, EN_CHANGE, EN_UPDATE = 0x0100, 0x0200, 0x0300, 0x0400
EM_SETSEL, EM_SETREADONLY, EM_LIMITTEXT = 0x00B1, 0x00CF, 0x00C5
CB_ADDSTRING, CB_DELETESTRING, CB_GETCOUNT, CB_GETCURSEL = 0x0143, 0x0144, 0x0146, 0x0147
CB_GETLBTEXT, CB_GETLBTEXTLEN, CB_RESETCONTENT, CB_SELECTSTRING, CB_SETCURSEL = 0x0148, 0x0149, 0x014B, 0x014D, 0x014E
CB_FINDSTRINGEXACT, CB_SETITEMHEIGHT = 0x0158, 0x0153
CBN_SELCHANGE, CBN_SETFOCUS, CBN_KILLFOCUS, CBN_DROPDOWN, CBN_CLOSEUP = 1, 3, 4, 7, 8

WS_OVERLAPPED, WS_POPUP, WS_CHILD, WS_VISIBLE, WS_DISABLED = 0, 0x80000000, 0x40000000, 0x10000000, 0x08000000
WS_CLIPSIBLINGS, WS_CLIPCHILDREN, WS_CAPTION, WS_BORDER = 0x04000000, 0x02000000, 0x00C00000, 0x00800000
WS_SYSMENU, WS_THICKFRAME, WS_MINIMIZEBOX, WS_MAXIMIZEBOX = 0x00080000, 0x00040000, 0x00020000, 0x00010000
WS_VSCROLL, WS_HSCROLL, WS_TABSTOP, WS_GROUP, WS_DLGFRAME = 0x00200000, 0x00100000, 0x00010000, 0x00020000, 0x00400000
WS_OVERLAPPEDWINDOW = WS_CAPTION | WS_SYSMENU | WS_THICKFRAME | WS_MINIMIZEBOX | WS_MAXIMIZEBOX
WS_EX_CLIENTEDGE, WS_EX_MDICHILD, WS_EX_CONTROLPARENT, WS_EX_DLGMODALFRAME = 0x200, 0x40, 0x10000, 0x1
WS_EX_TOOLWINDOW, WS_EX_TOPMOST, WS_EX_NOPARENTNOTIFY, WS_EX_WINDOWEDGE = 0x80, 0x8, 0x4, 0x100

ES_LEFT, ES_RIGHT, ES_MULTILINE, ES_AUTOHSCROLL, ES_AUTOVSCROLL, ES_PASSWORD = 0, 2, 4, 0x80, 0x40, 0x20
ES_WANTRETURN, ES_READONLY = 0x1000, 0x800
CBS_DROPDOWNLIST, CBS_HASSTRINGS = 0x0003, 0x0200
BS_PUSHBUTTON, BS_GROUPBOX, BS_OWNERDRAW = 0, 7, 0xB
SBS_HORZ, SBS_VERT = 0, 1
SS_LEFT = 0

CS_VREDRAW, CS_HREDRAW, CS_DBLCLKS, CS_GLOBALCLASS = 1, 2, 8, 0x4000
CW_USEDEFAULT = -0x80000000
SW_HIDE, SW_SHOW, SW_SHOWNORMAL, SW_MAXIMIZE, SW_SHOWNA = 0, 5, 1, 3, 8
SWP_NOSIZE, SWP_NOMOVE, SWP_NOZORDER, SWP_NOACTIVATE = 1, 2, 4, 0x10

MB_OK, MB_YESNO, MB_ICONEXCLAMATION, MB_ICONQUESTION, MB_ICONINFORMATION = 0, 4, 0x30, 0x20, 0x40
IDOK, IDCANCEL, IDYES, IDNO = 1, 2, 6, 7

VK_BACK, VK_TAB, VK_RETURN, VK_SHIFT, VK_CONTROL, VK_MENU, VK_ESCAPE = 8, 9, 13, 0x10, 0x11, 0x12, 0x1B
VK_SPACE, VK_PRIOR, VK_NEXT, VK_END, VK_HOME, VK_LEFT, VK_UP, VK_RIGHT, VK_DOWN = 0x20, 0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28
VK_DELETE, VK_F2, VK_F4 = 0x2E, 0x71, 0x73

DLGC_WANTARROWS, DLGC_WANTTAB, DLGC_WANTALLKEYS, DLGC_WANTCHARS = 1, 2, 4, 0x80

COLOR_WINDOW, COLOR_WINDOWTEXT, COLOR_BTNFACE, COLOR_BTNSHADOW = 5, 8, 15, 16
COLOR_GRAYTEXT, COLOR_BTNTEXT, COLOR_HIGHLIGHT, COLOR_HIGHLIGHTTEXT = 17, 18, 13, 14
COLOR_APPWORKSPACE, COLOR_3DHILIGHT, COLOR_3DDKSHADOW = 12, 20, 21

DT_LEFT, DT_CENTER, DT_RIGHT, DT_VCENTER, DT_SINGLELINE, DT_NOPREFIX = 0, 1, 2, 4, 0x20, 0x800
DT_END_ELLIPSIS, DT_WORDBREAK = 0x8000, 0x10
TRANSPARENT = 1
EDGE_SUNKEN, EDGE_RAISED, EDGE_ETCHED, BF_RECT = 0xA, 0x5, 0x6, 0xF
DFC_BUTTON, DFCS_BUTTONCHECK, DFCS_CHECKED, DFCS_INACTIVE = 4, 0, 0x400, 0x100
DFC_SCROLL, DFCS_SCROLLCOMBOBOX = 3, 5
ODS_SELECTED, ODS_DISABLED, ODS_FOCUS = 1, 4, 0x10
TPM_RETURNCMD, TPM_LEFTALIGN, TPM_TOPALIGN = 0x100, 0, 0
MF_STRING, MF_SEPARATOR, MF_GRAYED = 0, 0x800, 1
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 2
SB_LINEUP, SB_LINEDOWN, SB_PAGEUP, SB_PAGEDOWN, SB_THUMBTRACK, SB_THUMBPOSITION = 0, 1, 2, 3, 5, 4
SIF_RANGE, SIF_PAGE, SIF_POS = 1, 2, 4
SB_CTL = 2
IDC_ARROW = 32512
GWL_STYLE, GWL_EXSTYLE, GWL_ID = -16, -20, -12
GA_ROOT = 2
GW_CHILD, GW_HWNDNEXT = 5, 2


# ---------------------------------------------------------------- 구조체
class POINT(ctypes.Structure):
    _fields_ = [("x", wt.LONG), ("y", wt.LONG)]


class RECT(ctypes.Structure):
    _fields_ = [("left", wt.LONG), ("top", wt.LONG), ("right", wt.LONG), ("bottom", wt.LONG)]


class MSG(ctypes.Structure):
    _fields_ = [("hwnd", HWND), ("message", UINT), ("wParam", WPARAM), ("lParam", LPARAM),
                ("time", wt.DWORD), ("pt", POINT)]


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [("cbSize", UINT), ("style", UINT), ("lpfnWndProc", ctypes.c_void_p),
                ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int), ("hInstance", wt.HINSTANCE),
                ("hIcon", wt.HICON), ("hCursor", wt.HANDLE), ("hbrBackground", wt.HBRUSH),
                ("lpszMenuName", wt.LPCWSTR), ("lpszClassName", wt.LPCWSTR), ("hIconSm", wt.HICON)]


class PAINTSTRUCT(ctypes.Structure):
    _fields_ = [("hdc", wt.HDC), ("fErase", wt.BOOL), ("rcPaint", RECT), ("fRestore", wt.BOOL),
                ("fIncUpdate", wt.BOOL), ("rgbReserved", ctypes.c_byte * 32)]


class CLIENTCREATESTRUCT(ctypes.Structure):
    _fields_ = [("hWindowMenu", wt.HANDLE), ("idFirstChild", UINT)]


class DRAWITEMSTRUCT(ctypes.Structure):
    _fields_ = [("CtlType", UINT), ("CtlID", UINT), ("itemID", UINT), ("itemAction", UINT),
                ("itemState", UINT), ("hwndItem", HWND), ("hDC", wt.HDC), ("rcItem", RECT),
                ("itemData", ctypes.c_size_t)]


class NMHDR(ctypes.Structure):
    _fields_ = [("hwndFrom", HWND), ("idFrom", ctypes.c_size_t), ("code", UINT)]


class SYSTEMTIME(ctypes.Structure):
    _fields_ = [("wYear", wt.WORD), ("wMonth", wt.WORD), ("wDayOfWeek", wt.WORD), ("wDay", wt.WORD),
                ("wHour", wt.WORD), ("wMinute", wt.WORD), ("wSecond", wt.WORD), ("wMilliseconds", wt.WORD)]


class NMSELCHANGE(ctypes.Structure):
    _fields_ = [("nmhdr", NMHDR), ("stSelStart", SYSTEMTIME), ("stSelEnd", SYSTEMTIME)]


class SCROLLINFO(ctypes.Structure):
    _fields_ = [("cbSize", UINT), ("fMask", UINT), ("nMin", ctypes.c_int), ("nMax", ctypes.c_int),
                ("nPage", UINT), ("nPos", ctypes.c_int), ("nTrackPos", ctypes.c_int)]


class INITCOMMONCONTROLSEX(ctypes.Structure):
    _fields_ = [("dwSize", wt.DWORD), ("dwICC", wt.DWORD)]


def _f(dll, name, res, *args):
    fn = getattr(dll, name)
    fn.restype = res
    fn.argtypes = list(args)
    return fn


VP = ctypes.c_void_p
GetModuleHandleW = _f(kernel32, "GetModuleHandleW", wt.HMODULE, wt.LPCWSTR)
GlobalAlloc = _f(kernel32, "GlobalAlloc", wt.HGLOBAL, UINT, ctypes.c_size_t)
GlobalLock = _f(kernel32, "GlobalLock", VP, wt.HGLOBAL)
GlobalUnlock = _f(kernel32, "GlobalUnlock", wt.BOOL, wt.HGLOBAL)

RegisterClassExW = _f(user32, "RegisterClassExW", wt.ATOM, ctypes.POINTER(WNDCLASSEXW))
GetClassInfoExW = _f(user32, "GetClassInfoExW", wt.BOOL, wt.HINSTANCE, wt.LPCWSTR, ctypes.POINTER(WNDCLASSEXW))
CreateWindowExW = _f(user32, "CreateWindowExW", HWND, wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
                     ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, HWND, wt.HMENU, wt.HINSTANCE, VP)
DestroyWindow = _f(user32, "DestroyWindow", wt.BOOL, HWND)
DefWindowProcW = _f(user32, "DefWindowProcW", LRESULT, HWND, UINT, WPARAM, LPARAM)
CallWindowProcW = _f(user32, "CallWindowProcW", LRESULT, VP, HWND, UINT, WPARAM, LPARAM)
DefFrameProcW = _f(user32, "DefFrameProcW", LRESULT, HWND, HWND, UINT, WPARAM, LPARAM)
DefMDIChildProcW = _f(user32, "DefMDIChildProcW", LRESULT, HWND, UINT, WPARAM, LPARAM)
TranslateMDISysAccel = _f(user32, "TranslateMDISysAccel", wt.BOOL, HWND, ctypes.POINTER(MSG))
GetMessageW = _f(user32, "GetMessageW", wt.BOOL, ctypes.POINTER(MSG), HWND, UINT, UINT)
PeekMessageW = _f(user32, "PeekMessageW", wt.BOOL, ctypes.POINTER(MSG), HWND, UINT, UINT, UINT)
TranslateMessage = _f(user32, "TranslateMessage", wt.BOOL, ctypes.POINTER(MSG))
DispatchMessageW = _f(user32, "DispatchMessageW", LRESULT, ctypes.POINTER(MSG))
PostQuitMessage = _f(user32, "PostQuitMessage", None, ctypes.c_int)
SendMessageW = _f(user32, "SendMessageW", LRESULT, HWND, UINT, WPARAM, LPARAM)
PostMessageW = _f(user32, "PostMessageW", wt.BOOL, HWND, UINT, WPARAM, LPARAM)
RegisterWindowMessageW = _f(user32, "RegisterWindowMessageW", UINT, wt.LPCWSTR)
ShowWindow = _f(user32, "ShowWindow", wt.BOOL, HWND, ctypes.c_int)
UpdateWindow = _f(user32, "UpdateWindow", wt.BOOL, HWND)
MoveWindow = _f(user32, "MoveWindow", wt.BOOL, HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.BOOL)
SetWindowPos = _f(user32, "SetWindowPos", wt.BOOL, HWND, HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, UINT)
GetWindowRect = _f(user32, "GetWindowRect", wt.BOOL, HWND, ctypes.POINTER(RECT))
GetClientRect = _f(user32, "GetClientRect", wt.BOOL, HWND, ctypes.POINTER(RECT))
ScreenToClient = _f(user32, "ScreenToClient", wt.BOOL, HWND, ctypes.POINTER(POINT))
ClientToScreen = _f(user32, "ClientToScreen", wt.BOOL, HWND, ctypes.POINTER(POINT))
MapWindowPoints = _f(user32, "MapWindowPoints", ctypes.c_int, HWND, HWND, ctypes.POINTER(POINT), UINT)
AdjustWindowRectEx = _f(user32, "AdjustWindowRectEx", wt.BOOL, ctypes.POINTER(RECT), wt.DWORD, wt.BOOL, wt.DWORD)
GetParent = _f(user32, "GetParent", HWND, HWND)
GetAncestor = _f(user32, "GetAncestor", HWND, HWND, UINT)
GetDlgCtrlID = _f(user32, "GetDlgCtrlID", ctypes.c_int, HWND)
SetFocus = _f(user32, "SetFocus", HWND, HWND)
GetFocus = _f(user32, "GetFocus", HWND)
EnableWindow = _f(user32, "EnableWindow", wt.BOOL, HWND, wt.BOOL)
IsWindowEnabled = _f(user32, "IsWindowEnabled", wt.BOOL, HWND)
IsWindowVisible = _f(user32, "IsWindowVisible", wt.BOOL, HWND)
IsWindow = _f(user32, "IsWindow", wt.BOOL, HWND)
IsChild = _f(user32, "IsChild", wt.BOOL, HWND, HWND)
GetWindowTextW = _f(user32, "GetWindowTextW", ctypes.c_int, HWND, wt.LPWSTR, ctypes.c_int)
GetWindowTextLengthW = _f(user32, "GetWindowTextLengthW", ctypes.c_int, HWND)
SetWindowTextW = _f(user32, "SetWindowTextW", wt.BOOL, HWND, wt.LPCWSTR)
MessageBoxW = _f(user32, "MessageBoxW", ctypes.c_int, HWND, wt.LPCWSTR, wt.LPCWSTR, UINT)
MessageBeep = _f(user32, "MessageBeep", wt.BOOL, UINT)
CreatePopupMenu = _f(user32, "CreatePopupMenu", wt.HMENU)
AppendMenuW = _f(user32, "AppendMenuW", wt.BOOL, wt.HMENU, UINT, ctypes.c_size_t, wt.LPCWSTR)
TrackPopupMenu = _f(user32, "TrackPopupMenu", wt.BOOL, wt.HMENU, UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, HWND, VP)
DestroyMenu = _f(user32, "DestroyMenu", wt.BOOL, wt.HMENU)
GetCursorPos = _f(user32, "GetCursorPos", wt.BOOL, ctypes.POINTER(POINT))
GetKeyState = _f(user32, "GetKeyState", ctypes.c_short, ctypes.c_int)
SetCapture = _f(user32, "SetCapture", HWND, HWND)
ReleaseCapture = _f(user32, "ReleaseCapture", wt.BOOL)
OpenClipboard = _f(user32, "OpenClipboard", wt.BOOL, HWND)
EmptyClipboard = _f(user32, "EmptyClipboard", wt.BOOL)
SetClipboardData = _f(user32, "SetClipboardData", wt.HANDLE, UINT, wt.HANDLE)
CloseClipboard = _f(user32, "CloseClipboard", wt.BOOL)
BeginPaint = _f(user32, "BeginPaint", wt.HDC, HWND, ctypes.POINTER(PAINTSTRUCT))
EndPaint = _f(user32, "EndPaint", wt.BOOL, HWND, ctypes.POINTER(PAINTSTRUCT))
GetDC = _f(user32, "GetDC", wt.HDC, HWND)
ReleaseDC = _f(user32, "ReleaseDC", ctypes.c_int, HWND, wt.HDC)
InvalidateRect = _f(user32, "InvalidateRect", wt.BOOL, HWND, ctypes.POINTER(RECT), wt.BOOL)
FillRect = _f(user32, "FillRect", ctypes.c_int, wt.HDC, ctypes.POINTER(RECT), wt.HBRUSH)
FrameRect = _f(user32, "FrameRect", ctypes.c_int, wt.HDC, ctypes.POINTER(RECT), wt.HBRUSH)
DrawTextW = _f(user32, "DrawTextW", ctypes.c_int, wt.HDC, wt.LPCWSTR, ctypes.c_int, ctypes.POINTER(RECT), UINT)
DrawEdge = _f(user32, "DrawEdge", wt.BOOL, wt.HDC, ctypes.POINTER(RECT), UINT, UINT)
DrawFrameControl = _f(user32, "DrawFrameControl", wt.BOOL, wt.HDC, ctypes.POINTER(RECT), UINT, UINT)
DrawFocusRect = _f(user32, "DrawFocusRect", wt.BOOL, wt.HDC, ctypes.POINTER(RECT))
GetSysColor = _f(user32, "GetSysColor", wt.DWORD, ctypes.c_int)
GetSysColorBrush = _f(user32, "GetSysColorBrush", wt.HBRUSH, ctypes.c_int)
LoadCursorW = _f(user32, "LoadCursorW", wt.HANDLE, wt.HINSTANCE, VP)
SetScrollInfo = _f(user32, "SetScrollInfo", ctypes.c_int, HWND, ctypes.c_int, ctypes.POINTER(SCROLLINFO), wt.BOOL)
GetScrollInfo = _f(user32, "GetScrollInfo", wt.BOOL, HWND, ctypes.c_int, ctypes.POINTER(SCROLLINFO))
SetTimer = _f(user32, "SetTimer", ctypes.c_size_t, HWND, ctypes.c_size_t, UINT, VP)
KillTimer = _f(user32, "KillTimer", wt.BOOL, HWND, ctypes.c_size_t)
GetSystemMetrics = _f(user32, "GetSystemMetrics", ctypes.c_int, ctypes.c_int)
SetForegroundWindow = _f(user32, "SetForegroundWindow", wt.BOOL, HWND)
GetWindow = _f(user32, "GetWindow", HWND, HWND, UINT)
if IS64:
    GetWindowLongPtrW = _f(user32, "GetWindowLongPtrW", ctypes.c_ssize_t, HWND, ctypes.c_int)
else:
    GetWindowLongPtrW = _f(user32, "GetWindowLongW", ctypes.c_ssize_t, HWND, ctypes.c_int)
InitCommonControlsEx = _f(comctl32, "InitCommonControlsEx", wt.BOOL, ctypes.POINTER(INITCOMMONCONTROLSEX))

SetBkMode = _f(gdi32, "SetBkMode", ctypes.c_int, wt.HDC, ctypes.c_int)
SetTextColor = _f(gdi32, "SetTextColor", wt.COLORREF, wt.HDC, wt.COLORREF)
SetBkColor = _f(gdi32, "SetBkColor", wt.COLORREF, wt.HDC, wt.COLORREF)
SelectObject = _f(gdi32, "SelectObject", wt.HGDIOBJ, wt.HDC, wt.HGDIOBJ)
DeleteObject = _f(gdi32, "DeleteObject", wt.BOOL, wt.HGDIOBJ)
CreateSolidBrush = _f(gdi32, "CreateSolidBrush", wt.HBRUSH, wt.COLORREF)
CreatePen = _f(gdi32, "CreatePen", wt.HPEN, ctypes.c_int, ctypes.c_int, wt.COLORREF)
MoveToEx = _f(gdi32, "MoveToEx", wt.BOOL, wt.HDC, ctypes.c_int, ctypes.c_int, VP)
LineTo = _f(gdi32, "LineTo", wt.BOOL, wt.HDC, ctypes.c_int, ctypes.c_int)
Ellipse = _f(gdi32, "Ellipse", wt.BOOL, wt.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int)
Rectangle = _f(gdi32, "Rectangle", wt.BOOL, wt.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int)
GetStockObject = _f(gdi32, "GetStockObject", wt.HGDIOBJ, ctypes.c_int)
CreateFontW = _f(gdi32, "CreateFontW", wt.HFONT, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                 ctypes.c_int, wt.DWORD, wt.DWORD, wt.DWORD, wt.DWORD, wt.DWORD, wt.DWORD, wt.DWORD, wt.DWORD,
                 wt.LPCWSTR)
GetTextExtentPoint32W = _f(gdi32, "GetTextExtentPoint32W", wt.BOOL, wt.HDC, wt.LPCWSTR, ctypes.c_int,
                           ctypes.POINTER(wt.SIZE))
CreateCompatibleDC = _f(gdi32, "CreateCompatibleDC", wt.HDC, wt.HDC)
SIZE = wt.SIZE
NULL_BRUSH = 5


# ---------------------------------------------------------------- 도우미
def RGB(r, g, b):
    return r | (g << 8) | (b << 16)


def loword(v):
    return v & 0xFFFF


def hiword(v):
    return (v >> 16) & 0xFFFF


def get_xy(lp):
    return ctypes.c_short(lp & 0xFFFF).value, ctypes.c_short((lp >> 16) & 0xFFFF).value


def makelparam(lo, hi):
    return ((hi & 0xFFFF) << 16) | (lo & 0xFFFF)


def hv(h) -> int:
    """HWND 값을 int로(None → 0)."""
    if h is None:
        return 0
    if isinstance(h, int):
        return h
    if hasattr(h, "value"):
        return h.value or 0
    return int(h)


def get_text(h) -> str:
    n = GetWindowTextLengthW(h)
    buf = ctypes.create_unicode_buffer(n + 2)
    GetWindowTextW(h, buf, n + 2)
    return buf.value


def window_rect(h):
    r = RECT()
    GetWindowRect(h, ctypes.byref(r))
    return r.left, r.top, r.right - r.left, r.bottom - r.top


def client_size(h):
    r = RECT()
    GetClientRect(h, ctypes.byref(r))
    return r.right, r.bottom


def rect_in_parent(h):
    """부모 클라이언트 기준 좌표 (x, y, w, h)."""
    r = RECT()
    GetWindowRect(h, ctypes.byref(r))
    pts = (POINT * 2)(POINT(r.left, r.top), POINT(r.right, r.bottom))
    MapWindowPoints(None, GetParent(h), pts, 2)
    return pts[0].x, pts[0].y, pts[1].x - pts[0].x, pts[1].y - pts[0].y


def set_clipboard_text(owner, text: str) -> bool:
    if not OpenClipboard(owner):
        return False
    try:
        EmptyClipboard()
        data = (text + "\0").encode("utf-16-le")
        hmem = GlobalAlloc(GMEM_MOVEABLE, len(data))
        p = GlobalLock(hmem)
        ctypes.memmove(p, data, len(data))
        GlobalUnlock(hmem)
        SetClipboardData(CF_UNICODETEXT, hmem)
        return True
    finally:
        CloseClipboard()


class Paint:
    """with Paint(hwnd) as (hdc, ps): BeginPaint/EndPaint 짝 맞춤."""

    def __init__(self, hwnd):
        self.hwnd = hwnd
        self.ps = PAINTSTRUCT()

    def __enter__(self):
        self.hdc = BeginPaint(self.hwnd, ctypes.byref(self.ps))
        return self.hdc, self.ps

    def __exit__(self, *a):
        EndPaint(self.hwnd, ctypes.byref(self.ps))


def fill(hdc, x, y, w, h, color_or_sys, sys=True):
    r = RECT(x, y, x + w, y + h)
    if sys:
        FillRect(hdc, ctypes.byref(r), GetSysColorBrush(color_or_sys))
    else:
        br = CreateSolidBrush(color_or_sys)
        FillRect(hdc, ctypes.byref(r), br)
        DeleteObject(br)


def text_out(hdc, text, x, y, w, h, flags=DT_LEFT | DT_VCENTER | DT_SINGLELINE | DT_NOPREFIX, color=None):
    SetBkMode(hdc, TRANSPARENT)
    SetTextColor(hdc, GetSysColor(COLOR_BTNTEXT) if color is None else color)
    r = RECT(x, y, x + w, y + h)
    DrawTextW(hdc, text, -1, ctypes.byref(r), flags)


def edge(hdc, x, y, w, h, kind=EDGE_SUNKEN):
    r = RECT(x, y, x + w, y + h)
    DrawEdge(hdc, ctypes.byref(r), kind, BF_RECT)


def line(hdc, x1, y1, x2, y2, color):
    pen = CreatePen(0, 1, color)
    old = SelectObject(hdc, pen)
    MoveToEx(hdc, x1, y1, None)
    LineTo(hdc, x2, y2)
    SelectObject(hdc, old)
    DeleteObject(pen)

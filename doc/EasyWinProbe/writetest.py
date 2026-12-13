# -*- coding: utf-8 -*-
"""검사기 v4 — 쓰기 테스트 모드 (입력 방식 매트릭스 실측)

선택한 프로그램의 "새 접수 화면"에서 입력 방식별로 값이 들어가는지 시험하고, 끝나면 원래 값으로 되돌립니다.
- 사용자가 "동의"를 입력해야 시작합니다.
- 등록/저장/삭제 같은 버튼과 상단 도구 모음은 절대 누르지 않습니다.
- 입력칸의 원래 값은 복원용으로 메모리에만 두고, 결과 파일에는 길이와 일치 여부만 적습니다.
- 결과: 검사결과\\보낼파일_쓰기테스트_<프로그램>_<날짜시각>.zip (쓰기테스트_결과.txt + .json)
"""
import sys, os, time, datetime, ctypes, json, re, zipfile, subprocess, platform, traceback, shutil, hashlib
from ctypes import wintypes as wt

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)  # 임베디드 Python(._pth)은 스크립트 폴더를 경로에 넣지 않음
import probe  # noqa: E402  같은 폴더의 검사기 v3 (읽기 기능, 창 목록·프로세스 정보 재사용)

VERSION = '4.0 쓰기 테스트 (Python)'
TEST_TEXT = 'EWW1'  # 글자+숫자: 숫자만 받는 칸(KeyPress 필터)이면 '1'만 남음
DANGER_WORDS = ('등록', '저장', '삭제', '수정', '확정', '발송', '출력', '인쇄', '전송', '승인', '상신', '종료', '지움',
                '취소요청', '반려', '결재', '확인서', 'save', 'delete', 'submit', 'print')
SAFE_ANSWERS = ('취소', '아니요', '아니오', '닫기', 'Cancel', 'No', '확인', 'OK')  # '예/Yes'는 누르지 않음
SEC_COMPANY = ('ahnlab', 'nprotect', 'inca internet', 'raonsecure', 'raon secure', 'kings information', 'initech',
               'markany', 'fasoo', 'softcamp', 'softforum', 'wizvera', 'interezen', 'yessign', 'somansa', 'genians',
               'dbsafer', 'sga solutions', 'pentasecurity', 'penta security', 'nshc', 'jiransoft', 'ksign', 'dreamsecurity',
               'hancom secure', 'umlogics', 'nextsecurity', 'eugene')
SEC_EXE = ('astx', 'npk', 'nprotect', 'touchen', 'nxkey', 'kos', 'veraport', 'ipinside', 'delfino', 'anysign',
           'crossex', 'secukey', 'kdf', 'xecure', 'aossvc', 'v3l', 'v3svc', 'asdsvc', 'keysharp', 'kbd', 'keycrypt',
           'magicline', 'unisign', 'drm', 'dlp', 'privacy', 'fsc', 'scsk', 'mkdrm', 'fasoo', 'softcamp')
SEC_DRIVER = ('npk', 'astx', 'touchen', 'nxkey', 'kos', 'kdf', 'keycrypt', 'tkfs', 'sk', 'ahn', 'v3', 'inca',
              'raon', 'kbd', 'keyboard', 'markany', 'fasoo', 'softcamp', 'drm', 'dlp')

user32 = ctypes.WinDLL('user32', use_last_error=True)
kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
gdi32 = ctypes.WinDLL('gdi32', use_last_error=True)
psapi = ctypes.WinDLL('psapi', use_last_error=True)
shell32 = ctypes.WinDLL('shell32', use_last_error=True)

HWND = wt.HWND
LRESULT = ctypes.c_ssize_t
WPARAM = ctypes.c_size_t
LPARAM = ctypes.c_ssize_t
ULONG_PTR = ctypes.c_size_t


def _f(dll, name, res, *args):
    fn = getattr(dll, name)
    fn.restype = res
    fn.argtypes = list(args)
    return fn


WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, HWND, LPARAM)
EnumChildWindows = _f(user32, 'EnumChildWindows', wt.BOOL, HWND, WNDENUMPROC, LPARAM)
EnumWindows = _f(user32, 'EnumWindows', wt.BOOL, WNDENUMPROC, LPARAM)
SendMessageTimeoutW = _f(user32, 'SendMessageTimeoutW', LRESULT, HWND, wt.UINT, WPARAM, LPARAM, wt.UINT, wt.UINT,
                         ctypes.POINTER(ULONG_PTR))
PostMessageW = _f(user32, 'PostMessageW', wt.BOOL, HWND, wt.UINT, WPARAM, LPARAM)
GetClassNameW = _f(user32, 'GetClassNameW', ctypes.c_int, HWND, wt.LPWSTR, ctypes.c_int)
InternalGetWindowText = _f(user32, 'InternalGetWindowText', ctypes.c_int, HWND, wt.LPWSTR, ctypes.c_int)
GetWindowRect = _f(user32, 'GetWindowRect', wt.BOOL, HWND, ctypes.POINTER(wt.RECT))
GetClientRect = _f(user32, 'GetClientRect', wt.BOOL, HWND, ctypes.POINTER(wt.RECT))
MapWindowPoints = _f(user32, 'MapWindowPoints', ctypes.c_int, HWND, HWND, ctypes.POINTER(wt.POINT), wt.UINT)
ClientToScreen = _f(user32, 'ClientToScreen', wt.BOOL, HWND, ctypes.POINTER(wt.POINT))
IsWindow = _f(user32, 'IsWindow', wt.BOOL, HWND)
IsWindowVisible = _f(user32, 'IsWindowVisible', wt.BOOL, HWND)
IsWindowEnabled = _f(user32, 'IsWindowEnabled', wt.BOOL, HWND)
GetParent = _f(user32, 'GetParent', HWND, HWND)
GetWindow = _f(user32, 'GetWindow', HWND, HWND, wt.UINT)
GetAncestor = _f(user32, 'GetAncestor', HWND, HWND, wt.UINT)
GetDlgCtrlID = _f(user32, 'GetDlgCtrlID', ctypes.c_int, HWND)
GetWindowLongW = _f(user32, 'GetWindowLongW', wt.LONG, HWND, ctypes.c_int)
GetWindowThreadProcessId = _f(user32, 'GetWindowThreadProcessId', wt.DWORD, HWND, ctypes.POINTER(wt.DWORD))
AttachThreadInput = _f(user32, 'AttachThreadInput', wt.BOOL, wt.DWORD, wt.DWORD, wt.BOOL)
GetCurrentThreadId = _f(kernel32, 'GetCurrentThreadId', wt.DWORD)
SetFocus = _f(user32, 'SetFocus', HWND, HWND)
GetFocus = _f(user32, 'GetFocus', HWND)
SetForegroundWindow = _f(user32, 'SetForegroundWindow', wt.BOOL, HWND)
GetForegroundWindow = _f(user32, 'GetForegroundWindow', HWND)
BringWindowToTop = _f(user32, 'BringWindowToTop', wt.BOOL, HWND)
GetKeyboardState = _f(user32, 'GetKeyboardState', wt.BOOL, ctypes.POINTER(ctypes.c_ubyte))
SetKeyboardState = _f(user32, 'SetKeyboardState', wt.BOOL, ctypes.POINTER(ctypes.c_ubyte))
MapVirtualKeyW = _f(user32, 'MapVirtualKeyW', wt.UINT, wt.UINT, wt.UINT)
GetSystemMetrics = _f(user32, 'GetSystemMetrics', ctypes.c_int, ctypes.c_int)
GetCursorPos = _f(user32, 'GetCursorPos', wt.BOOL, ctypes.POINTER(wt.POINT))
SetCursorPos = _f(user32, 'SetCursorPos', wt.BOOL, ctypes.c_int, ctypes.c_int)
OpenClipboard = _f(user32, 'OpenClipboard', wt.BOOL, HWND)
CloseClipboard = _f(user32, 'CloseClipboard', wt.BOOL)
EmptyClipboard = _f(user32, 'EmptyClipboard', wt.BOOL)
GetClipboardData = _f(user32, 'GetClipboardData', wt.HANDLE, wt.UINT)
SetClipboardData = _f(user32, 'SetClipboardData', wt.HANDLE, wt.UINT, wt.HANDLE)
GetClipboardSequenceNumber = _f(user32, 'GetClipboardSequenceNumber', wt.DWORD)
GlobalLock = _f(kernel32, 'GlobalLock', ctypes.c_void_p, wt.HGLOBAL)
GlobalUnlock = _f(kernel32, 'GlobalUnlock', wt.BOOL, wt.HGLOBAL)
GlobalAlloc = _f(kernel32, 'GlobalAlloc', wt.HGLOBAL, wt.UINT, ctypes.c_size_t)
CreateWindowExW = _f(user32, 'CreateWindowExW', HWND, wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int,
                     ctypes.c_int, ctypes.c_int, ctypes.c_int, HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID)
DestroyWindow = _f(user32, 'DestroyWindow', wt.BOOL, HWND)
PeekMessageW = _f(user32, 'PeekMessageW', wt.BOOL, ctypes.POINTER(wt.MSG), HWND, wt.UINT, wt.UINT, wt.UINT)
TranslateMessage = _f(user32, 'TranslateMessage', wt.BOOL, ctypes.POINTER(wt.MSG))
DispatchMessageW = _f(user32, 'DispatchMessageW', LRESULT, ctypes.POINTER(wt.MSG))
PrintWindow = _f(user32, 'PrintWindow', wt.BOOL, HWND, wt.HDC, wt.UINT)
GetDC = _f(user32, 'GetDC', wt.HDC, HWND)
ReleaseDC = _f(user32, 'ReleaseDC', ctypes.c_int, HWND, wt.HDC)
CreateCompatibleDC = _f(gdi32, 'CreateCompatibleDC', wt.HDC, wt.HDC)
CreateCompatibleBitmap = _f(gdi32, 'CreateCompatibleBitmap', wt.HBITMAP, wt.HDC, ctypes.c_int, ctypes.c_int)
SelectObject = _f(gdi32, 'SelectObject', wt.HGDIOBJ, wt.HDC, wt.HGDIOBJ)
DeleteObject = _f(gdi32, 'DeleteObject', wt.BOOL, wt.HGDIOBJ)
DeleteDC = _f(gdi32, 'DeleteDC', wt.BOOL, wt.HDC)
GetDIBits = _f(gdi32, 'GetDIBits', ctypes.c_int, wt.HDC, wt.HBITMAP, wt.UINT, wt.UINT, ctypes.c_void_p,
               ctypes.c_void_p, wt.UINT)
IsUserAnAdmin = _f(shell32, 'IsUserAnAdmin', wt.BOOL)

WM_SETTEXT, WM_GETTEXT, WM_GETTEXTLENGTH, WM_CLOSE = 0x0C, 0x0D, 0x0E, 0x10
WM_KEYDOWN, WM_KEYUP, WM_CHAR, WM_COMMAND = 0x100, 0x101, 0x102, 0x111
WM_LBUTTONDOWN, WM_LBUTTONUP, WM_MOUSEMOVE = 0x201, 0x202, 0x200
BM_CLICK, EM_SETSEL = 0xF5, 0xB1
CB_GETCOUNT, CB_GETCURSEL, CB_SETCURSEL = 0x146, 0x147, 0x14E
WM_MDIGETACTIVE = 0x229
VK_CONTROL, VK_MENU, VK_HOME, VK_DOWN, VK_ESCAPE, VK_DELETE = 0x11, 0x12, 0x24, 0x28, 0x1B, 0x2E
ES_PASSWORD, ES_READONLY = 0x20, 0x800


class Blocked(Exception):
    pass


# ------------------------------------------------------------------ 기본 도우미
def hv(h):
    if h is None:
        return 0
    return h if isinstance(h, int) else (getattr(h, 'value', None) or 0)


def cls(h):
    b = ctypes.create_unicode_buffer(256)
    GetClassNameW(h, b, 256)
    return b.value


def caption(h):
    b = ctypes.create_unicode_buffer(512)
    InternalGetWindowText(h, b, 512)
    return b.value


def send(h, msg, wp=0, lp=0, timeout=2000):
    res = ULONG_PTR(0)
    if not SendMessageTimeoutW(h, msg, wp, lp, 2, timeout, ctypes.byref(res)):
        err = ctypes.get_last_error()
        raise Blocked('권한 부족(UIPI)' if err == 5 else '응답 없음(err=%d)' % err)
    return res.value


def post(h, msg, wp=0, lp=0):
    return bool(PostMessageW(h, msg, wp, lp))


def get_text(h):
    n = send(h, WM_GETTEXTLENGTH)
    buf = ctypes.create_unicode_buffer(n + 2)
    send(h, WM_GETTEXT, n + 2, ctypes.addressof(buf))
    return buf.value


def set_text(h, text):
    buf = ctypes.create_unicode_buffer(text)
    return send(h, WM_SETTEXT, 0, ctypes.addressof(buf))


def rect_in(h, ref):
    r = wt.RECT()
    GetWindowRect(h, ctypes.byref(r))
    pts = (wt.POINT * 2)(wt.POINT(r.left, r.top), wt.POINT(r.right, r.bottom))
    MapWindowPoints(None, ref, pts, 2)
    return pts[0].x, pts[0].y, pts[1].x - pts[0].x, pts[1].y - pts[0].y


def client_size(h):
    r = wt.RECT()
    GetClientRect(h, ctypes.byref(r))
    return r.right, r.bottom


def children(h):
    out = []

    def cb(c, _):
        out.append(hv(c))
        return True

    EnumChildWindows(h, WNDENUMPROC(cb), 0)
    return out


def pid_of(h):
    p = wt.DWORD(0)
    GetWindowThreadProcessId(h, ctypes.byref(p))
    return p.value


def top_windows(pid):
    out = []

    def cb(h, _):
        h = hv(h)
        if IsWindowVisible(h) and pid_of(h) == pid:
            out.append(h)
        return True

    EnumWindows(WNDENUMPROC(cb), 0)
    return out


def wait(fn, timeout=2.0, step=0.05):
    end = time.time() + timeout
    while True:
        v = fn()
        if v or time.time() >= end:
            return v
        time.sleep(step)


def makelp(x, y):
    return ((y & 0xFFFF) << 16) | (x & 0xFFFF)


def focus(h):
    me, tid = GetCurrentThreadId(), GetWindowThreadProcessId(h, None)
    ok = AttachThreadInput(me, tid, True)
    try:
        SetFocus(h)
        return hv(GetFocus()) == h
    finally:
        if ok:
            AttachThreadInput(me, tid, False)


def post_click(h, x, y):
    lp = makelp(x, y)
    post(h, WM_MOUSEMOVE, 0, lp)
    post(h, WM_LBUTTONDOWN, 1, lp)
    post(h, WM_LBUTTONUP, 0, lp)


def post_key(h, vk):
    scan = MapVirtualKeyW(vk, 0)
    post(h, WM_KEYDOWN, vk, 1 | (scan << 16))
    post(h, WM_KEYUP, vk, 1 | (scan << 16) | (0xC0 << 24))


# ------------------------------------------------------------------ SendInput
class MOUSEINPUT(ctypes.Structure):
    _fields_ = [('dx', wt.LONG), ('dy', wt.LONG), ('mouseData', wt.DWORD), ('dwFlags', wt.DWORD),
                ('time', wt.DWORD), ('dwExtraInfo', ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [('wVk', wt.WORD), ('wScan', wt.WORD), ('dwFlags', wt.DWORD), ('time', wt.DWORD),
                ('dwExtraInfo', ULONG_PTR)]


class _IU(ctypes.Union):
    _fields_ = [('mi', MOUSEINPUT), ('ki', KEYBDINPUT), ('pad', ctypes.c_byte * 32)]


class INPUT(ctypes.Structure):
    _fields_ = [('type', wt.DWORD), ('u', _IU)]


SendInput = _f(user32, 'SendInput', wt.UINT, wt.UINT, ctypes.POINTER(INPUT), ctypes.c_int)


def _send_inputs(items):
    arr = (INPUT * len(items))(*items)
    return SendInput(len(items), arr, ctypes.sizeof(INPUT)) == len(items)


def _k(vk=0, scan=0, flags=0):
    i = INPUT(type=1)
    i.u.ki = KEYBDINPUT(vk, scan, flags, 0, 0)
    return i


def si_key(vk):
    s = MapVirtualKeyW(vk, 0)
    return _send_inputs([_k(vk, s, 0), _k(vk, s, 2)])


def si_chord(*vks):
    items = [_k(v, MapVirtualKeyW(v, 0), 0) for v in vks] + [_k(v, MapVirtualKeyW(v, 0), 2) for v in reversed(vks)]
    return _send_inputs(items)


def si_type(text):
    ok = True
    for ch in text:
        ok = _send_inputs([_k(0, ord(ch), 4), _k(0, ord(ch), 4 | 2)]) and ok
    return ok


def si_click(sx, sy):
    vx, vy, vw, vh = (GetSystemMetrics(i) for i in (76, 77, 78, 79))
    ax, ay = int((sx - vx) * 65535 / max(1, vw - 1)), int((sy - vy) * 65535 / max(1, vh - 1))

    def m(f):
        i = INPUT(type=0)
        i.u.mi = MOUSEINPUT(ax, ay, 0, 0x8000 | 0x4000 | f, 0, 0)
        return i

    return _send_inputs([m(1), m(2), m(4)])


def force_foreground(h):
    root = hv(GetAncestor(h, 2)) or h
    if hv(GetForegroundWindow()) == root:
        return True
    si_key(VK_MENU)
    SetForegroundWindow(root)
    BringWindowToTop(root)
    return bool(wait(lambda: hv(GetForegroundWindow()) == root, 1.5))


# ------------------------------------------------------------------ 클립보드·캡처
def clip_get():
    for _ in range(10):
        if OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        return None
    try:
        hm = GetClipboardData(13)
        if not hm:
            return None
        p = GlobalLock(hm)
        try:
            return ctypes.wstring_at(p)
        finally:
            GlobalUnlock(hm)
    finally:
        CloseClipboard()


def clip_set(text):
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
        data = (text + '\0').encode('utf-16-le')
        hm = GlobalAlloc(2, len(data))
        p = GlobalLock(hm)
        ctypes.memmove(p, data, len(data))
        GlobalUnlock(hm)
        return bool(SetClipboardData(13, hm))
    finally:
        CloseClipboard()


class BIH(ctypes.Structure):
    _fields_ = [('biSize', wt.DWORD), ('biWidth', wt.LONG), ('biHeight', wt.LONG), ('biPlanes', wt.WORD),
                ('biBitCount', wt.WORD), ('biCompression', wt.DWORD), ('biSizeImage', wt.DWORD),
                ('biXPelsPerMeter', wt.LONG), ('biYPelsPerMeter', wt.LONG), ('biClrUsed', wt.DWORD),
                ('biClrImportant', wt.DWORD)]


def capture_region(top, h):
    """최상위 창을 PrintWindow로 그린 뒤 컨트롤 영역의 픽셀만 돌려줌(비교용, 파일로 저장하지 않음)."""
    r = wt.RECT()
    GetWindowRect(top, ctypes.byref(r))
    w_, h_ = r.right - r.left, r.bottom - r.top
    sdc = GetDC(None)
    mdc = CreateCompatibleDC(sdc)
    bmp = CreateCompatibleBitmap(sdc, w_, h_)
    old = SelectObject(mdc, bmp)
    try:
        PrintWindow(top, mdc, 2)
        bih = BIH(ctypes.sizeof(BIH), w_, -h_, 1, 32, 0, 0, 0, 0, 0, 0)
        buf = (ctypes.c_ubyte * (w_ * h_ * 4))()
        GetDIBits(mdc, bmp, 0, h_, buf, ctypes.byref(bih), 0)
    finally:
        SelectObject(mdc, old)
        DeleteObject(bmp)
        DeleteDC(mdc)
        ReleaseDC(None, sdc)
    cr = wt.RECT()
    GetWindowRect(h, ctypes.byref(cr))
    x0, y0 = cr.left - r.left, cr.top - r.top
    cw, ch = cr.right - cr.left, cr.bottom - cr.top
    data = bytes(buf)
    rows = []
    for yy in range(max(0, y0), min(h_, y0 + ch)):
        a = (yy * w_ + max(0, x0)) * 4
        rows.append(data[a:a + max(0, min(cw, w_ - x0)) * 4])
    return b''.join(rows)


def pixel_diff(a, b):
    if not a or not b or len(a) != len(b):
        return -1
    n = 0
    for i in range(0, len(a), 4):
        if a[i:i + 3] != b[i:i + 3]:
            n += 1
    return n


# ------------------------------------------------------------------ 대상 화면
class Ctl:
    def __init__(self, h, form):
        self.h = h
        self.cls = cls(h)
        self.id = GetDlgCtrlID(h)
        self.x, self.y, self.w, self.hh = rect_in(h, form)

    @property
    def key(self):
        return '%s#%d@%d,%d' % (self.cls, self.id, self.x, self.y)

    def desc(self):
        return '%s(ID %d, 위치 %d,%d, 크기 %dx%d)' % (self.cls, self.id, self.x, self.y, self.w, self.hh)


def active_form(frame):
    for c in children(frame):
        if cls(c) == 'MDIClient' and hv(GetParent(c)) == frame:
            try:
                h = send(c, WM_MDIGETACTIVE)
            except Blocked:
                return frame
            if h and IsWindow(h):
                return h
    return frame


def controls(form):
    out = []
    for h in children(form):
        try:
            out.append(Ctl(h, form))
        except Exception:
            pass
    return out


def on_screen(c, form):
    cw, ch = client_size(form)
    return IsWindowVisible(c.h) and c.x >= 0 and c.y >= 0 and c.x + c.w <= cw + 2 and c.y + c.hh <= ch + 2 and \
        c.w > 0 and c.hh > 0


def is_text(c):
    return ('TextBox' in c.cls or c.cls in ('Edit', 'RichEdit20W', 'RichEdit20A'))


def snapshot(form):
    """입력칸 글자, 콤보 선택·항목 수, 위치를 메모리에만 기록(결과 파일에 값은 남기지 않음)."""
    snap = {}
    for c in controls(form):
        v = None
        try:
            if is_text(c) and not (GetWindowLongW(c.h, -16) & ES_PASSWORD):
                v = ('t', get_text(c.h))
            elif 'ComboBox' in c.cls:
                v = ('c', send(c.h, CB_GETCURSEL), send(c.h, CB_GETCOUNT), get_text(c.h))
            elif 'DTPicker' in c.cls or 'DateTime' in c.cls:
                v = ('d', caption(c.h))
        except Blocked:
            v = ('x',)
        snap[c.h] = (c.key, (c.x, c.y), v)
    return snap


def diff(a, b, exclude=()):
    """값이 바뀐 컨트롤 수(위치 제외)."""
    out = []
    for h, (key, pos, v) in a.items():
        if h in exclude or h not in b:
            continue
        if b[h][2] != v:
            out.append(key)
    return out


def moved(a, b):
    return sum(1 for h in a if h in b and a[h][1] != b[h][1])


def h8(s):
    return hashlib.sha256(s.encode('utf-8')).hexdigest()[:8] if s else ''


# ------------------------------------------------------------------ 결과 기록
class Report:
    def __init__(self):
        self.lines = []
        self.data = {'version': VERSION, 'time': datetime.datetime.now().isoformat(timespec='seconds'), 'tests': [],
                     'env': {}, 'security': {}, 'dialogs': []}

    def p(self, s=''):
        print(s)
        self.lines.append(s)

    def sec(self, t):
        self.p('')
        self.p('=' * 60)
        self.p(t)
        self.p('=' * 60)

    def test(self, kind, method, ctl, screen, side=None, restored=None, note=''):
        rec = {'kind': kind, 'method': method, 'control': ctl, 'screen': screen, 'side_effects': side,
               'restored': restored, 'note': note}
        self.data['tests'].append(rec)
        mark = {True: 'O', False: 'X', None: '-'}
        self.p('  [%s] %-18s 반영=%s  다른칸변화=%s  복원=%s  %s' % (
            kind, method, mark.get(screen, screen), '-' if side is None else side, mark.get(restored, restored),
            note))


R = Report()


def handle_dialogs(pid, frame, known):
    """테스트 중 새로 뜬 메시지박스를 기록하고 안전한 버튼(취소/아니요/확인)으로 닫는다. '예'는 누르지 않는다."""
    found = []
    for h in top_windows(pid):
        if h in known or h == frame:
            continue
        info = {'class': cls(h), 'title': caption(h), 'text': '', 'buttons': []}
        btns = []
        for c in children(h):
            cc = cls(c)
            if cc == 'Static' and caption(c):
                info['text'] += caption(c)[:80]
            elif 'Button' in cc and caption(c):
                lab = re.sub(r'\s*\(&?\w\)$', '', caption(c)).replace('&', '')
                info['buttons'].append(lab)
                btns.append((lab, c))
        pressed = None
        for want in SAFE_ANSWERS:
            for lab, c in btns:
                if lab.lower() == want.lower():
                    post(c, BM_CLICK)
                    pressed = lab
                    break
            if pressed:
                break
        if not pressed and info['class'] != '#32770':
            post(h, WM_CLOSE)
            pressed = '(창 닫기)'
        info['pressed'] = pressed
        wait(lambda: not IsWindow(h), 2.0)
        found.append(info)
        R.data['dialogs'].append(info)
        R.p('    ! 대화상자: [%s] %s → %s' % (info['title'], info['text'][:60], pressed or '누르지 않음(사용자가 닫아야 함)'))
    return found


# ------------------------------------------------------------------ 시험 항목
class Tester:
    def __init__(self, frame, sendinput=False, tabs=0, ask=input):
        self.frame = frame
        self.pid = pid_of(frame)
        self.form = active_form(frame)
        self.si = sendinput
        self.tabs = tabs
        self.ask = ask
        self.known = set(top_windows(self.pid))
        self.deadline = 0.0  # 화면을 쓰는 시간 상한(0이면 없음). 넘으면 남은 시험을 건너뛰고 그때까지의 결과를 저장한다
        self.cut = False

    def over(self):
        """시간 상한을 넘었으면 True. 시험 하나를 시작하기 전에만 확인한다(시작한 시험은 복원까지 끝낸다)."""
        if self.deadline and time.time() > self.deadline:
            self.cut = True
            return True
        return False

    def settle(self, t=0.3):
        time.sleep(t)
        handle_dialogs(self.pid, self.frame, self.known)

    def focus_away(self):
        focus(self.form)

    def header_row(self, c):
        """화면 맨 위 줄(접수번호·접수구분 등)이면 True → 시험 대상 순서에서 뒤로 미룸."""
        return c.y < 45 or hv(GetParent(c.h)) == self.form

    def candidates(self):
        cs = [c for c in controls(self.form) if on_screen(c, self.form) and IsWindowEnabled(c.h)]
        return cs

    # ---- 입력칸
    def test_text(self):
        R.sec('【1】 입력칸(TextBox) 쓰기 → 다시 읽기 → 복원')
        tbs = []
        for c in self.candidates():
            if not is_text(c) or c.w < 30 or c.hh < 12:
                continue
            st = GetWindowLongW(c.h, -16)
            if st & (ES_PASSWORD | ES_READONLY):
                continue
            try:
                if get_text(c.h) == '':
                    tbs.append(c)
            except Blocked as e:
                R.p('  읽기 실패: %s' % e)
                return
        if not tbs:
            R.p('  시험할 빈 입력칸이 없습니다(새 접수 화면에서 실행하세요).')
            return
        # 화면 맨 위 머리 줄(접수번호 등)보다 탭·프레임 안의 넓은 칸을 먼저 고른다
        tbs.sort(key=lambda c: (self.header_row(c), c.w < 80, c.y, c.x))
        R.p('  빈 입력칸 %d개 중 2개로 시험합니다. 시험 글자: "%s"' % (len(tbs), TEST_TEXT))
        methods = ['settext', 'settext_focus', 'chars', 'uia'] + (['sendinput'] if self.si else [])
        for c in tbs[:2]:
            R.p('  대상: ' + c.desc())
            for m in methods:
                if self.over():
                    return
                self.one_text(c, m)

    def one_text(self, c, m):
        before = snapshot(self.form)
        note = ''
        try:
            if m == 'settext':
                set_text(c.h, TEST_TEXT)
            elif m == 'settext_focus':
                focus(c.h)
                set_text(c.h, TEST_TEXT)
                self.focus_away()
            elif m == 'chars':
                focus(c.h)
                send(c.h, EM_SETSEL, 0, -1)
                post(c.h, WM_CHAR, 8, 1)
                for ch in TEST_TEXT:
                    post(c.h, WM_CHAR, ord(ch), 1)
                time.sleep(0.2)
                self.focus_away()
            elif m == 'uia':
                el = probe.uia.ElementFromHandle(c.h)
                pat = el.GetCurrentPattern(10002)
                if not pat:
                    R.test('입력칸', m, c.key, None, note='ValuePattern 없음')
                    return
                pat.QueryInterface(probe.UIA.IUIAutomationValuePattern).SetValue(TEST_TEXT)
            elif m == 'sendinput':
                if not force_foreground(self.frame):
                    R.test('입력칸', m, c.key, None, note='대상 창을 앞으로 가져오지 못함')
                    return
                focus(c.h)
                send(c.h, EM_SETSEL, 0, -1)
                si_key(VK_DELETE)
                ok = si_type(TEST_TEXT)
                time.sleep(0.3)
                note = '' if ok else 'SendInput 거부됨'
                self.focus_away()
        except Blocked as e:
            R.test('입력칸', m, c.key, False, note=str(e))
            return
        except Exception as e:  # noqa
            R.test('입력칸', m, c.key, False, note='%s: %s' % (type(e).__name__, e))
            self.restore_text(c)
            return
        self.settle()
        got = get_text(c.h)
        after = snapshot(self.form)
        side = diff(before, after, exclude={c.h})
        if got == TEST_TEXT:
            res = True
        elif got and got in TEST_TEXT:
            res, note = False, (note + ' 일부만 들어감(%r: 숫자 칸 필터 등)' % got).strip()
        elif got == '':
            res, note = False, (note + ' 반영 안 됨').strip()
        else:
            res, note = False, (note + ' 다른 값(길이 %d)' % len(got)).strip()
        restored = self.restore_text(c, before)
        R.test('입력칸', m, c.key, res, len(side), restored, note)

    def restore_text(self, c, before=None):
        try:
            focus(c.h)
            set_text(c.h, '')
            self.focus_away()
            self.settle(0.2)
            ok = get_text(c.h) == ''
            if before is not None:
                after = snapshot(self.form)
                changed = [h for h, (k, pos, v) in before.items() if h in after and after[h][2] != v]
                for h in changed:  # 다른 칸이 같이 바뀌었으면 그 칸도 되돌림(글자 칸만)
                    v = before[h][2]
                    if v and v[0] == 't':
                        set_text(h, v[1])
                self.settle(0.1)
                ok = ok and not diff(before, snapshot(self.form))
            return ok
        except Blocked:
            return False

    # ---- 콤보
    def test_combo(self):
        R.sec('【2】 목록(ComboBox) 선택 → 다시 읽기 → 복원 (다른 목록이 따라 바뀌면 "이벤트 발생")')
        cbs = []
        for c in self.candidates():
            if 'ComboBox' not in c.cls:
                continue
            try:
                if send(c.h, CB_GETCOUNT) >= 2:
                    cbs.append(c)
            except Blocked as e:
                R.p('  읽기 실패: %s' % e)
                return
        if not cbs:
            R.p('  시험할 목록이 없습니다.')
            return
        cbs.sort(key=lambda c: (self.header_row(c), c.y, c.x))
        for c in cbs[:2]:
            R.p('  대상: ' + c.desc())
            for m in ['setcursel', 'setcursel_notify', 'keys'] + (['sendinput'] if self.si else []):
                if self.over():
                    return
                self.one_combo(c, m)

    def notify(self, c):
        parent = hv(GetParent(c.h))
        send(parent, WM_COMMAND, (1 << 16) | (c.id & 0xFFFF), c.h)

    def one_combo(self, c, m):
        before = snapshot(self.form)
        cur = send(c.h, CB_GETCURSEL)
        cur = -1 if cur > 0x7FFFFFFF else cur
        n = send(c.h, CB_GETCOUNT)
        target = (cur + 1) % n if cur >= 0 else 1
        if target == cur:
            target = 0
        note = ''
        try:
            if m == 'setcursel':
                send(c.h, CB_SETCURSEL, target)
            elif m == 'setcursel_notify':
                send(c.h, CB_SETCURSEL, target)
                self.notify(c)
            elif m == 'keys':
                focus(c.h)
                post_key(c.h, VK_HOME)
                for _ in range(target):
                    post_key(c.h, VK_DOWN)
            elif m == 'sendinput':
                if not force_foreground(self.frame):
                    R.test('목록', m, c.key, None, note='대상 창을 앞으로 가져오지 못함')
                    return
                focus(c.h)
                si_key(VK_HOME)
                for _ in range(target):
                    si_key(VK_DOWN)
        except Blocked as e:
            R.test('목록', m, c.key, False, note=str(e))
            return
        self.settle()
        got = send(c.h, CB_GETCURSEL)
        after = snapshot(self.form)
        side = diff(before, after, exclude={c.h})
        res = got == target
        # 복원: 원래 항목 + 통지(연쇄 목록도 되돌리기)
        try:
            send(c.h, CB_SETCURSEL, cur if cur >= 0 else 0xFFFFFFFF)
            if side or m != 'setcursel':
                self.notify(c)
            self.focus_away()
            self.settle(0.2)
            restored = not diff(before, snapshot(self.form))
        except Blocked:
            restored = False
        R.test('목록', m, c.key, res, len(side), restored, note or ('다른 칸 %d개 변화(이벤트 발생)' % len(side) if side else ''))

    # ---- 날짜
    def test_date(self):
        R.sec('【3】 날짜(DTPicker) 입력 → 다시 읽기 → 복원')
        ds = [c for c in self.candidates() if 'DTPicker' in c.cls or 'DateTime' in c.cls]
        if not ds:
            R.p('  날짜 칸이 없습니다.')
            return
        c = sorted(ds, key=lambda c: (c.y, c.x))[0]
        orig = caption(c.h)
        nums = re.findall(r'\d+', orig)
        R.p('  대상: %s, 표시 형식: %s' % (c.desc(), re.sub(r'\d', '9', orig)))
        if len(nums) < 3 or len(nums[0]) != 4:
            R.p('  날짜 형식을 알 수 없어 건너뜁니다.')
            return
        y, mo, d = int(nums[0]), int(nums[1]), int(nums[2])
        nd = d + 1 if d < 28 else d - 1
        new = '%04d%02d%02d' % (y, mo, nd)
        for m in ['settext', 'keys'] + (['sendinput'] if self.si else []):
            if self.over():
                return
            before = snapshot(self.form)
            try:
                if m == 'settext':
                    set_text(c.h, '%04d-%02d-%02d' % (y, mo, nd))
                elif m == 'keys':
                    focus(c.h)
                    post_key(c.h, VK_HOME)
                    for ch in new:
                        post(c.h, WM_CHAR, ord(ch), 1)
                elif m == 'sendinput':
                    if not force_foreground(self.frame):
                        R.test('날짜', m, c.key, None, note='대상 창을 앞으로 가져오지 못함')
                        continue
                    focus(c.h)
                    si_key(VK_HOME)
                    si_type(new)
            except Blocked as e:
                R.test('날짜', m, c.key, False, note=str(e))
                continue
            self.settle()
            self.focus_away()
            self.settle(0.2)
            got = ''.join(re.findall(r'\d+', caption(c.h)))
            side = diff(before, snapshot(self.form), exclude={c.h})
            res = got.endswith('%02d' % nd) and got != ''.join(nums)
            # 복원(키 메시지)
            try:
                focus(c.h)
                post_key(c.h, VK_HOME)
                for ch in '%04d%02d%02d' % (y, mo, d):
                    post(c.h, WM_CHAR, ord(ch), 1)
                time.sleep(0.3)  # 키 메시지가 처리된 뒤에 포커스를 옮긴다(먼저 옮기면 입력이 섞임)
                self.focus_away()
                self.settle(0.2)
                restored = caption(c.h) == orig
            except Blocked:
                restored = False
            R.test('날짜', m, c.key, res, len(side), restored)

    # ---- 체크
    def test_check(self):
        R.sec('【4】 체크(AfxWnd40 등) 누르기 → 화면 변화 → 다시 눌러 복원')
        cs = [c for c in self.candidates() if c.cls.startswith('AfxWnd') and 8 <= c.hh <= 30 and c.w >= 10]
        if not cs:
            R.p('  체크 칸이 없습니다.')
            return
        c = sorted(cs, key=lambda c: (c.y, c.x))[0]
        R.p('  대상: ' + c.desc())
        methods = ['bm_click', 'msg_click'] + (['sendinput'] if self.si else [])
        for m in methods:
            if self.over():
                return
            self.focus_away()
            time.sleep(0.1)
            before = capture_region(self.frame, c.h)
            snap = snapshot(self.form)

            def act():
                if m == 'bm_click':
                    post(c.h, BM_CLICK)
                elif m == 'msg_click':
                    post_click(c.h, min(6, c.w // 2), c.hh // 2)
                else:
                    if not force_foreground(self.frame):
                        raise Blocked('대상 창을 앞으로 가져오지 못함')
                    p = wt.POINT(min(6, c.w // 2), c.hh // 2)
                    ClientToScreen(c.h, ctypes.byref(p))
                    old = wt.POINT()
                    GetCursorPos(ctypes.byref(old))
                    si_click(p.x, p.y)
                    time.sleep(0.05)
                    SetCursorPos(old.x, old.y)

            try:
                act()
            except Blocked as e:
                R.test('체크', m, c.key, False, note=str(e))
                continue
            self.settle()
            self.focus_away()  # 포커스 사각형이 비교에 섞이지 않게
            time.sleep(0.15)
            after = capture_region(self.frame, c.h)
            changed = pixel_diff(before, after)
            side = diff(snap, snapshot(self.form))
            res = changed > 3
            restored = True
            if res:
                try:
                    act()
                    self.settle()
                    self.focus_away()
                    time.sleep(0.15)
                    restored = pixel_diff(before, capture_region(self.frame, c.h)) <= 3
                except Blocked:
                    restored = False
            R.test('체크', m, c.key, res, len(side), restored, '화면 픽셀 변화 %d' % changed)

    # ---- 탭
    def test_tab(self):
        R.sec('【5】 탭(SSTab) 전환 → 원래 탭으로 복귀')
        ts = [c for c in self.candidates() if 'SSTab' in c.cls or 'TabStrip' in c.cls or c.cls == 'SysTabControl32']
        if not ts:
            R.p('  탭이 없습니다.')
            return
        c = max(ts, key=lambda c: c.w * c.hh)
        n = self.tabs
        cw, _ = client_size(c.h)
        xs = None
        if not n:
            xs = self.detect_tabs(c)
            n = len(xs)
            if n < 2:
                R.p('  탭 머리글을 찾지 못해 건너뜁니다(탭 %d개 확인).' % n)
                return
            R.p('  탭 개수 자동 확인: %d개' % n)
        R.p('  대상: %s, 탭 %d개' % (c.desc(), n))
        orig = snapshot(self.form)

        def header(i):
            if xs:
                return xs[i], 10
            return cw * i // n + cw // n // 2, 10

        for m in ['msg_click'] + (['sendinput_click'] if self.si else []):
            if self.over():
                return
            moved_n = 0
            for i in range(n):
                x, y = header(i)
                if m == 'msg_click':
                    post_click(c.h, x, y)
                else:
                    if not force_foreground(self.frame):
                        break
                    p = wt.POINT(x, y)
                    ClientToScreen(c.h, ctypes.byref(p))
                    si_click(p.x, p.y)
                self.settle(0.3)
                moved_n = moved(orig, snapshot(self.form))
                if moved_n:
                    break
            res = moved_n > 0
            # 원래 탭으로: 각 탭 머리글을 눌러 위치가 처음과 같아지는 탭을 찾음
            restored = moved(orig, snapshot(self.form)) == 0
            for i in range(n):
                if restored:
                    break
                post_click(c.h, *header(i))
                self.settle(0.3)
                restored = moved(orig, snapshot(self.form)) == 0
            R.test('탭', m, c.key, res, moved_n, restored, '컨트롤 %d개 위치 이동' % moved_n)

    def detect_tabs(self, c, samples=16):
        """탭 머리글 줄을 왼쪽부터 메시지 클릭해 보며 '보이는 컨트롤 묶음'이 몇 가지로 바뀌는지 세어 탭 개수를 알아낸다.
        탭마다 처음 반응한 x 좌표를 돌려주고, 끝나면 처음 탭으로 되돌린다."""
        cw, _ = client_size(c.h)

        def state():
            return frozenset(h for h, (k, (x, y), v) in snapshot(self.form).items() if x > -2000 and y > -2000)

        first = state()
        seen = {}
        for j in range(samples):
            x = cw * (2 * j + 1) // (2 * samples)
            post_click(c.h, x, 10)
            self.settle(0.25)
            seen.setdefault(state(), x)
        back = seen.get(first)
        if back is not None:
            post_click(c.h, back, 10)
            self.settle(0.3)
        return sorted(seen.values())

    # ---- 그리드
    def test_grid(self):
        R.sec('【6】 표(Spread 그리드) Ctrl+C 복사 (클립보드 글자는 복원)')
        gs = [c for c in self.candidates() if 'Spread' in c.cls or 'SPR' in c.cls.upper() or 'Grid' in c.cls]
        if not gs:
            R.p('  화면에 보이는 표가 없습니다.')
            return
        c = max(gs, key=lambda c: c.w * c.hh)
        R.p('  대상: ' + c.desc())
        saved = clip_get()
        try:
            for m in ['ctrl_c_post', 'ctrl_c_attach'] + (['ctrl_c_sendinput'] if self.si else []):
                if self.over():
                    break
                clip_set('')
                seq = GetClipboardSequenceNumber()
                try:
                    if m == 'ctrl_c_post':
                        focus(c.h)
                        post(c.h, WM_KEYDOWN, ord('C'), 1)
                    elif m == 'ctrl_c_attach':
                        me, tid = GetCurrentThreadId(), GetWindowThreadProcessId(c.h, None)
                        ok = AttachThreadInput(me, tid, True)
                        try:
                            SetFocus(c.h)
                            time.sleep(0.05)
                            st = (ctypes.c_ubyte * 256)()
                            GetKeyboardState(st)
                            old = st[VK_CONTROL]
                            st[VK_CONTROL] = old | 0x80
                            SetKeyboardState(st)
                            try:
                                send(c.h, WM_KEYDOWN, ord('C'), 1)
                                post(c.h, WM_KEYUP, ord('C'), 0xC0000001)
                            finally:
                                st[VK_CONTROL] = old
                                SetKeyboardState(st)
                        finally:
                            if ok:
                                AttachThreadInput(me, tid, False)
                    else:
                        if not force_foreground(self.frame):
                            raise Blocked('대상 창을 앞으로 가져오지 못함')
                        focus(c.h)
                        si_chord(VK_CONTROL, ord('C'))
                except Blocked as e:
                    R.test('표', m, c.key, False, note=str(e))
                    continue
                changed = wait(lambda: GetClipboardSequenceNumber() != seq, 1.5)
                self.settle(0.1)
                txt = (clip_get() or '') if changed else None
                if txt is None:
                    R.test('표', m, c.key, False, None, None, '클립보드 변화 없음')
                else:
                    rows = [r for r in txt.replace('\r\n', '\n').split('\n') if r]
                    cols = max((r.count('\t') + 1 for r in rows), default=0)
                    R.test('표', m, c.key, True, None, None, ('%d행 x %d열 복사됨(내용은 기록 안 함)' % (len(rows), cols))
                           if rows else '복사됨(빈 표)')
        finally:
            clip_set(saved)

    # ---- 검색 팝업
    def test_lookup(self):
        R.sec('【7】 돋보기(검색) 버튼 → 팝업 구조 읽기 → 닫기')
        cs = self.candidates()
        tbs = [c for c in cs if is_text(c)]
        btn = None
        for c in sorted(cs, key=lambda c: (self.header_row(c), c.y, c.x)):
            if 'Button' not in c.cls or c.w > 32 or c.hh > 32 or caption(c.h).strip():
                continue
            if any(-6 <= c.x - (t.x + t.w) <= 30 and abs(c.y - t.y) <= 8 for t in tbs):
                btn = c
                break
        if not btn:
            R.p('  입력칸 옆의 글자 없는 작은 버튼(돋보기)을 찾지 못했습니다.')
            return
        R.p('  대상: ' + btn.desc())
        before_snap = snapshot(self.form)
        before_tops = set(top_windows(self.pid))
        try:
            post(btn.h, BM_CLICK)
        except Exception as e:  # noqa
            R.test('검색 팝업', 'bm_click', btn.key, False, note=str(e))
            return
        pop = wait(lambda: next((h for h in top_windows(self.pid) if h not in before_tops), 0), 3.0)
        if not pop:
            R.test('검색 팝업', 'bm_click', btn.key, False, note='3초 안에 새 창이 뜨지 않음')
            return
        kinds = {}
        for c in children(pop):
            kinds[cls(c)] = kinds.get(cls(c), 0) + 1
        info = '창 클래스 %s, 제목 길이 %d, 자식 %s' % (cls(pop), len(caption(pop)),
                                                ', '.join('%s %d' % kv for kv in sorted(kinds.items())))
        R.p('    팝업: ' + info)
        R.data['lookup_popup'] = {'class': cls(pop), 'children': kinds,
                                  'buttons': [caption(c) for c in children(pop) if 'Button' in cls(c)]}
        if cls(pop) == '#32770':
            handle_dialogs(self.pid, self.frame, before_tops)
            R.test('검색 팝업', 'bm_click', btn.key, False, note='팝업 대신 메시지박스: ' + info)
            return
        post(pop, WM_CLOSE)
        closed = wait(lambda: not IsWindow(pop), 2.0)
        if not closed:
            post_key(pop, VK_ESCAPE)
            closed = wait(lambda: not IsWindow(pop), 2.0)
        if not closed:
            if self.ask:
                self.ask('  ※ 검색 창이 자동으로 닫히지 않았습니다. 검색 창의 [닫기]를 직접 누른 뒤 Enter: ')
            else:
                R.p('  ※ 검색 창이 자동으로 닫히지 않았습니다. 검색 창의 [닫기]를 직접 눌러 주세요(2분 동안 기다림).')
                wait(lambda: not IsWindow(pop), max(8, self.deadline - time.time()) if self.deadline else 120)
            closed = not IsWindow(pop)
        self.settle(0.3)
        side = diff(before_snap, snapshot(self.form))
        R.test('검색 팝업', 'bm_click', btn.key, True, len(side), closed and not side,
               '닫기: %s' % ('WM_CLOSE/Esc' if closed else '사용자'))

    # ---- 자기 창 SendInput 기준 시험
    def test_self_sendinput(self):
        R.sec('【0-2】 기준 시험: 검사기 자신의 입력칸에 실제 키보드 입력(SendInput)')
        h = CreateWindowExW(0x8, 'EDIT', '', 0x10CF0000, 100, 100, 300, 60, None, None, None, None)
        if not h:
            R.p('  기준 창을 만들지 못했습니다.')
            return
        try:
            force_foreground(h)
            SetFocus(h)
            ok = si_type('EWW-OK')
            msg = wt.MSG()
            end = time.time() + 0.8
            while time.time() < end:
                while PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                    TranslateMessage(ctypes.byref(msg))
                    DispatchMessageW(ctypes.byref(msg))
                time.sleep(0.02)
            got = get_text(h)
            res = got == 'EWW-OK'
            R.data['self_sendinput'] = {'accepted': ok, 'typed_ok': res}
            R.test('기준', 'sendinput', 'self', res, note='SendInput 반환 %s, 읽은 길이 %d' % (ok, len(got)))
        finally:
            DestroyWindow(h)


# ------------------------------------------------------------------ 보안 프로그램 목록
def security_scan():
    R.sec('【0-1】 보안 프로그램(키보드 보안·DRM 등) 목록 — 이름이 맞는 것만 기록')
    tbl = probe.process_table()
    hits, seen = [], set()
    for pid, (ppid, exe) in tbl.items():
        name = exe.lower()
        comp = ''
        path = probe.proc_path(pid)
        if path:
            v = probe.file_version(path)
            comp = (v.get('CompanyName') or '') + ' / ' + (v.get('FileDescription') or '')
        key = (exe, comp)
        if key in seen:
            continue
        if any(k in name for k in SEC_EXE) or any(k in comp.lower() for k in SEC_COMPANY):
            seen.add(key)
            hits.append({'exe': exe, 'company': comp.strip(' /')})
    drivers = []
    try:
        arr = (ctypes.c_void_p * 2048)()
        need = wt.DWORD(0)
        psapi.EnumDeviceDrivers.argtypes = [ctypes.c_void_p, wt.DWORD, ctypes.POINTER(wt.DWORD)]
        psapi.GetDeviceDriverBaseNameW.argtypes = [ctypes.c_void_p, wt.LPWSTR, wt.DWORD]
        if psapi.EnumDeviceDrivers(arr, ctypes.sizeof(arr), ctypes.byref(need)):
            n = min(need.value // ctypes.sizeof(ctypes.c_void_p), 2048)
            b = ctypes.create_unicode_buffer(260)
            for i in range(n):
                if arr[i] and psapi.GetDeviceDriverBaseNameW(arr[i], b, 260):
                    nm = b.value.lower()
                    if any(nm.startswith(k) or ('_' + k) in nm for k in SEC_DRIVER):
                        drivers.append(b.value)
    except Exception as e:  # noqa
        drivers.append('(드라이버 목록 실패: %s)' % e)
    R.data['security'] = {'processes': hits, 'drivers': sorted(set(drivers)), 'process_count': len(tbl)}
    R.p('  실행 중 프로세스 %d개 중 해당: %d개' % (len(tbl), len(hits)))
    for x in hits:
        R.p('   - %s  (%s)' % (x['exe'], x['company']))
    R.p('  드라이버 중 해당: %s' % (', '.join(sorted(set(drivers))) or '없음'))


# ------------------------------------------------------------------ 실행
def relaunch_as_admin(args):
    params = ' '.join('"%s"' % a for a in [os.path.abspath(__file__)] + args)
    r = shell32.ShellExecuteW(None, 'runas', sys.executable, params, BASE_DIR, 1)
    return r > 32


def out_paths(pname):
    stamp = datetime.datetime.now().strftime('%m월%d일_%H시%M분%S초')
    name = '쓰기테스트_%s_%s' % (re.sub(r'[^\w\-]', '_', pname)[:25], stamp)
    for base in (BASE_DIR, os.path.join(os.path.expanduser('~'), 'Desktop'), os.environ.get('TEMP', '.')):
        try:
            res = os.path.join(base, '검사결과')
            os.makedirs(res, exist_ok=True)
            t = os.path.join(res, '.w')
            open(t, 'w').close()
            os.remove(t)
            return os.path.join(res, '보낼파일_' + name + '.zip')
        except Exception:
            continue
    raise RuntimeError('결과를 저장할 폴더가 없습니다.')


TIME_LIMIT = 40  # 초. 화면을 쓰는 시간(읽기 검사까지 합쳐 1분 이내가 되게)


def run(frame, sendinput=False, tabs=0, ask=input, explorer=True, only=None, limit=TIME_LIMIT):
    pid = pid_of(frame)
    path = probe.proc_path(pid) or ''
    pname = os.path.splitext(os.path.basename(path))[0] if path else 'unknown'
    ver = probe.file_version(path) if path else {}
    R.p('검사기 %s / Python %s %s' % (VERSION, platform.python_version(), platform.architecture()[0]))
    R.p('대상: %s (%s) / 32비트=%s / 관리자=%s' % (pname, ver.get('FileVersion', '?'),
                                           {1: '예', 0: '아니요'}.get(probe.proc_is32(pid), '?'),
                                           {1: '예', 0: '아니요'}.get(probe.proc_elevation(pid), '?')))
    R.p('검사기 관리자 권한: %s' % ('예' if IsUserAnAdmin() else '아니요'))
    R.data['env'] = {'target': pname, 'target_version': ver.get('FileVersion'), 'target_32bit': probe.proc_is32(pid),
                     'target_admin': probe.proc_elevation(pid), 'probe_admin': bool(IsUserAnAdmin()),
                     'os': platform.platform(), 'sendinput_consent': sendinput, 'tabs': tabs}
    ow = hv(GetWindow(frame, 4))  # 본 창의 주인(VB6는 숨은 ThunderRT6Main) — 창 목록 규칙 확인용
    R.data['env'].update(frame_class=cls(frame), frame_owner_class=cls(ow) if ow else '',
                         frame_owner_visible=bool(ow and IsWindowVisible(ow)),
                         frame_appwindow=bool(GetWindowLongW(frame, -20) & 0x40000))
    t = Tester(frame, sendinput, tabs, ask)
    R.p('검사 화면: %s (%s)' % (caption(t.form), cls(t.form)))
    initial = snapshot(t.form)
    # 순서 = 중요한 것부터(시간 상한에 닿으면 뒤의 것이 빠진다)
    steps = [('security', security_scan), ('self', t.test_self_sendinput), ('text', t.test_text),
             ('combo', t.test_combo), ('grid', t.test_grid), ('lookup', t.test_lookup), ('date', t.test_date),
             ('check', t.test_check), ('tab', t.test_tab)]
    t.deadline = time.time() + limit if limit else 0.0
    skipped = []
    for key, fn in steps:
        if only and key not in only:
            continue
        if key == 'self' and not sendinput:
            continue
        if t.over():
            skipped.append(key)
            continue
        try:
            fn()
        except Exception:
            R.p('  (이 항목에서 오류) ' + traceback.format_exc(limit=2).strip().splitlines()[-1])
            R.data.setdefault('errors', []).append(traceback.format_exc(limit=3))
        handle_dialogs(t.pid, frame, t.known)
    if t.cut:
        R.data['time_limit'] = {'seconds': limit, 'skipped': skipped}
        R.p('')
        R.p('※ 시간 상한(%d초)에 닿아 남은 시험을 건너뛰었습니다%s. 여기까지의 결과를 저장합니다.'
            % (limit, ' (%s)' % ', '.join(skipped) if skipped else ''))
    R.sec('【8】 복원 확인: 시작할 때와 지금 화면 비교')
    final = snapshot(t.form)
    changed = diff(initial, final)
    R.data['restore_diff'] = changed
    R.p('  값이 달라진 칸: %d개 %s' % (len(changed), ('(' + ', '.join(changed[:10]) + ')') if changed else '— 모두 원래대로'))
    R.p('')
    R.p('★ 이 화면은 저장하지 말고 닫으세요. (등록/저장 버튼은 누르지 않았습니다)')
    zip_path = out_paths(pname)
    tmp_txt = zip_path[:-4] + '.txt'
    with open(tmp_txt, 'w', encoding='utf-8-sig', newline='\r\n') as f:
        f.write('\n'.join(R.lines))
    with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as z:
        z.write(tmp_txt, '쓰기테스트_결과.txt')
        z.writestr('쓰기테스트_결과.json', json.dumps(R.data, ensure_ascii=False, indent=1))
    os.remove(tmp_txt)
    R.p('')
    R.p('▶ 결과 파일(이름이 "보낼파일_쓰기테스트_"로 시작)을 담당자에게 보내 주세요.')
    R.p('   ' + zip_path)
    if explorer:
        try:
            subprocess.Popen(['explorer.exe', '/select,' + zip_path])
        except Exception:
            pass
    print('ZIP=' + zip_path)
    return zip_path


def choose_window():
    wins = probe.list_top_windows()
    print('지금 열려 있는 창 목록:')
    for i, h in enumerate(wins, 1):
        p = probe.proc_path(probe.win_pid(h))
        pn = os.path.splitext(os.path.basename(p))[0] if p else '?'
        print('%3d) %s  [%s]' % (i, probe.win_text(h), pn))
    print()
    sel = input('시험할 프로그램 창의 번호를 입력하고 Enter (q = 종료): ').strip()
    if sel.isdigit() and 1 <= int(sel) <= len(wins):
        return hv(wins[int(sel) - 1])
    return 0


INTRO = '''=====================================================
  검사기 v4 - 쓰기 테스트 (입력 방식 실측)
=====================================================
이 시험은 선택한 프로그램의 화면에 실제로 글자를 넣어 봅니다.

[시작 전에 꼭 준비하세요]
  1. 시험할 프로그램에서 "새 접수" 화면을 열어 두세요(아무것도 입력하지 않은 빈 화면).
     이미 작성 중인 접수나 조회한 기존 접수 화면에서는 하지 마세요.
  2. 화면을 최소화하지 말고 크게 띄워 두세요.
  3. 시험 중에는 마우스와 키보드를 만지지 마세요(1분 이내, 넘으면 남은 시험을 건너뜁니다).

[검사기가 하는 일]
  - 빈 입력칸 2개에 "EWW1"을 넣었다가 지움 / 목록 2개를 바꿨다가 되돌림
  - 날짜 1개, 체크 1개, 탭 전환, 표 복사(Ctrl+C), 돋보기 검색 창 열고 닫기
  - 보안 프로그램(키보드 보안 등) 이름 확인

[검사기가 하지 않는 일]
  - 등록/저장/삭제/수정/출력 버튼, 상단 도구 모음은 절대 누르지 않습니다.
  - 입력칸에 원래 있던 값은 결과 파일에 적지 않습니다(길이와 일치 여부만).
  - 클립보드의 글자는 끝나면 되돌립니다(그림 등 다른 형식은 지워질 수 있음).

시험이 끝나면 화면이 처음 상태로 돌아왔는지 비교해서 알려 줍니다.
그래도 마지막에는 그 화면을 [저장하지 말고] 닫아 주세요.
'''


def main(argv=None):
    import argparse
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding='utf-8')
        except Exception:
            pass
    ap = argparse.ArgumentParser()
    ap.add_argument('--hwnd', type=lambda s: int(s, 0), default=0)
    ap.add_argument('--consent', action='store_true', help='(자동 시험용) 동의 질문 생략')
    ap.add_argument('--sendinput', choices=['y', 'n'], default=None)
    ap.add_argument('--tabs', type=int, default=None)
    ap.add_argument('--limit', type=int, default=TIME_LIMIT, help='화면을 쓰는 시간 상한(초). 0이면 없음')
    ap.add_argument('--only', default=None, help='쉼표로 구분: security,self,text,combo,date,check,tab,grid,lookup')
    ap.add_argument('--no-explorer', action='store_true')
    ap.add_argument('--auto', action='store_true',
                    help='(GUI용) 질문 없이 실행: 동의는 GUI에서 받음, 탭 개수 자동 확인, 검색 창은 사용자가 닫을 때까지 기다림')
    a = ap.parse_args(argv)
    if a.auto:
        if not a.hwnd or not IsWindow(a.hwnd):
            print('시험할 창이 없습니다(이미 닫힘).')
            return 1
        print('선택한 창: %s' % probe.win_text(a.hwnd))
        print('시험을 시작합니다. 마우스와 키보드를 만지지 마세요...')
        only = set(a.only.split(',')) if a.only else None
        run(a.hwnd, a.sendinput == 'y', a.tabs or 0, ask=None, explorer=False, only=only, limit=a.limit)
        return 0
    print(INTRO)
    frame = a.hwnd or choose_window()
    if not frame or not IsWindow(frame):
        print('창을 고르지 않아 종료합니다.')
        return 1
    pid = pid_of(frame)
    # 일반 권한에서는 관리자 프로세스의 토큰을 열 수 없어 -1(알 수 없음)이 나온다 → 관리자일 가능성으로 본다
    if probe.proc_elevation(pid) != 0 and not IsUserAnAdmin():
        print('※ 시험할 프로그램이 [관리자 권한]으로 실행 중입니다. 검사기도 관리자 권한이어야 입력할 수 있습니다.')
        if input('관리자 권한으로 다시 시작할까요? (Enter = 예, n = 아니요): ').strip().lower() != 'n':
            if relaunch_as_admin(sys.argv[1:]):
                print('관리자 권한 창에서 계속하세요. 이 창은 닫아도 됩니다.')
                return 0
            print('관리자 권한으로 시작하지 못했습니다. 일반 권한으로 계속합니다(대부분 "권한 부족"으로 나옵니다).')
    print('선택한 창: %s' % probe.win_text(frame))
    if not a.consent:
        if input('준비가 끝났고 위 내용에 동의하면 "동의"를 입력하세요: ').strip() != '동의':
            print('동의하지 않아 종료합니다. 아무것도 바꾸지 않았습니다.')
            return 1
    si = a.sendinput
    if si is None:
        print()
        print('실제 키보드·마우스 입력(SendInput) 시험도 할까요?')
        print('  - 키보드 보안 프로그램이 막는지 확인하는 시험입니다. 시험 중 화면 포커스가 프로그램으로 옮겨집니다.')
        si = 'y' if input('  y = 함께 시험, Enter = 건너뜀: ').strip().lower() == 'y' else 'n'
    tabs = a.tabs
    if tabs is None:
        print()
        s = input('화면의 가장 큰 탭 묶음(예: 기본내역/시험항목)의 탭 개수를 입력하세요(모르면 Enter = 자동 확인): ').strip()
        tabs = int(s) if s.isdigit() else 0
    print()
    print('시험을 시작합니다. 마우스와 키보드를 만지지 마세요...')
    only = set(a.only.split(',')) if a.only else None
    run(frame, si == 'y', tabs, explorer=not a.no_explorer, only=only, limit=a.limit)
    return 0


if __name__ == '__main__':
    try:
        rc = main()
    except Exception:
        print('오류가 발생했습니다. 아래 내용을 캡처해서 전달해 주세요.')
        traceback.print_exc()
        rc = 1
    if '--auto' not in sys.argv:
        try:
            input('\n창을 닫으려면 Enter를 누르세요.')
        except EOFError:
            pass
    sys.exit(rc)

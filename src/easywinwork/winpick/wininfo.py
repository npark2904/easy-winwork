"""열린 창 목록과 창 정보(ctypes만 사용).

검사기(임베디드 Python, pywin32 없음)와 본 앱(P4) 양쪽에서 쓰므로 easywinwork의 다른 모듈을 import하지 않는다.
창을 읽기만 하고, 대상 프로그램에 메시지를 보내지 않는다.
"""
from __future__ import annotations

import ctypes
import os
import sys
from ctypes import wintypes as wt
from dataclasses import dataclass, field

user32 = ctypes.WinDLL('user32', use_last_error=True)
kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
advapi32 = ctypes.WinDLL('advapi32', use_last_error=True)
shell32 = ctypes.WinDLL('shell32', use_last_error=True)
try:
    dwmapi = ctypes.WinDLL('dwmapi')
except OSError:  # pragma: no cover
    dwmapi = None

HWND = wt.HWND
WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, HWND, wt.LPARAM)


def _f(dll, name, res, *args):
    fn = getattr(dll, name)
    fn.restype = res
    fn.argtypes = list(args)
    return fn


EnumWindows = _f(user32, 'EnumWindows', wt.BOOL, WNDENUMPROC, wt.LPARAM)
EnumChildWindows = _f(user32, 'EnumChildWindows', wt.BOOL, HWND, WNDENUMPROC, wt.LPARAM)
IsWindow = _f(user32, 'IsWindow', wt.BOOL, HWND)
IsWindowVisible = _f(user32, 'IsWindowVisible', wt.BOOL, HWND)
IsIconic = _f(user32, 'IsIconic', wt.BOOL, HWND)
IsHungAppWindow = _f(user32, 'IsHungAppWindow', wt.BOOL, HWND)
GetWindowTextLengthW = _f(user32, 'GetWindowTextLengthW', ctypes.c_int, HWND)
GetWindowTextW = _f(user32, 'GetWindowTextW', ctypes.c_int, HWND, wt.LPWSTR, ctypes.c_int)
GetClassNameW = _f(user32, 'GetClassNameW', ctypes.c_int, HWND, wt.LPWSTR, ctypes.c_int)
GetWindowThreadProcessId = _f(user32, 'GetWindowThreadProcessId', wt.DWORD, HWND, ctypes.POINTER(wt.DWORD))
GetWindowLongW = _f(user32, 'GetWindowLongW', ctypes.c_long, HWND, ctypes.c_int)
GetWindow = _f(user32, 'GetWindow', HWND, HWND, wt.UINT)
GetAncestor = _f(user32, 'GetAncestor', HWND, HWND, wt.UINT)
GetWindowRect = _f(user32, 'GetWindowRect', wt.BOOL, HWND, ctypes.POINTER(wt.RECT))
GetCursorPos = _f(user32, 'GetCursorPos', wt.BOOL, ctypes.POINTER(wt.POINT))
SetWindowPos = _f(user32, 'SetWindowPos', wt.BOOL, HWND, HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                  ctypes.c_int, wt.UINT)
ShowWindow = _f(user32, 'ShowWindow', wt.BOOL, HWND, ctypes.c_int)
SetForegroundWindow = _f(user32, 'SetForegroundWindow', wt.BOOL, HWND)
OpenProcess = _f(kernel32, 'OpenProcess', wt.HANDLE, wt.DWORD, wt.BOOL, wt.DWORD)
CloseHandle = _f(kernel32, 'CloseHandle', wt.BOOL, wt.HANDLE)
GetCurrentProcess = _f(kernel32, 'GetCurrentProcess', wt.HANDLE)
QueryFullProcessImageNameW = _f(kernel32, 'QueryFullProcessImageNameW', wt.BOOL, wt.HANDLE, wt.DWORD, wt.LPWSTR,
                                ctypes.POINTER(wt.DWORD))
IsWow64Process = _f(kernel32, 'IsWow64Process', wt.BOOL, wt.HANDLE, ctypes.POINTER(wt.BOOL))
OpenProcessToken = _f(advapi32, 'OpenProcessToken', wt.BOOL, wt.HANDLE, wt.DWORD, ctypes.POINTER(wt.HANDLE))
GetTokenInformation = _f(advapi32, 'GetTokenInformation', wt.BOOL, wt.HANDLE, ctypes.c_int, ctypes.c_void_p,
                         wt.DWORD, ctypes.POINTER(wt.DWORD))
if dwmapi is not None:
    DwmGetWindowAttribute = _f(dwmapi, 'DwmGetWindowAttribute', ctypes.c_long, HWND, wt.DWORD, ctypes.c_void_p,
                               wt.DWORD)

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
TOKEN_QUERY = 0x0008
TokenElevation = 20
GW_OWNER = 4
GA_ROOT = 2
GA_ROOTOWNER = 3
WS_EX_TOOLWINDOW = 0x80
WS_EX_APPWINDOW = 0x40000
WS_EX_NOACTIVATE = 0x08000000
GWL_EXSTYLE = -20
DWMWA_CLOAKED = 14
DWMWA_EXTENDED_FRAME_BOUNDS = 9

DIALOG_CLASS = '#32770'  # Windows 표준 대화상자(메시지 상자·파일 열기 등)
# 고를 필요가 없는 셸 창
SHELL_CLASSES = {'Progman', 'WorkerW', 'Shell_TrayWnd', 'Shell_SecondaryTrayWnd', 'Windows.UI.Core.CoreWindow',
                 'ApplicationFrameWindow_Hidden', 'NotifyIconOverflowWindow', 'TopLevelWindowForOverflowXamlIsland'}


def hv(h) -> int:
    """HWND(ctypes가 None/int로 돌려줌)를 int로."""
    return int(h or 0)


def text_of(h) -> str:
    n = GetWindowTextLengthW(h)
    if n <= 0:
        return ''
    buf = ctypes.create_unicode_buffer(n + 1)
    GetWindowTextW(h, buf, n + 1)
    return buf.value


def class_of(h) -> str:
    buf = ctypes.create_unicode_buffer(256)
    GetClassNameW(h, buf, 256)
    return buf.value


def pid_of(h) -> int:
    pid = wt.DWORD(0)
    GetWindowThreadProcessId(h, ctypes.byref(pid))
    return pid.value


def window_rect(h) -> tuple[int, int, int, int]:
    """보이는 창 테두리(그림자 제외) 사각형. 물리 픽셀(left, top, right, bottom)."""
    r = wt.RECT()
    if dwmapi is not None and DwmGetWindowAttribute(h, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(r),
                                                    ctypes.sizeof(r)) == 0:
        return r.left, r.top, r.right, r.bottom
    GetWindowRect(h, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


class _FLASHWINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.UINT), ("hwnd", HWND), ("dwFlags", wt.DWORD), ("uCount", wt.UINT), ("dwTimeout", wt.DWORD)]


def flash_window(h: int, times: int = 4) -> None:
    """창을 앞으로 옮기지 않고 제목 줄·작업 표시줄만 깜빡인다."""
    info = _FLASHWINFO(ctypes.sizeof(_FLASHWINFO), h, 3, times, 0)  # FLASHW_ALL
    user32.FlashWindowEx(ctypes.byref(info))


def is_minimized(h) -> bool:
    return bool(IsIconic(h))


def is_cloaked(h) -> bool:
    if dwmapi is None:
        return False
    v = wt.DWORD(0)
    return DwmGetWindowAttribute(h, DWMWA_CLOAKED, ctypes.byref(v), 4) == 0 and v.value != 0


def process_path(pid: int) -> str:
    h = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return ''
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wt.DWORD(1024)
        if QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return buf.value
        return ''
    finally:
        CloseHandle(h)


def _token_elevated(proc) -> bool | None:
    tok = wt.HANDLE()
    if not OpenProcessToken(proc, TOKEN_QUERY, ctypes.byref(tok)):
        return None
    try:
        v = wt.DWORD(0)
        ret = wt.DWORD(0)
        if not GetTokenInformation(tok, TokenElevation, ctypes.byref(v), 4, ctypes.byref(ret)):
            return None
        return bool(v.value)
    finally:
        CloseHandle(tok)


def process_elevated(pid: int) -> bool | None:
    """대상 프로세스가 관리자 권한인지. 일반 권한에서 관리자 프로세스의 토큰은 열리지 않으므로
    프로세스는 열리는데 토큰이 안 열리면 관리자 권한으로 본다. 아예 모르면 None."""
    h = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return None
    try:
        v = _token_elevated(h)
        if v is None and ctypes.get_last_error() == 5 and not self_elevated():
            return True
        return v
    finally:
        CloseHandle(h)


def process_is32(pid: int) -> bool | None:
    if sys.maxsize <= 2 ** 32:
        return True  # 32bit Python에서는 64bit 프로세스를 구분하지 않음(검사기는 64bit)
    h = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return None
    try:
        w = wt.BOOL(0)
        if not IsWow64Process(h, ctypes.byref(w)):
            return None
        return bool(w.value)
    finally:
        CloseHandle(h)


_self_elev: bool | None = None


def self_elevated() -> bool:
    global _self_elev
    if _self_elev is None:
        _self_elev = bool(_token_elevated(GetCurrentProcess()))
    return _self_elev


@dataclass
class WinInfo:
    hwnd: int
    title: str
    cls: str
    pid: int
    exe_path: str = ''
    is32: bool | None = None
    elevated: bool | None = None
    hung: bool = False
    minimized: bool = False
    rect: tuple[int, int, int, int] = (0, 0, 0, 0)
    child_count: int = field(default=-1, repr=False)
    filtered: bool = False  # 평소 목록 규칙(is_pickable)에서는 빠지는 창('숨은 창도 보기'를 켰을 때만 목록에 나온다)

    @property
    def exe_name(self) -> str:
        return os.path.basename(self.exe_path) if self.exe_path else '(알 수 없음)'

    @property
    def needs_admin(self) -> bool:
        """이 창을 조작하려면 관리자 권한이 필요한데 지금 프로세스가 일반 권한인지."""
        return bool(self.elevated) and not self_elevated()

    def badges(self) -> list[str]:
        out = []
        if self.is32:
            out.append('32비트')
        if self.elevated:
            out.append('관리자 권한')
        elif self.elevated is None:
            out.append('권한 확인 불가')
        if self.hung:
            out.append('응답 없음')
        if self.minimized:
            out.append('최소화됨')
        return out

    def alive(self) -> bool:
        return bool(IsWindow(self.hwnd))


_proc_cache: dict[int, tuple[str, bool | None, bool | None]] = {}


def window_info(h: int, count_children: bool = False) -> WinInfo:
    pid = pid_of(h)
    proc = _proc_cache.get(pid)
    if proc is None:  # 다른 스레드의 목록 조회가 그 사이 지울 수 있으니 넣은 것을 다시 읽지 않는다
        proc = _proc_cache[pid] = (process_path(pid), process_is32(pid), process_elevated(pid))
    path, is32, elev = proc
    info = WinInfo(hwnd=hv(h), title=text_of(h), cls=class_of(h), pid=pid, exe_path=path, is32=is32,
                   elevated=elev, hung=bool(IsHungAppWindow(h)), minimized=bool(IsIconic(h)), rect=window_rect(h))
    if count_children:
        n = [0]

        def cb(c, _):
            n[0] += 1
            return n[0] < 5000

        EnumChildWindows(h, WNDENUMPROC(cb), 0)
        info.child_count = n[0]
    return info


def _on_screen(h) -> bool:
    """사람 눈에 보이는 창인지: 보임 표시가 있고 크기가 있다(최소화된 창은 크기가 없어도 있는 것으로 친다)."""
    if not IsWindowVisible(h):
        return False
    l, t, r, b = window_rect(h)
    return (r - l) > 1 and (b - t) > 1 or bool(IsIconic(h))


def _has_main_window(owner: int) -> bool:
    """크기 0인 주인(Delphi의 TApplication 등)이 표준 대화상자가 아닌 본 창도 갖고 있는지."""
    found = [False]

    def cb(h, _):
        if hv(GetWindow(h, GW_OWNER)) == owner and class_of(h) != DIALOG_CLASS and text_of(h).strip() and _on_screen(h):
            found[0] = True
        return not found[0]

    EnumWindows(WNDENUMPROC(cb), 0)
    return found[0]


def is_pickable(h) -> bool:
    """작업 표시줄에 나오는 보통 프로그램 창인지."""
    if not IsWindowVisible(h) or is_cloaked(h):
        return False
    if class_of(h) in SHELL_CLASSES:
        return False
    ex = GetWindowLongW(h, GWL_EXSTYLE)
    if ex & WS_EX_TOOLWINDOW and not ex & WS_EX_APPWINDOW:
        return False
    if ex & WS_EX_NOACTIVATE and not ex & WS_EX_APPWINDOW:
        return False
    owner = hv(GetWindow(h, GW_OWNER))
    # 주인 창이 있으면 보통 대화상자라 뺀다. 단 주인이 사람 눈에 안 보이는 창이면 그 창이 프로그램의 본 창이므로 넣는다:
    # 숨은 주인(VB6의 ThunderRT6Main — 검사기 v3은 이 경우를 빼서 Fiti 본 창이 목록에 안 나왔음),
    # 보임 표시는 있지만 크기가 0인 주인(Delphi의 TApplication 등 — G8: 이 경우를 빼서 본 창이 목록에 안 나왔음).
    if owner and not ex & WS_EX_APPWINDOW and _on_screen(owner):
        return False
    # 크기 0인 주인을 둔 표준 대화상자(메시지 상자·파일 열기 등)는, 그 프로그램의 본 창이 따로 있으면 뺀다.
    # 대화상자를 프로그램이 직접 그린 창은 본 창과 구별할 확실한 표시가 없어 그대로 보인다(본 창을 빼는 것보다 낫다).
    if owner and not ex & WS_EX_APPWINDOW and IsWindowVisible(owner) and class_of(h) == DIALOG_CLASS and _has_main_window(owner):
        return False
    if not text_of(h).strip():
        return False
    l, t, r, b = window_rect(h)
    return (r - l) > 1 and (b - t) > 1 or bool(IsIconic(h))


def is_hidden_candidate(h) -> bool:
    """평소 목록(is_pickable)에서는 빠지지만 '숨은 창도 보기'를 켜면 보일 창인지(G8).
    보임 표시가 있는 창 가운데 제목과 크기가 있거나(대화상자·도구 창·다른 가상 데스크톱의 창 등), 제목이 없어도 큰 창이다.
    보임 표시가 없는 창(프로그램이 속으로만 쓰는 창이 수백 개다)과 바탕 화면·작업 표시줄은 여기서도 뺀다."""
    if not IsWindowVisible(h) or class_of(h) in SHELL_CLASSES:
        return False
    l, t, r, b = window_rect(h)
    if text_of(h).strip() and ((r - l) > 1 and (b - t) > 1 or bool(IsIconic(h))):
        return True
    return (r - l) >= 200 and (b - t) >= 100


def list_windows(exclude_pids: set[int] | None = None, include_hidden: bool = False) -> list[WinInfo]:
    """고를 수 있는 창 목록. 화면 위쪽(최근에 쓴) 창이 먼저 온다.
    include_hidden이면 평소 규칙에서 걸러진 창(is_hidden_candidate)도 filtered=True 표시를 달아 넣는다."""
    exclude = {os.getpid()} if exclude_pids is None else set(exclude_pids)
    hs: list[int] = []

    def cb(h, _):
        hs.append(hv(h))
        return True

    EnumWindows(WNDENUMPROC(cb), 0)
    live = set()
    out = []
    for h in hs:
        try:
            extra = False
            if not is_pickable(h):
                if not (include_hidden and is_hidden_candidate(h)):
                    continue
                extra = True
            pid = pid_of(h)
            live.add(pid)
            if pid in exclude:
                continue
            info = window_info(h)
            info.filtered = extra
            out.append(info)
        except OSError:
            continue
    for pid in list(_proc_cache):
        if pid not in live:
            _proc_cache.pop(pid, None)
    return out


def cursor_pos() -> tuple[int, int]:
    p = wt.POINT()
    GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def top_window_at(x: int, y: int, exclude: set[int] = frozenset(), exclude_pid: int = 0) -> int:
    """화면 좌표(물리 픽셀)에서 가장 위에 보이는 최상위 창. exclude의 창(고르기용 덮개 등)은 건너뛴다.
    떠 있는 작은 도구 창이면 그 주인 창을 돌려준다. 없으면 0."""
    hs: list[int] = []

    def cb(h, _):
        hs.append(hv(h))
        return True

    EnumWindows(WNDENUMPROC(cb), 0)
    for h in hs:
        if h in exclude or not IsWindowVisible(h) or IsIconic(h) or is_cloaked(h):
            continue
        if exclude_pid and pid_of(h) == exclude_pid:
            continue
        l, t, r, b = window_rect(h)
        if not (l <= x < r and t <= y < b):
            continue
        if class_of(h) in SHELL_CLASSES:
            return 0
        if is_pickable(h):
            return h
        root = hv(GetAncestor(h, GA_ROOTOWNER))
        if root and root != h and root not in exclude and is_pickable(root):
            return root
        # 목록 규칙에 안 맞아도 사용자가 직접 가리킨 큰 창(제목 있음)은 고를 수 있게 함
        if text_of(h).strip() and (r - l) >= 200 and (b - t) >= 100:
            return h
        # 메뉴·툴팁처럼 고를 수 없는 창이면 그 아래를 계속 찾음
    return 0


# ------------------------------------------------------------------ 관리자 권한으로 다시 실행
class SHELLEXECUTEINFOW(ctypes.Structure):
    _fields_ = [('cbSize', wt.DWORD), ('fMask', ctypes.c_ulong), ('hwnd', HWND), ('lpVerb', wt.LPCWSTR),
                ('lpFile', wt.LPCWSTR), ('lpParameters', wt.LPCWSTR), ('lpDirectory', wt.LPCWSTR),
                ('nShow', ctypes.c_int), ('hInstApp', wt.HINSTANCE), ('lpIDList', ctypes.c_void_p),
                ('lpClass', wt.LPCWSTR), ('hkeyClass', wt.HKEY), ('dwHotKey', wt.DWORD),
                ('hIconOrMonitor', wt.HANDLE), ('hProcess', wt.HANDLE)]


ShellExecuteExW = _f(shell32, 'ShellExecuteExW', wt.BOOL, ctypes.POINTER(SHELLEXECUTEINFOW))
ERROR_CANCELLED = 1223


def quote_args(args: list[str]) -> str:
    out = []
    for a in args:
        if not a or any(c in a for c in ' \t"'):
            a = '"' + a.replace('\\"', '\\\\"').replace('"', '\\"') + '"'
        out.append(a)
    return ' '.join(out)


def run_as_admin(exe: str, args: list[str], cwd: str | None = None, owner: int = 0) -> tuple[bool, int]:
    """윈도우 확인 창(UAC)을 띄워 관리자 권한으로 실행. (성공, 오류코드) — 사용자가 '아니요'면 오류코드 1223.
    UAC를 우회하지 않는다: 확인 창에서 사용자가 직접 '예'를 눌러야 한다."""
    sei = SHELLEXECUTEINFOW()
    sei.cbSize = ctypes.sizeof(sei)
    sei.fMask = 0x00000400  # SEE_MASK_FLAG_NO_UI(오류 대화상자 대신 오류코드)
    sei.hwnd = owner or None
    sei.lpVerb = 'runas'
    sei.lpFile = exe
    sei.lpParameters = quote_args(args)
    sei.lpDirectory = cwd
    sei.nShow = 1
    ok = bool(ShellExecuteExW(ctypes.byref(sei)))
    return ok, (0 if ok else ctypes.get_last_error())


def file_version(path: str) -> str:
    """실행 파일의 제품 버전('1.98.2' 같은 글). 알 수 없으면 빈 글자. 작업 요령을 (프로그램, 주 버전)별로 나누는 데 쓴다."""
    if not path or not os.path.isfile(path):
        return ''
    try:
        ver = ctypes.WinDLL('version')
        size = ver.GetFileVersionInfoSizeW(path, None)
        if not size:
            return ''
        buf = ctypes.create_string_buffer(size)
        if not ver.GetFileVersionInfoW(path, 0, size, buf):
            return ''
        p = ctypes.c_void_p()
        n = wt.UINT()
        if not ver.VerQueryValueW(buf, '\\', ctypes.byref(p), ctypes.byref(n)) or n.value < 52:
            return ''
        d = (wt.DWORD * 13).from_address(p.value)  # VS_FIXEDFILEINFO: [4] ProductVersionMS, [5] ProductVersionLS
        ms, ls = d[4], d[5]
        return '%d.%d.%d' % (ms >> 16, ms & 0xFFFF, ls >> 16)
    except Exception:  # noqa: BLE001
        return ''


def window_version(h: int) -> str:
    """창을 띄운 프로그램의 제품 버전. 모르면 빈 글자."""
    try:
        return file_version(window_info(h).exe_path)
    except Exception:  # noqa: BLE001
        return ''

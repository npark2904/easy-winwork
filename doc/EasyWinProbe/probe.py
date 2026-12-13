# -*- coding: utf-8 -*-
"""AI 화면 제어 가능 여부 정밀 검사기 (Python 임베디드 버전)

- 선택한 창을 '읽기만' 합니다 (클릭/입력/변경 없음).
- 결과: 검사결과\보낼파일_검사결과_<프로그램>_<날짜시각>.zip  (분석결과_상세로그.txt + 화면캡처.png)
- v4: 읽기 기능은 v3과 같음. 입력 방식 실측(쓰기 테스트)은 별도 파일 writetest.py(2_쓰기_테스트하기.bat)
"""
import sys, os, time, datetime, ctypes, zlib, struct, re, zipfile, subprocess, platform, traceback, shutil
from ctypes import wintypes as wt

VERSION = '4.0 (Python)'  # 읽기 기능은 v3과 같음. 쓰기 테스트는 writetest.py
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
AUTO = False  # GUI(검사기.pyw)가 --hwnd로 부를 때: 탐색기를 열지 않고 결과 경로를 ZIP= 줄로 알림

# ------------------------------------------------------------------ WinAPI
user32 = ctypes.WinDLL('user32', use_last_error=True)
kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
gdi32 = ctypes.WinDLL('gdi32', use_last_error=True)
psapi = ctypes.WinDLL('psapi', use_last_error=True)
advapi32 = ctypes.WinDLL('advapi32', use_last_error=True)
shell32 = ctypes.WinDLL('shell32', use_last_error=True)
version_dll = ctypes.WinDLL('version', use_last_error=True)
try:
    dwmapi = ctypes.WinDLL('dwmapi')
except OSError:
    dwmapi = None

HWND = wt.HWND
user32.IsWindowVisible.argtypes = [HWND]
user32.IsIconic.argtypes = [HWND]
user32.GetWindowTextW.argtypes = [HWND, wt.LPWSTR, ctypes.c_int]
user32.GetClassNameW.argtypes = [HWND, wt.LPWSTR, ctypes.c_int]
user32.GetWindowRect.argtypes = [HWND, ctypes.POINTER(wt.RECT)]
user32.GetWindowThreadProcessId.argtypes = [HWND, ctypes.POINTER(wt.DWORD)]
user32.GetWindowLongW.argtypes = [HWND, ctypes.c_int]
user32.GetWindow.argtypes = [HWND, wt.UINT]
user32.GetWindow.restype = HWND
user32.GetForegroundWindow.restype = HWND
user32.GetDlgCtrlID.argtypes = [HWND]
user32.PrintWindow.argtypes = [HWND, wt.HDC, wt.UINT]
user32.GetDC.argtypes = [HWND]
user32.GetDC.restype = wt.HDC
user32.ReleaseDC.argtypes = [HWND, wt.HDC]
user32.GetDpiForWindow.argtypes = [HWND]
WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, HWND, wt.LPARAM)
user32.EnumWindows.argtypes = [WNDENUMPROC, wt.LPARAM]
user32.EnumChildWindows.argtypes = [HWND, WNDENUMPROC, wt.LPARAM]
kernel32.OpenProcess.restype = wt.HANDLE
kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
kernel32.CloseHandle.argtypes = [wt.HANDLE]
kernel32.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)]
kernel32.IsWow64Process.argtypes = [wt.HANDLE, ctypes.POINTER(wt.BOOL)]
advapi32.OpenProcessToken.argtypes = [wt.HANDLE, wt.DWORD, ctypes.POINTER(wt.HANDLE)]
advapi32.GetTokenInformation.argtypes = [wt.HANDLE, ctypes.c_int, ctypes.c_void_p, wt.DWORD, ctypes.POINTER(wt.DWORD)]
psapi.EnumProcessModulesEx.argtypes = [wt.HANDLE, ctypes.POINTER(wt.HMODULE), wt.DWORD, ctypes.POINTER(wt.DWORD), wt.DWORD]
psapi.GetModuleFileNameExW.argtypes = [wt.HANDLE, wt.HMODULE, wt.LPWSTR, wt.DWORD]
gdi32.CreateCompatibleDC.argtypes = [wt.HDC]
gdi32.CreateCompatibleDC.restype = wt.HDC
gdi32.CreateCompatibleBitmap.argtypes = [wt.HDC, ctypes.c_int, ctypes.c_int]
gdi32.CreateCompatibleBitmap.restype = wt.HBITMAP
gdi32.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]
gdi32.SelectObject.restype = wt.HGDIOBJ
gdi32.DeleteObject.argtypes = [wt.HGDIOBJ]
gdi32.DeleteDC.argtypes = [wt.HDC]
gdi32.BitBlt.argtypes = [wt.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.HDC, ctypes.c_int, ctypes.c_int, wt.DWORD]
gdi32.GetDIBits.argtypes = [wt.HDC, wt.HBITMAP, wt.UINT, wt.UINT, ctypes.c_void_p, ctypes.c_void_p, wt.UINT]

try:
    user32.SetProcessDPIAware()
except Exception:
    pass


def win_text(h):
    b = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(h, b, 512)
    return b.value


def win_class(h):
    b = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(h, b, 256)
    return b.value


def win_rect(h):
    r = wt.RECT()
    if not user32.GetWindowRect(h, ctypes.byref(r)):
        return None
    return r.left, r.top, r.right - r.left, r.bottom - r.top


def win_pid(h):
    p = wt.DWORD(0)
    user32.GetWindowThreadProcessId(h, ctypes.byref(p))
    return p.value


def proc_path(pid):
    h = kernel32.OpenProcess(0x1000, False, pid)
    if not h:
        return None
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wt.DWORD(1024)
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return buf.value
    finally:
        kernel32.CloseHandle(h)
    return None


def proc_elevation(pid):
    """1=관리자 0=일반 -1=알 수 없음"""
    h = kernel32.OpenProcess(0x1000, False, pid)
    if not h:
        return -1
    try:
        tok = wt.HANDLE()
        if not advapi32.OpenProcessToken(h, 8, ctypes.byref(tok)):
            return -1
        try:
            v = wt.DWORD(0)
            ret = wt.DWORD(0)
            if not advapi32.GetTokenInformation(tok, 20, ctypes.byref(v), 4, ctypes.byref(ret)):
                return -1
            return 1 if v.value else 0
        finally:
            kernel32.CloseHandle(tok)
    finally:
        kernel32.CloseHandle(h)


def proc_is32(pid):
    h = kernel32.OpenProcess(0x1000, False, pid)
    if not h:
        return -1
    try:
        w = wt.BOOL(0)
        if not kernel32.IsWow64Process(h, ctypes.byref(w)):
            return -1
        return 1 if w.value else 0
    finally:
        kernel32.CloseHandle(h)


def proc_modules(pid):
    """로드된 DLL 이름 목록. 접근 불가면 None"""
    h = kernel32.OpenProcess(0x0410, False, pid)
    if not h:
        return None
    try:
        arr = (wt.HMODULE * 4096)()
        need = wt.DWORD(0)
        if not psapi.EnumProcessModulesEx(h, arr, ctypes.sizeof(arr), ctypes.byref(need), 3):
            return None
        n = min(need.value // ctypes.sizeof(wt.HMODULE), 4096)
        out = []
        buf = ctypes.create_unicode_buffer(1024)
        for i in range(n):
            if psapi.GetModuleFileNameExW(h, arr[i], buf, 1024):
                out.append(os.path.basename(buf.value))
        return out
    finally:
        kernel32.CloseHandle(h)


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [('dwSize', wt.DWORD), ('cntUsage', wt.DWORD), ('th32ProcessID', wt.DWORD),
                ('th32DefaultHeapID', ctypes.c_size_t), ('th32ModuleID', wt.DWORD),
                ('cntThreads', wt.DWORD), ('th32ParentProcessID', wt.DWORD),
                ('pcPriClassBase', wt.LONG), ('dwFlags', wt.DWORD), ('szExeFile', wt.WCHAR * 260)]


def process_table():
    """{pid: (parent_pid, exe_name)}"""
    kernel32.CreateToolhelp32Snapshot.restype = wt.HANDLE
    snap = kernel32.CreateToolhelp32Snapshot(2, 0)
    tbl = {}
    if not snap or snap == wt.HANDLE(-1).value:
        return tbl
    try:
        e = PROCESSENTRY32W()
        e.dwSize = ctypes.sizeof(e)
        kernel32.Process32FirstW.argtypes = [wt.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
        kernel32.Process32NextW.argtypes = [wt.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
        ok = kernel32.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            tbl[e.th32ProcessID] = (e.th32ParentProcessID, e.szExeFile)
            ok = kernel32.Process32NextW(snap, ctypes.byref(e))
    finally:
        kernel32.CloseHandle(snap)
    return tbl


def file_version(path):
    info = {}
    try:
        size = version_dll.GetFileVersionInfoSizeW(path, None)
        if not size:
            return info
        buf = ctypes.create_string_buffer(size)
        if not version_dll.GetFileVersionInfoW(path, 0, size, buf):
            return info
        lp = ctypes.c_void_p()
        ln = wt.UINT()
        if not version_dll.VerQueryValueW(buf, '\\VarFileInfo\\Translation', ctypes.byref(lp), ctypes.byref(ln)):
            return info
        lang, cp = struct.unpack('<HH', ctypes.string_at(lp.value, 4))
        for key in ('ProductName', 'FileDescription', 'CompanyName', 'FileVersion'):
            sub = '\\StringFileInfo\\%04x%04x\\%s' % (lang, cp, key)
            if version_dll.VerQueryValueW(buf, sub, ctypes.byref(lp), ctypes.byref(ln)) and ln.value:
                info[key] = ctypes.wstring_at(lp.value, ln.value).rstrip('\0')
    except Exception:
        pass
    return info


def cmdline_flags(pid):
    """실행 옵션의 '이름'만 (값은 수집하지 않음). wmic가 없으면 None"""
    try:
        out = subprocess.run(['wmic', 'process', 'where', 'ProcessId=%d' % pid, 'get', 'CommandLine', '/value'],
                             capture_output=True, text=True, timeout=10, creationflags=0x08000000).stdout
        return sorted(set(re.findall(r'(?<=\s)--?[A-Za-z][\w-]*', out)))
    except Exception:
        return None


def list_top_windows():
    res = []

    def cb(h, l):
        try:
            if not user32.IsWindowVisible(h):
                return True
            title = win_text(h)
            if not title.strip():
                return True
            if user32.GetWindowLongW(h, -20) & 0x80:  # TOOLWINDOW
                return True
            ow = user32.GetWindow(h, 4)  # owner
            # 주인이 숨은 창이면(VB6 ThunderRT6Main 등) 본 창이므로 목록에 넣음(v4에서 고침)
            if ow and user32.IsWindowVisible(ow) and not user32.GetWindowLongW(h, -20) & 0x40000:
                return True
            if dwmapi:
                c = wt.DWORD(0)
                dwmapi.DwmGetWindowAttribute(wt.HWND(h), 14, ctypes.byref(c), 4)
                if c.value:
                    return True
            res.append(h)
        except Exception:
            pass
        return True

    user32.EnumWindows(WNDENUMPROC(cb), 0)
    return res


def child_windows(top, limit=2000):
    out = []

    def cb(h, l):
        if len(out) >= limit:
            return False
        r = win_rect(h) or (0, 0, 0, 0)
        tx = win_text(h).replace('\r', ' ').replace('\n', ' ')[:60]
        out.append('%s\t%s\tid=%d\t%s\t@%d,%d,%dx%d' % (
            win_class(h), tx, user32.GetDlgCtrlID(h),
            'visible' if user32.IsWindowVisible(h) else 'hidden', r[0], r[1], r[2], r[3]))
        return True

    user32.EnumChildWindows(top, WNDENUMPROC(cb), 0)
    return out


def monitors():
    res = []

    class MONITORINFOEX(ctypes.Structure):
        _fields_ = [('cbSize', wt.DWORD), ('rcMonitor', wt.RECT), ('rcWork', wt.RECT),
                    ('dwFlags', wt.DWORD), ('szDevice', wt.WCHAR * 32)]

    PROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HANDLE, wt.HDC, ctypes.POINTER(wt.RECT), wt.LPARAM)

    def cb(hm, hdc, rc, l):
        mi = MONITORINFOEX()
        mi.cbSize = ctypes.sizeof(mi)
        user32.GetMonitorInfoW(hm, ctypes.byref(mi))
        r = mi.rcMonitor
        res.append('%s  %dx%d  주모니터=%s' % (mi.szDevice, r.right - r.left, r.bottom - r.top, bool(mi.dwFlags & 1)))
        return True

    try:
        user32.EnumDisplayMonitors.argtypes = [wt.HDC, ctypes.c_void_p, PROC, wt.LPARAM]
        user32.GetMonitorInfoW.argtypes = [wt.HANDLE, ctypes.c_void_p]
        user32.EnumDisplayMonitors(None, None, PROC(cb), 0)
    except Exception as ex:
        res.append('(모니터 정보 수집 실패: %s)' % ex)
    return res


# ------------------------------------------------------------------ 스크린샷 (PNG, 외부 라이브러리 없음)
class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [('biSize', wt.DWORD), ('biWidth', wt.LONG), ('biHeight', wt.LONG), ('biPlanes', wt.WORD),
                ('biBitCount', wt.WORD), ('biCompression', wt.DWORD), ('biSizeImage', wt.DWORD),
                ('biXPelsPerMeter', wt.LONG), ('biYPelsPerMeter', wt.LONG), ('biClrUsed', wt.DWORD),
                ('biClrImportant', wt.DWORD)]


def write_png(path, w, h, bgra):
    rgb = bytearray(w * h * 3)
    rgb[0::3] = bgra[2::4]
    rgb[1::3] = bgra[1::4]
    rgb[2::3] = bgra[0::4]
    stride = w * 3
    raw = b''.join(b'\x00' + bytes(rgb[i * stride:(i + 1) * stride]) for i in range(h))

    def chunk(t, d):
        c = struct.pack('>I', len(d)) + t + d
        return c + struct.pack('>I', zlib.crc32(t + d) & 0xffffffff)

    png = b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0)) + \
        chunk(b'IDAT', zlib.compress(raw, 6)) + chunk(b'IEND', b'')
    with open(path, 'wb') as f:
        f.write(png)


def capture_window(hwnd, path):
    r = win_rect(hwnd)
    if not r or r[2] <= 0 or r[3] <= 0 or user32.IsIconic(hwnd):
        return '실패: 창이 최소화되었거나 크기가 없음'
    left, top, w, h = r
    if w * h > 60_000_000:
        return '실패: 창이 너무 큼'
    sdc = user32.GetDC(None)
    mdc = gdi32.CreateCompatibleDC(sdc)
    bmp = gdi32.CreateCompatibleBitmap(sdc, w, h)
    old = gdi32.SelectObject(mdc, bmp)
    method = 'PrintWindow'
    try:
        ok = user32.PrintWindow(hwnd, mdc, 2)
        bmi = BITMAPINFOHEADER()
        bmi.biSize = ctypes.sizeof(bmi)
        bmi.biWidth = w
        bmi.biHeight = -h
        bmi.biPlanes = 1
        bmi.biBitCount = 32
        buf = (ctypes.c_ubyte * (w * h * 4))()

        def grab():
            gdi32.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bmi), 0)
            return bytearray(buf)

        data = grab() if ok else None
        if not ok or data.count(0) == len(data):  # 실패 또는 전부 검정 -> 화면 복사
            gdi32.BitBlt(mdc, 0, 0, w, h, sdc, left, top, 0x00CC0020 | 0x40000000)
            data = grab()
            method = 'BitBlt(화면복사: 다른 창에 가려졌을 수 있음)'
        write_png(path, w, h, data)
        return method
    finally:
        gdi32.SelectObject(mdc, old)
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(mdc)
        user32.ReleaseDC(None, sdc)


# ------------------------------------------------------------------ UI Automation
import comtypes
import comtypes.client
from comtypes import COMError

comtypes.client.GetModule('UIAutomationCore.dll')
from comtypes.gen import UIAutomationClient as UIA

uia = comtypes.CoCreateInstance(UIA.CUIAutomation._reg_clsid_, interface=UIA.IUIAutomation,
                                clsctx=comtypes.CLSCTX_INPROC_SERVER)

CT = {}
for _n in dir(UIA):
    if _n.startswith('UIA_') and _n.endswith('ControlTypeId'):
        CT[getattr(UIA, _n)] = _n[4:-len('ControlTypeId')]

P = lambda n: getattr(UIA, 'UIA_%sPropertyId' % n)
PATTERNS = [('Invoke', 'IsInvokePatternAvailable'), ('Value', 'IsValuePatternAvailable'),
            ('Toggle', 'IsTogglePatternAvailable'), ('Select', 'IsSelectionItemPatternAvailable'),
            ('Expand', 'IsExpandCollapsePatternAvailable'), ('Scroll', 'IsScrollPatternAvailable'),
            ('Grid', 'IsGridPatternAvailable'), ('Table', 'IsTablePatternAvailable'),
            ('Text', 'IsTextPatternAvailable'), ('Range', 'IsRangeValuePatternAvailable')]
PAT_IDS = [(k, P(v)) for k, v in PATTERNS]
ID_VALUE = P('ValueValue')
ID_TOGGLE = P('ToggleToggleState')
ID_SELECTED = P('SelectionItemIsSelected')


def clean(s, n):
    s = (s or '').replace('\r', ' ').replace('\n', ' ').replace('\t', ' ').strip()
    return s[:n] + '...' if len(s) > n else s


class Row:
    __slots__ = ('depth', 'type', 'name', 'autoid', 'cls', 'fw', 'pats', 'value', 'state',
                 'enabled', 'offscreen', 'password', 'x', 'y', 'w', 'h')


class UiaScan:
    def __init__(self, content, max_rows=8000, max_sec=60):
        self.content = content
        self.max_rows = max_rows
        self.deadline = time.time() + max_sec
        self.rows = []
        self.truncated = False
        self.error = ''
        cr = uia.CreateCacheRequest()
        for n in ('Name', 'ControlType', 'AutomationId', 'ClassName', 'FrameworkId', 'IsEnabled',
                  'IsOffscreen', 'IsKeyboardFocusable', 'IsPassword', 'BoundingRectangle'):
            cr.AddProperty(P(n))
        for _, pid in PAT_IDS:
            cr.AddProperty(pid)
        for pid in (ID_VALUE, ID_TOGGLE, ID_SELECTED):
            cr.AddProperty(pid)
        cr.TreeScope = UIA.TreeScope_Element
        self.cr = cr
        self.walker = uia.ControlViewWalker

    def row(self, el, depth):
        r = Row()
        r.depth = depth
        r.type = r.name = r.autoid = r.cls = r.fw = r.pats = r.value = r.state = ''
        r.enabled = True
        r.offscreen = r.password = False
        r.x = r.y = r.w = r.h = 0
        try:
            r.type = CT.get(el.CachedControlType, str(el.CachedControlType))
            r.name = clean(el.CachedName, 100)
            r.autoid = clean(el.CachedAutomationId, 60)
            r.cls = clean(el.CachedClassName, 60)
            r.fw = el.CachedFrameworkId or ''
            r.enabled = bool(el.CachedIsEnabled)
            r.offscreen = bool(el.CachedIsOffscreen)
            r.password = bool(el.CachedIsPassword)
            b = el.CachedBoundingRectangle
            r.x, r.y, r.w, r.h = b.left, b.top, b.right - b.left, b.bottom - b.top
            ps = []
            for key, pid in PAT_IDS:
                if el.GetCachedPropertyValue(pid) is True:
                    ps.append(key)
            r.pats = ','.join(ps)
            if self.content and 'Value' in ps and not r.password:
                v = el.GetCachedPropertyValue(ID_VALUE)
                if isinstance(v, str):
                    r.value = clean(v, 100)
            if 'Toggle' in ps:
                t = el.GetCachedPropertyValue(ID_TOGGLE)
                if type(t) is int:
                    r.state = 'toggle=' + {0: 'off', 1: 'on', 2: 'mixed'}.get(t, str(t))
            if 'Select' in ps and el.GetCachedPropertyValue(ID_SELECTED) is True:
                r.state = (r.state + ' ' if r.state else '') + 'selected'
        except Exception as ex:
            if not r.type:
                r.type = '?'
            if not r.name:
                r.name = '(읽기 오류: %s)' % ex
        return r

    def walk(self, el, depth):
        try:
            c = self.walker.GetFirstChildElementBuildCache(el, self.cr)
        except COMError:
            return
        while c:
            if len(self.rows) >= self.max_rows or time.time() > self.deadline:
                self.truncated = True
                return
            self.rows.append(self.row(c, depth))
            if depth < 60:
                self.walk(c, depth + 1)
                if self.truncated:
                    return
            try:
                c = self.walker.GetNextSiblingElementBuildCache(c, self.cr)
            except COMError:
                break

    def run(self, hwnd):
        try:
            root = uia.ElementFromHandle(hwnd).BuildUpdatedCache(self.cr)
            self.rows.append(self.row(root, 0))
            self.walk(root, 1)
        except Exception as ex:
            self.error = str(ex)
        return self


# ------------------------------------------------------------------ 분석
SIGS = [
    (r'jvm\.dll|jawt\.dll', 'Java 프로그램 (Swing/AWT/JavaFX)'),
    (r'Qt[56]?Core|Qt[56]?Gui', 'Qt 프로그램 (C++/PyQt/PySide)'),
    (r'python\d+\.dll', 'Python 내장'),
    (r'tk\d+t?\.dll', 'Python Tkinter'),
    (r'PresentationCore|wpfgfx', 'WPF (.NET)'),
    (r'System\.Windows\.Forms', 'WinForms (.NET)'),
    (r'coreclr\.dll|clr\.dll', '.NET 프로그램'),
    (r'libcef\.dll|chrome_elf\.dll', '크롬 기반 (Chromium/CEF/Electron)'),
    (r'EmbeddedBrowserWebView|WebView2', '내장 웹화면 (WebView2)'),
    (r'mshtml\.dll|ieframe\.dll', '내장 인터넷익스플로러 화면 (WebBrowser 컨트롤)'),
    (r'flutter_windows\.dll', 'Flutter'),
    (r'mfc\d+u?\.dll', 'MFC (구형 Windows 프로그램)'),
    (r'vcl\d*\.bpl|rtl\d*\.bpl|borlndmm', '델파이/C++빌더 (VCL)'),
    (r'Infragistics|DevExpress|Syncfusion|Telerik|FarPoint|Xceed|ComponentOne|Janus|Fpspread', '서드파티 UI 컴포넌트(그리드 등)'),
    (r'd3d11\.dll|d3d9\.dll|opengl32\.dll|vulkan-1\.dll', '그래픽(GPU) 라이브러리 사용 (참고용)'),
]
INTERACTIVE = {'Button', 'CheckBox', 'ComboBox', 'Edit', 'Hyperlink', 'ListItem', 'MenuItem', 'RadioButton',
               'Slider', 'Spinner', 'TabItem', 'TreeItem', 'DataItem', 'SplitButton', 'Document'}


def top_n(d, n):
    return ', '.join('%s=%s' % kv for kv in sorted(d.items(), key=lambda kv: -kv[1])[:n])


def inc(d, k):
    d[k] = d.get(k, 0) + 1


def friendly_name(ver, pname):
    """파일명에 쓸 사람이 알아보기 쉬운 프로그램 이름"""
    raw = (ver.get('FileDescription') or ver.get('ProductName') or pname or '프로그램').strip()
    raw = re.sub(r'[^\w\- ]', '', raw).strip()
    raw = re.sub(r'\s+', '_', raw)[:25].strip('_')
    return raw or re.sub(r'[^\w\-]', '_', pname) or '프로그램'


def make_out_dir(friendly):
    """(작업폴더, zip경로) 반환. 결과는 '검사결과' 폴더 안에 zip 1개만 남깁니다."""
    now = datetime.datetime.now()
    stamp = now.strftime('%m월%d일_%H시%M분%S초')
    name = '검사결과_%s_%s' % (friendly, stamp)
    for base in (BASE_DIR, os.path.join(os.path.expanduser('~'), 'Desktop'), os.environ.get('TEMP', '.')):
        try:
            res = os.path.join(base, '검사결과')
            d = os.path.join(res, '작업중_' + name)
            os.makedirs(d, exist_ok=True)
            test = os.path.join(d, '.w')
            open(test, 'w').close()
            os.remove(test)
            return d, os.path.join(res, '보낼파일_' + name + '.zip')
        except Exception:
            continue
    raise RuntimeError('결과를 저장할 수 있는 폴더가 없습니다.')


def analyze(hwnd, all_wins, content):
    start = datetime.datetime.now()
    errs = []
    L = []

    def sec(t):
        L.extend(['', '=' * 60, t, '=' * 60])

    pid = win_pid(hwnd)
    title = win_text(hwnd)
    wcls = win_class(hwnd)
    path = proc_path(pid)
    pname = os.path.splitext(os.path.basename(path))[0] if path else 'unknown'
    ver = file_version(path) if path else {}
    out_dir, zip_path = make_out_dir(friendly_name(ver, pname))
    log_file = os.path.join(out_dir, '분석결과_상세로그.txt')

    print()
    print('[1/6] 프로그램 정보 수집 중... (%s)' % pname)
    mods = proc_modules(pid)
    mods_ok = mods is not None
    if not mods_ok:
        errs.append('로드된 DLL 목록 조회 실패 (관리자 권한 프로그램이거나 접근 제한)')
        mods = []
    elev = proc_elevation(pid)
    is32 = proc_is32(pid)
    me_admin = bool(shell32.IsUserAnAdmin())
    techs = [label for rx, label in SIGS if any(re.search(rx, m, re.I) for m in mods)]
    is_chromium = bool(re.match(r'Chrome_WidgetWin|Chrome_RenderWidgetHostHWND|Mozilla', wcls)) or \
        any(('Chromium' in t or 'WebView2' in t) for t in techs)
    jab = any('accessbridge' in m.lower() for m in mods)
    flags = cmdline_flags(pid)
    tbl = process_table()
    parent = tbl.get(pid, (0, ''))[0]
    parent_name = tbl.get(parent, (0, ''))[1]
    kids = {}
    for p, (pp, nm) in tbl.items():
        if pp == pid:
            inc(kids, nm)

    print('[2/6] PC 환경 수집 중...')
    dpi = user32.GetDpiForWindow(hwnd)
    try:
        sr = wt.BOOL(0)
        user32.SystemParametersInfoW(0x0046, 0, ctypes.byref(sr), 0)
        screen_reader = bool(sr.value)
    except Exception:
        screen_reader = False

    print('[3/6] 화면 캡처 중...')
    shot = '포함 안 함(사용자 선택)'
    if content:
        try:
            shot = capture_window(hwnd, os.path.join(out_dir, '화면캡처.png'))
        except Exception as ex:
            shot = '실패: %s' % ex
            errs.append('스크린샷 실패: %s' % ex)

    print('[4/6] Win32 컨트롤 수집 중...')
    child = []
    try:
        child = child_windows(hwnd)
    except Exception as ex:
        errs.append('Win32 자식창 수집 실패: %s' % ex)

    print('[5/6] 화면 요소(UI Automation) 분석 중... (큰 프로그램은 조금 걸려요)')
    t0 = time.time()
    max_sec = 15 if AUTO else 60  # 창 고르기 화면에서 실행하면 검사 전체를 1분 안에 끝낸다
    scan = UiaScan(content, max_sec=max_sec).run(hwnd)
    rescan = False
    if is_chromium and len(scan.rows) < 100:
        print('      크롬 계열 프로그램이라 화면 정보가 준비될 때까지 3초 기다린 후 다시 읽습니다...')
        time.sleep(3)
        scan = UiaScan(content, max_sec=max_sec).run(hwnd)
        rescan = True
    elapsed_ms = int((time.time() - t0) * 1000)
    rows = scan.rows
    if scan.error:
        errs.append('UIA 읽기 오류: ' + scan.error)

    print('[6/6] 결과 정리 및 저장 중...')
    total = len(rows)
    visible = inter = inter_named = acts = edits = edits_ok = texts = custom = max_depth = 0
    fw, types, classes, unnamed, pat = {}, {}, {}, {}, {}
    compact, text_lines, tree = [], [], []
    for r in rows:
        max_depth = max(max_depth, r.depth)
        inc(types, r.type)
        inc(fw, r.fw or '(없음)')
        if r.type in ('Custom', 'Pane'):
            custom += 1
        if r.pats:
            for p in r.pats.split(','):
                inc(pat, p)
        s = '  ' * r.depth + r.type + ' "' + r.name + '"'
        if r.autoid:
            s += ' id=' + r.autoid
        if r.cls:
            s += ' class=' + r.cls
        if r.pats:
            s += ' [' + r.pats + ']'
        if r.state:
            s += ' {' + r.state + '}'
        if r.value:
            s += ' value="' + r.value + '"'
        s += ' @%d,%d,%dx%d' % (r.x, r.y, r.w, r.h)
        if r.offscreen:
            s += ' (화면밖)'
        if not r.enabled:
            s += ' (비활성)'
        if r.password:
            s += ' (비밀번호칸-값 수집안함)'
        tree.append(s)
        if r.offscreen:
            continue
        visible += 1
        if r.type == 'Text' and r.name:
            texts += 1
            if len(text_lines) < 150:
                text_lines.append('  "%s"' % r.name[:80])
        if r.type in INTERACTIVE:
            inter += 1
            cls = r.cls or '(없음)'
            inc(classes, cls)
            if r.name:
                inter_named += 1
            else:
                inc(unnamed, cls)
            can_act = bool(re.search('Invoke|Value|Toggle|Select|Expand', r.pats))
            if can_act:
                acts += 1
            if r.type == 'Edit':
                edits += 1
                if 'Value' in r.pats:
                    edits_ok += 1
            compact.append('[%d] %s "%s" @(%d,%d)%s%s' % (inter, r.type, r.name, r.x, r.y,
                                                          (' =' + r.value) if r.value else '',
                                                          '' if can_act else ' (조작패턴없음)'))
    named_ratio = round(100 * inter_named / inter) if inter else 0
    act_ratio = round(100 * acts / inter) if inter else 0
    compact_tok = round(len('\n'.join(compact)) / 3)
    tree_tok = round(len('\n'.join(tree)) / 3)

    # ---- 판정
    reasons = []
    has_win32 = len(child) >= 5
    if inter < 3 or total < 10:
        grade, msg = '빨강 (어려움)', '화면의 버튼/입력칸을 거의 읽을 수 없습니다. 화면 캡처 + AI 이미지 인식 방식이 필요합니다(비용 증가, 정확도 하락).'
        if has_win32:
            reasons.append('Win32 컨트롤은 %d개 보입니다. 구형(레거시) 컨트롤이라면 Win32 메시지 방식으로 보완할 여지가 있습니다.' % len(child))
    elif named_ratio >= 70 and act_ratio >= 50 and inter >= 8:
        grade, msg = '초록 (매우 좋음)', '버튼/입력칸이 이름과 함께 잘 읽힙니다. AI가 글자 정보만으로 정확하고 저렴하게 조작할 수 있습니다.'
    elif named_ratio >= 40 or inter < 8:
        grade, msg = '노랑 (가능하나 보완 필요)', '일부는 잘 읽히지만 이름이 없거나 읽을 수 없는 부분이 있습니다. 글자 방식 + 화면 캡처 보완(혼합) 방식을 권장합니다.'
    else:
        grade, msg = '주황 (어려운 편)', '대부분의 요소에 이름이 없어 의미를 알기 어렵습니다. 화면 캡처/이미지 인식 의존도가 높습니다.'
    if user32.IsIconic(hwnd):
        reasons.insert(0, '★ 검사한 창이 최소화되어 있었습니다. 창을 화면에 크게 띄운 상태에서 다시 검사해야 정확합니다(캡처도 불가).')
    if elev == 1 and not me_admin:
        reasons.append('대상 프로그램이 관리자 권한으로 실행 중인데 이 검사기는 일반 권한입니다. "관리자 권한으로 실행" 후 다시 검사하면 결과가 달라질 수 있습니다.')
    if elev == -1 and not me_admin:
        reasons.append('대상 프로그램의 권한 정보를 읽지 못했습니다(관리자/보호된 프로그램 가능성). 관리자 권한으로 다시 검사해 보세요.')
    if any('Java' in t for t in techs):
        reasons.append('Java 접근성 브리지가 켜져 있습니다.' if jab else
                       'Java 프로그램인데 접근성 브리지가 꺼져 있습니다. 명령창에서 "jabswitch -enable" 실행 후 프로그램을 재시작하고 다시 검사하세요.')
    if is_chromium and inter < 8:
        reasons.append('크롬 계열 프로그램입니다. 실행 옵션 --force-renderer-accessibility 또는 --remote-debugging-port=9222 를 붙이면 크게 개선될 수 있습니다.')
    if any('인터넷익스플로러' in t for t in techs):
        reasons.append('내장 IE(WebBrowser) 화면이 있습니다. 해당 영역은 UIA로 잘 안 읽힐 수 있고 별도 방식(COM)이 필요할 수 있습니다.')
    if any('서드파티' in t for t in techs):
        reasons.append('서드파티 UI 컴포넌트(그리드 등)가 있습니다. 표/그리드 영역은 읽기 어려울 수 있으니 목록의 Grid/Table/DataItem 항목을 확인하세요.')
    if re.search(r'mstsc|msrdc|Citrix|wfica|wfcrun|vmware-view|AnyDesk|TeamViewer|vmrc', pname, re.I):
        reasons.append('원격 접속/가상화 프로그램으로 보입니다. 원격 화면은 그림만 전달되므로 화면 캡처 방식만 가능합니다.')
    if has_win32 and inter < 3:
        reasons.append('UIA는 비었지만 Win32 자식 창이 있습니다 -> 표준 Win32 컨트롤이면 다른 방식으로 읽을 수 있습니다.')
    if scan.truncated:
        reasons.append('요소가 너무 많아 8000개 / 60초에서 중단했습니다(일부만 분석됨).')
    if rescan:
        reasons.append('크롬 계열이라 3초 대기 후 재스캔했습니다.')
    if not mods_ok:
        reasons.append('로드된 DLL 목록을 못 읽어서 "만든 기술" 추정이 부정확합니다.')
    if is32 == 1:
        reasons.append('32비트 프로그램입니다.')

    # ---- 로그 작성
    L.append('AI 화면 제어 가능 여부 정밀 검사 로그')
    L.append('검사기 버전 %s | 검사 시각 %s | 수집 옵션: 화면캡처/입력칸내용 %s' % (
        VERSION, start.strftime('%Y-%m-%d %H:%M:%S'), '포함' if content else '제외'))
    sec('【0】 한눈에 보는 요약')
    L.append('판정: ' + grade)
    L.append(msg)
    L.extend('- ' + x for x in reasons)
    L.append('')
    L.append('프로그램: %s | 만든 기술(추정): %s' % (pname, ', '.join(techs) if techs else '알 수 없음'))
    L.append('화면 요소 전체 %d개 | 조작 요소(보이는 것) %d개 | 이름 읽힘 %d%% | 직접 조작 가능 %d%% | 입력칸 %d개(값 입력 가능 %d개)' % (
        total, inter, named_ratio, act_ratio, edits, edits_ok))
    L.append('Win32 컨트롤 %d개 | AI 전달 예상 분량: 조작요소 목록만 약 %d 토큰 / 전체 트리 약 %d 토큰' % (len(child), compact_tok, tree_tok))

    sec('【1】 PC 환경')
    L.append('OS: %s | build %s' % (platform.platform(), sys.getwindowsversion().build))
    L.append('검사기: Python %s (%s)' % (platform.python_version(), platform.architecture()[0]))
    for m in monitors():
        L.append('모니터: ' + m)
    L.append('대상 창 DPI: %s (배율 약 %s%%)' % (dpi, round(dpi / 96 * 100) if dpi else '?'))
    L.append('검사기 관리자 권한: %s | 화면낭독기 플래그: %s' % (me_admin, screen_reader))

    sec('【2】 대상 프로그램')
    L.append('창 제목: ' + title)
    L.append('프로세스: %s (PID %d) | 부모: %s' % (pname, pid, parent_name))
    L.append('경로: %s' % path)
    if ver:
        L.append('제품: %s | 설명: %s | 회사: %s | 버전: %s' % (ver.get('ProductName'), ver.get('FileDescription'),
                                                           ver.get('CompanyName'), ver.get('FileVersion')))
    L.append('비트: %s | 대상 관리자 권한: %s' % ({1: '32비트', 0: '64비트(기본)'}.get(is32, '알 수 없음'),
                                             {1: '예(관리자)', 0: '아니오'}.get(elev, '알 수 없음(접근 불가)')))
    L.append('실행 옵션(이름만): ' + (' '.join(flags) if flags else ('없음' if flags == [] else '확인불가(wmic 없음)')))
    L.append('자식 프로세스: ' + (', '.join('%s x%d' % kv for kv in kids.items()) if kids else '없음'))
    L.append('추정 기술: ' + (', '.join(techs) if techs else '알 수 없음'))
    if any('Java' in t for t in techs):
        L.append('Java 접근성 브리지: ' + ('켜짐' if jab else '꺼짐'))
    L.append('로드된 DLL (%d개): %s' % (len(mods), ', '.join(mods)))

    sec('【3】 대상 창 정보')
    L.append('hwnd=0x%X | 클래스=%s' % (hwnd, wcls))
    r = win_rect(hwnd)
    L.append('위치/크기: %s | 최소화=%s | 화면캡처 방식=%s' % (
        '%d,%d %dx%d' % r if r else '?', bool(user32.IsIconic(hwnd)), shot))
    L.append('같은 프로그램의 다른 최상위 창들:')
    for w in all_wins:
        if win_pid(w) == pid:
            L.append('  - "%s" class=%s' % (win_text(w), win_class(w)))

    sec('【4】 Win32 컨트롤 (구형 프로그램 분석용)')
    L.append('총 %d개 (최대 2000개까지 수집)' % len(child))
    if child:
        cc = {}
        for c in child:
            inc(cc, c.split('\t')[0])
        L.append('클래스별 개수: ' + top_n(cc, 20))
        L.append('--- 목록 (클래스 / 글자 / 컨트롤ID / 보임 / 위치) ---')
        L.extend(child[:400])

    sec('【5】 UI Automation 통계')
    L.append('스캔 시간 %d ms | 전체 %d개 | 화면에 보이는 것 %d개 | 최대 깊이 %d | 중단여부 %s' % (
        elapsed_ms, total, visible, max_depth, scan.truncated))
    L.append('프레임워크별: ' + top_n(fw, 10))
    L.append('요소 종류별: ' + top_n(types, 15))
    L.append('지원 패턴별(조작 방법): ' + top_n(pat, 12))
    L.append('조작요소 클래스별: ' + top_n(classes, 15))
    L.append('이름 없는 조작요소 클래스별: ' + top_n(unnamed, 10))
    L.append('정체불명(Pane/Custom): %d개 | 읽을 수 있는 글자: %d개' % (custom, texts))

    sec('【6】 조작 가능 요소 목록 (AI에게 실제로 전달할 압축 형태)')
    L.extend(compact[:500])
    L.append('')
    L.append('--- 화면에 보이는 글자 (최대 150개) ---')
    L.extend(text_lines)

    sec('【7】 수집 중 발생한 오류/경고')
    L.extend(('- ' + e) for e in errs) if errs else L.append('없음')

    sec('【8】 전체 UI 트리 (들여쓰기 = 계층 / [..]=조작 패턴 / @x,y,가로x세로)')
    L.extend(tree)

    with open(log_file, 'w', encoding='utf-8-sig', newline='\r\n') as f:
        f.write('\n'.join(L))

    try:
        with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as z:
            for fn in os.listdir(out_dir):
                z.write(os.path.join(out_dir, fn), fn)
        shutil.rmtree(out_dir, ignore_errors=True)  # zip이 만들어지면 작업 폴더는 삭제
    except Exception as ex:
        zip_path = None
        errs.append('zip 압축 실패: %s' % ex)

    print()
    print('━━━━━━━━━━━━━━━━ 검사 완료 ━━━━━━━━━━━━━━━━')
    print('프로그램 : %s' % pname)
    print('판정     : %s' % grade)
    print(msg)
    print('화면 요소 %d개 / 조작 요소 %d개 / 이름 읽힘 %d%% / 직접 조작 %d%%' % (total, inter, named_ratio, act_ratio))
    for x in reasons:
        print('  * ' + x)
    print()
    target = zip_path or out_dir
    print('▶ 검사가 끝났습니다. 아래 파일(이름이 "보낼파일_"로 시작)을 담당자에게 보내 주세요.' if zip_path
          else '▶ 압축에 실패했습니다. 아래 폴더를 통째로 담당자에게 보내 주세요.')
    print('   ' + target)
    if AUTO:
        print('ZIP=' + (zip_path or out_dir))
        return
    print('   (방금 열린 탐색기 창에서 파란색으로 선택된 파일입니다)')
    try:
        if zip_path:
            subprocess.Popen(['explorer.exe', '/select,' + zip_path])
        else:
            subprocess.Popen(['explorer.exe', out_dir])
    except Exception:
        pass


def main():
    print('Python %s / 검사기 %s' % (platform.python_version(), VERSION))
    while True:
        os.system('cls')
        print('=====================================================')
        print('  AI 화면 제어 가능 여부 정밀 검사기')
        print('  (선택한 프로그램을 분석해서 결과 파일(zip)을 만듭니다)')
        print('=====================================================')
        print()
        print('※ 이 검사기는 화면을 "읽기만" 합니다. 클릭/입력/변경은 하지 않습니다.')
        print()
        print('지금 열려 있는 창 목록:')
        wins = list_top_windows()
        for i, h in enumerate(wins, 1):
            p = proc_path(win_pid(h))
            pn = os.path.splitext(os.path.basename(p))[0] if p else '?'
            print('%3d) %s  [%s]' % (i, win_text(h), pn))
        print()
        print('검사할 창을 고르세요.')
        print('  - 목록의 번호를 입력하고 Enter')
        print('  - 번호 대신 그냥 Enter: 5초 안에 검사할 창을 마우스로 클릭하면 그 창을 검사합니다')
        print('  - q 입력: 종료')
        try:
            sel = input('입력: ').strip()
        except EOFError:
            break
        if sel.lower() == 'q':
            break
        hwnd = None
        if sel.isdigit() and 1 <= int(sel) <= len(wins):
            hwnd = wins[int(sel) - 1]
        elif sel == '':
            print('지금 검사할 창을 클릭하세요... ', end='', flush=True)
            for s in range(5, 0, -1):
                print('%d ' % s, end='', flush=True)
                time.sleep(1)
            print()
            hwnd = user32.GetForegroundWindow()
        if not hwnd:
            print('잘못된 입력입니다. 다시 선택해 주세요.')
            time.sleep(2)
            continue
        print()
        print('결과 파일에는 그 창에 보이는 글자(메뉴/버튼 이름, 화면 문구 등)가 들어갑니다.')
        print('"화면 캡처 사진"과 "입력칸에 적힌 내용"까지 포함하면 분석이 더 정확합니다.')
        print('(비밀번호 칸의 값은 어떤 경우에도 수집하지 않습니다.)')
        print('민감한 정보가 보이는 화면이면 n 을 입력하세요.')
        try:
            inc_c = input('캡처/입력칸 내용 포함: Enter = 포함, n = 포함 안 함: ').strip().lower()
        except EOFError:
            break
        try:
            analyze(hwnd, wins, inc_c != 'n')
        except Exception:
            print('오류가 발생했습니다. 아래 내용을 캡처해서 전달해 주세요.')
            traceback.print_exc()
        print()
        try:
            if input('Enter = 다른 창 검사하기 / q = 종료: ').strip().lower() == 'q':
                break
        except EOFError:
            break


def main_auto(argv):
    """질문 없이 한 창만 검사: probe.py --hwnd 0x1234 [--capture y|n]"""
    global AUTO
    import argparse
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding='utf-8')
        except Exception:
            pass
    ap = argparse.ArgumentParser()
    ap.add_argument('--hwnd', type=lambda s: int(s, 0), required=True)
    ap.add_argument('--capture', choices=['y', 'n'], default='y')
    a = ap.parse_args(argv)
    AUTO = True
    if not user32.IsWindow(wt.HWND(a.hwnd)):
        print('검사할 창이 없습니다(이미 닫힘).')
        return 1
    print('Python %s / 검사기 %s' % (platform.python_version(), VERSION))
    analyze(a.hwnd, list_top_windows(), a.capture == 'y')
    return 0


if __name__ == '__main__' and '--hwnd' in sys.argv:
    try:
        sys.exit(main_auto(sys.argv[1:]))
    except SystemExit:
        raise
    except Exception:
        print('오류가 발생했습니다.')
        traceback.print_exc()
        sys.exit(1)
elif __name__ == '__main__':
    try:
        main()
    except Exception:
        print('시작 중 오류가 발생했습니다. 아래 내용을 캡처해서 전달해 주세요.')
        traceback.print_exc()

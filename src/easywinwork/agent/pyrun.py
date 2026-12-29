"""제한 실행기: AI가 쓴 파이썬 코드를 첨부 작업 폴더에서 실행한다(doc/specs/attachments.md 4장).

AI는 CLI의 Bash가 아니라 이 실행기(`run_python` 도구)로만 코드를 돌린다. 프롬프트가 아니라 **OS와 코드가 강제**하는 제한:
- **AppContainer**(Windows 앱 격리): 네트워크 권한 없음, 낮은 무결성이라 다른 프로그램 창에 키·마우스 입력(SendInput)과
  창 메시지를 보낼 수 없음(UIPI), 파일은 허락한 곳(파이썬·허용 패키지 폴더 읽기, 첨부 작업 폴더 읽기·쓰기)만.
  가져오기 차단을 코드가 풀어도 이 경계는 OS가 지킨다(2026-12-14 실측: 차단을 풀고 접속하면 실패).
- Windows **Job Object**: 자식 프로세스 만들기 금지(ActiveProcessLimit=1), 메모리 상한, 닫으면 전부 종료,
  UI 제한(다른 프로그램 창의 USER 핸들 사용 금지, 클립보드·시스템 설정 차단)
- 환경변수 최소화(API 키·토큰 없음), 작업 폴더(cwd)는 이 대화의 첨부 복사본 + out/
- 시간 제한과 중지(취소) 지원, 출력 길이 상한
- **속도 방해물**(경계가 아님): 네트워크·ctypes·subprocess 등 가져오기 차단, 허용 목록 밖의 설치 패키지(PySide6, keyring 등) 차단,
  os.system 등 차단. 코드 한 줄로 풀 수 있으므로 경계는 위의 둘이다.
- **내부 전용 길**(`run_internal`): 우리가 쓴 고정 스크립트(PDF 쪽 그리기 `pdfpages.py`)만 같은 격리에서 돌린다. ctypes 차단만 풀리고 나머지는
  같다. 등록된 스크립트만 받으며 AI 도구(`run_python`)에는 연결돼 있지 않다.
- 격리를 못 걸면 실행하지 않는다(안전 우선). 처음 실행 때 파이썬·패키지·작업 폴더에 이 격리 SID의 권한을 더한다(기록해 두되 폴더 생성 시각·실제 권한을 함께 확인,
  로더 오류로 끝나면 다시 주고 한 번 더 실행).
"""
from __future__ import annotations

import os
import subprocess
import sys
import sysconfig
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_TIMEOUT = 60.0
MAX_TIMEOUT = 180.0
MAX_STDOUT = 8000  # AI에게 돌려줄 글자 수(토큰 절약)
MAX_STDERR = 2500
CAPTURE_BYTES = 200_000  # 읽어 두는 한계(넘는 출력은 버리고 파이프만 비운다)
MEMORY_LIMIT_MB = 1536
ALLOWED_PACKAGES = ("openpyxl", "et_xmlfile", "pypdf")  # 이 밖의 설치 패키지는 가져오기를 막는다

# 자식 프로세스에서 먼저 실행되는 부트스트랩(속도 방해물). 인자: 스크립트, 패키지 폴더들(; 구분), 허용 패키지(,)
_BOOT = r'''
import sys, os, runpy
script, site_dirs, allow = sys.argv[1], [d for d in sys.argv[2].split(";") if d], set(sys.argv[3].split(","))
BLOCK = {"ctypes", "_ctypes", "socket", "_socket", "ssl", "_ssl", "http", "ftplib", "smtplib", "poplib", "imaplib",
         "telnetlib", "xmlrpc", "socketserver", "asyncio", "subprocess", "_winapi", "multiprocessing", "webbrowser", "winreg",
         "_winreg", "msvcrt", "pty", "cffi", "_cffi_backend", "wsgiref", "nntplib", "ensurepip", "idlelib", "tkinter", "_tkinter"}
import importlib.abc, importlib.machinery
low = [d.lower() for d in site_dirs]
SUB = ("urllib.request", "urllib.response", "urllib.error", "urllib.robotparser")  # urllib.parse는 mimetypes 등이 쓴다
class _Stub(importlib.abc.Loader):
    def create_module(self, spec):
        import types
        m = types.ModuleType(spec.name)
        def _g(attr, _n=spec.name):
            if attr.startswith("__"):
                raise AttributeError(attr)
            def _f(*a, **k):
                raise PermissionError("이 실행기에서는 '%s'을(를) 쓸 수 없습니다" % _n)
            return _f
        m.__getattr__ = _g
        return m
    def exec_module(self, module):
        pass
class _Block(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path=None, target=None):
        top = name.partition(".")[0]
        if top in BLOCK or any(name == s or name.startswith(s + ".") for s in SUB):
            f = sys._getframe(1)  # 허용 패키지(pypdf 등)가 내부에서 가져가는 것은 통과시킨다(프로세스 실행은 Job Object가 막는다)
            while f is not None and f.f_globals.get("__name__", "").startswith(("importlib", "_frozen_importlib")):
                f = f.f_back
            # 표준 라이브러리 email(메일·mht 읽기)도 같다: email.utils가 socket을 가져가지만 쓰지는 않는다(껍데기로 충분)
            if f is not None and (f.f_globals.get("__name__", "").partition(".")[0] in allow or f.f_globals.get("__name__", "").partition(".")[0] == "email"):
                return importlib.machinery.ModuleSpec(name, _Stub(), is_package=False)  # 진짜 모듈 대신 쓸 수 없는 껍데기
            raise ImportError("이 실행기에서는 '%s' 모듈을 쓸 수 없습니다(네트워크·창 조작·프로세스 실행 차단)" % name)
        if low and top not in allow and top not in sys.stdlib_module_names:
            spec = importlib.machinery.PathFinder.find_spec(name, path)
            o = (getattr(spec, "origin", None) or "") if spec else ""
            locs = list(getattr(spec, "submodule_search_locations", None) or []) if spec else []
            if any(str(x).lower().startswith(t) for x in [o] + locs for t in low):
                raise ImportError("이 실행기에서는 '%s' 패키지를 쓸 수 없습니다(허용: %s)" % (top, ", ".join(sorted(allow))))
        return None
sys.path.extend(site_dirs)
for m in [m for m in sys.modules if m.partition(".")[0] in BLOCK]:
    del sys.modules[m]
sys.meta_path.insert(0, _Block())
def _no(*a, **k):
    raise PermissionError("이 실행기에서는 프로그램을 실행할 수 없습니다")
for n in ("system", "popen", "startfile", "spawnl", "spawnle", "spawnlp", "spawnlpe", "spawnv", "spawnve", "spawnvp", "spawnvpe",
          "execl", "execle", "execlp", "execlpe", "execv", "execve", "execvp", "execvpe", "posix_spawn", "add_dll_directory"):
    if hasattr(os, n):
        setattr(os, n, _no)
sys.argv = [script]
runpy.run_path(script, run_name="__main__")
'''

# **내부 전용** 부트스트랩: 우리가 쓴 고정 스크립트(pdfpages 등)가 ctypes를 쓰는 패키지(pypdfium2)를 부를 때만 쓴다.
# AI의 run_python(run)은 이 길을 쓸 수 없다(run_internal은 등록된 고정 스크립트만 받고 도구로 노출되지 않는다).
# 푸는 것은 가져오기 차단(속도 방해물)의 ctypes뿐이다. AppContainer·Job·환경 변수·시간·메모리 상한은 run과 같다.
# 격리 안에서는 WMI를 못 써서 platform.system()이 subprocess를 가져가려 한다(pypdfium2_raw가 부른다): 값을 미리 채워 둔다.
# ctypes.util이 가져가는 subprocess는 껍데기로 통과시킨다(email과 같은 방식: 프로세스 실행은 Job Object가 막는다).
_BOOT_INTERNAL = (_BOOT.replace('"ctypes", "_ctypes", ', "", 1)
                  .replace("sys.argv = [script]\n", "import platform\nplatform._uname_cache = platform.uname_result("
                           "'Windows', 'localhost', '10', '10.0', 'AMD64')\nsys.argv = [script] + sys.argv[4:]\n", 1)
                  .replace('.partition(".")[0] == "email"', '.partition(".")[0] in ("email", "ctypes")', 1))
assert (_BOOT_INTERNAL != _BOOT and "sys.argv[4:]" in _BOOT_INTERNAL and '"ctypes", "_ctypes"' not in _BOOT_INTERNAL
        and '("email", "ctypes")' in _BOOT_INTERNAL)
_INTERNAL_SCRIPTS: set[str] = set()  # 등록된 고정 스크립트의 해시(register_internal_script)


def register_internal_script(text: str) -> str:
    """앱 코드가 만든 고정 스크립트를 내부 실행 길에 등록한다. 등록되지 않은 글은 run_internal이 실행하지 않는다."""
    import hashlib

    _INTERNAL_SCRIPTS.add(hashlib.sha256(text.encode("utf-8")).hexdigest())
    return text


@dataclass
class PyResult:
    ok: bool
    exit_code: int | None
    stdout: str = ""
    stderr: str = ""
    timed_out: bool = False
    cancelled: bool = False
    truncated: bool = False
    seconds: float = 0.0
    new_files: list[dict] = field(default_factory=list)
    error: str = ""  # 실행기 자체 오류(프로세스를 못 띄움 등)
    full_stdout: str = ""  # 자르기 전 출력(읽어 둔 한계 CAPTURE_BYTES까지). 실행층이 길면 자료로 보관한다(5차 G17)
    full_stderr: str = ""


def interpreter() -> str:
    """코드를 돌릴 파이썬. 가상환경의 python.exe는 기본 파이썬을 자식으로 띄우는 중계기라(자식 금지와 충돌) 기본 파이썬을 쓴다."""
    exe = Path(getattr(sys, "_base_executable", None) or sys.executable)
    if exe.name.lower() == "pythonw.exe" and exe.with_name("python.exe").exists():
        exe = exe.with_name("python.exe")
    return str(exe)


def package_dirs(names: tuple[str, ...] = ALLOWED_PACKAGES) -> list[str]:
    """허용 패키지가 들어 있는 폴더(가상환경 site-packages 등)."""
    import importlib.util

    out: list[str] = []
    for name in names:
        try:
            spec = importlib.util.find_spec(name)
        except Exception:  # noqa: BLE001
            spec = None
        if spec and spec.origin:
            d = str(Path(spec.origin).resolve().parent.parent)
            if name in ("et_xmlfile",) and Path(spec.origin).name != "__init__.py":
                d = str(Path(spec.origin).resolve().parent)
            if d not in out:
                out.append(d)
    pure = sysconfig.get_paths().get("purelib")
    if pure and not out:
        out.append(pure)
    return out


def _package_folders(names: tuple[str, ...]) -> list[str]:
    """허용 패키지(AI용·내부 전용 모두) 자신의 폴더들. 안의 파일까지 읽기 권한을 줄 대상(상속이 꺼진 설치 파일 대비)."""
    import importlib.util

    out: list[str] = []
    for name in names:
        try:
            spec = importlib.util.find_spec(name)
        except Exception:  # noqa: BLE001
            spec = None
        if spec and spec.origin:
            d = str(Path(spec.origin).resolve().parent)
            if d not in out:
                out.append(d)
    return out


class _Job:
    """Windows Job Object. ctypes로 만든다(이 모듈은 앱 쪽 프로세스에서만 돈다)."""

    def __init__(self, memory_mb: int):
        import ctypes
        from ctypes import wintypes

        self.k = ctypes.WinDLL("kernel32", use_last_error=True)
        self.k.CreateJobObjectW.restype = wintypes.HANDLE
        self.k.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
        self.k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
        self.k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        self.k.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
        self.k.CloseHandle.argtypes = [wintypes.HANDLE]
        self.h = self.k.CreateJobObjectW(None, None)
        if not self.h:
            raise OSError("Job Object를 만들지 못했습니다")

        class BASIC(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD)]

        class IOC(ctypes.Structure):
            _fields_ = [(n, ctypes.c_uint64) for n in ("ro", "wo", "oo", "rb", "wb", "ob")]

        class EXT(ctypes.Structure):
            _fields_ = [("Basic", BASIC), ("Io", IOC), ("ProcessMemoryLimit", ctypes.c_size_t),
                        ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                        ("PeakJobMemoryUsed", ctypes.c_size_t)]

        class UI(ctypes.Structure):
            _fields_ = [("UIRestrictionsClass", wintypes.DWORD)]

        ext = EXT()
        # KILL_ON_JOB_CLOSE | ACTIVE_PROCESS | PROCESS_MEMORY | DIE_ON_UNHANDLED_EXCEPTION
        ext.Basic.LimitFlags = 0x2000 | 0x8 | 0x100 | 0x400
        ext.Basic.ActiveProcessLimit = 1
        ext.ProcessMemoryLimit = memory_mb * 1024 * 1024
        if not self.k.SetInformationJobObject(self.h, 9, ctypes.byref(ext), ctypes.sizeof(ext)):
            raise OSError("Job 제한을 걸지 못했습니다(%d)" % ctypes.get_last_error())
        ui = UI()
        # HANDLES | READCLIPBOARD | WRITECLIPBOARD | SYSTEMPARAMETERS | DISPLAYSETTINGS | GLOBALATOMS | DESKTOP | EXITWINDOWS
        ui.UIRestrictionsClass = 0x1 | 0x2 | 0x4 | 0x8 | 0x10 | 0x20 | 0x40 | 0x80
        if not self.k.SetInformationJobObject(self.h, 4, ctypes.byref(ui), ctypes.sizeof(ui)):
            raise OSError("Job UI 제한을 걸지 못했습니다(%d)" % ctypes.get_last_error())

    def assign(self, proc_handle: int) -> None:
        if not self.k.AssignProcessToJobObject(self.h, proc_handle):
            import ctypes

            raise OSError("프로세스를 Job에 넣지 못했습니다(%d)" % ctypes.get_last_error())

    def kill(self) -> None:
        if self.h:
            self.k.TerminateJobObject(self.h, 1)

    def close(self) -> None:
        if self.h:
            self.k.CloseHandle(self.h)
            self.h = None


def _resume(proc_handle: int) -> None:
    import ctypes
    from ctypes import wintypes

    nt = ctypes.WinDLL("ntdll")
    nt.NtResumeProcess.argtypes = [wintypes.HANDLE]
    nt.NtResumeProcess(proc_handle)


CONTAINER = "EasyWinWork.AttachmentCode"
ACL_RECORD = Path(__file__).resolve().parents[3] / "data" / "sandbox_acl.json"  # 권한을 더한 폴더 기록(다시 하지 않게)


class SandboxError(OSError):
    pass


LOADER_EXIT_CODES = (0xC0000135, 0xC0000022, 0xC0000142)  # DLL 없음 / 접근 거부 / DLL 초기화 실패: 파이썬이 시작도 못 한 로더 오류
SEM_FAILCRITICALERRORS = 0x0001
SEM_NOGPFAULTERRORBOX = 0x0002
_error_mode_lock = threading.Lock()


class _quiet_loader_errors:
    """자식을 띄우는 짧은 동안만 Windows 오류 모드를 걸어, 로더 오류("python312.dll이 없어…")가 화면에 오류 창을 띄우지 않고
    종료 코드로 끝나게 한다(자식이 부모의 오류 모드를 물려받는다). 띄운 뒤 원래 값으로 되돌린다."""

    def __enter__(self):
        import ctypes

        _error_mode_lock.acquire()
        try:
            self.k = ctypes.WinDLL("kernel32")
            self.prev = self.k.SetErrorMode(0)
            self.k.SetErrorMode(self.prev | SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX)
        except Exception:  # noqa: BLE001
            _error_mode_lock.release()
            raise
        return self

    def __exit__(self, *exc):
        try:
            self.k.SetErrorMode(self.prev)
        finally:
            _error_mode_lock.release()
        return False


def _birth_ns(path: str) -> int:
    """폴더·파일의 생성 시각(ns). 같은 경로에 다시 만들어졌는지 알아보는 데 쓴다(Windows의 st_ctime은 생성 시각)."""
    try:
        return os.stat(path).st_ctime_ns
    except OSError:
        return 0


class _Sandbox:
    """AppContainer 프로필과 권한(한 번 만들고 기록). 실행은 spawn()."""

    _lock = threading.Lock()
    _sid: str | None = None
    _psid = None
    _verified: set[str] = set()  # 이 프로세스에서 실제 권한을 확인했거나 방금 준 기록 키(폴더마다 icacls 확인은 프로세스당 한 번)

    @staticmethod
    def _has_grant(real: str, sid: str) -> bool:
        """폴더의 접근 목록(icacls)에 격리 SID가 실제로 있는지."""
        try:
            r = subprocess.run(["icacls", real], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW, timeout=60)
        except (OSError, subprocess.SubprocessError):
            return False
        return r.returncode == 0 and sid.encode("ascii") in r.stdout

    @classmethod
    def sid(cls):
        import ctypes

        with cls._lock:
            if cls._psid is None:
                ue = ctypes.WinDLL("userenv")
                adv = ctypes.WinDLL("advapi32")
                psid = ctypes.c_void_p()
                hr = ue.CreateAppContainerProfile(ctypes.c_wchar_p(CONTAINER), ctypes.c_wchar_p(CONTAINER),
                                                  ctypes.c_wchar_p("EasyWinWork attachment code"), None, 0, ctypes.byref(psid))
                if hr & 0xFFFFFFFF == 0x800700B7:  # 이미 있음
                    hr = ue.DeriveAppContainerSidFromAppContainerName(ctypes.c_wchar_p(CONTAINER), ctypes.byref(psid))
                if hr != 0 or not psid.value:
                    raise SandboxError("격리 프로필을 만들지 못했습니다(0x%08X)" % (hr & 0xFFFFFFFF))
                text = ctypes.c_wchar_p()
                if not adv.ConvertSidToStringSidW(psid, ctypes.byref(text)):
                    raise SandboxError("격리 SID를 읽지 못했습니다")
                cls._psid, cls._sid = psid, text.value
            return cls._psid, cls._sid

    @classmethod
    def ensure_access(cls, paths: list[tuple[str, str]], record: Path, fresh: list[str] = (), deep: list[str] = (),
                      force: bool = False) -> None:
        """(폴더, "RX"|"M") 목록에 격리 SID 권한을 더한다. 이미 더한 것은 record 파일로 건너뛴다.

        기록은 믿기만 하지 않는다: 키에 **폴더 생성 시각**이 들어 있어 같은 경로에 폴더가 다시 만들어지면(릴리즈 다시 만들기·압축 풀기)
        기록이 맞지 않아 다시 주고, 기록이 있어도 paths의 폴더는 **실제 권한(icacls)**이 있는지 프로세스당 한 번 확인해 없으면 다시 준다.
        deep은 생성 시각 키만 본다(안의 파일까지 확인하지 않음). force=True는 기록을 모두 무시하고 다시 준다(로더 오류 뒤 한 번 더 시도).

        fresh의 폴더(대화 작업 폴더)는 기록하지 않고 매번 안의 파일까지(/T) 다시 준다: 권한을 더하기 전에 있던 파일이나
        다른 곳에서 옮겨 온 파일은 폴더의 상속 권한을 받지 않기 때문이다. 작업 폴더의 **부모**에 주지 않는다(부모가 임시 폴더 전체일 수 있음).

        deep의 폴더(내부 전용 패키지 폴더)는 읽기·실행(RX)을 안의 파일까지(/T) **한 번** 준다(기록해 둠): uv가 깐 파일은 상속이 꺼져 있어
        폴더 권한만으로는 소스·dll을 못 읽는다(AI용 허용 패키지는 미리 만들어진 .pyc로 우연히 읽힌다)."""
        import json

        _, sid = cls.sid()
        try:
            done = json.loads(record.read_text(encoding="utf-8")) if record.exists() else {}
        except (OSError, ValueError):
            done = {}
        changed = False

        def remember(key: str) -> None:
            """새 키를 적고, 같은 (SID, 권한, 경로)의 옛 키(다른 생성 시각)와 옛 형식 키는 지운다."""
            nonlocal changed
            sid_, perm_, _, path_ = key.split("|", 3)
            for k in list(done):
                parts = k.split("|", 3)
                if k != key and (len(parts) != 4 or (parts[0] == sid_ and parts[1] == perm_ and parts[3] == path_)):
                    del done[k]
            done[key] = True
            cls._verified.add(key)
            changed = True

        for path, perm in paths:
            real = os.path.realpath(path)  # 연결(junction)이면 실제 폴더에 줘야 한다
            key = "%s|%s|%d|%s" % (sid, perm, _birth_ns(real), real.casefold())
            if not force and done.get(key) and (key in cls._verified or cls._has_grant(real, sid)):
                cls._verified.add(key)
                continue
            r = subprocess.run(["icacls", real, "/grant", "*%s:(OI)(CI)%s" % (sid, perm), "/Q"], capture_output=True,
                               creationflags=subprocess.CREATE_NO_WINDOW, timeout=300)
            if r.returncode != 0:
                raise SandboxError("격리 실행에 필요한 권한을 '%s'에 더하지 못했습니다" % real)
            remember(key)
        for path in deep:
            real = os.path.realpath(path)
            key = "%s|RXT|%d|%s" % (sid, _birth_ns(real), real.casefold())
            if not force and done.get(key):
                continue
            # 상속 표시((OI)(CI)) 없이 주어야 이미 있는 파일에 직접 들어간다
            r = subprocess.run(["icacls", real, "/grant", "*%s:RX" % sid, "/T", "/Q"], capture_output=True,
                               creationflags=subprocess.CREATE_NO_WINDOW, timeout=300)
            if r.returncode != 0:
                raise SandboxError("격리 실행에 필요한 읽기 권한을 '%s'에 더하지 못했습니다" % real)
            remember(key)
        for path in fresh:
            r = subprocess.run(["icacls", os.path.realpath(path), "/grant", "*%s:(OI)(CI)M" % sid, "/T", "/Q"], capture_output=True,
                               creationflags=subprocess.CREATE_NO_WINDOW, timeout=300)
            if r.returncode != 0:
                raise SandboxError("격리 실행에 필요한 권한을 작업 폴더 '%s'에 더하지 못했습니다" % path)
        if changed:
            record.parent.mkdir(parents=True, exist_ok=True)
            record.write_text(json.dumps(done, ensure_ascii=False, indent=0), encoding="utf-8")

    @classmethod
    def spawn(cls, cmd: list[str], cwd: str, env: dict[str, str]):
        """격리해서 멈춘 상태로 띄운다. (프로세스 핸들, 스레드 핸들, stdout 읽기, stderr 읽기)를 돌려준다."""
        import ctypes
        import msvcrt
        from ctypes import wintypes as W

        psid, _ = cls.sid()
        k = ctypes.WinDLL("kernel32", use_last_error=True)

        class SA(ctypes.Structure):
            _fields_ = [("nLength", W.DWORD), ("lpSecurityDescriptor", ctypes.c_void_p), ("bInheritHandle", W.BOOL)]

        class CAP(ctypes.Structure):
            _fields_ = [("AppContainerSid", ctypes.c_void_p), ("Capabilities", ctypes.c_void_p),
                        ("CapabilityCount", W.DWORD), ("Reserved", W.DWORD)]

        class SI(ctypes.Structure):
            _fields_ = [("cb", W.DWORD), ("lpReserved", W.LPWSTR), ("lpDesktop", W.LPWSTR), ("lpTitle", W.LPWSTR),
                        ("dwX", W.DWORD), ("dwY", W.DWORD), ("dwXSize", W.DWORD), ("dwYSize", W.DWORD),
                        ("dwXCountChars", W.DWORD), ("dwYCountChars", W.DWORD), ("dwFillAttribute", W.DWORD),
                        ("dwFlags", W.DWORD), ("wShowWindow", W.WORD), ("cbReserved2", W.WORD), ("lpReserved2", ctypes.c_void_p),
                        ("hStdInput", W.HANDLE), ("hStdOutput", W.HANDLE), ("hStdError", W.HANDLE)]

        class SIEX(ctypes.Structure):
            _fields_ = [("StartupInfo", SI), ("lpAttributeList", ctypes.c_void_p)]

        class PI(ctypes.Structure):
            _fields_ = [("hProcess", W.HANDLE), ("hThread", W.HANDLE), ("dwProcessId", W.DWORD), ("dwThreadId", W.DWORD)]

        k.CreatePipe.argtypes = [ctypes.POINTER(W.HANDLE), ctypes.POINTER(W.HANDLE), ctypes.c_void_p, W.DWORD]
        k.SetHandleInformation.argtypes = [W.HANDLE, W.DWORD, W.DWORD]
        k.CreateFileW.restype = W.HANDLE
        k.CreateFileW.argtypes = [W.LPCWSTR, W.DWORD, W.DWORD, ctypes.c_void_p, W.DWORD, W.DWORD, W.HANDLE]
        k.CloseHandle.argtypes = [W.HANDLE]
        k.InitializeProcThreadAttributeList.argtypes = [ctypes.c_void_p, W.DWORD, W.DWORD, ctypes.POINTER(ctypes.c_size_t)]
        k.UpdateProcThreadAttribute.argtypes = [ctypes.c_void_p, W.DWORD, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t,
                                                ctypes.c_void_p, ctypes.c_void_p]
        k.DeleteProcThreadAttributeList.argtypes = [ctypes.c_void_p]
        k.CreateProcessW.argtypes = [W.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, W.BOOL, W.DWORD,
                                     ctypes.c_void_p, W.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p]
        sa = SA(ctypes.sizeof(SA), None, True)
        pipes = []
        made: list = []
        try:
            for _ in range(2):
                r, w = W.HANDLE(), W.HANDLE()
                if not k.CreatePipe(ctypes.byref(r), ctypes.byref(w), ctypes.byref(sa), 0):
                    raise SandboxError("파이프를 만들지 못했습니다(%d)" % ctypes.get_last_error())
                made += [r.value, w.value]
                k.SetHandleInformation(r, 1, 0)  # 읽는 쪽은 자식에게 넘기지 않는다
                pipes.append((r, w))
            nul = k.CreateFileW("NUL", 0x80000000, 3, ctypes.byref(sa), 3, 0, None)
            if not nul or nul == W.HANDLE(-1).value:
                raise SandboxError("NUL을 열지 못했습니다")
            made.append(nul)
            size = ctypes.c_size_t()
            k.InitializeProcThreadAttributeList(None, 2, 0, ctypes.byref(size))
            alist = ctypes.create_string_buffer(size.value)
            if not k.InitializeProcThreadAttributeList(alist, 2, 0, ctypes.byref(size)):
                raise SandboxError("속성 목록을 만들지 못했습니다(%d)" % ctypes.get_last_error())
            try:
                cap = CAP(psid, None, 0, 0)  # 능력(capability) 없음: 네트워크·문서 폴더 등 아무것도 주지 않는다
                if not k.UpdateProcThreadAttribute(alist, 0, 0x20009, ctypes.byref(cap), ctypes.sizeof(cap), None, None):
                    raise SandboxError("격리 속성을 걸지 못했습니다(%d)" % ctypes.get_last_error())
                handles = (W.HANDLE * 3)(nul, pipes[0][1], pipes[1][1])
                if not k.UpdateProcThreadAttribute(alist, 0, 0x20002, handles, ctypes.sizeof(handles), None, None):
                    raise SandboxError("넘길 핸들을 정하지 못했습니다(%d)" % ctypes.get_last_error())
                si = SIEX()
                si.StartupInfo.cb = ctypes.sizeof(SIEX)
                si.StartupInfo.dwFlags = 0x100  # STARTF_USESTDHANDLES
                si.StartupInfo.hStdInput, si.StartupInfo.hStdOutput, si.StartupInfo.hStdError = nul, pipes[0][1], pipes[1][1]
                si.lpAttributeList = ctypes.addressof(alist)
                block = "".join("%s=%s\0" % kv for kv in sorted(env.items())) + "\0"
                pi = PI()
                # EXTENDED_STARTUPINFO | CREATE_NO_WINDOW | CREATE_UNICODE_ENVIRONMENT | CREATE_SUSPENDED
                with _quiet_loader_errors():  # 로더 오류가 화면에 오류 창을 띄우지 않고 종료 코드로 끝나게
                    ok = k.CreateProcessW(None, ctypes.create_unicode_buffer(subprocess.list2cmdline(cmd)), None, None, True,
                                          0x00080000 | 0x08000000 | 0x400 | 0x4, ctypes.create_unicode_buffer(block, len(block)),
                                          cwd, ctypes.byref(si), ctypes.byref(pi))
                if not ok:
                    raise SandboxError("격리 실행을 시작하지 못했습니다(%d)" % ctypes.get_last_error())
            finally:
                k.DeleteProcThreadAttributeList(alist)
            for h in (pipes[0][1].value, pipes[1][1].value, nul):  # 자식에게 넘긴 쪽은 닫는다(안 닫으면 끝을 못 읽음)
                k.CloseHandle(h)
                made.remove(h)
            out = os.fdopen(msvcrt.open_osfhandle(pipes[0][0].value, os.O_RDONLY), "rb")
            made.remove(pipes[0][0].value)
            err = os.fdopen(msvcrt.open_osfhandle(pipes[1][0].value, os.O_RDONLY), "rb")
            made.remove(pipes[1][0].value)
            return pi.hProcess, pi.hThread, out, err
        finally:
            for h in made:
                k.CloseHandle(h)


class _Proc:
    """격리 실행한 프로세스(Popen과 같은 쓰임새만)."""

    def __init__(self, hp, ht, out, err):
        import ctypes
        from ctypes import wintypes as W

        self.k = ctypes.WinDLL("kernel32")
        self.k.WaitForSingleObject.argtypes = [W.HANDLE, W.DWORD]
        self.k.GetExitCodeProcess.argtypes = [W.HANDLE, ctypes.POINTER(W.DWORD)]
        self.k.TerminateProcess.argtypes = [W.HANDLE, W.UINT]
        self.k.ResumeThread.argtypes = [W.HANDLE]
        self.k.CloseHandle.argtypes = [W.HANDLE]
        self._W = W
        self.hp, self.ht, self.stdout, self.stderr = hp, ht, out, err
        self.returncode = None

    def resume(self) -> None:
        if self.k.ResumeThread(self.ht) == 0xFFFFFFFF:
            raise OSError("프로세스를 시작하지 못했습니다")

    def poll(self):
        if self.returncode is None and self.k.WaitForSingleObject(self.hp, 0) == 0:
            import ctypes

            code = self._W.DWORD()
            self.k.GetExitCodeProcess(self.hp, ctypes.byref(code))
            self.returncode = int(code.value)
        return self.returncode

    def wait(self, timeout=None):
        self.k.WaitForSingleObject(self.hp, 0xFFFFFFFF if timeout is None else int(timeout * 1000))
        if self.poll() is None:
            raise subprocess.TimeoutExpired("python", timeout)
        return self.returncode

    def kill(self) -> None:
        if self.poll() is None:
            self.k.TerminateProcess(self.hp, 1)

    def close(self) -> None:
        for h in (self.hp, self.ht):
            if h:
                self.k.CloseHandle(h)
        self.hp = self.ht = None


def _snapshot(root: Path) -> dict[str, tuple[int, float]]:
    snap: dict[str, tuple[int, float]] = {}
    try:
        for p in list(root.glob("*")) + list((root / "out").glob("**/*")):
            if p.is_file() and not p.name.startswith("_run"):
                st = p.stat()
                snap[str(p.relative_to(root)).replace("\\", "/")] = (st.st_size, st.st_mtime)
            if len(snap) > 400:
                break
    except OSError:
        pass
    return snap


class PythonRunner:
    def __init__(self, workdir: Path, memory_mb: int = MEMORY_LIMIT_MB, restrict: bool = True):
        self.workdir = Path(workdir)
        self.memory_mb = memory_mb
        self.restrict = restrict  # False는 시험용(Job 없이 실행). 앱은 항상 True
        self._n = 0
        self._cancel = threading.Event()
        self._proc: subprocess.Popen | None = None

    def cancel(self) -> None:
        self._cancel.set()

    def resume(self) -> None:
        """중지를 풀어 다음 실행을 허락한다(새 요청이 시작될 때)."""
        self._cancel.clear()

    def run(self, code: str, timeout: float = DEFAULT_TIMEOUT) -> PyResult:
        """AI가 쓴 코드를 격리해 실행한다(run_python 도구가 쓰는 유일한 길)."""
        return self._execute(code, timeout, _BOOT, ALLOWED_PACKAGES, ())

    def run_internal(self, script_text: str, job: dict, extra_packages: tuple[str, ...], timeout: float = DEFAULT_TIMEOUT) -> PyResult:
        """**내부 전용**: register_internal_script로 등록된 고정 스크립트만 같은 격리(AppContainer·Job·상한)에서 돌린다.
        extra_packages(예: pypdfium2)는 허용 패키지에 더해지고 ctypes 가져오기 차단이 풀린다. job(JSON)은 스크립트가 sys.argv[1] 파일로 읽는다.
        이 메서드는 AI 도구(run_python)에 연결돼 있지 않다."""
        import hashlib
        import json

        if hashlib.sha256(script_text.encode("utf-8")).hexdigest() not in _INTERNAL_SCRIPTS:
            return PyResult(False, None, error="등록되지 않은 스크립트는 내부 실행 길로 돌릴 수 없습니다")
        self.workdir.mkdir(parents=True, exist_ok=True)
        jf = self.workdir / ("_run_job%d.json" % (self._n + 1))
        jf.write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
        try:
            return self._execute(script_text, timeout, _BOOT_INTERNAL, ALLOWED_PACKAGES + tuple(extra_packages), (jf.name,))
        finally:
            try:
                jf.unlink()
            except OSError:
                pass

    @staticmethod
    def _loader_failed(r: PyResult) -> bool:
        """파이썬이 시작도 못 하고 로더 오류로 끝났는가(DLL 없음·접근 거부·초기화 실패 종료 코드, 출력 없음)."""
        return (r.exit_code is not None and (r.exit_code & 0xFFFFFFFF) in LOADER_EXIT_CODES and not r.stdout
                and not r.timed_out and not r.cancelled and not r.error)

    def _execute(self, code: str, timeout: float, boot: str, packages: tuple[str, ...], argv_extra: tuple[str, ...]) -> PyResult:
        r = self._execute_once(code, timeout, boot, packages, argv_extra, False)
        if not self.restrict or not self._loader_failed(r):
            return r
        # 권한 기록이 실제와 맞지 않은 경우(폴더가 다시 만들어짐 등): 기록을 무시하고 권한을 다시 준 뒤 한 번만 다시 실행한다
        r = self._execute_once(code, timeout, boot, packages, argv_extra, True)
        if self._loader_failed(r):
            r.error = ("격리 실행에 필요한 권한이 맞지 않습니다. 권한을 다시 주고 한 번 더 시도했지만 파이썬이 시작되지 않았습니다"
                       "(종료 코드 0x%08X). 앱을 다시 켜 보고, 같으면 앱 폴더가 옮겨졌거나 보안 프로그램이 막고 있는지 확인해야 합니다."
                       % (r.exit_code & 0xFFFFFFFF))
        return r

    def _execute_once(self, code: str, timeout: float, boot: str, packages: tuple[str, ...], argv_extra: tuple[str, ...],
                      force_grant: bool) -> PyResult:
        timeout = max(1.0, min(float(timeout or DEFAULT_TIMEOUT), MAX_TIMEOUT))
        self.workdir.mkdir(parents=True, exist_ok=True)
        (self.workdir / "out").mkdir(exist_ok=True)
        tmp = self.workdir / "_tmp"
        tmp.mkdir(exist_ok=True)
        self._n += 1
        script = self.workdir / ("_run%d.py" % self._n)
        script.write_text(code, encoding="utf-8")
        before = _snapshot(self.workdir)
        env = {"SYSTEMROOT": os.environ.get("SYSTEMROOT", r"C:\Windows"), "TEMP": str(tmp), "TMP": str(tmp),
               "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONNOUSERSITE": "1"}
        cmd = [interpreter(), "-I", "-X", "utf8", "-c", boot, str(script), ";".join(package_dirs(packages)), ",".join(packages), *argv_extra]
        job = None
        t0 = time.time()
        if self._cancel.is_set():  # 시작 전에 중지됐으면 돌리지 않는다
            return PyResult(False, None, cancelled=True, error="사용자가 중지해 실행하지 않았습니다")
        if not self.restrict:
            try:
                with _quiet_loader_errors():
                    proc = subprocess.Popen(cmd, cwd=str(self.workdir), env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                            stderr=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW)
            except Exception as e:  # noqa: BLE001
                return PyResult(False, None, error="실행기를 시작하지 못했습니다: %s: %s" % (type(e).__name__, e))
        else:
            proc = None
            try:
                job = _Job(self.memory_mb)
                env = {**env, "USERPROFILE": os.environ.get("USERPROFILE", ""), "LOCALAPPDATA": os.environ.get("LOCALAPPDATA", "")}
                _Sandbox.ensure_access([(str(Path(interpreter()).parent), "RX")] + [(d, "RX") for d in package_dirs(packages)],
                                       ACL_RECORD, fresh=[str(self.workdir)], deep=_package_folders(packages), force=force_grant)
                proc = _Proc(*_Sandbox.spawn(cmd, str(self.workdir), env))
                job.assign(int(proc.hp))
                proc.resume()
            except Exception as e:  # noqa: BLE001 - 격리를 못 걸면 실행하지 않는다(안전 우선)
                if proc is not None:
                    proc.kill()
                    proc.close()
                if job:
                    job.close()
                return PyResult(False, None, error="실행기 격리를 적용하지 못해 실행하지 않았습니다: %s" % e)
        self._proc = proc
        bufs: dict[str, bytearray] = {"out": bytearray(), "err": bytearray()}
        over = {"out": False, "err": False}

        def pump(stream, key):
            while True:
                chunk = stream.read(8192)
                if not chunk:
                    return
                if len(bufs[key]) < CAPTURE_BYTES:
                    bufs[key].extend(chunk[:CAPTURE_BYTES - len(bufs[key])])
                else:
                    over[key] = True

        threads = [threading.Thread(target=pump, args=(proc.stdout, "out"), daemon=True),
                   threading.Thread(target=pump, args=(proc.stderr, "err"), daemon=True)]
        for t in threads:
            t.start()
        timed_out = cancelled = False
        deadline = t0 + timeout
        while proc.poll() is None:
            if self._cancel.is_set():
                cancelled = True
                break
            if time.time() > deadline:
                timed_out = True
                break
            time.sleep(0.03)
        if timed_out or cancelled:
            if job:
                job.kill()
            proc.kill()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
        for t in threads:
            t.join(timeout=2)
        if job:
            job.close()
        code_ = proc.poll() if isinstance(proc, _Proc) else proc.returncode
        if isinstance(proc, _Proc):
            proc.close()
        self._proc = None
        out = bytes(bufs["out"]).decode("utf-8", "replace")
        err = bytes(bufs["err"]).decode("utf-8", "replace")
        full_out, full_err = out, err
        truncated = over["out"] or len(out) > MAX_STDOUT
        if len(out) > MAX_STDOUT:
            out = out[:MAX_STDOUT] + "\n…(출력이 길어 잘림: 많은 값은 print 대신 out/ 파일에 저장하세요)"
        elif over["out"]:
            out += "\n…(출력이 너무 길어 잘림)"
        if len(err) > MAX_STDERR:
            err = "…" + err[-MAX_STDERR:]
        after = _snapshot(self.workdir)
        new = [{"path": k, "size": v[0]} for k, v in sorted(after.items()) if before.get(k) != v][:30]
        return PyResult(ok=(code_ == 0 and not timed_out and not cancelled), exit_code=code_, stdout=out, stderr=err,
                        timed_out=timed_out, cancelled=cancelled, truncated=truncated, seconds=round(time.time() - t0, 2),
                        new_files=new, full_stdout=full_out, full_stderr=full_err)

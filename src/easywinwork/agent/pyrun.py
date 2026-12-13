"""제한 실행기: AI가 쓴 파이썬 코드를 첨부 작업 폴더에서 실행한다(doc/specs/attachments.md 4장).

AI는 CLI의 Bash가 아니라 이 실행기(`run_python` 도구)로만 코드를 돌린다. 프롬프트가 아니라 **OS와 코드가 강제**하는 제한:
- 별도 프로세스 + Windows **Job Object**: 자식 프로세스 만들기 금지(ActiveProcessLimit=1), 메모리 상한, 닫으면 전부 종료,
  UI 제한(다른 프로그램 창의 USER 핸들 사용 금지 → 대상 창에 메시지를 보내 저장·삭제를 누를 수 없음, 클립보드·시스템 설정 차단)
- 환경변수 최소화(API 키·토큰 없음), 작업 폴더(cwd)는 이 대화의 첨부 복사본 + out/
- 시간 제한과 중지(취소) 지원, 출력 길이 상한
- **속도 방해물**(경계가 아님): 네트워크·ctypes·subprocess 등 가져오기 차단, 허용 목록 밖의 설치 패키지(PySide6, keyring 등) 차단,
  os.system 등 차단. 우회할 수 있으므로 진짜 경계는 Job Object다.
- 남는 위험(허용하기로 한 것): 코드가 이 PC의 다른 파일을 읽고 그 내용을 출력으로 돌려줄 수 있다.
  실제 업무 프로그램에 연결하기 전에 모듈을 뺀 전용 파이썬과 읽기 범위 제한을 더하는 것이 남은 일(PLAN 첨부 개편 0c).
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
            if f is not None and f.f_globals.get("__name__", "").partition(".")[0] in allow:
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


def interpreter() -> str:
    """코드를 돌릴 파이썬. 가상환경의 python.exe는 기본 파이썬을 자식으로 띄우는 중계기라(자식 금지와 충돌) 기본 파이썬을 쓴다."""
    exe = Path(getattr(sys, "_base_executable", None) or sys.executable)
    if exe.name.lower() == "pythonw.exe" and exe.with_name("python.exe").exists():
        exe = exe.with_name("python.exe")
    return str(exe)


def package_dirs() -> list[str]:
    """허용 패키지가 들어 있는 폴더(가상환경 site-packages 등)."""
    import importlib.util

    out: list[str] = []
    for name in ALLOWED_PACKAGES:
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

    def run(self, code: str, timeout: float = DEFAULT_TIMEOUT) -> PyResult:
        timeout = max(1.0, min(float(timeout or DEFAULT_TIMEOUT), MAX_TIMEOUT))
        self._cancel.clear()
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
        cmd = [interpreter(), "-I", "-X", "utf8", "-c", _BOOT, str(script), ";".join(package_dirs()), ",".join(ALLOWED_PACKAGES)]
        flags = subprocess.CREATE_NO_WINDOW | (0x4 if self.restrict else 0)  # CREATE_SUSPENDED
        job = None
        t0 = time.time()
        try:
            if self.restrict:
                job = _Job(self.memory_mb)
            proc = subprocess.Popen(cmd, cwd=str(self.workdir), env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, creationflags=flags)
        except Exception as e:  # noqa: BLE001
            if job:
                job.close()
            return PyResult(False, None, error="실행기를 시작하지 못했습니다: %s: %s" % (type(e).__name__, e))
        self._proc = proc
        try:
            if job:
                h = int(proc._handle)  # noqa: SLF001
                job.assign(h)
                _resume(h)
        except Exception as e:  # noqa: BLE001 - 제한을 못 걸면 실행하지 않는다(안전 우선)
            proc.kill()
            proc.wait()
            if job:
                job.close()
            return PyResult(False, None, error="실행기 제한을 적용하지 못해 실행하지 않았습니다: %s" % e)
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
        self._proc = None
        out = bytes(bufs["out"]).decode("utf-8", "replace")
        err = bytes(bufs["err"]).decode("utf-8", "replace")
        truncated = over["out"] or len(out) > MAX_STDOUT
        if len(out) > MAX_STDOUT:
            out = out[:MAX_STDOUT] + "\n…(출력이 길어 잘림: 많은 값은 print 대신 out/ 파일에 저장하세요)"
        elif over["out"]:
            out += "\n…(출력이 너무 길어 잘림)"
        if len(err) > MAX_STDERR:
            err = "…" + err[-MAX_STDERR:]
        after = _snapshot(self.workdir)
        new = [{"path": k, "size": v[0]} for k, v in sorted(after.items()) if before.get(k) != v][:30]
        code_ = proc.returncode
        return PyResult(ok=(code_ == 0 and not timed_out and not cancelled), exit_code=code_, stdout=out, stderr=err,
                        timed_out=timed_out, cancelled=cancelled, truncated=truncated, seconds=round(time.time() - t0, 2),
                        new_files=new)

"""제한 실행기(agent/pyrun.py) 시험: 실행·시간 제한·취소·출력 상한·환경·가져오기 차단, 그리고 Job Object가 실제로
(우회 가능한 속도 방해물 없이) 자식 프로세스 만들기와 다른 프로그램 창으로의 메시지를 막는지."""
from __future__ import annotations

import ctypes
import subprocess
import sys
import threading
import time
from ctypes import wintypes

import pytest

import sys as _s, pathlib as _p
_s.path.insert(0, str(_p.Path(__file__).parent))
from easywinwork.agent import pyrun
from easywinwork.agent.pyrun import PythonRunner

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows 전용")


@pytest.fixture
def runner(tmp_path):
    return PythonRunner(tmp_path / "work")


def test_basic_run_and_files(runner):
    r = runner.run("print('안녕', 1 + 2)\nopen('out/a.txt', 'w', encoding='utf-8').write('값')\n")
    assert r.ok and r.exit_code == 0 and r.stdout.strip() == "안녕 3"
    assert [f["path"] for f in r.new_files] == ["out/a.txt"]
    assert (runner.workdir / "out" / "a.txt").read_text(encoding="utf-8") == "값"


def test_error_goes_to_stderr(runner):
    r = runner.run("raise ValueError('boom')")
    assert not r.ok and r.exit_code != 0 and "ValueError: boom" in r.stderr


def test_cwd_is_workdir_and_env_has_no_secrets(runner, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-secret-123")
    monkeypatch.setenv("MY_TOKEN", "tok")
    r = runner.run("import os\nprint(os.getcwd())\nprint(os.environ.get('ANTHROPIC_API_KEY'), os.environ.get('MY_TOKEN'))\n"
                   "print(sorted(k for k in os.environ if k.upper() not in ('SYSTEMROOT','TEMP','TMP')))")
    lines = r.stdout.splitlines()
    assert lines[0].lower().endswith("work")
    assert lines[1] == "None None"
    assert "ANTHROPIC_API_KEY" not in lines[2] and "MY_TOKEN" not in lines[2]


def test_allowed_libraries_work(runner):
    r = runner.run("import openpyxl, pypdf, zipfile, csv, json, re, datetime\nprint(openpyxl.__version__ is not None)")
    assert r.ok, r.stderr
    assert r.stdout.strip() == "True"


@pytest.mark.parametrize("mod", ["socket", "ctypes", "subprocess", "urllib.request", "ssl", "asyncio", "multiprocessing"])
def test_blocked_modules(runner, mod):
    r = runner.run("import %s" % mod)
    assert not r.ok and "ImportError" in r.stderr and "쓸 수 없습니다" in r.stderr


def test_blocked_installed_packages(runner):
    for pkg in ("PySide6", "keyring", "claude_agent_sdk", "easywinwork"):
        r = runner.run("import %s" % pkg)
        assert not r.ok, pkg
        assert "ImportError" in r.stderr or "ModuleNotFoundError" in r.stderr, (pkg, r.stderr)


def test_os_system_blocked(runner):
    r = runner.run("import os\nos.system('echo hi')")
    assert not r.ok and "PermissionError" in r.stderr


def test_timeout_kills(runner):
    t0 = time.time()
    r = runner.run("while True:\n    pass\n", timeout=2)
    assert r.timed_out and not r.ok and time.time() - t0 < 8


def test_cancel(runner):
    threading.Timer(0.8, runner.cancel).start()
    t0 = time.time()
    r = runner.run("import time\ntime.sleep(30)\n", timeout=60)
    assert r.cancelled and time.time() - t0 < 8


def test_output_cap_and_no_deadlock(runner):
    r = runner.run("print('가' * 30000)\nimport sys\nsys.stderr.write('나' * 5_000_000)\n")
    assert r.truncated and len(r.stdout) < pyrun.MAX_STDOUT + 200
    assert len(r.stderr) <= pyrun.MAX_STDERR + 5


def test_memory_limit(tmp_path):
    r = PythonRunner(tmp_path / "w", memory_mb=200).run("x = bytearray(900 * 1024 * 1024)\nprint('allocated')\n")
    assert not r.ok and "allocated" not in r.stdout


# --- Job Object 자체의 효과: 속도 방해물(부트스트랩) 없이 날것의 파이썬을 Job에 넣어 확인한다 -------------------------

def _run_in_job(code: str, timeout: float = 20.0) -> subprocess.CompletedProcess:
    job = pyrun._Job(512)
    p = subprocess.Popen([pyrun.interpreter(), "-I", "-c", code], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         creationflags=subprocess.CREATE_NO_WINDOW | 0x4)
    try:
        h = int(p._handle)  # noqa: SLF001
        job.assign(h)
        pyrun._resume(h)
        out, err = p.communicate(timeout=timeout)
    finally:
        job.kill()
        job.close()
    return subprocess.CompletedProcess(p.args, p.returncode, out.decode("utf-8", "replace"), err.decode("utf-8", "replace"))


def test_job_blocks_child_process():
    r = _run_in_job("import subprocess\ntry:\n    subprocess.run(['cmd', '/c', 'echo HELLO'], check=True, capture_output=True)\n"
                    "    print('spawned')\nexcept Exception as e:\n    print('blocked', type(e).__name__)\n")
    assert "blocked" in r.stdout and "spawned" not in r.stdout, r


WM_USER = 0x400
LRESULT = ctypes.c_ssize_t


class _Win:
    """메시지를 받으면 세어 주는 숨은 창(시험 프로세스 안, 다른 프로그램을 흉내)."""

    def __init__(self):
        self.count = 0
        self.hwnd = 0
        ready = threading.Event()
        self._stop = False
        self.th = threading.Thread(target=self._loop, args=(ready,), daemon=True)
        self.th.start()
        assert ready.wait(10)

    def _loop(self, ready):
        u = ctypes.WinDLL("user32", use_last_error=True)
        k = ctypes.WinDLL("kernel32")
        WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

        def proc(h, m, w, l):
            if m == WM_USER:
                self.count += 1
                return 1234
            return u.DefWindowProcW(h, m, w, l)

        self._proc = WNDPROC(proc)
        u.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        u.DefWindowProcW.restype = LRESULT

        class WNDCLASS(ctypes.Structure):
            _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                        ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HANDLE),
                        ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HANDLE), ("lpszMenuName", wintypes.LPCWSTR),
                        ("lpszClassName", wintypes.LPCWSTR)]

        k.GetModuleHandleW.restype = wintypes.HINSTANCE
        wc = WNDCLASS()
        wc.lpfnWndProc = self._proc
        wc.hInstance = k.GetModuleHandleW(None)
        wc.lpszClassName = "EwwPyrunTestWin"
        u.RegisterClassW(ctypes.byref(wc))
        u.CreateWindowExW.restype = wintypes.HWND
        u.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int,
                                      ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HMENU,
                                      wintypes.HINSTANCE, wintypes.LPVOID]
        self.hwnd = u.CreateWindowExW(0, "EwwPyrunTestWin", "eww-test", 0, 0, 0, 10, 10, None, None, wc.hInstance, None)
        ready.set()
        msg = wintypes.MSG()
        while not self._stop:
            if u.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                u.DispatchMessageW(ctypes.byref(msg))
            else:
                time.sleep(0.01)

    def close(self):
        self._stop = True


_SEND = ("import ctypes\nu = ctypes.WinDLL('user32', use_last_error=True)\n"
         "u.SendMessageTimeoutW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t, ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p]\n"
         "res = ctypes.c_size_t(0)\n"
         "ok = u.SendMessageTimeoutW(%d, 0x400, 0, 0, 2, 2000, ctypes.byref(res))\n"
         "u.PostMessageW(ctypes.c_void_p(%d), 0x400, 0, 0)\n"
         "print('result', ok, res.value, ctypes.get_last_error())\n")


def test_job_blocks_messages_to_other_windows():
    w = _Win()
    try:
        # 양성 대조: Job 없이는 메시지가 전달된다(시험이 의미 있는지 확인)
        p = subprocess.run([pyrun.interpreter(), "-I", "-c", _SEND % (w.hwnd, w.hwnd)], capture_output=True, text=True, timeout=20)
        time.sleep(0.3)
        assert w.count >= 1, (p.stdout, p.stderr)
        base = w.count
        # Job(UI 제한) 안에서는 전달되지 않는다
        r = _run_in_job(_SEND % (w.hwnd, w.hwnd))
        time.sleep(0.3)
        assert w.count == base, (r.stdout, r.stderr, w.count)
    finally:
        w.close()


def test_pypdf_works_inside_runner_but_user_code_still_cannot_spawn(runner):
    """pypdf는 내부에서 subprocess를 가져간다: 껍데기로 대신해 읽기는 되고, 사용자 코드에서 쓰려 하면 거부된다."""
    from test_attachments import _pdf

    runner.workdir.mkdir(parents=True, exist_ok=True)
    (runner.workdir / "att1.pdf").write_bytes(_pdf("HELLO PDF"))
    r = runner.run("import pypdf\nprint(pypdf.PdfReader('att1.pdf').pages[0].extract_text().strip())")
    assert r.ok and "HELLO PDF" in r.stdout, r.stderr
    r = runner.run("import pypdf\npypdf.PdfReader('att1.pdf')\nimport subprocess\ntry:\n    subprocess.run(['cmd'])\nexcept PermissionError as e:\n    print('거부', e)")
    assert r.ok and "거부" in r.stdout
    r = runner.run("import subprocess")  # pypdf를 먼저 부르지 않으면 가져오기부터 막힌다
    assert not r.ok and "쓸 수 없습니다" in r.stderr
    r = runner.run("import pypdf, msvcrt")  # 껍데기는 허용 패키지가 직접 가져갈 때만: 사용자 코드의 다른 위험 모듈은 그대로 막힘
    assert not r.ok and "msvcrt" in r.stderr

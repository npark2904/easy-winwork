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


def _escape(code: str) -> str:
    """가져오기 차단을 코드가 스스로 푼 뒤 실행한다(차단은 속도 방해물일 뿐이라 경계가 아님을 전제로 시험)."""
    return 'import sys\nsys.meta_path[:] = [f for f in sys.meta_path if type(f).__name__ != "_Block"]\n' + code


def test_sandbox_blocks_network_even_when_import_block_is_removed(runner):
    import socket

    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    srv.settimeout(8)
    port = srv.getsockname()[1]
    got = []

    def accept():
        try:
            c, _ = srv.accept()
            got.append(c.recv(10))
        except OSError:
            pass

    t = threading.Thread(target=accept, daemon=True)
    t.start()
    r = runner.run(_escape('import socket\ntry:\n    socket.create_connection(("127.0.0.1", %d), timeout=3).sendall(b"leak")\n'
                           '    print("SENT")\nexcept OSError as e:\n    print("BLOCKED", type(e).__name__)\n' % port))
    t.join(10)
    srv.close()
    assert "BLOCKED" in r.stdout and got == [], (r.stdout, r.stderr, got)


def test_sandbox_blocks_window_messages_and_outside_writes(runner, tmp_path):
    outside = tmp_path.parent / ("_sandbox_probe_%d.txt" % time.time_ns())
    r = runner.run(_escape(
        'import ctypes\nu = ctypes.WinDLL("user32", use_last_error=True)\n'
        'print("POST", u.PostMessageW(u.FindWindowW("Shell_TrayWnd", None), 0x100, 0, 0))\n'
        'try:\n    open(r"%s", "w").write("x")\n    print("WROTE")\nexcept OSError:\n    print("NOWRITE")\n'
        'open("out/inside.txt", "w").write("ok")\n' % outside))
    assert r.ok, r.stderr
    assert "POST 0" in r.stdout and "NOWRITE" in r.stdout and not outside.exists()
    assert any(f["path"] == "out/inside.txt" for f in r.new_files)


def test_stop_before_start_is_kept_until_resume(runner):
    runner.cancel()
    r = runner.run("print('ran')")
    assert not r.ok and r.cancelled and "ran" not in r.stdout
    runner.resume()
    assert runner.run("print('ran')").stdout.strip() == "ran"


def test_sandbox_reads_files_that_existed_before_first_run(tmp_path):
    """권한을 더하기 전에 있던 첨부(그리고 임시 폴더 바로 아래 작업 폴더)도 읽는다. 부모 폴더에는 권한을 주지 않는다."""
    import tempfile

    from pathlib import Path

    wd = Path(tempfile.mkdtemp(prefix="eww-pyrun-pre-"))
    try:
        (wd / "att1.txt").write_text("hello", encoding="utf-8")
        r = PythonRunner(wd).run("print(open('att1.txt').read())", 60)
        assert r.ok and r.stdout.strip() == "hello", (r.stderr, r.error)
    finally:
        import shutil

        shutil.rmtree(wd, ignore_errors=True)


# --- 권한 기록이 실제와 어긋날 때(릴리즈 폴더를 같은 경로에 다시 만들면 격리 SID 권한이 사라지는데 기록은 남음) -------------------

def _has_sid(path) -> bool:
    out = subprocess.run(["icacls", str(path)], capture_output=True).stdout
    return pyrun._Sandbox.sid()[1].encode("ascii") in out


def _grants(monkeypatch) -> list:
    """icacls /grant 호출만 센다(실제로도 실행한다)."""
    calls: list = []
    real = subprocess.run

    def spy(cmd, *a, **k):
        if isinstance(cmd, list) and cmd[:1] == ["icacls"] and "/grant" in cmd:
            calls.append(cmd)
        return real(cmd, *a, **k)

    monkeypatch.setattr(pyrun.subprocess, "run", spy)
    return calls


def test_ensure_access_regrants_when_folder_recreated_and_record_remains(tmp_path, monkeypatch):
    rec = tmp_path / "acl.json"
    d = tmp_path / "python"
    d.mkdir()
    (d / "a.dll").write_text("x")
    pyrun._Sandbox.ensure_access([(str(d), "RX")], rec)
    assert _has_sid(d) and _has_sid(d / "a.dll")
    import shutil
    shutil.rmtree(d)  # 같은 경로에 다시 만든다(기록 파일은 그대로)
    d.mkdir()
    (d / "a.dll").write_text("y")
    assert not _has_sid(d) and not _has_sid(d / "a.dll")
    monkeypatch.setattr(pyrun._Sandbox, "_verified", set())  # 새 프로세스처럼
    pyrun._Sandbox.ensure_access([(str(d), "RX")], rec)
    assert _has_sid(d) and _has_sid(d / "a.dll")


def test_ensure_access_regrants_when_record_says_granted_but_permission_is_missing(tmp_path, monkeypatch):
    rec = tmp_path / "acl.json"
    d = tmp_path / "python"
    d.mkdir()
    pyrun._Sandbox.ensure_access([(str(d), "RX")], rec)
    sid = pyrun._Sandbox.sid()[1]
    subprocess.run(["icacls", str(d), "/remove", "*" + sid, "/Q"], capture_output=True, check=True)
    assert not _has_sid(d)
    monkeypatch.setattr(pyrun._Sandbox, "_verified", set())
    calls = _grants(monkeypatch)
    pyrun._Sandbox.ensure_access([(str(d), "RX")], rec)
    assert len(calls) == 1 and _has_sid(d)
    # 권한이 있고 이 프로세스에서 이미 확인했으면 다시 주지도, 다시 확인하지도 않는다
    calls.clear()
    pyrun._Sandbox.ensure_access([(str(d), "RX")], rec)
    assert calls == []


def test_ensure_access_record_key_has_birth_time_and_old_format_is_ignored(tmp_path, monkeypatch):
    import json
    import os

    rec = tmp_path / "acl.json"
    d = tmp_path / "python"
    d.mkdir()
    deep = tmp_path / "pkg"
    deep.mkdir()
    sid = pyrun._Sandbox.sid()[1]
    # 옛 형식 키(생성 시각 없음)는 믿지 않고 다시 준 뒤 새 형식으로 바꿔 적는다
    rec.write_text(json.dumps({"%s|RX|%s" % (sid, os.path.realpath(str(d)).casefold()): True}), encoding="utf-8")
    monkeypatch.setattr(pyrun._Sandbox, "_verified", set())
    calls = _grants(monkeypatch)
    pyrun._Sandbox.ensure_access([(str(d), "RX")], rec, deep=[str(deep)])
    assert len(calls) == 2 and _has_sid(d)
    keys = list(json.loads(rec.read_text(encoding="utf-8")))
    assert len(keys) == 2 and all(len(k.split("|", 3)) == 4 and k.split("|", 3)[2].isdigit() for k in keys), keys
    # 생성 시각이 달라지면(폴더가 다시 만들어짐) paths·deep 모두 다시 주고, 같은 폴더의 옛 키는 남기지 않는다
    monkeypatch.setattr(pyrun, "_birth_ns", lambda p: 12345)
    calls.clear()
    pyrun._Sandbox.ensure_access([(str(d), "RX")], rec, deep=[str(deep)])
    assert len(calls) == 2
    keys = list(json.loads(rec.read_text(encoding="utf-8")))
    assert len(keys) == 2 and all("|12345|" in k for k in keys), keys
    # 같은 생성 시각이면 deep은 기록만 보고 건너뛴다
    calls.clear()
    pyrun._Sandbox.ensure_access([(str(d), "RX")], rec, deep=[str(deep)])
    assert calls == []


def test_runner_retries_once_with_forced_grant_on_loader_error_then_gives_readable_error(tmp_path, monkeypatch):
    runner = PythonRunner(tmp_path / "w")
    seen: list = []
    codes = iter([0xC0000135, 0xC0000135])

    def fake_once(self, code, timeout, boot, packages, argv_extra, force_grant):
        seen.append(force_grant)
        return pyrun.PyResult(False, next(codes))

    monkeypatch.setattr(PythonRunner, "_execute_once", fake_once)
    r = runner.run("print(1)")
    assert seen == [False, True]  # 두 번째는 기록을 무시한다
    assert not r.ok and "격리 실행에 필요한 권한이 맞지 않습니다" in r.error and "0xC0000135" in r.error
    # 첫 번째만 로더 오류이고 다시 하니 되면 그 결과를 그대로 돌려준다
    seen.clear()
    codes2 = iter([0xC0000022, 0])
    def fake_once2(self, code, timeout, boot, packages, argv_extra, force_grant):
        seen.append(force_grant)
        c = next(codes2)
        return pyrun.PyResult(c == 0, c, stdout="ok" if c == 0 else "")

    monkeypatch.setattr(PythonRunner, "_execute_once", fake_once2)
    r = runner.run("print(1)")
    assert seen == [False, True] and r.ok and not r.error
    # 일반 실패(코드 오류 등)는 다시 시도하지 않는다
    seen.clear()
    codes3 = iter([1])
    monkeypatch.setattr(PythonRunner, "_execute_once",
                        lambda self, code, timeout, boot, packages, argv_extra, force_grant: (seen.append(force_grant), pyrun.PyResult(False, next(codes3), stderr="E"))[1])
    r = runner.run("raise SystemExit(1)")
    assert seen == [False] and r.exit_code == 1 and not r.error


def _mini_python(dst):
    """내장 파이썬(릴리즈 또는 검사기용)의 최상위 파일만 복사한 작은 인터프리터 폴더(표준 라이브러리는 python312.zip). 없으면 시험을 건너뛴다."""
    import shutil
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    for src in (root / "release" / "EasyWinWork" / "app" / "python", root / "doc" / "EasyWinProbe" / "python"):
        if (src / "python.exe").exists() and (src / "python312.zip").exists():
            dst.mkdir(parents=True)
            for f in src.iterdir():
                if f.is_file() and f.name != "python312._pth":
                    shutil.copy2(f, dst / f.name)
            (dst / "python312._pth").write_text("python312.zip\n", encoding="utf-8")
            return dst / "python.exe"
    pytest.skip("내장 파이썬 폴더가 없다")


def _use_mini(monkeypatch, tmp_path):
    exe = _mini_python(tmp_path / "app" / "python")
    monkeypatch.setattr(pyrun, "interpreter", lambda: str(exe))
    monkeypatch.setattr(pyrun, "ACL_RECORD", tmp_path / "app" / "data" / "sandbox_acl.json")
    monkeypatch.setattr(pyrun._Sandbox, "_verified", set())
    return exe


def test_real_run_works_when_record_is_stale_old_format(tmp_path, monkeypatch):
    """실제 재현: 새로 만든 파이썬 폴더(격리 SID 권한 없음) + "줬다"고 적힌 옛 기록 → 고친 코드는 권한을 다시 주고 성공한다."""
    import json
    import os

    exe = _use_mini(monkeypatch, tmp_path)
    sid = pyrun._Sandbox.sid()[1]
    pyrun.ACL_RECORD.parent.mkdir(parents=True)
    pyrun.ACL_RECORD.write_text(json.dumps({"%s|RX|%s" % (sid, os.path.realpath(str(exe.parent)).casefold()): True}), encoding="utf-8")
    assert not _has_sid(exe.parent)
    r = PythonRunner(tmp_path / "work").run("print('hello', 1 + 2)", 90)
    assert r.ok and r.stdout.strip() == "hello 3", (r.exit_code, r.stderr, r.error)
    assert _has_sid(exe.parent / "python312.dll")


def test_real_run_retries_after_loader_error_without_popup(tmp_path, monkeypatch):
    """첫 시도에서 권한이 실제로 없어 로더 오류로 끝나도(오류 창 없이 종료 코드로) 권한을 다시 주고 한 번 더 시도해 성공한다."""
    exe = _use_mini(monkeypatch, tmp_path)
    real_ensure = pyrun._Sandbox.ensure_access
    calls: list = []

    def flaky(paths, record, fresh=(), deep=(), force=False):
        calls.append(force)
        if not force:
            # 기록이 맞다고 믿고 아무것도 주지 않는 옛 동작을 흉내 낸다(파이썬 폴더에만 권한 없음, 작업 폴더는 준다)
            return real_ensure([], record, fresh=fresh)
        return real_ensure(paths, record, fresh=fresh, deep=deep, force=True)

    monkeypatch.setattr(pyrun._Sandbox, "ensure_access", staticmethod(flaky))
    r = PythonRunner(tmp_path / "work").run("print('again', 6 * 7)", 90)
    assert calls == [False, True]
    assert r.ok and r.stdout.strip() == "again 42", (r.exit_code, r.stderr, r.error)
    assert _has_sid(exe.parent / "python312.dll")


def test_real_run_reports_readable_error_when_loader_error_persists(tmp_path, monkeypatch):
    _use_mini(monkeypatch, tmp_path)
    real_ensure = pyrun._Sandbox.ensure_access
    monkeypatch.setattr(pyrun._Sandbox, "ensure_access",
                        staticmethod(lambda paths, record, fresh=(), deep=(), force=False: real_ensure([], record, fresh=fresh)))
    t0 = time.time()
    r = PythonRunner(tmp_path / "work").run("print('x')", 90)
    assert not r.ok and "격리 실행에 필요한 권한이 맞지 않습니다" in r.error and r.stdout == ""
    assert time.time() - t0 < 30  # 오류 창에서 멈추지 않고 종료 코드로 끝난다

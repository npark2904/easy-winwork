"""워커 클라이언트와 실행기(일반 권한 / 관리자 권한 / 32bit)."""
from __future__ import annotations

import ctypes
import json
import threading
import os
import secrets
import subprocess
import sys
import tempfile
import time
from ctypes import wintypes as wt
from multiprocessing.connection import Client
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
VENV32_PY = ROOT / ".venv32" / "Scripts" / "python.exe"
EMBED32_PY = ROOT / "python32" / "python.exe"  # 배포 zip의 32bit 워커용 Python(선택)
LOG_DIR = ROOT / "data" / "logs"


class WorkerError(RuntimeError):
    def __init__(self, err: dict):
        super().__init__(err.get("message", str(err)))
        self.code = err.get("code")


class WorkerClient:
    def __init__(self, address: str, authkey: bytes, timeout=20.0, proc=None):
        self.address = address
        self.proc = proc
        end = time.time() + timeout
        last = None
        while True:
            try:
                self.conn = Client(address, family="AF_PIPE", authkey=authkey)
                break
            except (FileNotFoundError, OSError) as e:
                last = e
                if time.time() > end:
                    raise RuntimeError("워커에 연결하지 못했습니다: %s" % last) from None
                time.sleep(0.2)
        self._id = 0
        self._lock = threading.Lock()  # GUI(오버레이)와 도구 실행 스레드가 같은 연결을 쓸 수 있다
        self._authkey = authkey
        self._ctl = None  # 제어용 두 번째 연결(중지·재개). 도구 호출이 오래 걸려도 막히지 않는다
        self._ctl_lock = threading.Lock()

    def request(self, method: str, **params):
        with self._lock:
            self._id += 1
            req = {"jsonrpc": "2.0", "id": self._id, "method": method, "params": params}
            self.conn.send_bytes(json.dumps(req, ensure_ascii=False).encode("utf-8"))
            res = json.loads(self.conn.recv_bytes().decode("utf-8"))
        if "error" in res:
            raise WorkerError(res["error"])
        return res["result"]

    def control(self, method: str, **params):
        """중지·재개 같은 급한 요청. 도구 호출 중이어도 기다리지 않도록 별도 연결로 보낸다(워커는 연결마다 스레드)."""
        with self._ctl_lock:
            if self._ctl is None:
                self._ctl = Client(self.address, family="AF_PIPE", authkey=self._authkey)
            try:
                self._id += 1
                req = {"jsonrpc": "2.0", "id": self._id, "method": method, "params": params}
                self._ctl.send_bytes(json.dumps(req, ensure_ascii=False).encode("utf-8"))
                res = json.loads(self._ctl.recv_bytes().decode("utf-8"))
            except (OSError, EOFError):
                self._ctl = None
                raise
        if "error" in res:
            raise WorkerError(res["error"])
        return res["result"]

    def call_tool(self, name: str, **args) -> dict:
        return self.request("call_tool", name=name, args=args)

    def close(self, shutdown=True):
        try:
            if shutdown:
                self.request("shutdown")
        except Exception:  # noqa: BLE001
            pass
        for cn in (self.conn, self._ctl):
            try:
                if cn is not None:
                    cn.close()
            except Exception:  # noqa: BLE001
                pass
        if self.proc is not None and hasattr(self.proc, "wait"):
            try:
                self.proc.wait(5)
            except Exception:  # noqa: BLE001
                self.proc.kill()


# ---------------------------------------------------------------- 실행기
class _SEI(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("fMask", wt.ULONG), ("hwnd", wt.HWND), ("lpVerb", wt.LPCWSTR),
                ("lpFile", wt.LPCWSTR), ("lpParameters", wt.LPCWSTR), ("lpDirectory", wt.LPCWSTR),
                ("nShow", ctypes.c_int), ("hInstApp", wt.HINSTANCE), ("lpIDList", ctypes.c_void_p),
                ("lpClass", wt.LPCWSTR), ("hkeyClass", wt.HKEY), ("dwHotKey", wt.DWORD), ("hIcon", wt.HANDLE),
                ("hProcess", wt.HANDLE)]


def _runas(exe: str, params: str, cwd: str) -> int:
    """관리자 권한으로 실행(UAC 확인 창이 뜬다). 프로세스 핸들을 돌려준다."""
    sei = _SEI()
    sei.cbSize = ctypes.sizeof(sei)
    sei.fMask = 0x40  # SEE_MASK_NOCLOSEPROCESS
    sei.lpVerb = "runas"
    sei.lpFile = exe
    sei.lpParameters = params
    sei.lpDirectory = cwd
    sei.nShow = 0  # SW_HIDE
    if not ctypes.windll.shell32.ShellExecuteExW(ctypes.byref(sei)):
        raise RuntimeError("관리자 권한 실행이 취소되었거나 실패했습니다(err=%d)." % ctypes.GetLastError())
    return sei.hProcess


def python_for(mode: str) -> str:
    if mode == "x86":
        for cand in (VENV32_PY, EMBED32_PY):
            if cand.exists():
                return str(cand)
        raise RuntimeError("32bit 환경(.venv32 또는 python32)이 없습니다. 개발 PC는 scripts\\setup_x86.bat을 먼저 실행하세요.")
    return sys.executable


def launch_worker(mode="normal", app="mockapp", hotkey=True, timeout=30.0) -> WorkerClient:
    """mode: normal(일반 권한) | admin(관리자 권한, UAC) | x86(32bit Python)"""
    pipe = r"\\.\pipe\easywinwork-" + secrets.token_hex(8)
    authkey = os.urandom(32)
    fd, keyfile = tempfile.mkstemp(prefix="eww-", suffix=".key")  # 사용자 임시 폴더(본인만 접근)
    with os.fdopen(fd, "wb") as fp:
        fp.write(authkey)
    py = python_for(mode)
    args = ["-m", "easywinwork", "worker", "--pipe", pipe, "--authkey-file", keyfile, "--app", app]
    if not hotkey:
        args.append("--no-hotkey")
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    proc = None
    if mode == "admin":
        _runas(py, subprocess.list2cmdline(args), str(ROOT))
    else:
        err = open(LOG_DIR / "worker-stderr.txt", "ab")
        proc = subprocess.Popen([py, *args], cwd=str(ROOT), stdout=subprocess.DEVNULL, stderr=err,
                                creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        return WorkerClient(pipe, authkey, timeout=timeout, proc=proc)
    finally:
        if os.path.exists(keyfile):
            time.sleep(0.5)
            try:
                os.unlink(keyfile)
            except OSError:
                pass

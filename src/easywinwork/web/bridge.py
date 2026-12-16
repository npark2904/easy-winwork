"""워커 안의 브리지: Native Messaging 호스트가 접속하는 이름 있는 파이프 서버 + 확장에 명령을 보내고 답을 기다린다.

- 파이프 이름과 인증 키는 실행할 때마다 새로 만들고 `data/web/bridge.json`에 적는다(호스트가 읽어서 접속).
  이 파일은 사용자 폴더 안이라 같은 사용자만 읽는다. 키는 로그·화면에 남기지 않는다.
- 호스트는 브라우저가 띄우므로 워커보다 먼저 떠 있을 수 있다 → 호스트는 브리지가 생길 때까지 다시 시도한다.
- 확장은 한 번에 하나만 연결된 것으로 본다(나중에 연결한 것이 이긴다).
"""
from __future__ import annotations

import json
import os
import secrets
import threading
import time
from multiprocessing.connection import Listener
from pathlib import Path

from .protocol import PROTOCOL_VERSION, request

def default_dir() -> Path:
    """브리지 정보 폴더. 환경 변수 EWW_WEB_DIR로 바꿀 수 있다(시험용)."""
    return Path(os.environ.get("EWW_WEB_DIR") or Path(__file__).resolve().parents[3] / "data" / "web")


def bridge_file(directory: Path | None = None) -> Path:
    return Path(directory or default_dir()) / "bridge.json"


class BridgeError(RuntimeError):
    def __init__(self, code: str, message: str, **extra):
        super().__init__(message)
        self.code, self.message, self.extra = code, message, extra


class WebBridge:
    def __init__(self, directory: Path | None = None, pipe: str | None = None):
        self.dir = Path(directory or default_dir())
        self.pipe = pipe or (r"\\.\pipe\easywinwork-web-" + secrets.token_hex(8))
        self.authkey = os.urandom(32)
        self.hello: dict | None = None
        self._conn = None
        self._send_lock = threading.Lock()
        self._lock = threading.Lock()
        self._next = 1
        self._waiters: dict[int, dict] = {}
        self._listener: Listener | None = None
        self._closed = False
        self._thread: threading.Thread | None = None
        self.stop_event: threading.Event | None = None  # 워커의 중지 신호(있으면 기다리다가 즉시 끝낸다)

    # ------------------------------------------------------------ 시작·끝
    def start(self) -> None:
        if self._listener is not None:
            return
        self._listener = Listener(self.pipe, family="AF_PIPE", authkey=self.authkey)
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = bridge_file(self.dir).with_suffix(".tmp")
        tmp.write_text(json.dumps({"pipe": self.pipe, "authkey": self.authkey.hex(), "pid": os.getpid(),
                                   "version": PROTOCOL_VERSION}), encoding="utf-8")
        os.replace(tmp, bridge_file(self.dir))
        self._thread = threading.Thread(target=self._accept_loop, name="eww-web-bridge", daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._closed = True
        try:
            f = bridge_file(self.dir)
            if f.is_file() and json.loads(f.read_text(encoding="utf-8")).get("pid") == os.getpid():
                f.unlink()
        except Exception:  # noqa: BLE001
            pass
        c, self._conn = self._conn, None
        for x in (c, self._listener):
            try:
                if x:
                    x.close()
            except Exception:  # noqa: BLE001
                pass
        self._fail_all("bridge_closed", "브리지가 닫혔습니다.")

    # ------------------------------------------------------------ 연결
    @property
    def connected(self) -> bool:
        return self._conn is not None and self.hello is not None

    def info(self) -> dict:
        return dict(self.hello or {}) if self.connected else {}

    def wait_connected(self, timeout: float) -> bool:
        end = time.time() + timeout
        while time.time() < end:
            if self.connected:
                return True
            time.sleep(0.05)
        return self.connected

    def _accept_loop(self) -> None:
        while not self._closed:
            try:
                conn = self._listener.accept()
            except Exception:  # noqa: BLE001 - 인증 실패·닫힘: 다음 접속을 기다린다
                if self._closed:
                    return
                time.sleep(0.05)
                continue
            threading.Thread(target=self._serve, args=(conn,), name="eww-web-conn", daemon=True).start()

    def _serve(self, conn) -> None:
        with self._lock:
            old, self._conn = self._conn, conn
            self.hello = None
        if old is not None:
            try:
                old.close()
            except Exception:  # noqa: BLE001
                pass
        try:
            while not self._closed:
                msg = conn.recv()
                t = msg.get("type") if isinstance(msg, dict) else None
                if t == "hello":
                    self.hello = {k: msg.get(k) for k in ("version", "browser", "ext_version")}
                elif t == "response":
                    with self._lock:
                        w = self._waiters.get(msg.get("id"))
                    if w:
                        w["msg"] = msg
                        w["ev"].set()
                elif t == "host" and msg.get("event") == "extension_disconnected":
                    self.hello = None
                    self._fail_all("extension_disconnected", "브라우저 확장 연결이 끊겼습니다.")
        except (EOFError, OSError):
            pass
        finally:
            with self._lock:
                if self._conn is conn:
                    self._conn, self.hello = None, None
            self._fail_all("extension_disconnected", "브라우저 확장 연결이 끊겼습니다.", only_if_no_conn=True)

    def _fail_all(self, code: str, message: str, only_if_no_conn: bool = False) -> None:
        with self._lock:
            if only_if_no_conn and self._conn is not None:
                return
            ws = list(self._waiters.values())
        for w in ws:
            w["error"] = (code, message)
            w["ev"].set()

    # ------------------------------------------------------------ 명령
    def request(self, cmd: str, args: dict | None = None, timeout: float = 20.0) -> dict:
        """확장에 명령을 보내고 결과(result)를 돌려준다. 실패하면 BridgeError."""
        if not self.connected:
            raise BridgeError("extension_not_connected", "브라우저 확장이 연결돼 있지 않습니다.")
        with self._lock:
            rid = self._next
            self._next += 1
            w = {"ev": threading.Event(), "msg": None, "error": None}
            self._waiters[rid] = w
        try:
            with self._send_lock:
                self._conn.send(request(rid, cmd, args))
            end = time.time() + timeout
            while not w["ev"].wait(0.1):
                if self.stop_event is not None and self.stop_event.is_set():
                    raise BridgeError("stopped", "사용자가 중지했습니다.")
                if time.time() > end:
                    raise BridgeError("timeout", "브라우저 확장이 %.0f초 안에 답하지 않았습니다(%s)." % (timeout, cmd))
            if w["error"]:
                raise BridgeError(*w["error"])
            msg = w["msg"]
            if not msg.get("ok"):
                e = msg.get("error") or {}
                raise BridgeError(str(e.get("code", "extension_error")), str(e.get("message", "")))
            return msg.get("result") or {}
        except (OSError, EOFError):
            raise BridgeError("extension_disconnected", "브라우저 확장 연결이 끊겼습니다.") from None
        finally:
            with self._lock:
                self._waiters.pop(rid, None)

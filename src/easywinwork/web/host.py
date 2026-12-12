"""Native Messaging 호스트: 브라우저가 확장의 요청으로 띄우는 작은 프로그램.

    python -m easywinwork.web.host

stdin/stdout으로 확장과 대화하고(길이+JSON), 워커의 브리지(이름 있는 파이프)와는 같은 사전을 그대로 주고받는다.
- 브리지가 아직 없으면(워커가 안 떴음) 확장에는 아무것도 보내지 않고 0.5초마다 다시 접속을 시도한다.
- 확장→브리지: 그대로 전달. 브리지→확장: 그대로 전달(1MB 초과 응답은 오류로 바꿈).
- stdout은 프로토콜 전용이다. 사람이 읽을 글은 stderr(→ data/logs/web-host.txt)로만 쓴다.
"""
from __future__ import annotations

import json
import sys
import threading
import time
from multiprocessing.connection import Client
from pathlib import Path

from .bridge import bridge_file
from .protocol import (MAX_TO_EXTENSION, ProtocolError, err_response, read_message, write_message)


def load_bridge_info(directory: Path | None = None) -> dict | None:
    try:
        d = json.loads(bridge_file(directory).read_text(encoding="utf-8"))
        return {"pipe": d["pipe"], "authkey": bytes.fromhex(d["authkey"])}
    except (OSError, KeyError, ValueError):
        return None


class Host:
    def __init__(self, stdin, stdout, directory: Path | None = None, retry: float = 0.5, log=None):
        self.stdin, self.stdout, self.dir, self.retry = stdin, stdout, directory, retry
        self.log = log or (lambda *a: None)
        self._out_lock = threading.Lock()
        self._conn = None
        self._conn_lock = threading.Lock()
        self._hello: dict | None = None  # 마지막 hello(브리지가 새로 붙으면 다시 보낸다)
        self._stop = False

    def _to_ext(self, msg: dict) -> None:
        with self._out_lock:
            try:
                write_message(self.stdout, msg, MAX_TO_EXTENSION)
            except ProtocolError as e:
                if msg.get("type") == "request":
                    write_message(self.stdout, err_response(msg.get("id", 0), "too_large", str(e)))
                else:
                    raise

    def _connect_loop(self) -> None:
        while not self._stop:
            if self._conn is None:
                info = load_bridge_info(self.dir)
                if info:
                    try:
                        c = Client(info["pipe"], family="AF_PIPE", authkey=info["authkey"])
                        with self._conn_lock:
                            self._conn = c
                            if self._hello:
                                c.send(self._hello)
                        threading.Thread(target=self._pump_bridge, args=(c,), daemon=True).start()
                        self.log("브리지에 연결됨")
                    except Exception as e:  # noqa: BLE001
                        self.log("브리지 접속 실패:", type(e).__name__)
            time.sleep(self.retry if self._conn is None else 0.2)

    def _pump_bridge(self, c) -> None:
        try:
            while not self._stop:
                msg = c.recv()
                if isinstance(msg, dict) and msg.get("type") == "request":
                    self._to_ext(msg)
        except (EOFError, OSError):
            pass
        finally:
            with self._conn_lock:
                if self._conn is c:
                    self._conn = None
            self.log("브리지 연결 끊김")

    def run(self) -> int:
        threading.Thread(target=self._connect_loop, daemon=True).start()
        try:
            while True:
                msg = read_message(self.stdin)
                if msg is None:
                    break
                if msg.get("type") == "hello":
                    self._hello = msg
                with self._conn_lock:
                    c = self._conn
                if c is None:
                    if msg.get("type") == "response":
                        pass  # 보낼 곳이 없는 응답은 버린다
                    continue
                try:
                    c.send(msg)
                except (OSError, EOFError):
                    with self._conn_lock:
                        self._conn = None
        except ProtocolError as e:
            self.log("프로토콜 오류:", e)
            return 1
        finally:
            self._stop = True
            with self._conn_lock:
                c = self._conn
            if c is not None:
                try:
                    c.send({"type": "host", "event": "extension_disconnected"})
                    c.close()
                except Exception:  # noqa: BLE001
                    pass
        return 0


def main() -> int:
    stdin, stdout = sys.stdin.buffer, sys.stdout.buffer
    sys.stdout = sys.stderr  # 실수로 print해도 프로토콜 스트림을 오염시키지 않는다
    from ..automation.safety import LOG_DIR

    def log(*a):
        try:
            LOG_DIR.mkdir(parents=True, exist_ok=True)
            with open(LOG_DIR / "web-host.txt", "a", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + " ".join(str(x) for x in a) + "\n")
        except OSError:
            pass

    return Host(stdin, stdout, log=log).run()


if __name__ == "__main__":
    sys.exit(main())

"""웹 어댑터의 연결부 시험: 메시지 형식, 호스트(Native Messaging) ↔ 브리지, 실제 호스트 프로세스, 워커 연동.

브라우저·확장 없이 "가짜 확장"(이 파일의 FakeExt)이 확장 쪽 역할을 한다.
"""
from __future__ import annotations

import io
import json
import os
import struct
import subprocess
import sys
import threading
import time
from multiprocessing.connection import Client
from pathlib import Path

import pytest

from easywinwork.web import protocol as P
from easywinwork.web.bridge import BridgeError, WebBridge, bridge_file
from easywinwork.web.host import Host

ROOT = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------- 메시지 형식
def test_frame_roundtrip_korean_and_limits():
    msg = {"type": "request", "id": 3, "cmd": "fill", "args": {"text": "가상바이어(주) ✓"}}
    raw = P.encode(msg)
    assert struct.unpack("<I", raw[:4])[0] == len(raw) - 4
    assert P.read_message(io.BytesIO(raw)) == msg
    with pytest.raises(P.ProtocolError):
        P.encode({"x": "a" * (P.MAX_TO_EXTENSION + 10)})  # 호스트→확장 1MB 상한
    assert P.read_message(io.BytesIO(b"")) is None  # 닫힘


def test_frame_rejects_bad_input():
    with pytest.raises(P.ProtocolError):
        P.read_message(io.BytesIO(b"\x01\x00"))  # 머리 잘림
    with pytest.raises(P.ProtocolError):
        P.read_message(io.BytesIO(struct.pack("<I", 10) + b"abc"))  # 본문 잘림
    with pytest.raises(P.ProtocolError):
        P.read_message(io.BytesIO(struct.pack("<I", 3) + b"[1]"))  # 사전 아님
    with pytest.raises(P.ProtocolError):
        P.read_message(io.BytesIO(struct.pack("<I", 4) + b"\xff\xfe{}"))  # UTF-8/JSON 아님
    with pytest.raises(P.ProtocolError):
        P.read_message(io.BytesIO(struct.pack("<I", 999) + b"x"), limit=100)


# ---------------------------------------------------------------- 가짜 확장
class FakeExt:
    """호스트의 stdout을 읽어 명령에 답하고, stdin으로 hello·응답을 보낸다."""

    def __init__(self, handler=None):
        self.to_host_r, self.to_host_w = os.pipe()  # 확장 → 호스트 stdin
        self.from_host_r, self.from_host_w = os.pipe()  # 호스트 stdout → 확장
        self.host_stdin = os.fdopen(self.to_host_r, "rb", buffering=0)
        self.host_stdout = os.fdopen(self.from_host_w, "wb", buffering=0)
        self.ext_out = os.fdopen(self.to_host_w, "wb", buffering=0)
        self.ext_in = os.fdopen(self.from_host_r, "rb", buffering=0)
        self.handler = handler or (lambda cmd, args: {"echo": cmd, "args": args})
        self.seen: list[dict] = []
        self._t = threading.Thread(target=self._loop, daemon=True)
        self._t.start()

    def hello(self):
        P.write_message(self.ext_out, {"type": "hello", "version": 1, "browser": "chrome", "ext_version": "0.1.0"})

    def _loop(self):
        while True:
            try:
                m = P.read_message(self.ext_in)
            except Exception:  # noqa: BLE001
                return
            if m is None:
                return
            self.seen.append(m)
            if m.get("type") == "request":
                try:
                    try:
                        out = P.ok_response(m["id"], self.handler(m["cmd"], m["args"]))
                    except Exception as e:  # noqa: BLE001
                        out = P.err_response(m["id"], "boom", str(e))
                    P.write_message(self.ext_out, out)
                except (ValueError, OSError):  # 시험이 끝나 파이프가 닫힘
                    return

    def close(self):
        for f in (self.ext_out,):
            try:
                f.close()
            except OSError:
                pass


@pytest.fixture
def bridge(tmp_path):
    b = WebBridge(tmp_path / "web")
    b.start()
    yield b
    b.close()


def start_host(ext: FakeExt, directory, retry=0.1):
    h = Host(ext.host_stdin, ext.host_stdout, directory, retry=retry)
    t = threading.Thread(target=h.run, daemon=True)
    t.start()
    return h, t


def test_bridge_request_roundtrip_through_host(bridge):
    ext = FakeExt(lambda cmd, args: {"cmd": cmd, "n": args.get("n", 0) + 1})
    start_host(ext, bridge.dir)
    ext.hello()
    assert bridge.wait_connected(5)
    assert bridge.info()["browser"] == "chrome"
    assert bridge.request("ping", {"n": 41}) == {"cmd": "ping", "n": 42}
    ext.close()


def test_extension_error_becomes_bridge_error(bridge):
    ext = FakeExt(lambda cmd, args: (_ for _ in ()).throw(RuntimeError("탭 없음")))
    start_host(ext, bridge.dir)
    ext.hello()
    assert bridge.wait_connected(5)
    with pytest.raises(BridgeError) as e:
        bridge.request("tabs")
    assert e.value.code == "boom" and "탭 없음" in e.value.message
    ext.close()


def test_not_connected_and_timeout_and_stop(bridge):
    with pytest.raises(BridgeError) as e:
        bridge.request("tabs")
    assert e.value.code == "extension_not_connected"
    ext = FakeExt(lambda cmd, args: time.sleep(5) or {})
    start_host(ext, bridge.dir)
    ext.hello()
    assert bridge.wait_connected(5)
    with pytest.raises(BridgeError) as e:
        bridge.request("tabs", timeout=0.5)
    assert e.value.code == "timeout"
    ev = threading.Event()
    bridge.stop_event = ev
    threading.Timer(0.3, ev.set).start()
    t0 = time.time()
    with pytest.raises(BridgeError) as e:
        bridge.request("tabs", timeout=10)
    assert e.value.code == "stopped" and time.time() - t0 < 2
    ext.close()


def test_extension_disconnect_fails_pending_and_clears_state(bridge):
    gate = threading.Event()
    ext = FakeExt(lambda cmd, args: gate.wait(5) or {})
    start_host(ext, bridge.dir)
    ext.hello()
    assert bridge.wait_connected(5)
    errs = []

    def call():
        try:
            bridge.request("tabs", timeout=10)
        except BridgeError as e:
            errs.append(e.code)

    t = threading.Thread(target=call)
    t.start()
    time.sleep(0.3)
    ext.close()  # 브라우저가 닫혀 호스트 stdin이 끊김
    t.join(5)
    assert errs == ["extension_disconnected"]
    assert not bridge.connected
    gate.set()


def test_host_started_before_bridge_connects_later_and_resends_hello(tmp_path):
    d = tmp_path / "web"
    ext = FakeExt(lambda cmd, args: {"ok_late": True})
    start_host(ext, d, retry=0.1)  # 브리지가 아직 없다
    ext.hello()
    time.sleep(0.4)
    b = WebBridge(d)
    b.start()
    try:
        assert b.wait_connected(5), "호스트가 브리지를 찾아 hello를 다시 보내야 한다"
        assert b.request("ping") == {"ok_late": True}
    finally:
        b.close()
        ext.close()


def test_bridge_file_has_authkey_and_is_removed_on_close(tmp_path):
    b = WebBridge(tmp_path / "w")
    b.start()
    info = json.loads(bridge_file(tmp_path / "w").read_text(encoding="utf-8"))
    assert info["pipe"] == b.pipe and bytes.fromhex(info["authkey"]) == b.authkey
    # 틀린 키로는 접속할 수 없다
    with pytest.raises(Exception):
        Client(b.pipe, family="AF_PIPE", authkey=b"x" * 32)
    b.close()
    assert not bridge_file(tmp_path / "w").exists()


def test_real_host_process_over_stdio(tmp_path):
    """실제 `python -m easywinwork.web.host` 프로세스를 띄워 표준 입출력으로 대화한다(Windows 바이너리 모드 확인)."""
    d = tmp_path / "web"
    b = WebBridge(d)
    b.start()
    env = dict(os.environ, EWW_WEB_DIR=str(d), PYTHONIOENCODING="utf-8")
    env["PYTHONPATH"] = str(ROOT / "src")
    p = subprocess.Popen([sys.executable, "-m", "easywinwork.web.host"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, env=env, cwd=str(ROOT))
    try:
        P.write_message(p.stdin, {"type": "hello", "version": 1, "browser": "edge", "ext_version": "0.1.0"})
        assert b.wait_connected(10)
        assert b.info()["browser"] == "edge"
        res = {}

        def ask():
            try:
                res["v"] = b.request("snapshot", {"query": "가상"}, timeout=10)
            except BridgeError as e:
                res["e"] = e

        t = threading.Thread(target=ask)
        t.start()
        req = P.read_message(p.stdout)
        assert req["type"] == "request" and req["cmd"] == "snapshot" and req["args"] == {"query": "가상"}
        P.write_message(p.stdin, P.ok_response(req["id"], {"url": "https://example.test/가상", "elements": []}))
        t.join(10)
        assert res.get("v") == {"url": "https://example.test/가상", "elements": []}, res
    finally:
        p.stdin.close()
        try:
            p.wait(10)
        except subprocess.TimeoutExpired:
            p.kill()
        err = p.stderr.read().decode("utf-8", "replace")
        b.close()
    assert p.returncode == 0, err
    assert not p.stdout.read(), "표준 출력에는 프로토콜 외의 글자가 나오면 안 된다"

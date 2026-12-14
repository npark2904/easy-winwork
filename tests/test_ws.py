"""이 PC 안 웹소켓 받기: 프레임 머리만 오고 본문이 늦게 와도 스트림이 어긋나지 않는다."""
from __future__ import annotations

import base64
import hashlib
import json
import socket
import struct
import threading
import time

from easywinwork.web.ws import WebSocket


def _server(script):
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)

    def run():
        c, _ = srv.accept()
        req = b""
        while b"\r\n\r\n" not in req:
            req += c.recv(4096)
        key = [ln.split(b": ")[1] for ln in req.split(b"\r\n") if ln.lower().startswith(b"sec-websocket-key")][0]
        acc = base64.b64encode(hashlib.sha1(key + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest())
        c.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: " + acc + b"\r\n\r\n")
        script(c)
        time.sleep(2)
        c.close()
        srv.close()

    threading.Thread(target=run, daemon=True).start()
    return srv.getsockname()[1]


def frame(text: str) -> bytes:
    data = text.encode()
    n = len(data)
    head = bytes([0x81, n]) if n < 126 else bytes([0x81, 126]) + struct.pack(">H", n)
    return head + data


def test_late_body_after_header_is_not_lost():
    one, two = frame(json.dumps({"id": 1, "x": "a" * 300})), frame(json.dumps({"id": 2}))

    def script(c):
        c.sendall(one[:4])  # 머리만
        time.sleep(0.5)
        c.sendall(one[4:] + two)

    port = _server(script)
    ws = WebSocket("ws://127.0.0.1:%d/" % port)
    assert ws.recv(timeout=0.2) is None  # 본문이 아직 안 옴
    got = []
    end = time.time() + 3
    while len(got) < 2 and time.time() < end:
        m = ws.recv(timeout=0.2)
        if m:
            got.append(json.loads(m)["id"])
    assert got == [1, 2]

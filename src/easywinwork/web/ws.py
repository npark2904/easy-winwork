"""아주 작은 WebSocket 클라이언트(표준 라이브러리만). 브라우저의 원격 제어(CDP)에 접속할 때만 쓴다.

지원: ws:// 접속(127.0.0.1), 텍스트 프레임 보내기(마스킹), 받기(조각 합치기), ping→pong, close. 압축·wss는 지원하지 않는다.
"""
from __future__ import annotations

import base64
import os
import select
import socket
import struct
import time
from urllib.parse import urlsplit


class WsError(OSError):
    pass


class WebSocket:
    def __init__(self, url: str, timeout: float = 10.0):
        u = urlsplit(url)
        if u.scheme != "ws" or u.hostname not in ("127.0.0.1", "localhost", "::1"):
            raise WsError("이 PC 안의 ws:// 주소만 허용합니다: %s" % url)
        self.sock = socket.create_connection((u.hostname, u.port or 80), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        path = (u.path or "/") + ("?" + u.query if u.query else "")
        req = ("GET %s HTTP/1.1\r\nHost: %s:%d\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
               "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n") % (path, u.hostname, u.port or 80, key)
        self.sock.sendall(req.encode("ascii"))
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise WsError("핸드셰이크 중 연결이 끊겼습니다")
            head += chunk
            if len(head) > 65536:
                raise WsError("핸드셰이크 응답이 너무 깁니다")
        status = head.split(b"\r\n", 1)[0]
        if b" 101 " not in status + b" ":
            raise WsError("웹소켓 접속 거절: %s" % status.decode("latin1", "replace"))
        self._buf = head.split(b"\r\n\r\n", 1)[1]
        self._frag = b""  # 여러 프레임으로 나뉜 메시지의 앞부분
        self.closed = False

    def settimeout(self, t: float | None) -> None:
        self.sock.settimeout(t)

    def send(self, text: str) -> None:
        data = text.encode("utf-8")
        n = len(data)
        hdr = bytearray([0x81])
        if n < 126:
            hdr.append(0x80 | n)
        elif n < 65536:
            hdr.append(0x80 | 126)
            hdr += struct.pack(">H", n)
        else:
            hdr.append(0x80 | 127)
            hdr += struct.pack(">Q", n)
        mask = os.urandom(4)
        hdr += mask
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(data)) if n < 4096 else _mask_big(data, mask)
        self.sock.sendall(bytes(hdr) + masked)

    def _fill(self, n: int) -> None:
        """버퍼에 n바이트가 모일 때까지 받는다. 시간이 다 되면 socket.timeout(이미 받은 바이트는 버퍼에 남는다)."""
        while len(self._buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                self.closed = True
                raise WsError("연결이 끊겼습니다")
            self._buf += chunk

    def _frame(self) -> tuple[int, bytes]:
        """프레임 하나를 통째로 꺼낸다. 다 오기 전에 시간이 다 되면 아무것도 꺼내지 않는다(다음 recv가 이어 받음)."""
        self._fill(2)
        n, head = self._buf[1] & 0x7F, 2
        if n == 126:
            self._fill(4)
            n, head = struct.unpack(">H", self._buf[2:4])[0], 4
        elif n == 127:
            self._fill(10)
            n, head = struct.unpack(">Q", self._buf[2:10])[0], 10
        self._fill(head + n)  # 서버→클라이언트는 마스크 없음
        b1, payload = self._buf[0], bytes(self._buf[head:head + n])
        self._buf = self._buf[head + n:]
        return b1, payload

    def pending(self) -> bool:
        """기다리지 않고 볼 때 읽을 것이 있는가(받다 만 프레임이 버퍼에 있거나 소켓에 와 있음)."""
        if self._buf:
            return True
        try:
            return bool(select.select([self.sock], [], [], 0)[0])
        except (OSError, ValueError):
            return True  # 소켓이 닫혔으면 recv가 그 사실을 알린다

    def recv(self, timeout: float | None = None) -> str | None:
        """텍스트 메시지 하나. timeout 안에 아무것도 안 오면 None(연결은 유지, 받다 만 프레임은 다음에 이어 받음)."""
        end = None if timeout is None else time.time() + timeout
        while True:
            if end is not None:
                left = end - time.time()
                if left <= 0 and not self._buf:
                    return None
                self.sock.settimeout(max(left, 0.01))
            try:
                b1, payload = self._frame()
            except socket.timeout:
                return None
            op, fin = b1 & 0x0F, bool(b1 & 0x80)
            if op == 0x8:
                self.closed = True
                raise WsError("서버가 연결을 닫았습니다")
            if op == 0x9:  # ping
                self._pong(payload)
                continue
            if op == 0xA:
                continue
            self._frag += payload
            if fin:
                msg, self._frag = self._frag, b""
                return msg.decode("utf-8")

    def _pong(self, payload: bytes) -> None:
        mask = os.urandom(4)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(bytes([0x8A, 0x80 | len(payload)]) + mask + masked)

    def close(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass
        self.closed = True


def _mask_big(data: bytes, mask: bytes) -> bytes:
    # 큰 데이터는 정수 XOR로 빠르게
    n = len(data)
    m = (mask * (n // 4 + 1))[:n]
    return (int.from_bytes(data, "little") ^ int.from_bytes(m, "little")).to_bytes(n, "little")

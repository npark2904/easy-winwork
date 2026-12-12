"""웹 어댑터의 메시지 형식.

확장(JS) ↔ 호스트: Chrome Native Messaging 규격. 한 메시지 = 4바이트 길이(리틀엔디안) + UTF-8 JSON.
  호스트→확장은 한 메시지 1MB 이하, 확장→호스트는 64MiB 이하(Chrome 규격).
호스트 ↔ 워커의 브리지: multiprocessing.connection(이름 있는 파이프 + 인증 키)으로 같은 JSON 사전을 주고받는다.

메시지 종류(`type`):
  hello     확장→브리지  {"type":"hello","version":1,"browser":"chrome","ext_version":"0.1.0"}  연결 직후 한 번
  request   브리지→확장  {"type":"request","id":7,"cmd":"snapshot","args":{...}}
  response  확장→브리지  {"type":"response","id":7,"ok":true,"result":{...}} 또는 {"ok":false,"error":{"code":..,"message":..}}
  host      호스트→브리지 {"type":"host","event":"extension_disconnected"}  (확장 쪽이 끊김)
"""
from __future__ import annotations

import json
import struct
from typing import BinaryIO

PROTOCOL_VERSION = 1
MAX_TO_EXTENSION = 1024 * 1024  # 호스트→확장 한 메시지 최대 크기(Chrome 규격)
MAX_FROM_EXTENSION = 64 * 1024 * 1024
HOST_NAME = "com.easywinwork.host"

# 확장이 처리하는 명령(브리지가 보내는 것). 이외의 명령은 확장이 거절한다.
COMMANDS = ("ping", "tabs", "activate", "navigate", "snapshot", "text", "fill", "select", "check", "click", "press",
            "screenshot")


class ProtocolError(ValueError):
    pass


def encode(msg: dict, limit: int = MAX_TO_EXTENSION) -> bytes:
    data = json.dumps(msg, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(data) > limit:
        raise ProtocolError("메시지가 너무 큽니다: %d바이트 (최대 %d)" % (len(data), limit))
    return struct.pack("<I", len(data)) + data


def write_message(stream: BinaryIO, msg: dict, limit: int = MAX_TO_EXTENSION) -> None:
    stream.write(encode(msg, limit))
    stream.flush()


def read_message(stream: BinaryIO, limit: int = MAX_FROM_EXTENSION) -> dict | None:
    """한 메시지를 읽는다. 스트림이 닫혔으면(처음 4바이트가 비어 있으면) None."""
    head = _read_exact(stream, 4)
    if not head:
        return None
    if len(head) < 4:
        raise ProtocolError("길이 머리가 잘렸습니다")
    (n,) = struct.unpack("<I", head)
    if n > limit:
        raise ProtocolError("메시지가 너무 큽니다: %d바이트" % n)
    body = _read_exact(stream, n)
    if len(body) < n:
        raise ProtocolError("본문이 잘렸습니다")
    try:
        msg = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise ProtocolError("JSON이 아닙니다: %s" % e) from None
    if not isinstance(msg, dict):
        raise ProtocolError("메시지는 사전이어야 합니다")
    return msg


def _read_exact(stream: BinaryIO, n: int) -> bytes:
    buf = b""
    while len(buf) < n:
        chunk = stream.read(n - len(buf))
        if not chunk:
            break
        buf += chunk
    return buf


def request(req_id: int, cmd: str, args: dict | None = None) -> dict:
    return {"type": "request", "id": req_id, "cmd": cmd, "args": args or {}}


def ok_response(req_id: int, result: dict) -> dict:
    return {"type": "response", "id": req_id, "ok": True, "result": result}


def err_response(req_id: int, code: str, message: str) -> dict:
    return {"type": "response", "id": req_id, "ok": False, "error": {"code": code, "message": message}}

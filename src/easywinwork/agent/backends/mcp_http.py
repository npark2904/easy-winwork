"""앱 안에서 도는 로컬 HTTP MCP(Streamable HTTP) 서버: 별도 프로세스인 AI CLI에 우리 도구를 준다(N6).

- 127.0.0.1의 임의 포트에만 열고, 연결마다 새로 만든 `Authorization: Bearer` 값이 없으면 거절한다.
- 표준 라이브러리만 쓴다. 필요한 방법만 처리한다: initialize, tools/list, tools/call, ping, 알림(202).
- 결과 글자가 `page_bytes`(UTF-8 바이트)를 넘으면 나눠 보내고 `read_more`로 다음 쪽을 읽게 한다.
  (Antigravity CLI는 약 1만 바이트를 넘는 결과를 파일로 떼어 내 AI가 읽지 못한다: WORKLOG)
- AI 회사를 모르는 부품이다. 도구 실행은 넘겨받은 `call(name, args) -> ToolOutput`이 한다.
"""
from __future__ import annotations

import hmac
import json
import secrets
import threading
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable

from ..types import ToolOutput, ToolSpec

PAGE_BYTES = 8000
MAX_REQUEST = 20 << 20
KEEP_RESULTS = 8
READ_MORE = ToolSpec(
    "read_more", "나눠서 온 긴 도구 결과의 다음 쪽을 읽는다.",
    {"type": "object", "properties": {"result_id": {"type": "string"}, "part": {"type": "integer", "description": "읽을 쪽 번호(2부터)"}},
     "required": ["result_id", "part"]})


def split_pages(text: str, limit: int) -> list[str]:
    """UTF-8 바이트가 limit 이하인 조각으로 나눈다. 글자 중간은 자르지 않고, 가능하면 줄 끝에서 자른다."""
    pages, start, n = [], 0, len(text)
    while start < n:
        size, i, last_nl = 0, start, -1
        while i < n:
            c = len(text[i].encode("utf-8"))
            if size + c > limit:
                break
            size += c
            if text[i] == "\n":
                last_nl = i
            i += 1
        end = last_nl + 1 if i < n and last_nl >= start + (i - start) // 2 else max(i, start + 1)
        pages.append(text[start:end])
        start = end
    return pages or [""]


class McpHttpServer:
    def __init__(self, specs: list[ToolSpec], call: Callable[[str, dict], ToolOutput], page_bytes: int = PAGE_BYTES):
        self.specs = list(specs) + [READ_MORE]
        self.call = call
        self.page_bytes = page_bytes
        self.token = secrets.token_urlsafe(32)
        self._pages: OrderedDict[str, list[str]] = OrderedDict()
        self._lock = threading.Lock()
        self._httpd: ThreadingHTTPServer | None = None
        self._local = threading.local()  # 지금 처리 중인 도구 호출의 `_meta`(Antigravity가 호출한 대화 번호를 싣는다). 호출 콜백이 읽는다

    @property
    def url(self) -> str:
        assert self._httpd, "start()를 먼저 부르세요"
        return "http://127.0.0.1:%d/mcp" % self._httpd.server_address[1]

    def start(self) -> None:
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):  # 콘솔에 요청 기록을 남기지 않는다
                pass

            def do_GET(self):
                self.send_response(405)
                self.end_headers()

            do_DELETE = do_GET

            def do_POST(self):
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                    if not 0 < length <= MAX_REQUEST:
                        raise ValueError
                    # 거절할 때도 본문은 읽는다: 안 읽고 닫으면 Windows에서 상대가 응답 대신 연결 끊김을 본다
                    body = self.rfile.read(length)
                    auth = self.headers.get("Authorization") or ""
                    if not hmac.compare_digest(auth.encode("utf-8", "replace"), ("Bearer " + owner.token).encode()):
                        self.send_response(401)
                        self.end_headers()
                        return
                    reply = owner.handle(json.loads(body))
                except (ValueError, TypeError, AttributeError):
                    self.send_response(400)
                    self.end_headers()
                    return
                try:
                    if reply is None:
                        self.send_response(202)
                        self.end_headers()
                        return
                    body = json.dumps(reply, ensure_ascii=False).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                except OSError:  # 중지로 CLI가 이미 끊긴 경우
                    pass

        class Server(ThreadingHTTPServer):
            daemon_threads = True
            block_on_close = False  # 사용자 승인을 기다리는 도구 호출이 있어도 닫을 수 있게

        self._httpd = Server(("127.0.0.1", 0), Handler)
        threading.Thread(target=self._httpd.serve_forever, daemon=True, name="eww-mcp").start()

    def stop(self) -> None:
        h, self._httpd = self._httpd, None
        if h is not None:
            h.shutdown()
            h.server_close()

    # ------------------------------------------------------------ 방법 처리
    @property
    def call_meta(self) -> dict:
        """지금 도구 호출(콜백 안에서 부른다)에 실려 온 `_meta`. 없으면 빈 사전."""
        return getattr(self._local, "meta", None) or {}

    def handle(self, msg: dict) -> dict | None:
        method, mid = msg.get("method"), msg.get("id")
        if mid is None:  # 알림
            return None
        params = msg.get("params") or {}
        if method == "initialize":
            result = {"protocolVersion": params.get("protocolVersion") or "2025-03-26",
                      "capabilities": {"tools": {}}, "serverInfo": {"name": "easywinwork", "version": "1"}}
        elif method == "tools/list":
            result = {"tools": [{"name": s.name, "description": s.description, "inputSchema": s.input_schema} for s in self.specs]}
        elif method == "tools/call":
            meta = params.get("_meta")
            self._local.meta = meta if isinstance(meta, dict) else {}
            result = self._tool_result(str(params.get("name")), params.get("arguments") or {})
        elif method == "ping":
            result = {}
        else:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "method not found"}}
        return {"jsonrpc": "2.0", "id": mid, "result": result}

    def _tool_result(self, name: str, args: dict) -> dict:
        if name == READ_MORE.name:
            return self._read_more(args)
        if not any(s.name == name for s in self.specs):
            return _content("모르는 도구입니다: %s" % name, [], True)
        out = self.call(name, args)
        return _content(self._paged(out.text), out.images, out.is_error)

    def _paged(self, text: str) -> str:
        if len(text.encode("utf-8")) <= self.page_bytes:
            return text
        pages = split_pages(text, self.page_bytes - 400)  # 안내 문구 몫
        rid = secrets.token_hex(4)
        with self._lock:
            self._pages[rid] = pages
            while len(self._pages) > KEEP_RESULTS:
                self._pages.popitem(last=False)
        return self._page_text(rid, pages, 1)

    @staticmethod
    def _page_text(rid: str, pages: list[str], part: int) -> str:
        more = (' 다음 쪽은 read_more(result_id="%s", part=%d).' % (rid, part + 1)) if part < len(pages) else " 마지막 쪽입니다."
        return "%s\n[긴 결과를 나눠 보냄: %d/%d쪽.%s]" % (pages[part - 1], part, len(pages), more)

    def _read_more(self, args: dict) -> dict:
        rid = str(args.get("result_id") or "")
        with self._lock:
            pages = self._pages.get(rid)
        try:
            part = int(args.get("part") or 0)
        except (TypeError, ValueError):
            part = 0
        if not pages or not 1 <= part <= len(pages):
            return _content("읽을 쪽이 없습니다(결과가 지워졌거나 번호가 틀림). 도구를 다시 부르세요.", [], True)
        return _content(self._page_text(rid, pages, part), [], False)


def _content(text: str, images: list[tuple[str, str]], is_error: bool) -> dict:
    content = [{"type": "text", "text": text}]
    content += [{"type": "image", "data": b64, "mimeType": mime} for mime, b64 in images]
    return {"content": content, "isError": is_error}

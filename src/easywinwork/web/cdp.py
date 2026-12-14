"""전용 브라우저용 브리지: `WebBridge`(확장 방식)와 같은 겉모양(request/connected/info)으로 CDP(원격 제어)를 감싼다.

그래서 `WebToolbox`(web_* 도구와 안전 규칙)는 확장이든 전용 브라우저든 그대로 쓴다. 페이지 안에서 도는 부품은 확장과 같은
`webext/page_agent.js`를 **격리된 세계(isolated world)** 에 주입해 쓴다(페이지의 스크립트가 부품을 건드리지 못함).
"""
from __future__ import annotations

import json
import threading
import time
import urllib.request
from pathlib import Path

from .bridge import BridgeError
from .ws import WebSocket, WsError

AGENT_PATH = Path(__file__).resolve().parents[3] / "webext" / "page_agent.js"
PAGE_CMDS = {"snapshot", "text", "fill", "select", "check", "click", "press", "insert_rich"}


def _http(port: int, path: str, method: str = "GET", timeout: float = 5.0):
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path), method=method)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = r.read().decode("utf-8")
    return json.loads(body) if body.strip().startswith(("{", "[")) else body


_INTERNAL_URLS = ("devtools://", "edge://", "chrome://", "chrome-extension://", "chrome-untrusted://")
_NEW_TAB_URLS = ("chrome://newtab", "chrome://new-tab-page", "edge://newtab")
NO_TAB_MESSAGE = "조작할 수 있는 탭이 없습니다(설정 같은 브라우저 안내 화면은 조작하지 않습니다). 새 탭이나 웹페이지를 열어 주세요."


def is_internal_url(url: str) -> bool:
    """브라우저 안내·설정 탭(조작 대상이 아님). 새 탭 화면은 주소를 열 수 있는 '빈 탭'이라 조작 대상에 넣는다."""
    return url.startswith(_INTERNAL_URLS) and not url.startswith(_NEW_TAB_URLS)


class Cdp:
    """연결 하나(페이지 또는 브라우저)에 대한 CDP 호출. 이벤트 메시지는 무시한다."""

    def __init__(self, ws_url: str, stop_event=None, connect_timeout: float = 10.0):
        self.ws = WebSocket(ws_url, timeout=connect_timeout)
        self.n = 0
        self.stop_event = stop_event

    def call(self, method: str, params: dict | None = None, timeout: float = 20.0, session: str | None = None) -> dict:
        self.n += 1
        mid = self.n
        msg = {"id": mid, "method": method, "params": params or {}}
        if session:
            msg["sessionId"] = session
        self.ws.send(json.dumps(msg))
        end = time.time() + timeout
        while True:
            if self.stop_event is not None and self.stop_event.is_set():
                raise BridgeError("stopped", "사용자가 중지했습니다.")
            left = end - time.time()
            if left <= 0:
                raise BridgeError("timeout", "브라우저가 %.0f초 안에 답하지 않았습니다(%s)." % (timeout, method))
            raw = self.ws.recv(min(0.2, left))
            if raw is None:
                continue
            msg = json.loads(raw)
            if msg.get("id") != mid:
                continue
            if "error" in msg:
                e = msg["error"]
                raise BridgeError("cdp_error", "%s: %s" % (method, e.get("message", e)))
            return msg.get("result") or {}

    def close(self) -> None:
        self.ws.close()


def browser_command(port: int, method: str, params: dict | None = None):
    v = _http(port, "/json/version")
    c = Cdp(v["webSocketDebuggerUrl"])
    try:
        return c.call(method, params)
    finally:
        c.close()


class CdpBridge:
    MODE = "dedicated"
    LABEL = "전용 브라우저"  # 끊김 안내 문구에 쓰는 이름

    def __init__(self, port: int):
        self.port = port
        self.stop_event: threading.Event | None = None
        self._lock = threading.Lock()
        self._ids: dict[str, int] = {}  # CDP 대상 id(글자) ↔ 도구가 쓰는 탭 번호
        self._rev: dict[int, str] = {}
        self._sess: dict[int, tuple[Cdp, int | None]] = {}  # 탭 번호 → (연결, 격리 세계 contextId)
        self._agent = AGENT_PATH.read_text(encoding="utf-8")
        self._ver: dict | None = None
        self._ver_t = 0.0

    # ------------------------------------------------------------ 겉모양(WebBridge와 같음)
    def _version(self) -> dict | None:
        if time.time() - self._ver_t < 1.0:
            return self._ver
        try:
            self._ver = _http(self.port, "/json/version", timeout=2.0)
        except Exception:  # noqa: BLE001
            self._ver = None
        self._ver_t = time.time()
        return self._ver

    @property
    def connected(self) -> bool:
        return self._version() is not None

    def info(self) -> dict:
        v = self._version() or {}
        b = v.get("Browser", "")
        return {"version": 1, "browser": "edge" if "Edg" in b else "chrome", "ext_version": "cdp", "mode": self.MODE}

    def wait_connected(self, timeout: float) -> bool:
        end = time.time() + timeout
        while time.time() < end:
            if self.connected:
                return True
            time.sleep(0.2)
        return self.connected

    def close(self) -> None:
        for c, _ in list(self._sess.values()):
            c.close()
        self._sess.clear()

    # ------------------------------------------------------------ 탭
    def _tab_no(self, target_id: str) -> int:
        if target_id not in self._ids:
            n = len(self._ids) + 1
            self._ids[target_id] = n
            self._rev[n] = target_id
        return self._ids[target_id]

    def _targets(self) -> list[dict]:
        try:
            items = _http(self.port, "/json/list")
        except Exception:  # noqa: BLE001
            raise BridgeError("extension_disconnected", "%s와 연결이 끊겼습니다(창이 닫혔을 수 있습니다)." % self.LABEL) from None
        return [t for t in items if t.get("type") == "page" and not is_internal_url(str(t.get("url", "")))]

    def _target_of(self, args: dict) -> tuple[int, dict]:
        tabs = self._targets()
        if not tabs:
            raise BridgeError("no_tab", NO_TAB_MESSAGE)
        want = args.get("tab")
        if want is not None:
            tid = self._rev.get(int(want))
            t = next((x for x in tabs if x["id"] == tid), None)
            if t is None:
                raise BridgeError("no_tab", "그 번호의 탭이 없습니다.")
        else:
            t = tabs[0]
        return self._tab_no(t["id"]), t

    # ------------------------------------------------------------ 명령
    def request(self, cmd: str, args: dict | None = None, timeout: float = 20.0) -> dict:
        args = dict(args or {})
        with self._lock:
            try:
                return self._do(cmd, args, timeout)
            except (WsError, OSError) as e:
                for k, (c, _) in list(self._sess.items()):
                    c.close()
                    self._sess.pop(k, None)
                raise BridgeError("extension_disconnected", "%s와 연결이 끊겼습니다: %s" % (self.LABEL, e)) from None

    def _do(self, cmd: str, args: dict, timeout: float) -> dict:
        if cmd == "ping":
            return {"pong": True}
        if cmd == "tabs":
            tabs = self._targets()
            return {"tabs": [{"id": self._tab_no(t["id"]), "title": t.get("title", ""), "url": t.get("url", ""),
                              "active": i == 0} for i, t in enumerate(tabs)]}
        if cmd == "activate":
            n, t = self._target_of(args)
            self._activate(t)
            return {}
        n, t = self._target_of(args)
        if cmd == "navigate":
            url = str(args.get("url", ""))
            if not url.lower().startswith(("http://", "https://")):
                raise BridgeError("bad_url", "http·https 주소만 열 수 있습니다.")
            self._cdp(n, t).call("Page.navigate", {"url": url}, timeout)
            self._sess[n] = (self._sess[n][0], None)  # 새 문서: 격리 세계를 다시 만든다
            return {"ok": True, "url": url}
        if cmd == "screenshot":
            r = self._cdp(n, t).call("Page.captureScreenshot", {"format": "png"}, max(timeout, 30))
            return {"png_base64": r.get("data")}
        if cmd in PAGE_CMDS:
            return self._page(n, t, cmd, {k: v for k, v in args.items() if k != "tab"}, timeout)
        raise BridgeError("unsupported", "지원하지 않는 명령: %s" % cmd)

    def _activate(self, t: dict) -> None:
        _http(self.port, "/json/activate/" + t["id"])

    def _cdp(self, n: int, t: dict) -> Cdp:
        c = self._sess.get(n)
        if c is None or c[0].ws.closed:
            c = (Cdp(t["webSocketDebuggerUrl"], self.stop_event), None)
            self._sess[n] = c
        c[0].stop_event = self.stop_event
        return c[0]

    def _world(self, n: int, cdp: Cdp, fresh: bool = False) -> int | None:
        ctx = self._sess[n][1]
        if ctx is not None and not fresh:
            return ctx
        try:
            tree = cdp.call("Page.getFrameTree")
            fid = tree["frameTree"]["frame"]["id"]
            ctx = cdp.call("Page.createIsolatedWorld", {"frameId": fid, "worldName": "EasyWinWork"})["executionContextId"]
        except BridgeError:
            ctx = None  # 격리 세계를 못 만들면 기본 세계로(덜 안전하지만 동작은 한다)
        self._sess[n] = (cdp, ctx)
        return ctx

    def _page(self, n: int, t: dict, cmd: str, args: dict, timeout: float) -> dict:
        cdp = self._cdp(n, t)
        expr = "%s\n;globalThis.__eww[%s](%s)" % (self._agent, json.dumps(cmd), json.dumps(args, ensure_ascii=False))
        for attempt in (0, 1):
            ctx = self._world(n, cdp, fresh=attempt == 1)
            params = {"expression": expr, "returnByValue": True, "awaitPromise": True}
            if ctx is not None:
                params["contextId"] = ctx
            try:
                r = cdp.call("Runtime.evaluate", params, timeout)
            except BridgeError as e:
                if attempt == 0 and e.code == "cdp_error" and "context" in e.message.lower():
                    continue  # 페이지가 이동해 세계가 사라짐 → 새로 만들어 한 번 더
                raise
            if "exceptionDetails" in r:
                d = r["exceptionDetails"]
                raise BridgeError("page_error", "페이지 부품 오류: %s" % (d.get("exception", {}).get("description") or d.get("text")))
            val = (r.get("result") or {}).get("value")
            if not isinstance(val, dict):
                raise BridgeError("no_result", "페이지에서 결과를 받지 못했습니다.")
            return val
        raise BridgeError("no_result", "페이지에서 결과를 받지 못했습니다.")

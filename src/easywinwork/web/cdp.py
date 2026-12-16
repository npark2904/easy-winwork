"""전용 브라우저용 브리지: `WebBridge`(확장 방식)와 같은 겉모양(request/connected/info)으로 CDP(원격 제어)를 감싼다.

그래서 `WebToolbox`(web_* 도구와 안전 규칙)는 확장이든 전용 브라우저든 그대로 쓴다. 페이지 안에서 도는 부품은 확장과 같은
`webext/page_agent.js`를 **격리된 세계(isolated world)** 에 주입해 쓴다(페이지의 스크립트가 부품을 건드리지 못함).
"""
from __future__ import annotations

import base64
import json
import re
import threading
import time
import urllib.request
from pathlib import Path

from .bridge import BridgeError
from .ws import WebSocket, WsError

AGENT_PATH = Path(__file__).resolve().parents[3] / "webext" / "page_agent.js"
PAGE_CMDS = {"snapshot", "text", "fill", "select", "check", "click", "press", "insert_rich", "focus_info", "type_sim", "mouse_sim", "view_info",
             "blocks", "delete_block", "paste_image", "replace_text", "outline", "read_blocks"}
# 진짜 입력(CDP Input.*)으로 보내는 명령. 확장 방식(WebBridge)에는 없어 워커가 흉내 입력(type_sim·press·mouse_sim)으로 대신한다
INPUT_CMDS = {"input_text", "input_key", "input_mouse", "input_keys"}
_MODS = {"alt": 1, "ctrl": 2, "control": 2, "meta": 4, "win": 4, "cmd": 4, "shift": 8}
_KEYS = {"Enter": ("Enter", 13, "\r"), "Tab": ("Tab", 9, ""), "Escape": ("Escape", 27, ""), "Backspace": ("Backspace", 8, ""),
         "Delete": ("Delete", 46, ""), "ArrowDown": ("ArrowDown", 40, ""), "ArrowUp": ("ArrowUp", 38, ""), "ArrowLeft": ("ArrowLeft", 37, ""),
         "ArrowRight": ("ArrowRight", 39, ""), "Home": ("Home", 36, ""), "End": ("End", 35, ""), "PageUp": ("PageUp", 33, ""),
         "PageDown": ("PageDown", 34, ""), "Insert": ("Insert", 45, ""), "Space": ("Space", 32, " "), " ": ("Space", 32, " ")}


def parse_key(spec: str) -> tuple[str, str, int, str, int] | None:
    """'Ctrl+Shift+ArrowLeft' → (key, code, 가상 키 번호, 글자, 조합 비트). 모르는 키면 None."""
    parts = [x.strip() for x in str(spec or "").split("+")]
    if str(spec).endswith("+") and len(parts) >= 2 and parts[-1] == "":
        parts[-1] = "+"
    mods, key = 0, ""
    for p in [x for x in parts if x]:
        if p.lower() in _MODS:
            mods |= _MODS[p.lower()]
        else:
            key = p
    if not key:
        return None
    if key in _KEYS:
        code, vk, text = _KEYS[key]
        return (" " if key in ("Space", " ") else key), code, vk, text, mods
    if len(key) == 1:
        ch = key
        if ch.isalpha():
            return ch, "Key" + ch.upper(), ord(ch.upper()), ch, mods
        if ch.isdigit():
            return ch, "Digit" + ch, ord(ch), ch, mods
        return ch, "", ord(ch) if ord(ch) < 128 else 0, ch, mods
    if re.fullmatch(r"F([1-9]|1[0-2])", key):
        return key, key, 111 + int(key[1:]), "", mods
    return None


def png_size(b64: str) -> tuple[int, int]:
    try:
        head = base64.b64decode(b64[:64])
        return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")
    except Exception:  # noqa: BLE001
        return 0, 0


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
    REAL_INPUT = True  # Input.* 명령으로 진짜 키·마우스 입력을 보낼 수 있다(확장 방식 WebBridge에는 없음)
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
            w, h = png_size(r.get("data") or "")
            return {"png_base64": r.get("data"), "w": w, "h": h}
        if cmd in INPUT_CMDS:
            return self._input(self._cdp(n, t), cmd, args, timeout)
        if cmd in PAGE_CMDS:
            return self._page(n, t, cmd, {k: v for k, v in args.items() if k != "tab"}, timeout)
        raise BridgeError("unsupported", "지원하지 않는 명령: %s" % cmd)

    # ------------------------------------------------------------ 진짜 입력(Input.*): 사이트가 사람의 키보드·마우스 입력으로 받는다
    def _input(self, cdp: Cdp, cmd: str, args: dict, timeout: float) -> dict:
        if cmd == "input_text":
            lines = str(args.get("text", "")).split("\n")
            for i, ln in enumerate(lines):
                if self.stop_event is not None and self.stop_event.is_set():
                    raise BridgeError("stopped", "비상정지로 입력을 멈췄습니다.")
                if i:
                    self._key(cdp, "Enter", "Enter", 13, "\r", int(args.get("newline_mods", 0)))
                if ln:
                    cdp.call("Input.insertText", {"text": ln}, timeout)
                time.sleep(0.03)
            return {"ok": True, "typed": len(str(args.get("text", ""))), "lines": len(lines)}
        if cmd == "input_keys":  # 글자 칸이 아닌 곳(그림 편집기)에 글자마다 실제 키를 보낸다: 페이지가 keydown으로 받는다
            text = str(args.get("text", ""))
            for ch in text:
                if self.stop_event is not None and self.stop_event.is_set():
                    raise BridgeError("stopped", "비상정지로 입력을 멈췄습니다.")
                vk = ord(ch.upper()) if ch.isascii() and ch.isalnum() else (32 if ch == " " else 0)
                code = ("Key" + ch.upper()) if ch.isascii() and ch.isalpha() else ("Digit" + ch if ch.isascii() and ch.isdigit() else "")
                self._key(cdp, ch, code, vk, ch, 0)
                time.sleep(0.01)
            return {"ok": True, "typed": len(text)}
        if cmd == "input_key":
            k = parse_key(str(args.get("key", "")))
            if k is None:
                raise BridgeError("bad_key", "모르는 키입니다: %s" % args.get("key"))
            key, code, vk, text, mods = k
            self._key(cdp, key, code, vk, text if not mods & (1 | 2 | 4) else "", mods)
            return {"ok": True, "pressed": str(args.get("key"))}
        # input_mouse: x, y는 화면(CSS) 좌표
        x, y = float(args["x"]), float(args["y"])
        act = str(args.get("action", "click"))
        ev = lambda typ, xx, yy, **kw: cdp.call("Input.dispatchMouseEvent", {"type": typ, "x": xx, "y": yy, **kw}, timeout)  # noqa: E731
        ev("mouseMoved", x, y)
        if act == "hover":
            return {"ok": True}
        if act == "drag":
            x2, y2 = float(args["x2"]), float(args["y2"])
            ev("mousePressed", x, y, button="left", clickCount=1, buttons=1)
            for i in range(1, 11):
                ev("mouseMoved", x + (x2 - x) * i / 10, y + (y2 - y) * i / 10, button="left", buttons=1)
                time.sleep(0.02)
            ev("mouseReleased", x2, y2, button="left", clickCount=1)
            return {"ok": True}
        button = "right" if act == "right" else "left"
        for c in ((1, 2) if act == "double" else (1,)):
            ev("mousePressed", x, y, button=button, clickCount=c, buttons=2 if button == "right" else 1)
            ev("mouseReleased", x, y, button=button, clickCount=c)
        return {"ok": True}

    @staticmethod
    def _key(cdp: Cdp, key: str, code: str, vk: int, text: str, mods: int) -> None:
        base = {"key": key, "code": code, "windowsVirtualKeyCode": vk, "nativeVirtualKeyCode": vk, "modifiers": mods}
        cdp.call("Input.dispatchKeyEvent", {"type": "keyDown" if text else "rawKeyDown", **base, **({"text": text, "unmodifiedText": text} if text else {})})
        cdp.call("Input.dispatchKeyEvent", {"type": "keyUp", **base})

    def evaluate_main(self, expression: str, tab: int | None = None, timeout: float = 30.0) -> dict:
        """페이지의 **기본 세계**(페이지 스크립트와 같은 곳)에서 식을 계산한다. 편집기 자체 객체에 닿아야 하는 web_run과 시험 판정용.
        돌려주는 값: {"value": JSON 값} 또는 {"exception": 설명}."""
        with self._lock:
            try:
                n, t = self._target_of({"tab": tab} if tab is not None else {})
                r = self._cdp(n, t).call("Runtime.evaluate", {"expression": expression, "returnByValue": True, "awaitPromise": True,
                                                              "userGesture": True, "timeout": int(timeout * 1000)}, timeout + 5)
            except (WsError, OSError) as e:
                raise BridgeError("extension_disconnected", "%s와 연결이 끊겼습니다: %s" % (self.LABEL, e)) from None
        if "exceptionDetails" in r:
            d = r["exceptionDetails"]
            return {"exception": str((d.get("exception") or {}).get("description") or d.get("text") or "오류")[:2000]}
        return {"value": (r.get("result") or {}).get("value")}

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

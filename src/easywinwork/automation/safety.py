"""안전 장치: 승인 토큰(danger 동작), 비상정지(전역 단축키), 동작 로그(JSONL).

승인 토큰 검사는 프롬프트가 아니라 이 워커 코드에서 한다. AI가 토큰을 지어내도 실행되지 않는다.
"""
from __future__ import annotations

import datetime as dt
import json
import secrets
import threading
import time
from pathlib import Path

from . import win32 as w

ROOT = Path(__file__).resolve().parents[3]
LOG_DIR = ROOT / "data" / "logs"


# ---------------------------------------------------------------- 승인 토큰
class Approvals:
    """1회용 승인 토큰. 동작(action)·화면(screen)에 묶이고 ttl초 뒤 만료된다."""

    def __init__(self, ttl=120.0):
        self.ttl = ttl
        self._tokens: dict[str, tuple[str, str, float]] = {}
        self._lock = threading.Lock()

    def issue(self, action: str, screen: str = "") -> str:
        tok = secrets.token_urlsafe(16)
        with self._lock:
            self._purge()
            self._tokens[tok] = (action, screen, time.time() + self.ttl)
        return tok

    def consume(self, token: str | None, action: str, screen: str = "") -> bool:
        if not token:
            return False
        with self._lock:
            self._purge()
            rec = self._tokens.get(token)
            if not rec or rec[0] != action or (rec[1] and rec[1] != screen):
                return False
            del self._tokens[token]
            return True

    def _purge(self):
        now = time.time()
        for k in [k for k, v in self._tokens.items() if v[2] < now]:
            del self._tokens[k]


# ---------------------------------------------------------------- 비상정지
class StopSwitch:
    """Ctrl+Alt+Q(전역 단축키) 또는 IPC stop으로 켜진다. 켜지면 모든 도구가 거부된다."""

    HOTKEY_ID = 0xE57

    def __init__(self):
        self.event = threading.Event()
        self.hotkey_ok = False
        self.presses = 0  # 단축키를 누른 횟수(앱이 보고 다른 워커와 AI 작업까지 멈춘다)
        self._tid = 0
        self._thread: threading.Thread | None = None

    @property
    def stopped(self) -> bool:
        return self.event.is_set()

    def stop(self, reason="요청"):
        self.reason = reason
        self.event.set()

    def resume(self):
        self.event.clear()

    def start_hotkey(self, vk=ord("Q"), mods=w.MOD_CONTROL | w.MOD_ALT) -> bool:
        ready = threading.Event()

        def run():
            self._tid = w.GetCurrentThreadId()
            self.hotkey_ok = bool(w.RegisterHotKey(None, self.HOTKEY_ID, mods | w.MOD_NOREPEAT, vk))
            ready.set()
            if not self.hotkey_ok:
                return
            msg = w.wt.MSG()
            while w.GetMessageW(w.ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == w.WM_HOTKEY and msg.wParam == self.HOTKEY_ID:
                    self.presses += 1
                    self.stop("단축키 Ctrl+Alt+Q")
            w.UnregisterHotKey(None, self.HOTKEY_ID)

        self._thread = threading.Thread(target=run, name="eww-hotkey", daemon=True)
        self._thread.start()
        ready.wait(2)
        return self.hotkey_ok

    def close(self):
        if self._tid:
            w.PostThreadMessageW(self._tid, w.WM_QUIT, 0, 0)


# ---------------------------------------------------------------- 동작 로그
class ActionLog:
    def __init__(self, directory: Path | None = LOG_DIR, mask_values=False):
        self.dir = Path(directory) if directory else None
        self.mask = mask_values
        self._lock = threading.Lock()

    def write(self, tool: str, args: dict, result: dict, elapsed: float):
        if not self.dir:
            return
        self.dir.mkdir(parents=True, exist_ok=True)
        rec = {"time": dt.datetime.now().isoformat(timespec="milliseconds"), "tool": tool,
               "args": self._clean(args), "ok": result.get("ok"), "elapsed_ms": int(elapsed * 1000)}
        if not result.get("ok"):
            rec["error"] = result.get("error")
        else:
            rec["result"] = self._clean({k: v for k, v in result.items() if k not in ("ok", "png_base64", "text")})
        path = self.dir / ("actions-%s.jsonl" % dt.date.today().strftime("%Y%m%d"))
        with self._lock, open(path, "a", encoding="utf-8") as fp:
            fp.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")

    def _clean(self, d: dict) -> dict:
        out = {}
        for k, v in d.items():
            if k in ("approval", "token"):
                v = "***"
            elif self.mask and k in ("value", "values", "keyword", "option", "rows", "items"):
                v = "(가림)"
            out[k] = v
        return out

"""내 브라우저에 연결: 사용자가 평소 쓰는(로그인된) Chrome/Edge에 CDP로 붙는다. 명세: doc/WEB_BROWSER.md

- 브라우저의 "이 브라우저 인스턴스에 원격 디버깅 허용" 스위치(chrome://inspect/#remote-debugging, Edge는 edge://inspect)를 **사용자가** 켜면,
  브라우저가 사용자 데이터 폴더에 `DevToolsActivePort`(포트·웹소켓 경로)를 적는다. 이 스위치를 앱이 대신 켜지 않는다(쿠키 탈취를 막는 보안 장치).
- 이 방식에는 `/json/list` 같은 HTTP 주소가 없다(404). 브라우저 전체 웹소켓 하나로 `Target.*` 명령을 보내고 탭마다 세션(flatten)으로 붙는다.
- **연결(웹소켓 접속)할 때마다 브라우저에 "원격 디버깅을 허용하시겠습니까?" 창이 뜬다**(연결 중에도 새 연결마다). 그래서 앱은 브라우저 하나에 연결을
  한 번만 열어 **같은 브라우저의 창들이 함께 쓰고**, 창을 빼거나 새 대화를 시작해도 유지한다(워커의 `browser_root`). 끊기면 사용자에게 다시 허용을
  부탁한다. 허용 창은 앱이 대신 누르지 않는다.
- 사용자가 고른 **창의 탭만** 다룬다(창 번호는 `Browser.getWindowForTarget`으로 알아낸다). 다른 창의 탭은 읽지도 조작하지도 않는다.
"""
from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import time
import unicodedata
from pathlib import Path

from .bridge import BridgeError
from .browser import CANDIDATES
from .cdp import Cdp, CdpBridge, is_internal_url

MIN_MAJOR = 144  # Chrome 공식 문서의 기준. Edge도 같은 값으로 본다(Edge 쪽 최소 버전은 문서로 확인하지 못함)
KINDS = {
    "chrome": {"name": "Chrome", "address": "chrome://inspect/#remote-debugging", "policy": r"SOFTWARE\Policies\Google\Chrome",
               "user_data": ("Google", "Chrome", "User Data")},
    "edge": {"name": "Edge", "address": "edge://inspect/#remote-debugging", "policy": r"SOFTWARE\Policies\Microsoft\Edge",
             "user_data": ("Microsoft", "Edge", "User Data")},
}


# ------------------------------------------------------------------ 상태 확인(읽기 전용: 브라우저 설정은 건드리지 않는다)
def exe_path(kind: str) -> str | None:
    for k, p in CANDIDATES:
        if k == kind and Path(p).is_file():
            return p
    return None


def exe_version(path: str) -> str | None:
    try:
        import win32api

        info = win32api.GetFileVersionInfo(path, "\\")
        ms, ls = info["FileVersionMS"], info["FileVersionLS"]
        return "%d.%d.%d.%d" % (ms >> 16, ms & 0xFFFF, ls >> 16, ls & 0xFFFF)
    except Exception:  # noqa: BLE001
        return None


def user_data_dir(kind: str) -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base).joinpath(*KINDS[kind]["user_data"])


def policy_blocked(kind: str) -> bool:
    """사내 정책 `RemoteDebuggingAllowed`가 0(끔)이면 True. 정책이 없으면 False. (미확인: 막혔을 때 브라우저 쪽 증상)"""
    try:
        import winreg
    except ImportError:  # pragma: no cover
        return False
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(hive, KINDS[kind]["policy"]) as k:
                v, _ = winreg.QueryValueEx(k, "RemoteDebuggingAllowed")
                if int(v) == 0:
                    return True
        except OSError:
            continue
    return False


def switch_flag(user_dir: Path) -> bool | None:
    """`Local State`의 허용 스위치 값(devtools.remote_debugging.user-enabled). 파일이 없거나 못 읽으면 None.
    브라우저는 이 파일을 잠시 뒤에 저장하므로 방금 켠 직후에는 아직 False일 수 있다(그래서 포트 파일을 더 믿는다)."""
    try:
        d = json.loads((user_dir / "Local State").read_text(encoding="utf-8"))
        v = d.get("devtools", {}).get("remote_debugging", {}).get("user-enabled")
        return bool(v) if v is not None else False
    except (OSError, ValueError):
        return None


def live_endpoint(user_dir: Path, timeout: float = 0.5) -> tuple[int, str] | None:
    """`DevToolsActivePort`가 가리키는 포트가 실제로 열려 있으면 (포트, 웹소켓 경로). TCP 연결만 해 보므로 허용 창은 뜨지 않는다."""
    try:
        lines = (user_dir / "DevToolsActivePort").read_text(encoding="utf-8").split()
        port, path = int(lines[0]), lines[1]
    except (OSError, ValueError, IndexError):
        return None
    try:
        socket.create_connection(("127.0.0.1", port), timeout=timeout).close()
    except OSError:
        return None  # 브라우저가 꺼져 있고 파일만 남은 경우
    return port, path


def status(kind: str, user_dir: Path | None = None) -> dict:
    """브라우저 하나의 연결 준비 상태.

    state: not_installed(설치 안 됨) · version_low(버전이 낮음) · blocked(사내 정책으로 차단) · need_setup(스위치를 켜야 함)
           · not_running(켜져 있지만 브라우저가 꺼져 있음) · ready(포트가 열려 있음)
    """
    meta = KINDS[kind]
    exe = exe_path(kind)
    d = {"kind": kind, "name": meta["name"], "address": meta["address"], "installed": bool(exe), "version": None, "state": "not_installed"}
    if not exe:
        return d
    ver = exe_version(exe)
    d["version"] = ver
    try:
        major = int((ver or "0").split(".")[0])
    except ValueError:
        major = 0
    if ver and major < MIN_MAJOR:
        d["state"] = "version_low"
        return d
    if policy_blocked(kind):
        d["state"] = "blocked"
        return d
    ud = Path(user_dir) if user_dir else user_data_dir(kind)
    ep = live_endpoint(ud)
    if ep:
        d.update(state="ready", port=ep[0], path=ep[1])
    elif switch_flag(ud):
        d["state"] = "not_running"
    else:
        d["state"] = "need_setup"
    return d


def all_status(user_dirs: dict | None = None) -> list[dict]:
    return [status(k, (user_dirs or {}).get(k)) for k in KINDS if exe_path(k)]


def launch_browser(kind: str) -> bool:
    """사용자의 브라우저를 그냥 연다(주소 없음). 설정 페이지는 브라우저가 명령줄의 chrome://·edge:// 주소를 막아 앱이 열 수 없다(실험으로 확인)."""
    exe = exe_path(kind)
    if not exe:
        return False
    subprocess.Popen([exe], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
    return True


# ------------------------------------------------------------------ 창 제목 → 탭
_MORE = re.compile(r"\s*(및 페이지 \d+개 더|and \d+ more pages?)\s*$")


def _norm(s: str) -> str:
    return unicodedata.normalize("NFC", s or "").replace("​", "").strip()


def _title_candidates(window_title: str) -> list[str]:
    """창 제목에서 만들 수 있는 현재 탭 제목 후보(Edge는 '제목 - 프로필 - Microsoft Edge')."""
    t = _norm(window_title)
    t = re.sub(r"\s*-\s*(Google Chrome|Microsoft Edge)\s*$", "", t)
    out = [t]
    m = re.match(r"^(.*)\s-\s[^-]{1,40}$", t)  # 뒤쪽 ' - 프로필 이름'
    if m:
        out.append(m.group(1))
    return [_MORE.sub("", x).strip() for x in out]


class _Sess:
    """브라우저 웹소켓 하나 위의 탭 세션. `Cdp`와 같은 겉모양(call·ws·stop_event)."""

    def __init__(self, bridge: "MyBrowserBridge", target_id: str):
        self.bridge, self.tid, self.sid = bridge, target_id, None

    @property
    def ws(self):
        return self.bridge._root.ws

    @property
    def stop_event(self):
        return self.bridge._root.stop_event

    @stop_event.setter
    def stop_event(self, v):
        self.bridge._root.stop_event = v

    def _attach(self) -> str:
        r = self.bridge._root.call("Target.attachToTarget", {"targetId": self.tid, "flatten": True})
        self.sid = r["sessionId"]
        try:
            self.bridge._root.call("Page.enable", {}, 5, session=self.sid)  # 페이지 확인 창이 뜨고 닫히는 것을 알림으로 받는다
        except BridgeError as e:
            if e.code == "timeout":  # 이미 떠 있던 확인 창 때문일 수 있다(실측): 다음 명령 전에 살아났는지 본다
                self.bridge._root.stuck.add(self.sid)
        return self.sid

    def drain(self) -> None:
        self.bridge._root.drain()

    def dialog(self) -> dict | None:
        return self.bridge._root.dialog(self.sid) if self.sid else None

    def is_stuck(self) -> bool:
        return bool(self.sid) and self.bridge._root.is_stuck(self.sid)

    def call(self, method: str, params: dict | None = None, timeout: float = 20.0, guard: bool = True) -> dict:
        for attempt in (0, 1):
            sid = self.sid or self._attach()
            try:
                return self.bridge._root.call(method, params, timeout, session=sid, guard=guard)
            except BridgeError as e:
                if attempt == 0 and e.code == "cdp_error" and "session" in e.message.lower():
                    self.sid = None  # 세션이 사라졌으면 다시 붙어 한 번 더
                    continue
                raise
        raise BridgeError("no_result", "탭 세션을 만들지 못했습니다.")

    def close(self) -> None:  # 연결은 브리지가 닫는다
        pass


class MyBrowserBridge(CdpBridge):
    """실행 중인 사용자 브라우저에 붙는 브리지. `CdpBridge`와 겉모양이 같아 `WebToolbox`가 그대로 쓴다."""

    MODE = "attached"
    LABEL = "내 브라우저"

    def __init__(self, port: int, ws_path: str, title_fn=None, rect_fn=None, window_id: int | None = None, front_fn=None):
        super().__init__(port)
        self.front_fn = front_fn  # 고른 창이 지금 맨 앞인가(제목·위치가 같은 창을 가려낼 때)
        self.ws_path = ws_path
        self.title_fn = title_fn  # 고른 창의 지금 제목(활성 탭을 알아내는 데 쓴다)
        self.rect_fn = rect_fn  # 고른 창의 화면 위치(제목이 같은 창이 여럿일 때 구별)
        self.window_id = window_id
        # 고른 창의 탭이 연 새 창(팝업·새 창으로 열린 링크): 브라우저가 알려 주는 '연 탭'(openerId)으로 확인해 같이 다룬다(2026-12-15).
        # 연결할 때 이미 있던 창은 넣지 않는다(사용자의 다른 창).
        self.extra_windows: set[int] = set()
        self._known_tabs: set[str] | None = None
        self.adopted: list[str] = []  # 새로 넣은 창의 탭 제목(도구 결과로 한 번 알림)
        self._root: Cdp | None = None
        self.owns_connection = True  # False면 여러 창이 함께 쓰는 연결: close()가 끊지 않는다
        self._win_of: dict[str, int] = {}
        self._bounds: dict[int, dict] = {}
        self._ver_cache: dict | None = None

    # ------------------------------------------------------------ 연결
    def connect(self, wait: float = 90.0) -> None:
        """연결을 열고 고른 창을 정한다."""
        self.open(wait)
        self._select_window()
        try:
            allp = self._all_pages(internal=True)  # 연결 때 이미 있던 탭(사용자의 다른 창 포함)
            self._known_tabs = None
            self._adopt_opened(allp, {t["id"]: self._window_of(t["id"], fresh=True) for t in allp})
        except Exception:  # noqa: BLE001 - 첫 도구 호출 때 다시 기억한다
            self._known_tabs = None

    @property
    def connection(self) -> Cdp | None:
        return self._root

    def use_connection(self, root: Cdp) -> None:
        """이미 허용받아 열려 있는 연결을 함께 쓴다(허용 창이 다시 뜨지 않는다)."""
        self._root = root
        self._sess.clear()
        self._ver_t = 0.0
        root.stop_event = self.stop_event

    def open(self, wait: float = 90.0) -> None:
        """웹소켓을 연다. 브라우저에 허용 창이 뜨고, 사용자가 허용할 때까지(최대 wait초) 기다린다."""
        url = "ws://127.0.0.1:%d%s" % (self.port, self.ws_path)
        try:
            self._root = Cdp(url, self.stop_event, connect_timeout=wait)
        except OSError as e:
            raise BridgeError("not_allowed", "브라우저가 연결을 받아 주지 않았습니다(허용 창에서 '허용'을 누르지 않았거나 브라우저가 꺼졌습니다): %s" % e) from None

    def _select_window(self) -> None:
        """고른 창의 번호를 정한다(이미 정해져 있으면 그대로)."""
        if self.window_id is not None:
            return
        pages = self._all_pages(internal=True)  # 어느 창인지 알아낼 때는 설정 같은 안내 탭의 제목도 본다(그 탭이 보이는 창일 수 있다)
        for t in pages:
            self._window_of(t["id"])
        want = _title_candidates(self.title_fn()) if self.title_fn else []
        cands = [t for t in pages if _norm(t["title"]) in want or (not _norm(t["title"]) and self._url_title(t) in want)]
        wins = {self._win_of.get(t["id"]) for t in cands} - {None}
        if len(wins) > 1 and self.rect_fn:
            wins = self._narrow_by_rect(wins)
        if len(wins) > 1 and self.front_fn:
            wins = self._narrow_by_front(wins, cands)
        if not wins:
            raise BridgeError("no_window", "고른 브라우저 창의 탭을 찾지 못했습니다(창 제목: %s)." % (want[0] if want else "?"))
        if len(wins) > 1:
            raise BridgeError("ambiguous_window", "같은 제목의 브라우저 창이 여러 개라 어느 창인지 구별하지 못했습니다. 한 창의 탭 제목을 바꾸거나 다른 창을 닫고 다시 시도하세요.")
        self.window_id = wins.pop()

    @staticmethod
    def _url_title(t: dict) -> str:
        return re.sub(r"^https?://", "", t.get("url", ""))

    def _narrow_by_rect(self, wins: set) -> set:
        try:
            l, t, r, b = self.rect_fn()
        except Exception:  # noqa: BLE001
            return wins
        keep = set()
        for w in wins:
            bd = self._bounds.get(w) or {}
            for scale in self._scales():
                if all(abs(a - c * scale) <= 24 for a, c in ((l, bd.get("left", 1e9)), (t, bd.get("top", 1e9)),
                                                            (r - l, bd.get("width", 1e9)), (b - t, bd.get("height", 1e9)))):
                    keep.add(w)
        return keep or wins

    def _narrow_by_front(self, wins: set, cands: list[dict]) -> set:
        """제목도 위치도 같은 창들: 후보 창의 (지금 보이는) 탭을 하나씩 앞으로 불러 보고, 고른 창이 맨 앞이 되는 것을 찾는다.
        정확히 하나일 때만 정하고, 아니면 그대로 둬서 '구별 못 함'으로 알린다."""
        hit = set()
        for w in wins:
            tab = next((t for t in cands if self._win_of.get(t["id"]) == w), None)
            if tab is None:
                return wins
            try:
                self._root.call("Target.activateTarget", {"targetId": tab["id"]}, timeout=5)
                time.sleep(0.4)
                if self.front_fn():
                    hit.add(w)
            except Exception:  # noqa: BLE001
                return wins
        return hit if len(hit) == 1 else wins

    @staticmethod
    def _scales():
        return (1.0, 1.25, 1.5, 1.75, 2.0, 2.5, 3.0)

    # ------------------------------------------------------------ 겉모양(CdpBridge 대체)
    def _version(self) -> dict | None:
        if self._root is None or self._root.ws.closed:
            return None
        if time.time() - self._ver_t < 1.0:
            return self._ver
        try:
            r = self._root.call("Browser.getVersion", timeout=3)
            self._ver = {"Browser": r.get("product", "")}
        except Exception:  # noqa: BLE001
            self._ver = None
        self._ver_t = time.time()
        return self._ver

    def close(self) -> None:
        root = self._root
        if root is not None and not self.owns_connection and not root.ws.closed:  # 함께 쓰는 연결: 이 창의 탭에서만 손을 뗀다
            root.stop_event = None
            for c, _ in list(self._sess.values()):
                if getattr(c, "sid", None):
                    try:
                        root.call("Target.detachFromTarget", {"sessionId": c.sid}, timeout=3)
                    except Exception:  # noqa: BLE001 - 탭이 이미 닫혔을 수 있다
                        pass
        self._sess.clear()
        if root is not None and self.owns_connection:
            root.close()

    def _all_pages(self, internal: bool = False) -> list[dict]:
        try:
            infos = self._root.call("Target.getTargets")["targetInfos"]
        except BridgeError:
            raise
        except Exception:  # noqa: BLE001
            raise BridgeError("extension_disconnected", "%s와 연결이 끊겼습니다(창이 닫혔을 수 있습니다)." % self.LABEL) from None
        out = []
        for i in infos:
            url = str(i.get("url", ""))
            if i.get("type") != "page" or url.startswith("devtools://") or (not internal and is_internal_url(url)):
                continue
            out.append({"id": i["targetId"], "title": i.get("title", ""), "url": url, "opener": i.get("openerId") or ""})
        return out

    def _window_of(self, tid: str, fresh: bool = False) -> int | None:
        if fresh or tid not in self._win_of:
            try:
                r = self._root.call("Browser.getWindowForTarget", {"targetId": tid})
                self._win_of[tid] = r["windowId"]
                self._bounds[r["windowId"]] = r.get("bounds") or {}
            except BridgeError:
                return None
        return self._win_of.get(tid)

    def _targets(self) -> list[dict]:
        """고른 창의 탭만(활성 탭이 맨 앞). 다른 창의 탭은 목록에도 나오지 않는다."""
        if self._root is None or self._root.ws.closed:
            raise BridgeError("extension_disconnected", "%s와 연결이 끊겼습니다. 다시 연결하려면 브라우저의 허용 창에서 '허용'을 눌러야 합니다." % self.LABEL)
        # 탭은 다른 창으로 끌어 옮길 수 있으므로 매번 다시 확인한다(고른 창의 탭만 다루게)
        allp = self._all_pages()
        wins = {t["id"]: self._window_of(t["id"], fresh=True) for t in allp}
        self._adopt_opened(allp, wins)
        mine = {self.window_id} | self.extra_windows
        pages = [t for t in allp if wins.get(t["id"]) in mine]
        pages.sort(key=lambda t: wins.get(t["id"]) != self.window_id)  # 고른 창의 탭이 먼저
        want = _title_candidates(self.title_fn()) if self.title_fn else []
        act = next((t for t in pages if _norm(t["title"]) in want), None)
        if act:
            pages = [act] + [t for t in pages if t is not act]
        return [{**t, "type": "page"} for t in pages]

    def _adopt_opened(self, allp: list[dict], wins: dict) -> None:
        """고른 창(과 이미 넣은 창)의 탭이 연 새 탭이 다른 창에 있으면 그 창도 다룬다. 처음 본 목록은 '원래 있던 탭'으로 기억만."""
        ids = {t["id"] for t in allp}
        mine = {self.window_id} | self.extra_windows
        if self._known_tabs is None:
            self._known_tabs = ids
            self._foreign = {wins.get(i) for i in ids} - mine - {None}
            return
        foreign = getattr(self, "_foreign", set())
        changed = True
        while changed:  # 새 창의 탭이 또 새 창을 열 수 있다
            changed = False
            mine_tabs = {t["id"] for t in allp if wins.get(t["id"]) in mine}
            for t in allp:
                wid = wins.get(t["id"])
                if t["id"] in self._known_tabs or wid is None or wid in mine or wid in foreign:
                    continue  # 원래 있던 창(사용자의 다른 창)에 들어간 탭이면 그 창을 넘겨받지 않는다
                if t.get("opener") and t["opener"] in mine_tabs:
                    self.extra_windows.add(wid)
                    mine.add(wid)
                    self.adopted.append(t["title"] or t["url"])
                    changed = True
        self._known_tabs |= ids
        self._foreign = (foreign | {wins.get(i) for i in ids}) - mine - {None}

    def _activate(self, t: dict) -> None:
        self._root.call("Target.activateTarget", {"targetId": t["id"]})

    def _conn(self, cdp):
        """다른 출처 프레임 대상 알림을 받는 연결은 브라우저 연결 하나이고, 이 탭은 그 위의 세션 이름으로 가린다."""
        if not cdp.sid:
            cdp._attach()
        return self._root, cdp.sid

    def _cdp(self, n: int, t: dict):
        c = self._sess.get(n)
        if c is None or not isinstance(c[0], _Sess) or c[0].tid != t["id"]:
            c = (_Sess(self, t["id"]), None)
            self._sess[n] = c
        self._root.stop_event = self.stop_event
        return c[0]

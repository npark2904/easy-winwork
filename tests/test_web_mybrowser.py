"""내 브라우저에 연결(N1) 시험.

- 감지(status): 가짜 사용자 데이터 폴더로 확인한다. 사용자의 실제 브라우저 설정은 건드리지 않는다(읽기만).
- 연결: **임시 프로필**의 Chrome·Edge를 화면 밖 창으로 띄우고, 허용 스위치를 시험이 임시 프로필의 `Local State`에 미리 써 둔다
  (앱은 사용자 프로필에 이것을 하지 않는다). 브라우저가 띄우는 허용 창은 **시험이 띄운 임시 브라우저에 한해** UI 자동화(invoke, 마우스 없음)로 누른다.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import pytest

from easywinwork.automation.safety import Approvals, StopSwitch
from easywinwork.web import browser as B
from easywinwork.web import mybrowser as M
from easywinwork.web.bridge import BridgeError
from easywinwork.web.tools import WebToolbox

ROOT = Path(__file__).resolve().parents[1]
PAGE = (ROOT / "webext" / "testpage" / "index.html").as_uri()
BROWSERS = [(k, p) for k, p in B.CANDIDATES if Path(p).is_file()]
SEEDED = {"devtools": {"remote_debugging": {"user-enabled": True}}}


# ---------------------------------------------------------------------------- 감지(상태)
def test_status_states(tmp_path, monkeypatch):
    monkeypatch.setattr(M, "exe_path", lambda kind: r"C:\fake\browser.exe")
    monkeypatch.setattr(M, "exe_version", lambda p: "158.0.1.0")
    monkeypatch.setattr(M, "policy_blocked", lambda kind: False)
    # 스위치가 꺼진 새 프로필
    assert M.status("chrome", tmp_path)["state"] == "need_setup"
    # 스위치는 켰지만 브라우저가 꺼져 있음(포트 파일 없음)
    (tmp_path / "Local State").write_text(json.dumps(SEEDED), encoding="utf-8")
    assert M.status("chrome", tmp_path)["state"] == "not_running"
    # 포트 파일은 있지만 아무도 듣지 않음(꺼진 브라우저의 낡은 파일)
    (tmp_path / "DevToolsActivePort").write_text("1\n/devtools/browser/x", encoding="utf-8")
    assert M.status("chrome", tmp_path)["state"] == "not_running"
    # 실제로 듣는 포트가 있으면 ready
    import socket

    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]
    (tmp_path / "DevToolsActivePort").write_text("%d\n/devtools/browser/abc" % port, encoding="utf-8")
    st = M.status("edge", tmp_path)
    srv.close()
    assert st["state"] == "ready" and st["port"] == port and st["path"] == "/devtools/browser/abc"
    # 버전이 낮음 · 정책 차단 · 설치 안 됨
    monkeypatch.setattr(M, "exe_version", lambda p: "143.0.0.0")
    assert M.status("chrome", tmp_path)["state"] == "version_low"
    monkeypatch.setattr(M, "exe_version", lambda p: "158.0.1.0")
    monkeypatch.setattr(M, "policy_blocked", lambda kind: True)
    assert M.status("chrome", tmp_path)["state"] == "blocked"
    monkeypatch.setattr(M, "exe_path", lambda kind: None)
    assert M.status("chrome", tmp_path)["state"] == "not_installed"


def test_switch_flag_and_missing_files(tmp_path):
    assert M.switch_flag(tmp_path) is None  # 파일 없음
    (tmp_path / "Local State").write_text("{}", encoding="utf-8")
    assert M.switch_flag(tmp_path) is False
    (tmp_path / "Local State").write_text(json.dumps(SEEDED), encoding="utf-8")
    assert M.switch_flag(tmp_path) is True
    (tmp_path / "Local State").write_text("깨진 파일", encoding="utf-8")
    assert M.switch_flag(tmp_path) is None
    assert M.live_endpoint(tmp_path) is None


def test_window_title_candidates():
    f = M._title_candidates
    assert f("EasyWinWork 웹 시험 페이지 - Google Chrome") == ["EasyWinWork 웹 시험 페이지"]
    # Edge: '제목 및 페이지 N개 더 - 프로필 - Microsoft Edge'(이름 사이에 보이지 않는 글자가 낀다)
    c = f("메일함 및 페이지 3개 더 - 프로필 1 - Microsoft\u200b Edge")
    assert "메일함" in c
    assert "메일함" in f("메일함 - 프로필 1 - Microsoft\u200b Edge")


# ---------------------------------------------------------------------------- 실제 브라우저(임시 프로필)
def _procs(prof: Path) -> list[tuple[int, str]]:
    ps = ("Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*%s*' -and $_.Name -match 'chrome|msedge' } | "
          "ForEach-Object { '' + $_.ProcessId + ' ' + $_.Name }" % prof.name)
    out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True).stdout.split("\n")
    return [(int(x.split()[0]), x.split()[1]) for x in out if x.strip()]


def kill_profile(prof: Path):
    for pid, _ in _procs(prof):
        subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True)


class Clicker(threading.Thread):
    """시험이 띄운 임시 브라우저의 허용 창에서 '허용'을 누른다(UIA invoke, 마우스를 쓰지 않음). 앱 코드는 이것을 하지 않는다."""

    def __init__(self, prof: Path):
        super().__init__(daemon=True)
        self.prof, self.stop, self.clicks = prof, False, 0

    def run(self):
        from pywinauto import Desktop

        while not self.stop:
            try:
                pids = {p for p, _ in _procs(self.prof)}
                for w in Desktop(backend="uia").windows():
                    if w.process_id() not in pids:
                        continue
                    ds = w.descendants()
                    if not any("원격 디버깅을 허용" in (c.window_text() or "") for c in ds if c.element_info.control_type in ("Text", "Window")):
                        continue
                    for c in ds:
                        if c.element_info.control_type == "Button" and c.window_text() == "허용":
                            c.invoke()
                            self.clicks += 1
            except Exception:  # noqa: BLE001
                pass
            time.sleep(0.4)


def _window_titles(prof: Path) -> list[str]:
    import win32gui
    import win32process

    pids = {p for p, _ in _procs(prof)}
    out = []

    def cb(h, _):
        if win32gui.IsWindowVisible(h) and win32gui.GetClassName(h) == "Chrome_WidgetWin_1":
            if win32process.GetWindowThreadProcessId(h)[1] in pids and win32gui.GetWindowText(h):
                out.append((h, win32gui.GetWindowText(h)))

    win32gui.EnumWindows(cb, None)
    return out


@pytest.fixture(params=BROWSERS or [("none", "")], ids=lambda p: p[0])
def running(request):
    kind, exe = request.param
    if not exe:
        pytest.skip("Edge/Chrome 없음")
    prof = Path(tempfile.mkdtemp(prefix="eww-mine-"))
    (prof / "Local State").write_text(json.dumps(SEEDED), encoding="utf-8")
    subprocess.Popen([exe, "--user-data-dir=" + str(prof), "--no-first-run", "--no-default-browser-check", "--disable-sync",
                      "--window-position=-2400,100", "--window-size=900,700", PAGE],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    clicker = Clicker(prof)
    try:
        for _ in range(60):
            if M.live_endpoint(prof):
                break
            time.sleep(0.3)
        assert M.live_endpoint(prof), "스위치를 미리 써 둔 프로필에서 포트 파일이 생기지 않았다"
        yield kind, prof, clicker
    finally:
        clicker.stop = True
        kill_profile(prof)
        shutil.rmtree(prof, ignore_errors=True)


def test_attach_real_browser_window_scope(running):
    kind, prof, clicker = running
    port, path = M.live_endpoint(prof)
    for _ in range(40):  # 창 제목이 페이지 제목이 될 때까지
        wins = [w for w in _window_titles(prof) if "웹 시험 페이지" in w[1]]
        if wins:
            break
        time.sleep(0.3)
    assert wins, _window_titles(prof)
    hwnd = wins[0][0]
    import win32gui

    clicker.start()
    bridge = M.MyBrowserBridge(port, path, title_fn=lambda: win32gui.GetWindowText(hwnd))
    ap = Approvals()
    tb = WebToolbox(bridge, approvals=ap, stop=StopSwitch())
    try:
        bridge.connect(wait=60)
        assert clicker.clicks >= 1  # 연결마다 허용 창이 떴다
        # 같은 브라우저의 다른 창(다른 제목)을 하나 더 만든다 → 고른 창의 탭이 아니므로 목록에 나오면 안 된다
        other = bridge._root.call("Target.createTarget", {"url": "data:text/html,<title>다른 창 탭</title>x", "newWindow": True})["targetId"]
        time.sleep(1.0)
        st = tb.call("web_state")
        assert st["ok"] and st["extension"]["mode"] == "attached"
        titles = [t["title"] for t in st["tabs"]]
        assert titles and all("웹 시험 페이지" in t for t in titles), titles
        # 번호를 알아낼 수 없는 다른 창 탭은 직접 지정해도 거절된다
        assert tb.call("web_use_tab", {"tab": 99})["error"]["code"] == "no_tab"
        # 고른 창의 탭이 연 새 창(팝업)은 '연 탭' 정보로 확인해 같이 다룬다(2026-12-15)
        tid = bridge._targets()[0]["id"]
        sid = bridge._root.call("Target.attachToTarget", {"targetId": tid, "flatten": True})["sessionId"]
        bridge._root.call("Runtime.evaluate", {"expression": "window.open(location.href + '?popup', '_blank', 'popup,width=400,height=300')",
                                               "userGesture": True}, session=sid)
        time.sleep(1.5)
        st2 = tb.call("web_state")
        assert len(st2["tabs"]) == len(st["tabs"]) + 1 and st2.get("adopted_windows"), st2
        assert all("다른 창 탭" not in t["title"] for t in st2["tabs"])  # 앞에서 만든(연 탭이 없는) 다른 창은 여전히 빠짐
        # 일반 흐름: 스냅샷 → 입력(승인 후) → 검증
        sn = tb.call("web_snapshot")
        assert sn["ok"]
        buyer = next(e for e in sn["elements"] if e.get("name") == "buyer")
        assert tb.call("web_fill", {"ref": buyer["ref"], "text": "가상바이어"})["error"]["code"] == "needs_approval"
        tok = ap.issue("web_session:'%s' 탭에서 클릭·입력을 시작(10분간)" % tb._title())
        r = tb.call("web_fill", {"ref": buyer["ref"], "text": "가상바이어", "approval": tok})
        assert r["ok"] and r["verified"] and r["value"] == "가상바이어"
        pw = next(e for e in sn["elements"] if e.get("secret"))
        assert tb.call("web_fill", {"ref": pw["ref"], "text": "x"})["error"]["code"] == "secret"
        # 연결을 끊으면 안내가 '다시 허용'을 말한다
        bridge._root.close()
        err = tb.call("web_state")
        assert not err["ok"] and err["error"]["code"] == "extension_disconnected" and "허용" in err["error"]["message"]
        del other
    finally:
        bridge.close()


def test_ambiguous_window_is_refused(running):
    """제목이 같은 창이 둘이면 어느 쪽인지 알 수 없으므로 연결을 거절한다(엉뚱한 창을 조작하지 않기 위해)."""
    kind, prof, clicker = running
    port, path = M.live_endpoint(prof)
    clicker.start()
    bridge = M.MyBrowserBridge(port, path, title_fn=lambda: "EasyWinWork 웹 시험 페이지 (가상 데이터)")
    try:
        # 연결만 먼저(창 선택 없이), 같은 페이지를 새 창으로 한 번 더 연다
        bridge._root = M.Cdp("ws://127.0.0.1:%d%s" % (port, path), None, connect_timeout=60)
        bridge._root.call("Target.createTarget", {"url": PAGE, "newWindow": True})
        time.sleep(1.5)
        with pytest.raises(BridgeError) as ei:
            bridge._select_window()
        assert ei.value.code == "ambiguous_window"
    finally:
        bridge.close()


def test_session_connect_my_browser_with_real_worker(running):
    """AgentSession → 실제 워커 프로세스 → 내 브라우저(임시 프로필) 연결. 고른 창의 탭만 보이고, 같은 창을 또 더하면 권한만 바뀐다."""
    from easywinwork.agent import session as S
    from easywinwork.agent.settings import Settings

    class NullIO:
        def event(self, e): ...

    kind, prof, clicker = running
    for _ in range(40):
        wins = [w for w in _window_titles(prof) if "웹 시험 페이지" in w[1]]
        if wins:
            break
        time.sleep(0.3)
    assert wins
    hwnd, title = wins[0]
    clicker.start()
    ses = S.AgentSession(NullIO(), Settings())
    try:
        assert S.browser_kind(hwnd) == kind
        res = ses.connect_my_browser(hwnd, title, wait=60, status_fn=lambda k: M.status(k, prof))
        assert res["connected"] and res["web"] and res["access"] == "write"
        t = ses.targets[0]
        assert t.web and t.hwnd == hwnd and t.program in ("Chrome", "Edge")
        names = {d["name"] for d in t.client.request("list_tools")}
        assert "web_state" in names and "win_state" not in names
        st = t.client.request("call_tool", name="web_state", args={})
        assert st["ok"] and st["extension"]["mode"] == "attached" and len(st["tabs"]) == 1
        again = ses.connect_my_browser(hwnd, title, status_fn=lambda k: M.status(k, prof))
        assert again["already"] and len(ses.targets) == 1

        # 같은 브라우저의 다른 창을 더하거나 뺐다가 다시 더해도 허용 창은 다시 뜨지 않는다
        clicks = clicker.clicks
        subprocess.Popen([dict(BROWSERS)[kind], "--user-data-dir=" + str(prof), "--new-window",
                          "data:text/html,<meta charset=utf-8><title>둘째 창 시험</title>x"],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(40):
            second = [w for w in _window_titles(prof) if "둘째 창 시험" in w[1]]
            if second:
                break
            time.sleep(0.3)
        assert second
        h2, title2 = second[0]
        r2 = ses.connect_my_browser(h2, title2, wait=20, status_fn=lambda k: M.status(k, prof))
        t2 = ses.find_target(r2["name"])
        st2 = t2.client.call_tool("web_state")
        assert st2["ok"] and [x["title"] for x in st2["tabs"]] == ["둘째 창 시험"], st2
        assert [x["title"] for x in t.client.call_tool("web_state")["tabs"]] != ["둘째 창 시험"]
        assert ses.remove_target(t.name) and t2.client.call_tool("web_state")["ok"]
        ses.clear_targets()  # 새 대화를 시작해도 연결은 남는다
        r3 = ses.connect_my_browser(hwnd, title, wait=20, status_fn=lambda k: M.status(k, prof))
        assert ses.find_target(r3["name"]).client.call_tool("web_state")["ok"]
        assert clicker.clicks == clicks, "허용 창이 다시 떴다"
    finally:
        ses.close()


class FakeRoot:
    """허용 창 없이 연결 횟수만 세는 가짜 브라우저 연결."""

    def __init__(self):
        self.ws = type("W", (), {"closed": False})()
        self.stop_event = None

    def call(self, method, params=None, timeout=20.0, session=None):
        return {}

    def close(self):
        self.ws.closed = True


def test_worker_opens_one_browser_connection_for_all_windows(monkeypatch):
    """허용 창은 연결할 때마다 뜨므로, 같은 브라우저의 창을 여러 개 붙여도 연결은 한 번만 연다."""
    from easywinwork.automation.worker import Worker

    opened = []

    def open_(self, wait=90.0):
        self._root = FakeRoot()
        opened.append(self._root)

    monkeypatch.setattr(M.MyBrowserBridge, "open", open_)
    monkeypatch.setattr(M.MyBrowserBridge, "_select_window", lambda self: None)
    monkeypatch.setattr(M.MyBrowserBridge, "_version", lambda self: {"Browser": "Chrome/150"})
    wk = Worker("generic", log_dir=None, hotkey=False)
    for h in (11, 22):
        assert wk.m_attach_mybrowser(1, "/devtools/browser/a", h)["connected"]
    assert len(opened) == 1 and wk.m_browser_state(1, "/devtools/browser/a")["open"]
    wk.m_stop()  # 앞서 누른 중지가 창 추가를 막지 않는다
    assert wk.m_attach_mybrowser(1, "/devtools/browser/a", 33)["connected"] and len(opened) == 1
    wk.m_detach_window(11)
    assert wk.m_call_tool("web_state", {}, window=11)["error"]["code"] == "no_window"
    assert not opened[0].ws.closed  # 창을 빼도 연결은 둔다
    assert wk.m_attach_mybrowser(1, "/devtools/browser/b", 44)["connected"] and len(opened) == 2  # 브라우저를 다시 켠 경우
    assert opened[0].ws.closed
    wk.m_shutdown()
    assert opened[1].ws.closed


def test_session_shares_one_browser_worker(monkeypatch):
    from easywinwork.agent import session as S
    from easywinwork.agent.settings import Settings

    class NullIO:
        def event(self, e): ...

    launched = []

    class Fake:
        def __init__(self):
            self.log, self.closed = [], False

        def request(self, method, **kw):
            self.log.append((method, kw))
            return {"connected": True, "extension": {"browser": "chrome"}} if method == "attach_mybrowser" else {}

        control = request

        def close(self):
            self.closed = True

    monkeypatch.setattr(S, "browser_kind", lambda h: "chrome")
    monkeypatch.setattr(S, "launch_worker", lambda *a, **k: launched.append(Fake()) or launched[-1])
    ready = lambda k: {"state": "ready", "port": 1, "path": "/p", "name": "Chrome"}  # noqa: E731
    ses = S.AgentSession(NullIO(), Settings())
    a = ses.connect_my_browser(11, "가", status_fn=ready)
    b = ses.connect_my_browser(22, "나", status_fn=ready)
    assert len(launched) == 1 and len(ses.targets) == 2 and ses.clients == [launched[0]]
    ses.find_target(a["name"]).client.call_tool("web_state")
    assert launched[0].log[-1] == ("call_tool", {"name": "web_state", "args": {}, "window": 11})
    ses.remove_target(b["name"])
    assert launched[0].log[-1] == ("detach_window", {"window": 22}) and not launched[0].closed
    ses.clear_targets()
    assert not launched[0].closed
    ses.connect_my_browser(11, "가", status_fn=ready)
    assert len(launched) == 1 and ses.clients == [launched[0]]
    ses.close()
    assert launched[0].closed


def test_reference_browser_uses_web_mode_and_general_mode_is_read_only(monkeypatch):
    from easywinwork.agent import session as S
    from easywinwork.agent.settings import Settings

    class NullIO:
        def event(self, e): ...

    class Fake:
        elevated = False

        def request(self, method, **kw):
            if method == "attach_mybrowser":
                return {"connected": True, "extension": {"browser": "chrome"}}
            return {"title": "Jira", "adapter": "가짜"} if method == "attach_generic" else {}

        control = request

        def close(self): ...

    state = {"state": "ready", "port": 1, "path": "/p", "name": "Chrome"}
    monkeypatch.setattr(S, "browser_kind", lambda h: "chrome")
    monkeypatch.setattr(S, "is_browser_window", lambda h: True)
    monkeypatch.setattr(S, "is_excel_window", lambda h: False)
    monkeypatch.setattr(S, "launch_worker", lambda *a, **k: Fake())
    monkeypatch.setattr(M, "status", lambda kind, user_dir=None: state)
    ses = S.AgentSession(NullIO(), Settings())
    monkeypatch.setattr(ses, "window_name", lambda h, app: "Chrome")
    r = ses.add_target(11, None, title_hint="가", access="read")  # 참조: 설정이 켜져 있으면 웹 모드(읽기 전용)
    t = ses.find_target(r["name"])
    assert t.web and t.access == "read" and r["access"] == "read"

    state["state"] = "need_setup"  # 꺼져 있으면 안내 없이 화면 읽기
    r = ses.add_target(22, None, title_hint="나", access="read")
    assert not ses.find_target(r["name"]).web and "limited" not in r

    r = ses.add_target(33, None, title_hint="다", access="write")  # 일반 모드 브라우저의 조작 요청은 읽기로
    t = ses.find_target(r["name"])
    assert r["limited"] and r["access"] == "read" and t.access == "read"
    assert ses.set_access(t.name, "write") and t.access == "read"
    ses.settings.allow_general_browser = True
    assert ses.set_access(t.name, "write") and t.access == "write"


def test_session_refuses_when_switch_is_off(tmp_path, monkeypatch):
    from easywinwork.agent import session as S
    from easywinwork.agent.settings import Settings
    from easywinwork.automation.client import WorkerError

    class NullIO:
        def event(self, e): ...

    monkeypatch.setattr(S, "browser_kind", lambda h: "chrome")
    ses = S.AgentSession(NullIO(), Settings())
    with pytest.raises(WorkerError) as ei:
        ses.connect_my_browser(123456, "창", status_fn=lambda k: {"state": "need_setup", "name": "Chrome", "kind": k})
    assert ei.value.code == "browser_not_ready"
    monkeypatch.setattr(S, "browser_kind", lambda h: None)
    with pytest.raises(WorkerError) as ei:
        ses.connect_my_browser(123457, "창")
    assert ei.value.code == "not_chrome_edge"


def test_window_showing_new_tab_page_connects(running):
    """새 탭 화면(chrome://newtab, edge://newtab)만 보이는 창도 연결되고, 그 탭에서 주소를 열 수 있다.
    설정 같은 다른 안내 탭만 있는 창은 연결은 되지만 조작할 탭이 없다."""
    import win32gui

    kind, prof, clicker = running
    port, path = M.live_endpoint(prof)
    scheme = "edge" if kind == "edge" else "chrome"
    clicker.start()
    for url, operable in ((scheme + "://newtab/", True), (scheme + "://version/", False)):
        bridge = M.MyBrowserBridge(port, path)
        ap = Approvals()
        tb = WebToolbox(bridge, approvals=ap, stop=StopSwitch())
        try:
            bridge._root = M.Cdp("ws://127.0.0.1:%d%s" % (port, path), tb.stop.event, connect_timeout=60)
            before = {h for h, _ in _window_titles(prof)}
            bridge._root.call("Target.createTarget", {"url": url, "newWindow": True})
            new = []
            for _ in range(40):
                time.sleep(0.3)
                new = [w for w in _window_titles(prof) if w[0] not in before]
                if new:
                    break
            assert new, _window_titles(prof)
            time.sleep(1.0)
            hwnd = new[0][0]
            bridge.title_fn = lambda h=hwnd: win32gui.GetWindowText(h)
            bridge._select_window()  # 예전에는 여기서 '탭을 찾지 못했습니다'
            st = tb.call("web_state")
            assert st["ok"]
            if not operable:
                assert st["tabs"] == []
                err = tb.call("web_snapshot")
                assert err["error"]["code"] == "no_tab" and "안내 화면" in err["error"]["message"]
                continue
            assert len(st["tabs"]) == 1, st["tabs"]
            assert tb.call("web_snapshot")["ok"]
            need = tb.call("web_navigate", {"url": "https://example.invalid/"})
            assert need["error"]["code"] == "needs_approval", need
        finally:
            bridge.close()


def test_tab_dragged_to_another_window_leaves_the_chosen_window():
    """고른 창의 탭을 다른 창으로 끌어내면 그 탭은 더 이상 대상이 아니고, 끌어온 탭은 대상이 된다."""
    where = {"A": 1, "B": 1, "C": 2}

    class Root(FakeRoot):
        def call(self, method, params=None, timeout=20.0, session=None):
            if method == "Target.getTargets":
                return {"targetInfos": [{"targetId": t, "type": "page", "title": t, "url": "https://example.test/" + t} for t in where]}
            if method == "Browser.getWindowForTarget":
                return {"windowId": where[params["targetId"]], "bounds": {}}
            return {}

    b = M.MyBrowserBridge(1, "/devtools/browser/a", window_id=1)
    b._root = Root()
    assert {t["id"] for t in b._targets()} == {"A", "B"}
    where["B"], where["C"] = 2, 1  # B를 다른 창으로, C를 고른 창으로
    assert {t["id"] for t in b._targets()} == {"A", "C"}


def test_window_opened_by_chosen_tab_is_adopted_but_existing_windows_are_not():
    """2026-12-15: 고른 창(1)의 탭 A가 연 새 창(3)은 같이 다루고, 연결 때 이미 있던 창(2)과 연 탭이 없는 새 창(4)은 다루지 않는다."""
    tabs = {"A": (1, ""), "B": (2, "")}

    class Root(FakeRoot):
        def call(self, method, params=None, timeout=20.0, session=None):
            if method == "Target.getTargets":
                return {"targetInfos": [{"targetId": t, "type": "page", "title": t, "url": "https://example.test/" + t, "openerId": o}
                                        for t, (w, o) in tabs.items()]}
            if method == "Browser.getWindowForTarget":
                return {"windowId": tabs[params["targetId"]][0], "bounds": {}}
            return {}

    b = M.MyBrowserBridge(1, "/devtools/browser/a", window_id=1)
    b._root = Root()
    assert {t["id"] for t in b._targets()} == {"A"}
    tabs["P"] = (3, "A")  # A가 연 팝업 창
    tabs["Q"] = (4, "")  # 사용자가 따로 연 새 창
    tabs["R"] = (2, "A")  # A가 열었지만 원래 있던 창(2)에 들어간 탭 → 창 2 전체를 넘겨받지 않게, 새 창만
    got = {t["id"] for t in b._targets()}
    assert "P" in got and "Q" not in got and b.adopted == ["P"], (got, b.adopted)
    assert "B" not in got
    tabs["S"] = (5, "P")  # 팝업이 또 연 창
    assert "S" in {t["id"] for t in b._targets()}


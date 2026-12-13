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
    finally:
        ses.clear_targets()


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

"""일반 모드(화면 지도 없는 프로그램) 시험: MockApp을 지도 없이 조작한다.

실제 입력 장치는 쓰지 않고 창 메시지로만 동작해야 한다(포커스·커서 불변도 확인).
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt

import pytest

from conftest import fake_real_input, wait_until
from easywinwork.automation import win32 as w
from easywinwork.automation.adapters import detect_adapter
from easywinwork.automation.generic import GenericToolbox

pytestmark = pytest.mark.mockapp


def cursor():
    p = wt.POINT()
    ctypes.windll.user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


@pytest.fixture
def gen(mock):
    g = GenericToolbox()
    g.attach(mock.frame)
    return g, mock


def approve(g, res):
    """needs_approval 응답의 action으로 토큰을 만들어 준다(사용자 승인 흉내)."""
    assert res["ok"] is False and res["error"]["code"] == "needs_approval", res
    return g.approvals.issue(res["error"]["action"], "")


def wide_edit(g):
    """글자 수 제한이 없을 법한 넓은 입력칸."""
    return next(c for c in g.call("win_controls")["controls"] if c["kind"] == "edit" and c.get("enabled", True) and c["pos"][2] >= 100)


def test_detect_adapter_mockapp(mock):
    r = detect_adapter(mock.frame, with_uia=False)
    st = {c["adapter"]: c["status"] for c in r["candidates"]}
    assert st["win32"] in ("ready", "partial")
    assert st["vision"] == "ready"
    assert "Win32" in r["summary"]


def test_tools_listed_and_state(gen):
    g, mock = gen
    s = g.call("win_state")
    assert s["ok"] and s["windows"] and s["session_approved"] is False
    assert g.call("win_nope")["error"]["code"] == "unsupported"


def test_controls_and_read(gen):
    g, mock = gen
    res = g.call("win_controls")
    assert res["ok"] and res["controls"]
    kinds = {c["kind"] for c in res["controls"]}
    assert "edit" in kinds
    ed = next(c for c in res["controls"] if c["kind"] == "edit")
    r = g.call("win_read", {"control": ed["n"]})
    assert r["ok"] and "text" in r
    assert g.call("win_read", {"control": 9999})["error"]["code"] == "not_found"


def test_type_needs_session_approval_then_verified_and_no_foreground_change(gen):
    g, mock = gen
    ed = wide_edit(g)
    fg0, cur0 = w.fg(), cursor()
    r = g.call("win_type", {"text": "가상값 abc 12", "control": ed["n"], "replace": True})
    tok = approve(g, r)
    assert "win_session" in r["error"]["action"]
    r = g.call("win_type", {"text": "가상값 abc 12", "control": ed["n"], "replace": True, "approval": tok})
    assert r["ok"], r
    assert r["verified"] is True and r["value"] == "가상값 abc 12"
    # 승인은 10분간 유지 → 두 번째는 토큰 없이
    r2 = g.call("win_type", {"text": "XY", "control": ed["n"], "replace": True})
    assert r2["ok"] and r2["value"] == "XY"
    assert w.fg() == fg0 and cursor() == cur0, "사용자의 포커스·마우스를 건드렸다"


def test_newline_refused(gen):
    g, _ = gen
    ed = wide_edit(g)
    r = g.call("win_type", {"text": "a\nb", "control": ed["n"]})
    assert r["error"]["code"] == "bad_args"


def test_enter_free_but_save_combo_and_danger_click_need_individual_approval(gen, monkeypatch):
    """낱개 Enter는 세션 승인 뒤 따로 묻지 않는다(2026-12-15 사용자 결정). 저장 같은 조합키와 위험 글자 클릭은 그대로 따로 승인."""
    g, mock = gen
    ed = wide_edit(g)
    # 세션 승인부터
    r = g.call("win_key", {"key": "tab", "control": ed["n"]})
    assert g.call("win_key", {"key": "tab", "control": ed["n"], "approval": approve(g, r)})["ok"]
    # Enter는 세션 승인만으로 된다
    r = g.call("win_key", {"key": "enter", "control": ed["n"]})
    assert r["ok"] and r["key"] == "enter", r
    # Ctrl+S(저장)는 세션 승인이 있어도 따로 승인
    assert g.call("win_key", {"key": "ctrl+s", "control": ed["n"]})["error"]["code"] == "needs_foreground"  # 실제 입력 설정이 꺼져 있으면 승인 전에 거절
    fake_real_input(g, monkeypatch)
    r = g.call("win_key", {"key": "ctrl+s", "control": ed["n"]})
    assert r["error"]["code"] == "needs_approval" and "CTRL+S" in r["error"]["action"], r
    # 위험 글자 label의 클릭도 따로 승인(승인 없이는 클릭이 가지 않는다)
    btn = next(c for c in g.call("win_controls")["controls"] if c["kind"] == "button")
    r = g.call("win_click", {"label": "저장 버튼", "control": btn["n"]})
    assert r["error"]["code"] == "needs_approval" and "저장" in r["error"]["action"]
    # 엉뚱한 토큰은 거부
    bad = g.approvals.issue("win_click:다른 것", "")
    r = g.call("win_click", {"label": "저장 버튼", "control": btn["n"], "approval": bad})
    assert r["error"]["code"] == "needs_approval"


def test_secret_and_bad_args(gen):
    g, _ = gen
    assert g.call("win_click", {"label": "x"})["error"]["code"] == "bad_args"
    assert g.call("win_click", {"label": "x", "x": 5, "y": 5})["error"]["code"] == "need_screenshot"
    assert g.call("win_key", {"key": "f13"})["error"]["code"] == "bad_args"


def test_screenshot_and_coordinate_click_maps_to_control(gen):
    """그림 좌표로 입력칸을 클릭하면 그 칸에 키보드 초점이 간다(= 좌표 변환이 맞다)."""
    g, mock = gen
    shot = g.call("win_screenshot", {"max_side": 600})
    assert shot["ok"] and shot["png_base64"]
    ed = wide_edit(g)
    x, y, cw, ch = ed["pos"]
    s = g.shot
    k = s["shown_w"] / s["src_w"]
    px, py = (x + cw / 2) * k, (y + ch / 2) * k
    r = g.call("win_click", {"label": "입력칸", "x": px, "y": py})
    tok = approve(g, r)
    r = g.call("win_click", {"label": "입력칸", "x": px, "y": py, "approval": tok})
    assert r["ok"], r
    # 클릭한 칸이 가장 깊은 자식 창으로 맞았는지: 직전 클릭 위치로 typing 대상을 풀면 그 칸이어야 한다
    h, explicit = g._typing_target(None)[:2]
    assert h == g.ctrls[ed["n"]] and explicit is False
    r = g.call("win_type", {"text": "좌표입력"})
    assert r["ok"] and "좌표입력" in r.get("value", "")


def test_zoom_region(gen):
    g, _ = gen
    g.call("win_screenshot")
    r = g.call("win_screenshot", {"region": [0, 0, 200, 150], "max_side": 400})
    assert r["ok"] and r["w"] <= 400
    assert g.call("win_screenshot", {"region": [0, 0, 5, 5]})["ok"]


def test_stop_switch_blocks(gen):
    g, _ = gen
    g.stop.stop("시험")
    assert g.call("win_state")["error"]["code"] == "stopped"
    g.stop.resume()
    assert g.call("win_state")["ok"]


# ---------------------------------------------------------------- 에이전트 층 + 워커 프로세스 통합
class _IO:
    def __init__(self, approve=True):
        self.events, self.approvals, self._ok = [], [], approve

    def event(self, ev):
        self.events.append(ev)

    def ask(self, q, options):
        return options[0] if options else ""

    def approve(self, title, lines, reject="action"):
        self.approvals.append((title, lines))
        return self._ok, "" if self._ok else "하지 마세요"


def test_executor_generic_end_to_end(mock):
    """실제 워커(일반 모드) + 실행층: 도구 목록, 승인 흐름(조작 시작 → 저장 조합키), 거절 시 실행 안 됨."""
    import json

    from easywinwork.agent.toolexec import Target, ToolExecutor
    from easywinwork.automation.client import launch_worker

    client = launch_worker("normal", "generic", hotkey=False)
    try:
        res = client.request("attach_generic", hwnd=mock.frame)
        assert res["generic"] and "Win32" in res["adapter"]
        io = _IO(approve=True)
        ex = ToolExecutor([Target("프로그램", client, "일반 모드", generic=True)], io)
        names = {s.name for s in ex.specs()}
        assert "win_click" in names and "win_screenshot" in names
        assert "propose_plan" not in names and "pick_target" not in names and "get_state" not in names
        assert all("approval" not in s.input_schema.get("properties", {}) for s in ex.specs())

        ctl = json.loads(ex.run("win_controls", {}).text)["controls"]
        ed = next(c for c in ctl if c["kind"] == "edit" and c.get("enabled", True) and c["pos"][2] >= 100)
        out = ex.run("win_type", {"text": "실행층 시험", "control": ed["n"], "replace": True})
        r = json.loads(out.text)
        assert r["ok"] and r["verified"] is True
        assert len(io.approvals) == 1 and "조작" in io.approvals[0][0] + " ".join(io.approvals[0][1]) or io.approvals
        # Enter는 세션 승인 뒤 따로 묻지 않는다(2026-12-15 사용자 결정)
        r = json.loads(ex.run("win_key", {"key": "tab", "control": ed["n"]}).text)
        assert r["ok"]
        n0 = len(io.approvals)
        r = json.loads(ex.run("win_key", {"key": "enter", "control": ed["n"]}).text)
        assert r["ok"] and len(io.approvals) == n0
        # 거절
        io2 = _IO(approve=False)
        ex2 = ToolExecutor([Target("프로그램", client, "일반 모드", generic=True)], io2)
        # 이미 세션 승인이 있으므로 Delete·Enter는 묻지 않고, 저장 조합키(Ctrl+S)만 거절 대상
        r = json.loads(ex2.run("win_key", {"key": "delete", "control": ed["n"]}).text)
        assert r["ok"] and not io2.approvals
        r = json.loads(ex2.run("win_key", {"key": "enter", "control": ed["n"]}).text)
        assert r["ok"] and not io2.approvals
        r = json.loads(ex2.run("win_key", {"key": "ctrl+s", "control": ed["n"]}).text)
        assert r["ok"] is False and r["error"]["code"] == "user_declined" and len(io2.approvals) == 1
        # 화면 지도 도구는 일반 모드 대상에서 쓸 수 없다
        out = ex.run("get_state", {})
        assert out.is_error
    finally:
        client.close()


def test_session_add_target_generic(mock):
    """GUI가 쓰는 AgentSession: 화면 지도가 없으면(app=None) 일반 모드로 연결되고 도구가 win_*로 나온다."""
    from easywinwork.agent.session import AgentSession, WorkerError
    from easywinwork.agent.settings import Settings

    sess = AgentSession(_IO(), Settings())
    try:
        res = sess.add_target(mock.frame, None, title_hint="모의 창")
        assert res["generic"] and sess.targets[0].generic
        assert "일반 모드" in sess.targets[0].description
        runner = sess.make_runner(stream=False)
        assert {s.name for s in runner.execu.specs()} >= {"win_state", "win_click", "win_uia_do"}
        # 허용 앱 목록이 있으면 일반 모드는 막힌다
        sess.clear_targets()
        sess2 = AgentSession(_IO(), Settings(allowed_apps=["mockapp"]))
        with pytest.raises(WorkerError):
            sess2.add_target(mock.frame, None)
    finally:
        sess.clear_targets()


def test_danger_is_judged_by_the_real_button_text_not_the_ai_label(gen):
    """AI가 위험 단추를 '다음'이라고 적거나 Space로 눌러도 실제 단추 글자로 승인을 받는다."""
    g, mock = gen
    ed = wide_edit(g)
    r = g.call("win_key", {"key": "tab", "control": ed["n"]})
    assert g.call("win_key", {"key": "tab", "control": ed["n"], "approval": approve(g, r)})["ok"]
    btn = next(c for c in g.call("win_controls")["controls"] if c["kind"] == "button" and "등록" in (c.get("text") or ""))
    r = g.call("win_click", {"label": "다음", "control": btn["n"]})
    assert r["error"]["code"] == "needs_approval" and "등록" in r["error"]["action"], r
    r = g.call("win_key", {"key": "space", "control": btn["n"]})
    assert r["error"]["code"] == "needs_approval" and "등록" in r["error"]["action"], r

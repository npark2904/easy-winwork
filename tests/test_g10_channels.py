"""통로를 차례로 시도하고 기억하기(5차 G10).

앞부분은 통로 모의 폼(tests/mock_forms/EwwMockChannelForm.cs)을 띄워 실제 창에서 본다:
- 창 메시지 글자를 버리는 칸 → 한 번의 넣기 안에서 접근성 값 쓰기로 바뀐다(tried에 message:unchanged).
- 세 글자까지만 받는 칸(일부만 들어감) → 멈추고 다른 통로로 다시 넣지 않는다.
- 값 쓰기까지 버리는 칸 → 실제 입력이 허용되지 않았으면 needs_foreground(retry_real).
- 전에 통한 통로로 넣었는데 그대로면 다른 통로로 바꾸지 않는다(프로그램의 거절을 비켜 가지 않게).
- 누르기는 전달이 안 됐을 때만 다음 통로로 간다(눌렸는지 모르면 다시 누르지 않는다). 판정은 폼이 남긴 누른 횟수로 한다.
뒷부분은 실행층(ToolExecutor)과 기억(ChannelStore)을 본다: 결과가 기억으로 들어가고, 다음 호출 전에 힌트가 가고, 주 버전이 다르면
쓰지 않고, 실제 입력은 앞의 통로가 연달아 3번 실패하기 전에는 앞당기지 않으며, 기억 파일에 창 제목·값이 들어가지 않는다.
창은 이 시험이 띄운 것만 pid로 정리한다. 실제 키보드·마우스는 쓰지 않는다.
"""
from __future__ import annotations

import ctypes
import json
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))

import mock_form as M  # noqa: E402

from easywinwork.automation import generic_actions as GA  # noqa: E402
from easywinwork.automation import steps as ST  # noqa: E402
from easywinwork.automation.finder import Item  # noqa: E402
from easywinwork.automation.generic import GenericToolbox  # noqa: E402
from easywinwork.automation.worker import Worker  # noqa: E402
from easywinwork.knowledge.channels import LEARN_STREAK, ChannelStore, outcomes  # noqa: E402

u32 = ctypes.windll.user32
EDIT = "WindowsForms10.EDIT"


@pytest.fixture
def form(tmp_path):
    procs = []

    def start(kind="winforms"):
        path = tmp_path / ("channel_%s_%d.json" % (kind, len(procs)))
        p = subprocess.Popen(M.channel_command(kind, path))
        procs.append(p)
        hwnd = 0
        for _ in range(200):
            hwnd = u32.FindWindowW(None, M.CHANNEL_TITLES[kind])
            if hwnd and path.exists():
                break
            time.sleep(0.1)
        assert hwnd and path.exists(), "통로 모의 폼(%s)이 뜨지 않았다" % kind
        time.sleep(0.4)
        g = GenericToolbox()
        g.defer_when_user_active = False
        g.attach(hwnd)
        g.grant_until = time.time() + 600  # 클릭·입력 시작 승인은 받은 것으로
        return g, path

    yield start
    for p in procs:
        if p.poll() is None:
            subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)


def ok(r):
    assert r.get("ok", True) is not False, r
    return r


def _st(path):
    """폼이 쓰는 중인 상태 파일을 읽으면 빈 것이 온다: 다 쓴 것을 읽을 때까지 잠깐 다시 읽는다."""
    for _ in range(20):
        st = M.read_state(path)
        if "values" in st:
            return st
        time.sleep(0.05)
    return st


# ------------------------------------------------------------ 넣기 사다리(실제 창)
def test_message_blocked_field_switches_to_value_write_in_one_call(form):
    g, path = form()
    r = ok(g.call("win_type", {"target": "막힌칸", "text": "가나다"}))
    assert r["via"] == "uia" and r["verified"] is True and r["tried"] == ["message:unchanged", "uia:ok"], r
    assert r["ctl"] == EDIT and "channel_note" in r  # 글자를 거절하는 칸일 수 있다는 알림
    st = _st(path)
    assert st["values"]["막힌칸"] == "가나다" and st["values"]["막힌칸 글자"] == "0", st  # 글자 메시지로는 하나도 안 들어갔다
    r = ok(g.call("win_type", {"target": "보통칸", "text": "보통"}))
    assert r["via"] == "message" and r["verified"] is True and "tried" not in r, r  # 보통 칸은 예전 그대로(한 통로)


def test_partial_value_stops_without_a_second_channel(form):
    g, path = form()
    r = ok(g.call("win_type", {"target": "세글자", "text": "ABCDE"}))
    assert r["via"] == "message" and r["verified"] is False and r["tried"] == ["message:partial"], r
    assert _st(path)["values"]["세글자"] == "ABC"  # 값 쓰기로 덮어썼으면 'ABCDE'(값 쓰기는 글자 수 제한을 받지 않는다)


def test_unchanged_everywhere_asks_for_real_input_without_turning_it_on(form):
    g, path = form()
    assert g.allow_real is False
    r = g.call("win_type", {"target": "잠긴칸", "text": "새값"})
    e = r["error"]
    assert e["code"] == "needs_foreground" and e["retry_real"] and e["setting"] == "allow_real_input", r
    assert e["tried"] == ["message:unchanged", "uia:unchanged"] and e["ctl"] == EDIT, r
    assert g.allow_real is False and _st(path)["values"]["잠긴칸"] == "처음"


def test_channel_that_worked_before_is_not_bypassed_when_value_stays(form):
    g, path = form()
    ok(g.call("win_type", {"target": "보통칸", "text": "보통"}))  # 이 종류의 칸에 창 메시지가 통했다(이번 실행)
    r = ok(g.call("win_type", {"target": "막힌칸", "text": "다른 글"}))
    assert r["via"] == "message" and r["verified"] is False and r["tried"] == ["message:unchanged"], r
    assert r["channel_note"] == GA.KNOWN_NOTE
    assert _st(path)["values"]["막힌칸"] == ""  # 값 쓰기로 비켜 가지 않았다


def test_hints_reorder_and_known_from_memory(form):
    g, path = form()
    g.channel_hints = {"type": {EDIT: {"first": [], "last": ["message"], "known": ["uia"]}}}
    r = ok(g.call("win_type", {"target": "막힌칸", "text": "하나"}))
    assert r["via"] == "uia" and r["verified"] is True and "tried" not in r, r  # 기억대로 값 쓰기부터(창 메시지는 시도하지 않음)
    g.channel_hints = {"type": {EDIT: {"first": [], "last": [], "known": ["message"]}}}
    r = ok(g.call("win_type", {"target": "막힌칸", "text": "둘"}))
    assert r["tried"] == ["message:unchanged"] and r["channel_note"] == GA.KNOWN_NOTE, r
    assert _st(path)["values"]["막힌칸"] == "하나"
    g.channel_hints = {"type": {EDIT: {"first": ["real"], "last": [], "known": []}}}
    r = ok(g.call("win_type", {"target": "보통칸", "text": "셋"}))  # 실제 입력이 허용되지 않았으면 앞당기지 않는다
    assert r["via"] == "message" and r["verified"] is True, r


def test_wpf_value_refusing_field_is_written_once(form):
    g, path = form("wpf")
    r = g.call("win_type", {"target": "막힌값", "text": "새값"})
    e = r["error"]
    assert e["code"] == "needs_foreground" and e["tried"] == ["uia:unchanged"] and e["ctl"] == "uia:edit/WPF", r
    st = _st(path)
    assert st["clicks"].get("값 쓰기 시도") == 1 and st["values"]["막힌값"] == "그대로", st
    r = ok(g.call("win_type", {"target": "보통값", "text": "보통"}))
    assert r["via"] == "uia" and r["verified"] is True and "tried" not in r and r["ctl"] == "uia:edit/WPF", r


def test_type_ways_skip_read_only_number_and_unsure_classes():
    g = GenericToolbox.__new__(GenericToolbox)
    calls = []
    orig = (GA.w.IsWindowEnabled, GA.w.style)
    import easywinwork.automation.generic as G
    try:
        G.w.IsWindowEnabled = lambda h: True
        for style, text, want in ((0x0800, "a", ["message"]), (0x2000, "12a", ["message"]), (0x2000, "123", ["message", "uia", "real"]),
                                  (0, "가", ["message", "uia", "real"])):
            G.w.style = lambda h, s=style: s
            calls.append(g._type_ways(1, "Edit", "", text, True) == want)
        G.w.style = lambda h: 0
        assert g._type_ways(1, "RichEdit20W", "", "a", True) == ["message", "real"]  # 서식 편집 영역에는 값 쓰기를 쓰지 않는다
        assert g._type_ways(1, "MyGrid", "", "a", True) == ["message"]  # 클래스로 입력칸임이 확실하지 않으면 사다리 없음
        assert g._type_ways(1, "Edit", None, "a", True) == ["message"]  # 넣기 전 값을 못 읽었으면 사다리 없음
    finally:
        G.w.IsWindowEnabled, G.w.style = orig
    assert all(calls), calls


# ------------------------------------------------------------ 누르기(실제 창)
def test_click_moves_on_only_when_press_is_not_delivered(form):
    g, path = form()
    r = ok(g.call("win_click", {"target": "도장"}))
    assert r["via"] == "uia" and "tried" not in r and r["ctl"].startswith("uia:button/"), r
    time.sleep(0.3)
    assert _st(path)["clicks"]["도장"] == 1
    press = g.uia.press
    g.uia.press = lambda e: None  # 접근성 누르기를 지원하지 않는 요소: 전달 실패 → 창 메시지 클릭
    r = ok(g.call("win_click", {"target": "도장"}))
    assert r["via"] == "message" and r["tried"] == ["uia:failed", "message:sent"], r
    time.sleep(0.3)
    assert _st(path)["clicks"]["도장"] == 2

    def unsure(e):
        press(e)  # 눌렀지만 응답이 오지 않은 것처럼
        raise RuntimeError("응답 없음")
    g.uia.press = unsure
    r = ok(g.call("win_click", {"target": "도장"}))
    assert r["uncertain"] and r["via"] == "uia" and "tried" not in r, r  # 눌렸는지 모르면 다른 통로로 다시 누르지 않는다
    time.sleep(0.3)
    assert _st(path)["clicks"]["도장"] == 3  # 두 번 눌리지 않았다
    g.uia.press = lambda e: pytest.fail("기억이 뒤로 미룬 접근성 누르기를 썼다")
    g.channel_hints = {"click": {r["ctl"]: {"first": [], "last": ["uia"], "known": []}}}
    r = ok(g.call("win_click", {"target": "도장"}))
    assert r["via"] == "message" and "tried" not in r, r
    time.sleep(0.3)
    assert _st(path)["clicks"]["도장"] == 4


# ------------------------------------------------------------ 고르기(창 없이)
class _Combo:
    """창이 있는 콤보를 흉내 낸다: deaf면 CB_SETCURSEL을 버린다."""

    def __init__(self, deaf):
        self.deaf, self.index, self.sent = deaf, 0, []

    def send(self, h, msg, wp=0, lp=0, *a):
        self.sent.append(msg)
        if msg == GA.CB_SETCURSEL and not self.deaf:
            self.index = wp
        return 0


@pytest.mark.parametrize("deaf", [False, True])
def test_combo_ladder_only_when_selection_did_not_move(monkeypatch, deaf):
    c = _Combo(deaf)
    for k, v in {"combo_items": lambda h: ["하나", "둘", "셋"], "combo_index": lambda h: c.index, "send": c.send,
                 "IsWindowEnabled": lambda h: True, "get_text": lambda h, *a: ["하나", "둘", "셋"][c.index], "GetParent": lambda h: 1,
                 "GetDlgCtrlID": lambda h: 5, "hv": lambda h: h}.items():
        monkeypatch.setattr(GA.w, k, v, raising=False)
    g = GenericToolbox.__new__(GenericToolbox)
    g.channel_hints, g._worked, g.allow_real = {}, {}, False
    g._ctl_name = lambda **k: "ThunderRT6ComboBox"
    seen = []

    def by_uia(it, want, approval=None):
        seen.append(want)
        c.index = 1
        return {"selected": want, "via": "uia", "verified": True}
    g._select_child = by_uia
    it = Item(via="win", h=7, kind="combo", name="구분", rect=(0, 0, 10, 10))
    r = g._select_combo_win(it, "둘")
    if deaf:
        assert r["via"] == "uia" and r["tried"] == ["message:unchanged", "uia:ok"] and seen == ["둘"], r
        assert GA.WM_COMMAND not in c.sent  # 골라지지 않은 채로 '골랐다' 알림을 보내지 않았다
    else:
        assert r["via"] == "message" and r["verified"] is True and "tried" not in r and seen == [], r
        assert ("select", "ThunderRT6ComboBox") in g._worked
    c.index = 0
    g._worked = {("select", "ThunderRT6ComboBox"): {"message"}}  # 창 메시지가 통한 적이 있으면 바꾸지 않는다
    seen.clear()
    r = g._select_combo_win(it, "셋")
    assert seen == [] and r["via"] == "message", r
    if deaf:
        assert r["verified"] is False and r["tried"] == ["message:unchanged"], r


# ------------------------------------------------------------ 동작 목록의 단계 결과
def test_step_rows_carry_tried_and_ctl_even_when_stopped():
    p = ST.Plan(0, "type", "win_type", {}, None, "")
    row = ST._row(p, {"ok": True, "via": "uia", "verified": True, "tried": ["message:unchanged", "uia:ok"], "ctl": EDIT})
    assert row["tried"] == ["message:unchanged", "uia:ok"] and row["ctl"] == EDIT and row["via"] == "uia"
    row = ST._row(p, {"ok": False, "error": {"code": "needs_foreground", "tried": ["uia:unchanged"], "ctl": "uia:edit/WPF"}})
    assert row["tried"] == ["uia:unchanged"] and row["ctl"] == "uia:edit/WPF"


def test_win_do_step_rides_the_ladder(form):
    g, path = form()
    r = ok(g.call("win_do", {"steps": [{"do": "type", "target": "막힌칸", "text": "목록"}, {"do": "click", "target": "도장"}]}))
    rows = r["steps"]
    assert rows[0]["via"] == "uia" and rows[0]["tried"] == ["message:unchanged", "uia:ok"] and rows[0]["ctl"] == EDIT, rows
    assert rows[1]["via"] == "uia" and rows[1]["ctl"].startswith("uia:button/"), rows
    assert _st(path)["values"]["막힌칸"] == "목록"


# ------------------------------------------------------------ 기억(ChannelStore)
def test_outcomes_count_only_what_the_rules_say():
    assert outcomes("type", {"ok": True, "via": "uia", "verified": True, "ctl": "E", "tried": ["message:unchanged", "uia:ok"]}) == \
        ("E", [("message", False), ("uia", True)])
    assert outcomes("type", {"ok": True, "via": "message", "verified": False, "ctl": "E"}) == ("E", [])  # 확인 안 된 것은 성공이 아니다
    assert outcomes("type", {"ok": True, "via": "message", "verified": False, "ctl": "E", "tried": ["message:partial"]}) == ("E", [])
    assert outcomes("click", {"ok": True, "via": "message", "ctl": "B", "tried": ["uia:failed", "message:sent"]}) == \
        ("B", [("uia", False), ("message", True)])
    assert outcomes("click", {"ok": True, "via": "uia", "ctl": "B"}) == ("B", [("uia", True)])
    assert outcomes("type", {"ok": False, "error": {"code": "needs_foreground", "ctl": "E", "tried": ["uia:unchanged"]}}) == \
        ("E", [("uia", False)])


def test_store_hints_versions_and_real_promotion(tmp_path):
    s = ChannelStore(tmp_path / "channels.json")
    for _ in range(LEARN_STREAK - 1):
        s.record("Fiti", "5.2.0", "type", EDIT, [("message", False), ("uia", False), ("real", True)])
    h = s.hints("fiti.exe", "5.9", allow_real=True)
    assert h["type"][EDIT]["first"] == [] and h["type"][EDIT]["last"] == [], h  # 3번 전에는 실제 입력을 앞당기지 않는다
    s.record("Fiti", "5.2.0", "type", EDIT, [("message", False), ("uia", False), ("real", True)])
    h = s.hints("fiti", "5.9", allow_real=True)
    assert h["type"][EDIT]["first"] == ["real"] and h["type"][EDIT]["last"] == ["message", "uia"], h
    assert s.hints("fiti", "5.9", allow_real=False)["type"][EDIT]["first"] == []  # 사용자가 실제 입력을 켜지 않았으면 앞당기지 않는다
    assert s.hints("fiti", "6.0", allow_real=True) == {} and s.describe("fiti", "6.0") == ""  # 주 버전이 다르면 쓰지 않는다
    assert s.describe("fiti", "5.0") == "입력칸은 실제 입력"
    s.record("fiti", "6.0", "click", "ThunderRT6CommandButton", [("message", True)])  # 새 주 버전으로 적으면 처음부터
    data = json.loads((tmp_path / "channels.json").read_text(encoding="utf-8"))
    assert data["fiti.exe"]["version"] == "6" and "type" not in data["fiti.exe"], data
    s.record("fiti", "6.0", "type", EDIT, [("message", True)])
    for _ in range(5):
        s.record("fiti", "6.0", "type", EDIT, [("message", False), ("uia", True)])
    h = s.hints("fiti", "6.1")
    assert h["type"][EDIT]["last"] == [] and set(h["type"][EDIT]["known"]) == {"message", "uia"}, h  # 한 번 통한 통로는 뒤로 미루지 않는다
    assert s.forget("fiti") and not s.has("fiti") and s.hints("fiti", "6.1") == {}


class _InProc:
    """실행층과 진짜 GenericToolbox를 한 프로세스에서 잇는다(set_channel_hints는 워커 메서드 그대로)."""

    def __init__(self, g):
        self.g, self.requests = g, []

    def call_tool(self, name, **a):
        return self.g.call(name, a)

    def request(self, method, **p):
        self.requests.append((method, p))
        if method == "set_channel_hints":
            return Worker.m_set_channel_hints(SimpleNamespace(generic=self.g), **p)
        return {}


class _IO:
    def event(self, ev):
        pass

    def ask(self, q, options):
        return options[0] if options else ""

    def approve(self, title, lines, reject="action", changes=None):
        return True, ""


def _executor(client, store, version="5.1"):
    from easywinwork.agent import toolexec as TE
    from easywinwork.agent.session import AgentSession

    t = TE.Target("통로 폼 — chanform", client, "일반 모드 창", generic=True, access="write", program="ChanForm")
    ex = TE.ToolExecutor([t], _IO(), catalogs=AgentSession.catalogs())
    ex.channels = store
    ex._versions[t.name] = version
    ex.augment_request("칸에 넣어 줘")
    return ex


def test_results_flow_into_memory_and_next_call_starts_with_what_worked(form, tmp_path):
    g, path = form()
    store = ChannelStore(tmp_path / "channels.json")
    c = _InProc(g)
    ex = _executor(c, store)
    for i in range(LEARN_STREAK):
        out = ex.run("win_type", {"target": "막힌칸", "text": "값%d" % i})
        assert not out.is_error and json.loads(out.text)["tried"] == ["message:unchanged", "uia:ok"], out.text
    raw = (tmp_path / "channels.json").read_text(encoding="utf-8")
    data = json.loads(raw)
    st = data["chanform.exe"]["type"][EDIT]
    assert st["message"]["fail"] == LEARN_STREAK and st["message"]["ok"] == 0 and st["uia"]["ok"] == LEARN_STREAK, data
    assert data["chanform.exe"]["version"] == "5"
    # 기억 파일에는 실행 파일 이름·컨트롤 종류·통로·횟수만: 창 제목·칸 값·경로가 없다
    for bad in ("통로 폼", "값0", "막힌칸", str(tmp_path), "ChanForm"):
        assert bad not in raw, bad
    keys = {k for prog in data.values() for kind in ("type", "select", "click") for v in (prog.get(kind) or {}).values()
            for ch in v.values() if isinstance(ch, dict) for k in ch}
    assert keys <= {"ok", "fail", "streak", "last_ok"}, keys
    sent = [p["hints"] for m, p in c.requests if m == "set_channel_hints"]
    assert sent and sent[-1]["type"][EDIT]["known"] == ["uia"], sent  # 바뀔 때만 보낸다
    out = ex.run("win_type", {"target": "막힌칸", "text": "다음"})
    r = json.loads(out.text)
    assert r["via"] == "uia" and "tried" not in r, r  # 창 메시지를 건너뛰고 기억한 통로부터
    assert g.channel_hints["type"][EDIT]["last"] == ["message"]
    n = len([1 for m, _ in c.requests if m == "set_channel_hints"])
    ex.run("win_type", {"target": "막힌칸", "text": "또"})
    assert len([1 for m, _ in c.requests if m == "set_channel_hints"]) == n  # 기억이 그대로면 다시 보내지 않는다


def test_other_major_version_does_not_use_memory(form, tmp_path):
    g, path = form()
    store = ChannelStore(tmp_path / "channels.json")
    for _ in range(LEARN_STREAK):
        store.record("ChanForm", "5.1", "type", EDIT, [("message", False), ("uia", True)])
    ex = _executor(_InProc(g), store, version="6.0")
    r = json.loads(ex.run("win_type", {"target": "막힌칸", "text": "새"}).text)
    assert r["tried"] == ["message:unchanged", "uia:ok"], r  # 기억(5판)을 쓰지 않고 기본 순서로
    assert g.channel_hints == {}
    data = json.loads((tmp_path / "channels.json").read_text(encoding="utf-8"))
    assert data["chanform.exe"]["version"] == "6" and data["chanform.exe"]["type"][EDIT]["message"]["fail"] == 1, data


def test_win_do_rows_are_learned_per_step(tmp_path):
    store = ChannelStore(tmp_path / "channels.json")

    class C:
        def __init__(self):
            self.requests = []

        def request(self, method, **p):
            self.requests.append((method, p))
            return {}

        def call_tool(self, name, **a):
            return {"ok": True, "done": 2, "total": 2, "steps": [
                {"i": 1, "do": "type", "ok": True, "via": "uia", "verified": True, "tried": ["message:unchanged", "uia:ok"], "ctl": EDIT},
                {"i": 2, "do": "click", "ok": True, "via": "message", "tried": ["uia:failed", "message:sent"], "ctl": "uia:custom/WPF"}]}
    ex = _executor(C(), store)
    out = ex.run("win_do", {"steps": [{"do": "type", "target": "막힌칸", "text": "가"}, {"do": "click", "target": "도장"}]})
    assert not out.is_error, out.text
    data = json.loads((tmp_path / "channels.json").read_text(encoding="utf-8"))["chanform.exe"]
    assert data["type"][EDIT]["uia"]["ok"] == 1 and data["type"][EDIT]["message"]["fail"] == 1, data
    assert data["click"]["uia:custom/WPF"]["uia"]["fail"] == 1 and data["click"]["uia:custom/WPF"]["message"]["ok"] == 1, data


def test_resumed_list_counts_only_from_the_stopped_step(tmp_path):
    """실제 입력이 필요해 멈춘 목록을 이어 하면 앞 단계는 다시 세지 않는다."""
    store = ChannelStore(tmp_path / "channels.json")
    row1 = {"i": 1, "do": "type", "ok": True, "via": "message", "verified": True, "ctl": EDIT}

    class C:
        def request(self, method, **p):
            return {}

        def call_tool(self, name, **a):
            if a.get("real"):
                return {"ok": True, "done": 2, "total": 2, "steps": [row1, {"i": 2, "do": "type", "ok": True, "via": "real", "verified": True,
                                                                          "ctl": "uia:edit/WPF"}]}
            return {"ok": False, "error": {"code": "needs_foreground", "retry_real": True, "message": "실제 입력"}, "done": 1, "total": 2,
                    "steps": [row1, {"i": 2, "do": "type", "ok": False, "code": "needs_foreground", "tried": ["uia:unchanged"],
                                     "ctl": "uia:edit/WPF"}]}
    ex = _executor(C(), store)
    out = ex.run("win_do", {"steps": [{"do": "type", "target": "가", "text": "1"}, {"do": "type", "target": "나", "text": "2"}]})
    assert not out.is_error, out.text
    data = json.loads((tmp_path / "channels.json").read_text(encoding="utf-8"))["chanform.exe"]["type"]
    assert data[EDIT]["message"]["ok"] == 1, data  # 이어 한 결과의 1단계는 다시 세지 않았다
    assert data["uia:edit/WPF"]["uia"]["fail"] == 1 and data["uia:edit/WPF"]["real"]["ok"] == 1, data


def test_worker_rpc_keeps_only_known_kinds_and_channels():
    g = SimpleNamespace()
    out = Worker.m_set_channel_hints(SimpleNamespace(generic=g), hints={
        "type": {EDIT: {"first": ["real", "bash"], "last": ["message"], "known": ["uia", 3]}}, "approve": {"x": {"first": ["real"]}}})
    assert out == {"kinds": ["type"]}
    assert g.channel_hints == {"type": {EDIT: {"first": ["real"], "last": ["message"], "known": ["uia"]}}}


def test_ladder_order_never_moves_real_forward_without_permission():
    g = GenericToolbox.__new__(GenericToolbox)
    g._worked, g.allow_real = {}, False
    g.channel_hints = {"type": {"E": {"first": ["real"], "last": ["message"], "known": []}}}
    assert g._ladder("type", "E", ["message", "uia", "real"]) == (["uia", "message", "real"], set())
    g.allow_real = True
    assert g._ladder("type", "E", ["message", "uia", "real"])[0] == ["real", "uia", "message"]
    assert g._ladder("type", "E", ["message"])[0] == ["message"]  # 힌트가 통로를 더하지는 않는다
    g._worked = {("type", "E"): {"uia"}}
    assert g._ladder("type", "E", ["message", "uia", "real"])[1] == {"uia"}

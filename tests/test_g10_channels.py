"""통로를 차례로 시도하고 기억하기(5차 G10, 검토 반영 05b).

앞부분은 통로 모의 폼(tests/mock_forms/EwwMockChannelForm.cs)을 띄워 실제 창에서 본다:
- 창이 있는 표준 입력칸의 사다리는 창 메시지 → (사용자 설정이 켜져 있을 때만) 실제 입력이다. 값 쓰기로는 넘어가지 않는다
  ('값이 그대로'는 전달 실패의 증거가 아니다: 글자 수 제한·자동 형식·입력 검사로 되돌린 칸).
- 설정이 꺼져 있거나 실행층이 요청 동안 한 번만 켠 상태면 실제 입력으로 넘어가지 않고 verified:false·tried·channel_note로 끝난다.
- 통로를 바꾸기 직전에 새 창이 떴으면 멈추고, 늦게라도 값이 바뀌었으면 더 넣지 않는다.
- 세 글자까지만 받는 칸(일부만 들어감)은 멈춘다. 전에 통한 통로로 넣었는데 그대로면 다른 통로로 바꾸지 않는다.
- 누르기는 전달이 안 됐을 때만 다음 통로로 간다(눌렸는지 모르면 다시 누르지 않는다). 판정은 폼이 남긴 누른 횟수로 한다.
뒷부분은 고르기(가짜), 동작 목록, 실행층(ToolExecutor)과 기억(ChannelStore)을 본다.
실제 입력은 실제 키보드를 쓰지 않는 가짜(창 글자를 바꾸는 함수)로 바꿔 본다. 창은 이 시험이 띄운 것만 pid로 정리한다.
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


def _fake_real(g, setting=True):
    """실제 키보드를 쓰지 않는 가짜 실제 입력(창 글자를 통째로 바꾼다). setting이면 사용자 설정이 켜진 것으로 둔다. 부른 기록을 돌려준다."""
    calls = []

    def typ(h, text, replace, saved=None, newline="shift_enter"):
        calls.append(text)
        if h:
            GA.w.set_text(h, text if replace else (GA.w.get_text(h) or "") + text)

    g._real_type = typ
    g._real_click_at = lambda *a, **k: calls.append("click")
    g.allow_real = True
    g.real_setting = setting
    return calls


# ------------------------------------------------------------ 넣기 사다리(실제 창)
def test_message_blocked_field_does_not_switch_to_value_write(form):
    g, path = form()
    r = ok(g.call("win_type", {"target": "막힌칸", "text": "가나다"}))
    assert r["via"] == "message" and r["verified"] is False and r["tried"] == ["message:unchanged"], r
    assert r["channel_note"] == GA.UNCHANGED_NOTE and "real=true" in r["channel_note"] and "win_uia_do(set)" in r["channel_note"]
    st = _st(path)
    assert st["values"]["막힌칸"] == "" and st["values"]["막힌칸 글자"] == "0", st  # 값 쓰기로 비켜 가지 않았다
    r = ok(g.call("win_type", {"target": "보통칸", "text": "보통"}))
    assert r["via"] == "message" and r["verified"] is True and "tried" not in r and "channel_note" not in r, r


def test_partial_value_stops_without_a_second_channel(form):
    g, path = form()
    calls = _fake_real(g)
    r = ok(g.call("win_type", {"target": "세글자", "text": "ABCDE"}))
    assert r["via"] == "message" and r["verified"] is False and r["tried"] == ["message:partial"], r
    assert _st(path)["values"]["세글자"] == "ABC" and calls == []  # 일부라도 들어갔으면 실제 입력으로도 다시 넣지 않는다


@pytest.mark.parametrize("field,before,text", [
    ("세글자", "ABC", "ABCD"),  # 글자 수 제한: 잘린 결과가 이전 값과 같다
    ("대문자칸", "ABC", "abc"),  # 자동 형식: 대문자로 바뀐 결과가 이전 값과 같다
    ("숫자칸", "100", "100원"),  # 입력 검사: 숫자 아닌 글을 이전 값으로 되돌린다
])
def test_value_equal_to_before_is_not_bypassed_with_value_write(form, field, before, text):
    g, path = form()
    if field == "세글자":
        ok(g.call("win_type", {"target": "세글자", "text": before}))
        g._worked = {}  # 이번 실행의 '통한 통로'는 지운다(처음 보는 칸 종류처럼)
    assert _st(path)["values"][field] == before
    r = ok(g.call("win_type", {"target": field, "text": text}))
    assert r["via"] == "message" and r["verified"] is False and r["tried"] == ["message:unchanged"], r
    assert r["channel_note"] == GA.UNCHANGED_NOTE
    time.sleep(0.3)
    assert _st(path)["values"][field] == before  # 값 쓰기였으면 프로그램의 검사를 건너뛴 값이 들어갔다


def test_setting_off_or_once_grant_never_goes_real_inside_the_ladder(form):
    g, path = form()
    assert g.allow_real is False and g.real_setting is False
    calls = _fake_real(g, setting=False)
    g.allow_real = False
    r = ok(g.call("win_type", {"target": "잠긴칸", "text": "새값"}))  # 예전의 needs_foreground가 아니다
    assert r["verified"] is False and r["tried"] == ["message:unchanged"] and r["channel_note"] == GA.UNCHANGED_NOTE, r
    tools = SimpleNamespace(allow_foreground=False)
    Worker.m_set_allow_foreground(SimpleNamespace(tools=tools, generic=g), allow=True, once=True)  # 실행층이 요청 동안 한 번 켠 것
    assert g.allow_real is True and g.real_setting is False
    r = ok(g.call("win_type", {"target": "막힌칸", "text": "둘"}))
    assert r["via"] == "message" and r["verified"] is False and r["tried"] == ["message:unchanged"], r
    assert calls == [] and _st(path)["values"]["막힌칸"] == ""  # 한 번 허용은 사다리가 스스로 실제 입력으로 가는 데 쓰이지 않는다
    r = ok(g.call("win_type", {"target": "막힌칸", "text": "셋", "real": True}))  # 그것을 필요로 한 호출(real=true)에는 쓰인다
    assert r["via"] == "real" and r["verified"] is True and calls == ["셋"], r
    Worker.m_set_allow_foreground(SimpleNamespace(tools=tools, generic=g), allow=False)
    assert g.allow_real is False and g.real_setting is False


def test_setting_on_goes_real_after_an_unchanged_message(form):
    g, path = form()
    calls = _fake_real(g)
    Worker.m_set_allow_foreground(SimpleNamespace(tools=SimpleNamespace(), generic=g), allow=True)  # 사용자 설정
    assert g.real_setting is True
    r = ok(g.call("win_type", {"target": "막힌칸", "text": "가나다"}))
    assert r["via"] == "real" and r["verified"] is True and r["tried"] == ["message:unchanged", "real:ok"], r
    assert calls == ["가나다"] and "channel_note" not in r
    st = _st(path)
    assert st["values"]["막힌칸"] == "가나다" and st["values"]["막힌칸 글자"] == "0", st


def test_window_that_opens_between_channels_stops_the_ladder(form):
    g, path = form()
    calls = _fake_real(g)
    r = ok(g.call("win_type", {"target": "조회칸", "text": "가나"}))
    assert r["verified"] is False and r["tried"] == ["message:window"] and r["channel_note"] == GA.WINDOW_NOTE, r
    assert calls == [], calls  # 새 창이 뜬 채로 실제 키를 보내지 않았다
    assert r.get("new_windows") or r.get("popup") or r.get("adopted_windows"), r
    st = _st(path)
    assert st["values"]["조회칸"] == "처음" and st["clicks"]["조회 창"] == 1, st


def test_late_value_is_judged_again_before_switching(form):
    g, path = form()
    calls = _fake_real(g)
    real_outcome, seen = g._typed_outcome, []

    def slow_first(*a, **k):  # 처음 판정 때는 아직 반영 전이었던 것처럼(큐에 남은 글자)
        seen.append(k.get("reads", 4))
        return "unchanged" if len(seen) == 1 else real_outcome(*a, **k)
    g._typed_outcome = slow_first
    r = ok(g.call("win_type", {"target": "보통칸", "text": "늦게"}))
    assert r["via"] == "message" and r["verified"] is True and "tried" not in r, r  # 한 통로로 통했다(tried는 싣지 않는다)
    assert calls == [] and seen == [4, 2] and _st(path)["values"]["보통칸"] == "늦게"  # 두 번 넣지 않았다


def test_channel_that_worked_before_is_not_bypassed_when_value_stays(form):
    g, path = form()
    calls = _fake_real(g)
    ok(g.call("win_type", {"target": "보통칸", "text": "보통"}))  # 이 종류의 칸에 창 메시지가 통했다(이번 실행)
    r = ok(g.call("win_type", {"target": "막힌칸", "text": "다른 글"}))
    assert r["via"] == "message" and r["verified"] is False and r["tried"] == ["message:unchanged"], r
    assert r["channel_note"] == GA.KNOWN_NOTE and calls == []
    assert _st(path)["values"]["막힌칸"] == ""


def test_hints_never_bring_value_write_forward(form):
    g, path = form()
    g.channel_hints = {"type": {EDIT: {"first": ["uia"], "last": ["message"], "known": ["uia"]}}}
    r = ok(g.call("win_type", {"target": "막힌칸", "text": "하나"}))
    assert r["via"] == "message" and r["tried"] == ["message:unchanged"], r  # 기억이 값 쓰기를 말해도 창 메시지부터, 값 쓰기는 없음
    g.channel_hints = {"type": {EDIT: {"first": [], "last": [], "known": ["message"]}}}
    r = ok(g.call("win_type", {"target": "막힌칸", "text": "둘"}))
    assert r["tried"] == ["message:unchanged"] and r["channel_note"] == GA.KNOWN_NOTE, r
    assert _st(path)["values"]["막힌칸"] == ""
    g.channel_hints = {"type": {EDIT: {"first": ["real"], "last": [], "known": []}}}
    r = ok(g.call("win_type", {"target": "보통칸", "text": "셋"}))  # 사용자 설정이 꺼져 있으면 실제 입력을 앞당기지 않는다
    assert r["via"] == "message" and r["verified"] is True, r
    calls = _fake_real(g)
    r = ok(g.call("win_type", {"target": "막힌칸", "text": "넷"}))  # 설정이 켜져 있으면 기억대로 실제 입력부터
    assert r["via"] == "real" and "tried" not in r and calls == ["넷"], r


def test_wpf_value_refusing_field_is_written_once(form):
    g, path = form("wpf")
    r = ok(g.call("win_type", {"target": "막힌값", "text": "새값"}))  # 설정 꺼짐: 예전처럼 verified:false로 끝난다
    assert r["via"] == "uia" and r["verified"] is False and r["tried"] == ["uia:unchanged"], r
    assert r["channel_note"] == GA.UNCHANGED_UIA_NOTE and r["ctl"] == "uia:edit/WPF"
    st = _st(path)
    assert st["clicks"].get("값 쓰기 시도") == 1 and st["values"]["막힌값"] == "그대로", st
    r = ok(g.call("win_type", {"target": "보통값", "text": "보통"}))
    assert r["via"] == "uia" and r["verified"] is True and "tried" not in r and r["ctl"] == "uia:edit/WPF", r
    calls = _fake_real(g)  # 설정 켜짐: 값이 그대로면 실제 입력까지(가짜라 값은 그대로)
    g._worked = {}  # '보통값'에서 통한 값 쓰기는 같은 종류(WPF 입력칸)로 세므로 지운다(통한 통로면 다른 통로로 가지 않는다)
    r = ok(g.call("win_type", {"target": "막힌값", "text": "또"}))
    assert r["via"] == "real" and r["tried"] == ["uia:unchanged", "real:unchanged"] and calls == ["click", "또"], r
    assert _st(path)["clicks"].get("값 쓰기 시도") == 2


def test_type_ways_skip_read_only_number_and_unsure_classes():
    g = GenericToolbox.__new__(GenericToolbox)
    calls = []
    orig = (GA.w.IsWindowEnabled, GA.w.style)
    import easywinwork.automation.generic as G
    try:
        G.w.IsWindowEnabled = lambda h: True
        for style, text, want in ((0x0800, "a", ["message"]), (0x2000, "12a", ["message"]), (0x2000, "123", ["message", "real"]),
                                  (0x2000, "１２３", ["message"]), (0, "가", ["message", "real"])):
            G.w.style = lambda h, s=style: s
            calls.append(g._type_ways(1, "Edit", "", text, True) == want)
        G.w.style = lambda h: 0x2000  # RichEdit에서 이 비트는 ES_DISABLENOSCROLL이다(숫자 칸이 아님)
        assert g._type_ways(1, "RichEdit20W", "", "a", True) == ["message", "real"]
        G.w.style = lambda h: 0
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
    g.channel_hints = {"click": {r["ctl"]: {"first": [], "last": ["uia"], "known": ["message"]}}}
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


def _combo_box(monkeypatch, deaf):
    c = _Combo(deaf)
    for k, v in {"combo_items": lambda h: ["하나", "둘", "셋"], "combo_index": lambda h: c.index, "send": c.send,
                 "IsWindowEnabled": lambda h: True, "get_text": lambda h, *a: ["하나", "둘", "셋"][c.index], "GetParent": lambda h: 1,
                 "GetDlgCtrlID": lambda h: 5, "hv": lambda h: h}.items():
        monkeypatch.setattr(GA.w, k, v, raising=False)
    g = GenericToolbox.__new__(GenericToolbox)
    g.channel_hints, g._worked, g.allow_real, g.real_setting = {}, {}, False, False
    g._ctl_name = lambda **k: "ThunderRT6ComboBox"
    return c, g, Item(via="win", h=7, kind="combo", name="구분", rect=(0, 0, 10, 10))


@pytest.mark.parametrize("deaf", [False, True])
def test_combo_ladder_only_when_selection_did_not_move(monkeypatch, deaf):
    c, g, it = _combo_box(monkeypatch, deaf)
    seen = []

    def by_uia(it, want, approval=None):
        seen.append(want)
        c.index = 1
        return {"selected": want, "via": "uia", "verified": True}
    g._select_child = by_uia
    r = g._select_combo_win(it, "둘")
    if deaf:
        assert r["via"] == "uia" and r["tried"] == ["message:unchanged", "uia:ok"] and seen == ["둘"], r
        assert GA.WM_COMMAND not in c.sent  # 골라지지 않은 채로 '골랐다' 알림을 보내지 않았다
    else:
        assert r["via"] == "message" and r["verified"] is True and "tried" not in r and seen == [], r
        assert ("select", "ThunderRT6ComboBox") in g._worked
    c.index, c.sent = 0, []
    g._worked = {("select", "ThunderRT6ComboBox"): {"message"}}  # 창 메시지가 통한 적이 있으면 바꾸지 않는다
    seen.clear()
    r = g._select_combo_win(it, "셋")
    assert seen == [] and r["via"] == "message", r
    if deaf:
        assert r["verified"] is False and r["tried"] == ["message:unchanged"], r
        assert GA.WM_COMMAND not in c.sent  # 그대로인 선택을 '골랐다'고 알리지 않는다(검토 9)


def test_combo_uia_error_after_selecting_is_not_sent_again(monkeypatch):
    c, g, it = _combo_box(monkeypatch, True)

    def selects_then_fails(it, want, approval=None):
        c.index = 2  # 골랐지만
        raise RuntimeError("닫다가 오류")
    g._select_child = selects_then_fails
    r = g._select_combo_win(it, "셋")
    assert r["via"] == "uia" and r["verified"] is True and r["tried"] == ["message:unchanged", "uia:ok"], r
    assert c.sent.count(GA.CB_SETCURSEL) == 1 and GA.WM_COMMAND not in c.sent  # 다시 고르거나 알림을 또 보내지 않았다
    c.index, c.sent = 0, []
    g._select_child = lambda it, want, approval=None: {"ok": False, "error": {"code": "not_found"}}
    r = g._select_combo_win(it, "셋")
    assert r["verified"] is False and r["tried"] == ["message:unchanged", "uia:failed"], r
    assert c.sent.count(GA.CB_SETCURSEL) == 1 and GA.WM_COMMAND not in c.sent


class _Sel:
    """접근성 고르기를 흉내 낸다: 고르면 pick이 골라진다(다른 항목일 수 있음)."""

    def __init__(self, pick):
        self.value, self.pick = "하나", pick

    def select_item(self, e):
        self.value = self.pick
        return True

    def default_action(self, e):
        return False

    def state(self, e):
        return {"value": self.value}

    def parent(self, e):
        return None


def _chooser(uia, qt=False):
    g = GenericToolbox.__new__(GenericToolbox)
    g.uia, g.cur, g.channel_hints, g._worked, g.allow_real, g.real_setting = uia, 0, {}, {}, False, False
    g._is_qt = lambda: qt
    g._raw_windows = lambda: []
    clicks = []
    g._msg_click_elem = lambda opt: clicks.append(opt) or True
    return g, clicks


def test_choose_stops_when_another_item_got_selected():
    g, clicks = _chooser(_Sel("둘"))
    via, done, tried = g._choose({"elem": object()}, object(), "셋", False, "X")
    assert (via, done, tried) == ("uia", False, ["uia:other"]) and clicks == []  # 다른 항목이 골라졌다: 다시 고르지 않는다
    g, clicks = _chooser(_Sel("하나"))  # 고르기가 아무것도 바꾸지 않았다: 다음 통로로
    via, done, tried = g._choose({"elem": object()}, object(), "셋", False, "X")
    assert tried == ["uia:unchanged", "message:unchanged"] and len(clicks) == 1


def test_select_memory_reorders_only_with_a_success_record():
    g, clicks = _chooser(_Sel("하나"))
    g.channel_hints = {"select": {"X": {"first": [], "last": ["uia"], "known": []}}}
    _, _, tried = g._choose({"elem": object()}, object(), "셋", False, "X")
    assert tried[0].startswith("uia:"), tried  # 실패만으로는 틀의 기본 순서를 뒤집지 않는다
    g.channel_hints = {"select": {"X": {"first": [], "last": ["uia"], "known": ["message"]}}}
    _, _, tried = g._choose({"elem": object()}, object(), "셋", False, "X")
    assert tried[0].startswith("message:"), tried
    g, clicks = _chooser(_Sel("하나"), qt=True)  # Qt는 클릭이 먼저다(접근성 선택은 화면만 바꾼다): 실패 기억만으로 바꾸지 않는다
    g.channel_hints = {"select": {"X": {"first": [], "last": ["message"], "known": []}}}
    _, _, tried = g._choose({"elem": object()}, object(), "셋", False, "X")
    assert tried[0].startswith("message:"), tried


def test_ladder_order_never_moves_real_forward_without_the_setting():
    g = GenericToolbox.__new__(GenericToolbox)
    g._worked, g.allow_real, g.real_setting = {}, False, False
    g.channel_hints = {"type": {"E": {"first": ["real"], "last": ["message"], "known": []}}}
    assert g._ladder("type", "E", ["message", "real"]) == (["message", "real"], set())
    g.allow_real = True  # 실행층이 요청 동안 한 번 켠 것: 앞당기지 않는다
    assert g._ladder("type", "E", ["message", "real"])[0] == ["message", "real"]
    g.real_setting = True
    assert g._ladder("type", "E", ["message", "real"])[0] == ["real", "message"]
    assert g._ladder("type", "E", ["message"])[0] == ["message"]  # 힌트가 통로를 더하지는 않는다
    g._worked = {("type", "E"): {"uia"}}
    assert g._ladder("type", "E", ["uia", "real"])[1] == {"uia"}


# ------------------------------------------------------------ 동작 목록의 단계 결과
def test_step_rows_carry_tried_ctl_and_channel_note():
    p = ST.Plan(0, "type", "win_type", {}, None, "")
    row = ST._row(p, {"ok": True, "via": "message", "verified": False, "tried": ["message:unchanged"], "ctl": EDIT,
                      "channel_note": GA.UNCHANGED_NOTE})
    assert row["tried"] == ["message:unchanged"] and row["ctl"] == EDIT and row["channel_note"] == GA.UNCHANGED_NOTE
    row = ST._row(p, {"ok": False, "error": {"code": "needs_foreground", "tried": ["uia:failed"], "ctl": "uia:edit/WPF"}})
    assert row["tried"] == ["uia:failed"] and row["ctl"] == "uia:edit/WPF"


def test_win_do_stops_at_the_unchanged_field_with_the_note(form):
    g, path = form()
    r = g.call("win_do", {"steps": [{"do": "type", "target": "막힌칸", "text": "목록"}, {"do": "click", "target": "도장"}]})
    assert r["ok"] is False and r["error"]["code"] == "verify_failed", r
    row = r["steps"][-1]
    assert row["tried"] == ["message:unchanged"] and row["channel_note"] == GA.UNCHANGED_NOTE, row
    time.sleep(0.3)
    st = _st(path)
    assert st["values"]["막힌칸"] == "" and "도장" not in st["clicks"], st  # 값 쓰기로 넘어가지 않고, 뒤 단계(누르기)도 하지 않았다


def test_resume_gives_real_only_to_the_stopped_step():
    from test_g9_win_do import FakeTB
    tb = FakeTB()
    steps = [{"do": "type", "text": "가"}, {"do": "key", "key": "ctrl+shift+left"}, {"do": "click", "target": "다음"},
             {"do": "key", "key": "ctrl+z"}]
    r = ST.run(tb, steps)
    assert r["error"]["code"] == "needs_foreground" and r["error"]["step"] == 2
    tb.calls.clear()
    r = ST.run(tb, steps, real=True)  # 실행층이 실제 입력으로 이어 한다
    assert [(c[0], c[1].get("real")) for c in tb.calls] == [("win_key", True), ("win_click", None), ("win_key", None)], tb.calls
    assert r["error"]["code"] == "needs_foreground" and r["error"]["step"] == 4  # 뒤 단계는 평소 통로로: 또 필요하면 거기서 멈춘다
    tb.calls.clear()
    r = ST.run(tb, steps, real=True)
    assert r["ok"] and [(c[0], c[1].get("real")) for c in tb.calls] == [("win_key", True)], tb.calls


# ------------------------------------------------------------ 기억(ChannelStore)
def test_outcomes_count_only_what_the_rules_say():
    assert outcomes("type", {"ok": True, "via": "real", "verified": True, "ctl": "E", "tried": ["message:unchanged", "real:ok"]}) == \
        ("E", [("message", False), ("real", True)])
    assert outcomes("type", {"ok": True, "via": "message", "verified": False, "ctl": "E"}) == ("E", [])  # 확인 안 된 것은 성공이 아니다
    assert outcomes("type", {"ok": True, "via": "message", "verified": False, "ctl": "E", "tried": ["message:partial"]}) == ("E", [])
    assert outcomes("type", {"ok": True, "via": "message", "verified": False, "ctl": "E", "tried": ["message:window"]}) == ("E", [])
    assert outcomes("select", {"ok": True, "via": "uia", "verified": False, "ctl": "L", "tried": ["uia:other"]}) == ("L", [])
    assert outcomes("click", {"ok": True, "via": "message", "ctl": "B", "tried": ["uia:failed", "message:sent"]}) == \
        ("B", [("uia", False), ("message", True)])
    assert outcomes("click", {"ok": True, "via": "uia", "ctl": "B"}) == ("B", [("uia", True)])
    assert outcomes("type", {"ok": False, "error": {"code": "needs_foreground", "ctl": "E", "tried": ["uia:failed"]}}) == \
        ("E", [("uia", False)])


def test_store_hints_versions_and_real_promotion(tmp_path):
    s = ChannelStore(tmp_path / "channels.json")
    for _ in range(LEARN_STREAK - 1):
        s.record("Fiti", "5.2.0", "type", EDIT, [("message", False), ("real", True)])
    h = s.hints("fiti.exe", "5.9", allow_real=True)
    assert h["type"][EDIT]["first"] == [] and h["type"][EDIT]["last"] == [], h  # 3번 전에는 실제 입력을 앞당기지 않는다
    s.record("Fiti", "5.2.0", "type", EDIT, [("message", False), ("real", True)])
    h = s.hints("fiti", "5.9", allow_real=True)
    assert h["type"][EDIT]["first"] == ["real"] and h["type"][EDIT]["last"] == ["message"], h
    assert s.hints("fiti", "5.9", allow_real=False)["type"][EDIT]["first"] == []  # 사용자가 실제 입력을 켜지 않았으면 앞당기지 않는다
    assert s.hints("fiti", "6.0", allow_real=True) == {} and s.describe("fiti", "6.0") == ""  # 주 버전이 다르면 쓰지 않는다
    assert s.describe("fiti", "5.0") == "입력칸은 실제 입력"
    s.record("fiti", "6.0", "click", "ThunderRT6CommandButton", [("message", True)])  # 새 주 버전으로 적으면 처음부터
    data = json.loads((tmp_path / "channels.json").read_text(encoding="utf-8"))
    assert data["fiti.exe"]["version"] == "6" and "type" not in data["fiti.exe"], data
    s.record("fiti", "6.0", "type", EDIT, [("message", True)])
    for _ in range(5):
        s.record("fiti", "6.0", "type", EDIT, [("message", False), ("real", True)])
    h = s.hints("fiti", "6.1", allow_real=True)
    assert h["type"][EDIT]["last"] == [], h  # 한 번 통한 통로는 뒤로 미루지 않는다
    assert h["type"][EDIT]["first"] == ["real"], h  # 실제 입력을 앞당기는 것은 '연달아 그대로' 기준(설정이 켜져 있을 때만)
    assert set(h["type"][EDIT]["known"]) == {"message", "real"}
    assert s.forget("fiti") and not s.has("fiti") and s.hints("fiti", "6.1") == {}


def test_store_survives_bad_shapes_locked_and_broken_files(tmp_path, monkeypatch):
    path = tmp_path / "channels.json"
    path.write_text(json.dumps({"fiti.exe": {"version": "5", "used": "어제", "type": [1, 2], "select": {"C": {"message": {"ok": "3"}}},
                                             "click": {"B": "x"}}}), encoding="utf-8")
    s = ChannelStore(path)
    assert s.describe("fiti", "5") == "" and s.hints("fiti", "5") == {}  # 모양이 틀린 칸은 없는 것으로
    assert s.record("fiti", "5.1", "type", EDIT, [("message", True)]) and s.record("fiti", "5.1", "select", "C", [("message", True)])
    assert s.hints("fiti", "5")["type"][EDIT]["known"] == ["message"]  # 틀린 파일이어도 기억이 다시 쌓인다
    assert s.describe("fiti", "5") == "입력칸은 창 메시지, 목록·콤보는 창 메시지"
    locked = tmp_path / "locked.json"
    locked.write_text(json.dumps({"a.exe": {"version": "", "used": 1}}), encoding="utf-8")
    s2 = ChannelStore(locked)
    read = Path.read_text

    def deny(self, *a, **k):
        if self == locked:
            raise PermissionError("다른 프로그램이 잠금")
        return read(self, *a, **k)
    monkeypatch.setattr(Path, "read_text", deny)
    s2.record("b", "", "type", EDIT, [("message", True)])  # 읽지 못한 채로는 쓰지 않는다
    monkeypatch.setattr(Path, "read_text", read)
    assert set(json.loads(locked.read_text(encoding="utf-8"))) == {"a.exe"}  # 있던 기억을 덮어쓰지 않았다
    s2.record("b", "", "type", EDIT, [("message", True)])
    assert set(json.loads(locked.read_text(encoding="utf-8"))) == {"a.exe", "b.exe"}
    broken = tmp_path / "broken.json"
    broken.write_text("{깨진 파일", encoding="utf-8")
    ChannelStore(broken).record("c", "", "type", EDIT, [("message", True)])
    assert broken.with_suffix(".bad").read_text(encoding="utf-8") == "{깨진 파일"  # 깨진 파일은 옆에 남긴다
    assert set(json.loads(broken.read_text(encoding="utf-8"))) == {"c.exe"}


class _InProc:
    """실행층과 진짜 GenericToolbox를 한 프로세스에서 잇는다(set_channel_hints·set_allow_foreground는 워커 메서드 그대로)."""

    def __init__(self, g):
        self.g, self.requests = g, []

    def call_tool(self, name, **a):
        return self.g.call(name, a)

    def request(self, method, **p):
        self.requests.append((method, p))
        if method == "set_channel_hints":
            return Worker.m_set_channel_hints(SimpleNamespace(generic=self.g), **p)
        if method == "set_allow_foreground":
            return Worker.m_set_allow_foreground(SimpleNamespace(tools=SimpleNamespace(), generic=self.g), **p)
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


def test_results_flow_into_memory_and_value_write_is_never_learned_forward(form, tmp_path):
    g, path = form()
    store = ChannelStore(tmp_path / "channels.json")
    c = _InProc(g)
    ex = _executor(c, store)
    for i in range(LEARN_STREAK + 1):
        out = ex.run("win_type", {"target": "막힌칸", "text": "값%d" % i})
        r = json.loads(out.text)
        assert r["tried"] == ["message:unchanged"] and r["verified"] is False and "ctl" not in r, out.text  # ctl은 AI에게 보내지 않는다
    assert _st(path)["values"]["막힌칸"] == ""
    raw = (tmp_path / "channels.json").read_text(encoding="utf-8")
    data = json.loads(raw)
    st = data["chanform.exe"]["type"][EDIT]
    assert st["message"]["fail"] == LEARN_STREAK + 1 and st["message"]["ok"] == 0 and set(st) <= {"message", "used"}, data
    assert data["chanform.exe"]["version"] == "5"
    # 기억 파일에는 실행 파일 이름·컨트롤 종류·통로·횟수만: 창 제목·칸 값·경로가 없다
    for bad in ("통로 폼", "값0", "막힌칸", str(tmp_path), "ChanForm"):
        assert bad not in raw, bad
    keys = {k for prog in data.values() for kind in ("type", "select", "click") for v in (prog.get(kind) or {}).values()
            for ch in v.values() if isinstance(ch, dict) for k in ch}
    assert keys <= {"ok", "fail", "streak", "last_ok"}, keys
    assert g.channel_hints["type"][EDIT]["last"] == ["message"]  # 기억이 창 메시지를 뒤로 보내도 값 쓰기는 사다리에 없다


def test_real_first_needs_the_user_setting_and_a_real_success(form, tmp_path):
    g, path = form()
    store = ChannelStore(tmp_path / "channels.json")
    c = _InProc(g)
    ex = _executor(c, store)
    calls = _fake_real(g)
    ex.real_input_setting = True  # 사용자 설정(세션이 넣는 값)
    for i in range(LEARN_STREAK):
        r = json.loads(ex.run("win_type", {"target": "막힌칸", "text": "값%d" % i}).text)
        assert r["via"] == "real" and r["tried"] == ["message:unchanged", "real:ok"], r
    r = json.loads(ex.run("win_type", {"target": "막힌칸", "text": "다음"}).text)
    assert r["via"] == "real" and "tried" not in r and calls[-1] == "다음", r  # 창 메시지가 연달아 그대로였고 실제 입력이 통했다
    assert ("set_allow_foreground", {"allow": True, "once": True}) not in c.requests  # 실행층이 따로 켜지 않았다
    ex.real_input_setting = False
    g.real_setting = False
    r = json.loads(ex.run("win_type", {"target": "막힌칸", "text": "끝"}).text)
    assert r["via"] == "message" and r["tried"] == ["message:unchanged"], r  # 설정이 꺼지면 앞당기지 않는다


def test_hints_are_sent_again_for_a_new_worker_or_window(tmp_path):
    from easywinwork.agent import toolexec as TE
    store = ChannelStore(tmp_path / "channels.json")
    store.record("ChanForm", "5.1", "type", EDIT, [("message", True)])

    class C:
        def __init__(self):
            self.requests = []

        def request(self, method, **p):
            self.requests.append((method, p))
            return {}

        def call_tool(self, name, **a):
            return {"ok": True, "via": "message", "verified": True, "ctl": EDIT}
    c1, c2 = C(), C()
    ex = _executor(c1, store)
    name = next(iter(ex.targets))
    ex.run("win_type", {"target": "가", "text": "1"})
    ex.run("win_type", {"target": "가", "text": "2"})
    assert len([m for m, _ in c1.requests if m == "set_channel_hints"]) == 1  # 기억이 그대로면 다시 보내지 않는다
    ex.add_target(TE.Target(name, c2, "일반 모드 창", generic=True, access="write", program="ChanForm"))  # 같은 이름, 새 워커
    ex.run("win_type", {"target": "가", "text": "3"})
    assert [m for m, _ in c2.requests].count("set_channel_hints") == 1


def test_other_major_version_does_not_use_memory(form, tmp_path):
    g, path = form()
    store = ChannelStore(tmp_path / "channels.json")
    for _ in range(LEARN_STREAK):
        store.record("ChanForm", "5.1", "type", EDIT, [("message", False), ("real", True)])
    _fake_real(g)
    ex = _executor(_InProc(g), store, version="6.0")
    ex.real_input_setting = True
    r = json.loads(ex.run("win_type", {"target": "막힌칸", "text": "새"}).text)
    assert r["tried"] == ["message:unchanged", "real:ok"], r  # 기억(5판)을 쓰지 않고 기본 순서로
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
                {"i": 1, "do": "type", "ok": True, "via": "real", "verified": True, "tried": ["message:unchanged", "real:ok"], "ctl": EDIT},
                {"i": 2, "do": "click", "ok": True, "via": "message", "tried": ["uia:failed", "message:sent"], "ctl": "uia:custom/WPF"}]}
    ex = _executor(C(), store)
    out = ex.run("win_do", {"steps": [{"do": "type", "target": "막힌칸", "text": "가"}, {"do": "click", "target": "도장"}]})
    assert not out.is_error, out.text
    assert '"ctl"' not in out.text
    data = json.loads((tmp_path / "channels.json").read_text(encoding="utf-8"))["chanform.exe"]
    assert data["type"][EDIT]["real"]["ok"] == 1 and data["type"][EDIT]["message"]["fail"] == 1, data
    assert data["click"]["uia:custom/WPF"]["uia"]["fail"] == 1 and data["click"]["uia:custom/WPF"]["message"]["ok"] == 1, data


def test_resumed_list_counts_only_from_the_stopped_step(tmp_path):
    """실제 입력이 필요해 멈춘 목록을 이어 하면 앞 단계는 다시 세지 않는다. 실행층의 한 번 허용은 once로 알린다."""
    store = ChannelStore(tmp_path / "channels.json")
    row1 = {"i": 1, "do": "type", "ok": True, "via": "message", "verified": True, "ctl": EDIT}

    class C:
        def __init__(self):
            self.requests = []

        def request(self, method, **p):
            self.requests.append((method, p))
            return {}

        def call_tool(self, name, **a):
            if a.get("real"):
                return {"ok": True, "done": 2, "total": 2, "steps": [row1, {"i": 2, "do": "type", "ok": True, "via": "real", "verified": True,
                                                                          "ctl": "uia:edit/WPF"}]}
            return {"ok": False, "error": {"code": "needs_foreground", "retry_real": True, "message": "실제 입력"}, "done": 1, "total": 2,
                    "steps": [row1, {"i": 2, "do": "type", "ok": False, "code": "needs_foreground", "tried": ["uia:failed"],
                                     "ctl": "uia:edit/WPF"}]}
    c = C()
    ex = _executor(c, store)
    out = ex.run("win_do", {"steps": [{"do": "type", "target": "가", "text": "1"}, {"do": "type", "target": "나", "text": "2"}]})
    assert not out.is_error, out.text
    assert ("set_allow_foreground", {"allow": True, "once": True}) in c.requests
    data = json.loads((tmp_path / "channels.json").read_text(encoding="utf-8"))["chanform.exe"]["type"]
    assert data[EDIT]["message"]["ok"] == 1, data  # 이어 한 결과의 1단계는 다시 세지 않았다
    assert data["uia:edit/WPF"]["uia"]["fail"] == 1 and data["uia:edit/WPF"]["real"]["ok"] == 1, data


def test_worker_rpc_keeps_only_known_kinds_and_channels():
    g = SimpleNamespace()
    out = Worker.m_set_channel_hints(SimpleNamespace(generic=g), hints={
        "type": {EDIT: {"first": ["real", "bash"], "last": ["message"], "known": ["uia", 3]}}, "approve": {"x": {"first": ["real"]}}})
    assert out == {"kinds": ["type"]}
    assert g.channel_hints == {"type": {EDIT: {"first": ["real"], "last": ["message"], "known": ["uia"]}}}

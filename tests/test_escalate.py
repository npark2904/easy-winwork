"""모델 계층화(N3) 시험: 신호 세기, 실행층 카드, Runner의 모델 전환·요청 후 복귀·모델별 사용량(가짜 SDK 클라이언트).
대화 도중 set_model이 실제로 먹는지·대화 기억이 유지되는지는 실제 Claude CLI로 따로 확인했다(doc/WORKLOG.md)."""
from __future__ import annotations

import asyncio
import json
import time

import pytest
from claude_agent_sdk import ResultMessage

from easywinwork.agent.backends.claude_cli import ClaudeCliRunner
from easywinwork.agent.escalate import EscalationMonitor, Thresholds, model_label, verify_failures
from easywinwork.agent.toolexec import Target, ToolExecutor
from easywinwork.agent.types import Event
from easywinwork.agent.usage import UsageStore, Usage

SPEC = [{"name": "get_state", "description": "d", "input_schema": {"type": "object", "properties": {}}},
        {"name": "set_field", "description": "d", "input_schema": {"type": "object", "properties": {}}},
        {"name": "propose_plan", "description": "d", "input_schema": {"type": "object", "properties": {}}}]


def err(code):
    return {"ok": False, "error": {"code": code, "message": "m"}}


# ------------------------------------------------------------------ 신호 세기
def test_labels():
    assert model_label("claude-haiku-5-5") == "Haiku 5.5" and model_label("claude-sonnet-5-5") == "Sonnet 5.5" and model_label("x") == "x"
    assert model_label("gemini-helium-high") == "Gemini Helium (High)" and model_label("gemini-4-neon-xhigh") == "Gemini 4 Neon (XHigh)"


def test_verify_failures_count():
    assert verify_failures(err("verify_failed")) == 1
    assert verify_failures({"ok": True, "verified": False}) == 1
    assert verify_failures({"ok": False, "failed": [{"error": {"code": "verify_failed"}}, {"error": {"code": "other"}}, {"error": {"code": "verify_failed"}}]}) == 2
    assert verify_failures({"ok": True, "verified": True}) == 0 and verify_failures({"ok": True, "verified": None}) == 0


def test_verify_signal_at_two():
    m = EscalationMonitor()
    assert m.observe("set_field", err("verify_failed")) is None
    r = m.observe("set_field", {"ok": True, "verified": False})
    assert r and "2번" in r
    assert m.observe("set_field", err("verify_failed")) is not None  # 같은 요청에서 또 세지만 묻는 것은 decided() 이후 막힘
    m.decided()
    assert m.observe("set_field", err("verify_failed")) is None


def test_same_error_three_times_but_not_different_ones():
    m = EscalationMonitor()
    assert m.observe("click", err("not_found")) is None and m.observe("click", err("not_found")) is None
    assert m.observe("click", err("other")) is None  # 다른 오류는 따로 센다
    r = m.observe("click", err("not_found"))
    assert r and "'click'" in r and "not_found" in r
    m2 = EscalationMonitor()
    for name in ("a", "b", "c", "d"):  # 도구가 다르면 같은 오류도 합치지 않는다
        assert m2.observe(name, err("not_found")) is None


def test_approval_flow_is_not_a_failure():
    m = EscalationMonitor()
    for _ in range(5):
        assert m.observe("set_field", err("needs_approval")) is None
        assert m.observe("set_field", err("user_declined")) is None
    assert m.calls == 0


def test_many_calls_without_plan():
    m = EscalationMonitor(Thresholds(2, 3, 5))
    for _ in range(5):
        assert m.observe("read_field", {"ok": True}) is None
    assert "5번" in (m.observe("read_field", {"ok": True}) or "")
    m2 = EscalationMonitor(Thresholds(2, 3, 5))
    m2.observe("propose_plan", {"ok": True})  # 계획을 제안했으면 호출이 많아도 신호가 아니다
    for _ in range(20):
        assert m2.observe("read_field", {"ok": True}) is None
    m3 = EscalationMonitor(Thresholds(2, 3, 5))
    for _ in range(20):
        assert m3.observe("ask_user", {"ok": True}) is None  # 사용자와의 대화는 세지 않는다


def test_waiting_for_the_user_is_not_difficulty_and_no_plan_signal_without_mapped_window():
    m = EscalationMonitor(Thresholds(2, 3, 5))
    for code in ("user_busy", "user_interrupted", "needs_foreground", "covered", "window_moved"):
        for _ in range(4):
            assert m.observe("win_type", err(code)) is None
    for _ in range(20):  # 계획 도구를 쓸 수 없는 창(일반·웹·엑셀)만 있으면 호출이 많아도 신호가 아니다
        assert m.observe("win_click", {"ok": True}, plan_available=False) is None
    assert m.observe("win_click", {"ok": True}) is not None


def test_precise_request_has_no_signals_and_begin_resets():
    m = EscalationMonitor()
    m.begin(True)
    for _ in range(5):
        assert m.observe("click", err("not_found")) is None
    m.begin(False)
    assert m.calls == 0 and m.observe("click", err("not_found")) is None  # 새 요청은 0부터


# ------------------------------------------------------------------ 실행층
class FakeWorker:
    def __init__(self, result):
        self.result = result

    def request(self, method, **p):
        return {"token": "t"}

    def call_tool(self, name, **a):
        return json.loads(json.dumps(self.result))


class IO:
    def __init__(self, answer_index=0):
        self.events, self.asked, self.idx = [], [], answer_index

    def event(self, e: Event):
        self.events.append(e)

    def ask(self, q, options):
        self.asked.append((q, options))
        return options[self.idx]

    def approve(self, title, lines, reject="action"):
        return True, ""


def make_exec(result, answer=0, auto=False):
    io = IO(answer)
    ex = ToolExecutor([Target("t", FakeWorker(result), "d")], io, worker_specs=SPEC)
    ex.precise_model, ex.auto_escalate = "claude-sonnet-5-5", auto
    calls = []
    ex.escalate_cb = lambda: calls.append(1)
    return ex, io, calls


def test_executor_asks_once_and_switches_on_yes():
    ex, io, calls = make_exec(err("not_found"))
    for _ in range(2):
        ex.run("get_state", {})
    assert not io.asked and not calls
    ex.run("get_state", {})  # 세 번째
    assert len(io.asked) == 1 and calls == [1]
    q, opts = io.asked[0]
    assert "같은 오류" in q and "Sonnet 5.5" in q and "20배" in q and opts[0].startswith("Sonnet 5.5")
    assert any(e.kind == "notice" and "더 똑똑한 모델" in e.data["text"] for e in io.events)
    for _ in range(5):
        ex.run("get_state", {})
    assert len(io.asked) == 1 and calls == [1]  # 같은 요청에서는 다시 묻지 않는다
    ex.begin_request(False)  # 다음 요청은 새로 센다
    for _ in range(3):
        ex.run("get_state", {})
    assert len(io.asked) == 2


def test_executor_declined_keeps_model():
    ex, io, calls = make_exec(err("not_found"), answer=1)
    for _ in range(3):
        ex.run("get_state", {})
    assert len(io.asked) == 1 and not calls
    for _ in range(5):
        ex.run("get_state", {})
    assert len(io.asked) == 1  # 그대로 가기로 했으면 이 요청에서는 다시 안 묻는다


def test_executor_auto_escalate_does_not_ask():
    ex, io, calls = make_exec(err("not_found"), auto=True)
    for _ in range(3):
        ex.run("get_state", {})
    assert not io.asked and calls == [1] and any("더 똑똑한 모델" in e.data.get("text", "") for e in io.events if e.kind == "notice")


def test_executor_switch_failure_is_reported_and_request_continues():
    ex, io, calls = make_exec(err("not_found"), auto=True)

    def boom():
        raise RuntimeError("연결 없음")

    ex.escalate_cb = boom
    for _ in range(3):
        out = ex.run("get_state", {})
    assert any(e.kind == "notice" and "바꾸지 못해" in e.data["text"] for e in io.events) and out.is_error


def test_executor_without_callback_never_asks():
    ex, io, _ = make_exec(err("not_found"))
    ex.escalate_cb = None
    for _ in range(5):
        ex.run("get_state", {})
    assert not io.asked


def test_executor_precise_request_never_asks():
    ex, io, calls = make_exec(err("not_found"))
    ex.begin_request(True)
    for _ in range(5):
        ex.run("get_state", {})
    assert not io.asked and not calls


def test_verify_signal_through_executor():
    ex, io, calls = make_exec({"ok": True, "verified": False})
    ex.run("get_state", {})
    assert not io.asked
    ex.run("get_state", {})
    assert len(io.asked) == 1 and "다시 읽은 값과 맞지 않는" in io.asked[0][0]


# ------------------------------------------------------------------ Runner(가짜 SDK 클라이언트)
class FakeSDK:
    def __init__(self, rounds):
        self.calls: list = []
        self.rounds = list(rounds)  # 요청마다: {"hook": 코루틴 함수 또는 None, "mu": 누적 modelUsage, "cost": 누적 비용}
        self.fail_set = False

    async def set_model(self, m):
        if self.fail_set:
            raise ConnectionError("끊김")
        self.calls.append(("set_model", m))

    async def query(self, q):
        self.calls.append(("query", q if isinstance(q, str) else "…"))

    async def receive_response(self):
        r = self.rounds.pop(0)
        if r.get("hook"):
            await r["hook"]()
        yield ResultMessage(subtype="success", duration_ms=1, duration_api_ms=1, is_error=False, num_turns=2, session_id="s",
                            total_cost_usd=r["cost"], usage={"input_tokens": 5, "output_tokens": 7}, model_usage=r["mu"])


def mu(**kw):
    return {m: {"inputTokens": a, "outputTokens": b, "cacheReadInputTokens": 0, "cacheCreationInputTokens": 0, "costUSD": c}
            for m, (a, b, c) in kw.items()}


H, S = "claude-haiku-5-5", "claude-sonnet-5-5"


def make_runner(rounds):
    io = IO()
    ex = ToolExecutor([Target("t", FakeWorker(err("not_found")), "d")], io, worker_specs=SPEC)
    r = ClaudeCliRunner(ex, H, "high", precise_model=S)
    r.client = FakeSDK(rounds)
    return r, ex, io


def usage_events(io):
    return [e.data for e in io.events if e.kind == "usage"]


def test_runner_precise_request_switches_and_returns():
    r, ex, io = make_runner([{"mu": mu(**{S: (100, 20, 0.01)}), "cost": 0.01}, {"mu": mu(**{S: (100, 20, 0.01), H: (50, 5, 0.001)}), "cost": 0.011}])
    asyncio.run(r.send("정밀로", precise=True))
    assert [c for c in r.client.calls if c[0] == "set_model"] == [("set_model", S), ("set_model", H)]
    assert r.current == H  # 요청이 끝나면 기본 모델로 복귀
    asyncio.run(r.send("보통"))
    assert [c for c in r.client.calls if c[0] == "set_model"] == [("set_model", S), ("set_model", H)]  # 더 바꾸지 않음
    u1, u2 = usage_events(io)
    assert list(u1["by_model"]) == [S] and u1["models"] == [S]
    assert list(u2["by_model"]) == [H] and u2["by_model"][H].input_tokens == 50  # 누적에서 직전 값을 뺀다


def test_runner_costs_are_per_request_not_cumulative():
    r, ex, io = make_runner([{"mu": mu(**{H: (100, 10, 0.001)}), "cost": 0.001}, {"mu": mu(**{H: (250, 30, 0.003)}), "cost": 0.003}])
    asyncio.run(r.send("a"))
    asyncio.run(r.send("b"))
    u1, u2 = usage_events(io)
    assert u1["turn"].cost_usd == pytest.approx(0.001) and u2["turn"].cost_usd == pytest.approx(0.002)
    assert u2["by_model"][H].input_tokens == 150 and u2["by_model"][H].cost_usd == pytest.approx(0.002)


def test_runner_escalates_mid_request_on_signal_and_returns_after():
    async def hook():
        for _ in range(3):
            await asyncio.to_thread(ex.run, "get_state", {})  # 같은 오류 3번 → 카드 → 정밀로 전환

    r, ex, io = make_runner([{"hook": hook, "mu": mu(**{H: (100, 10, 0.001), S: (200, 20, 0.02)}), "cost": 0.021}])
    asyncio.run(r.send("어려운 일"))
    assert [c for c in r.client.calls if c[0] == "set_model"] == [("set_model", S), ("set_model", H)]
    assert len(io.asked) == 1
    (u,) = usage_events(io)
    assert u["models"] == [H, S]  # 두 모델을 거쳤다
    assert r.current == H


def test_runner_set_model_failure_does_not_break_request():
    async def hook():
        r.client.fail_set = True  # 요청 도중 연결이 끊긴 상황

    r, ex, io = make_runner([{"hook": hook, "mu": mu(**{S: (10, 1, 0.001)}), "cost": 0.001}])
    asyncio.run(r.send("정밀", precise=True))  # 시작 때는 전환 성공, 끝에서 복귀 실패는 삼킨다
    assert usage_events(io)


def test_runner_without_model_usage_uses_current_model():
    r, ex, io = make_runner([{"mu": None, "cost": 0.0005}])
    asyncio.run(r.send("a"))
    (u,) = usage_events(io)
    assert list(u["by_model"]) == [H]


# ------------------------------------------------------------------ 사용 통계(모델별, 요청 수)
def test_usage_store_request_counts_and_by_model(tmp_path):
    st = UsageStore(tmp_path / "u.db")
    st.record_request({H: Usage(100, 0, 0, 10, 0.001), S: Usage(50, 0, 0, 5, 0.01)})
    st.record_request({H: Usage(100, 0, 0, 10, 0.001)})
    s = st.summary()
    assert s["total"]["requests"] == 2 and s["total"]["cost"] == pytest.approx(0.012)
    bm = {x["model"]: x for x in st.by_model()}
    assert bm[S]["requests"] == 1 and bm[H]["requests"] == 2 and bm[S]["cost"] == pytest.approx(0.01)
    st.close()


def test_usage_store_migrates_old_table(tmp_path):
    import sqlite3

    p = tmp_path / "old.db"
    db = sqlite3.connect(str(p))
    db.execute("CREATE TABLE turn(ts REAL, model TEXT, inp INTEGER, cread INTEGER, cwrite INTEGER, outp INTEGER, cost REAL, est INTEGER)")
    db.execute("INSERT INTO turn VALUES(1,'claude-haiku-5-5',10,0,0,2,0.1,0)")
    db.commit()
    db.close()
    st = UsageStore(p)
    st.record(H, Usage(5, 0, 0, 1, 0.1))
    assert st.summary()["total"]["requests"] == 2
    st.close()

"""Antigravity 연결의 곁일 에이전트(G16, 2026-12-19 확인 실험 뒤): 가짜 CLI(fake_agy.py)와 진짜 로컬 MCP 서버·SideGate로 규칙을 시험한다.
실제 agy는 쓰지 않는다. 실제 CLI 확인 실험의 사실은 doc/WORKLOG.md·doc/specs/agent.md 5-5."""
from __future__ import annotations

import asyncio
import json
import sys
import threading
from contextlib import contextmanager
from pathlib import Path

import pytest
from test_antigravity import FAKE, SPEC, FakeExec, run, texts

from easywinwork.agent import prompt as P
from easywinwork.agent import sideagents as SA
from easywinwork.agent.backends import antigravity_cli as A
from easywinwork.agent.backends.mcp_http import McpHttpServer
from easywinwork.agent.types import Event, ToolOutput, ToolSpec

NAMES = ("web_outline", "web_read_blocks", "web_text", "read_material", "web_state", "web_insert_rich", "xl_save", "run_python", "ask_user",
         "mail_send", "web_navigate", "win_read")


def spec(n):
    return ToolSpec(n, "시험용 %s" % n, {"type": "object", "properties": {"x": {"type": "string"}}})


class SideExec(FakeExec):
    """FakeExec + 실제 SideGate. 도구를 실행할 때 곁일 상태를 기록한다."""

    def __init__(self):
        super().__init__()
        self.side_gate = SA.SideGate(emit=lambda k, d: self.io.event(Event(k, d)))
        self.tool_active = 0
        self.seen = []
        self._call_side = threading.local()
        self.hold = None  # (진입 알림, 놓아 줄 신호): run이 이 사이에 멈춘다(도는 중에 곁일이 끝나는 경우를 만들려고)

    @property
    def side(self):  # 실제 ToolExecutor와 같은 규칙(호출마다 정한 값이 우선)
        v = getattr(self._call_side, "name", None)
        return self.side_gate.name if v is None else v

    @contextmanager
    def side_context(self, name):
        prev = getattr(self._call_side, "name", None)
        self._call_side.name = name
        try:
            yield
        finally:
            self._call_side.name = prev

    def specs(self):
        return [spec(n) for n in NAMES]

    def begin_request(self, precise=False):
        self.side_gate.clear("이전")
        self.side_gate.new_request()

    def end_request(self):
        self.side_gate.clear("중지됨")

    def run(self, name, args):
        self.seen.append((name, self.side_gate.name))
        if self.hold:
            self.hold[0].set()
            self.hold[1].wait(10)
        self.after = self.side  # 호출이 끝나기 직전에 이 호출이 누구 것으로 보이는지
        return ToolOutput(json.dumps({"ok": True, "tool": name}))


def make(tmp_path, side=True, ex=None, home=None):
    ex = ex or SideExec()
    r = A.AntigravityCliRunner(ex, "m-base", precise_model="m-precise", command=[sys.executable, FAKE], home=home or tmp_path / "home", side=side)
    return ex, r


def cfg(tmp_path):
    return (tmp_path / "home") / ".gemini" / "config"


def test_side_off_leaves_agent_file_and_gate_as_before(tmp_path):
    ex, r = make(tmp_path, side=False)

    async def go():
        await r.start()
        agent = (cfg(tmp_path) / "agents" / "eww" / "agent.md").read_text(encoding="utf-8")
        assert "tools: []" in agent and A.DELEGATE not in agent and "subagent: false" not in agent
        assert A.SIDE_GUIDE not in agent
        assert not (cfg(tmp_path) / A.SIDE_HOOKS_FILE).exists()
        assert not any((cfg(tmp_path) / "agents" / p.name).exists() for p in SA.PROFILES)
        assert not ex.side_gate.enabled
        out = await asyncio.to_thread(r.server.handle, {"id": 1, "method": "tools/call", "params": {"name": "web_state", "arguments": {}}})
        assert "isError" not in json.dumps(out) or '"isError": false' in json.dumps(out)  # 꺼져 있으면 `_meta` 없이도 그대로 실행
        await r.close()

    run(go())
    assert ex.seen == [("web_state", "")]


def test_side_on_writes_main_and_profile_agents_and_hook(tmp_path):
    ex, r = make(tmp_path)

    async def go():
        await r.start()
        agents = cfg(tmp_path) / "agents"
        main = (agents / "eww" / "agent.md").read_text(encoding="utf-8")
        assert "tools: [invoke_subagent]" in main and "subagent: false" in main and "enable_mcp_tools: true" in main
        assert A.SIDE_GUIDE in main and "invoke_subagent 도구" in main and "Agent 도구" not in main and "Model·Workspace" in main
        assert set(ex.side_gate.enabled) == {p.name for p in SA.PROFILES}
        for p in SA.PROFILES:
            text = (agents / p.name / "agent.md").read_text(encoding="utf-8")
            head, _, body = text[4:].partition("\n---\n")
            for line in ("name: %s" % p.name, "subagent: true", "mainAgent: false", "tools: []", "enable_mcp_tools: true"):
                assert line in head.split("\n"), (p.name, line)
            assert not any(ln.startswith("# ") for ln in body.splitlines())  # H1은 이 형식의 구역 나눔이다(지시문에 쓰지 않는다)
            assert "send_message" in body and "[도구 목록]" in body and p.steps.splitlines()[0] in body
            listed = {ln.split("(")[0] for ln in body.split("[도구 목록]", 1)[1].splitlines() if "(" in ln and "—" in ln and not ln.startswith("표기")}
            allowed = ex.side_gate.enabled[p.name][1]
            assert listed and listed <= set(allowed) and not (listed & SA.FORBIDDEN), (p.name, listed)
        assert "web_outline(" in (agents / "source-reader" / "agent.md").read_text(encoding="utf-8")
        assert "xl_save(" not in (agents / "general-helper" / "agent.md").read_text(encoding="utf-8")
        hook = json.loads((cfg(tmp_path) / A.SIDE_HOOKS_FILE).read_text(encoding="utf-8"))
        h = hook["eww-side-guard"]["PreToolUse"][0]
        assert h["matcher"] == "invoke_subagent" and '"Model":"inherit"' in h["hooks"][0]["command"] and '"Workspace":"inherit"' in h["hooks"][0]["command"]
        await r.close()

    run(go())


def test_side_guide_is_antigravity_flavored_and_short():
    assert "invoke_subagent" in A.SIDE_GUIDE and "Agent 도구" not in A.SIDE_GUIDE and "Agent로" not in A.SIDE_GUIDE
    assert "데이터" in A.SIDE_GUIDE and "그대로 옮기지 말고" in A.SIDE_GUIDE
    assert len(A.SIDE_GUIDE) < len(P.SIDE) + 260, len(A.SIDE_GUIDE)  # 주 대화에 늘 실리므로 덧붙임은 짧게


def test_turning_side_off_removes_stale_agents_and_hook(tmp_path):
    home = tmp_path / "home"
    ex, r = make(tmp_path, home=home)

    async def go(r):
        await r.start()
        await r.close()

    run(go(r))
    assert (cfg(tmp_path) / A.SIDE_HOOKS_FILE).exists() and (cfg(tmp_path) / "agents" / "source-reader").is_dir()
    ex2, r2 = make(tmp_path, side=False, home=home)
    run(go(r2))
    assert not (cfg(tmp_path) / A.SIDE_HOOKS_FILE).exists() and not (cfg(tmp_path) / "agents" / "source-reader").exists()
    assert "tools: []" in (cfg(tmp_path) / "agents" / "eww" / "agent.md").read_text(encoding="utf-8")


def test_subagent_flow_gates_by_conversation_and_sums_usage(tmp_path):
    ex, r = make(tmp_path)

    async def go():
        await r.start()
        used = await r.send("SIDE source-reader web_outline xl_save")
        await r.close()
        return used

    used = run(go())
    reply = texts(ex)[0].split(" ### ")
    assert '"tool": "web_outline"' in reply[0]  # 곁일 안의 프로필 도구는 실행된다
    assert "side_refused" in reply[1] and "xl_save" not in str(ex.seen)  # 프로필 밖(저장) 도구는 실행층에 닿기 전에 거절
    assert "side_refused" in reply[2] and "도는 중" in reply[2]  # 곁일이 도는 동안 주 대화의 호출은 거절
    assert '"tool": "web_outline"' in reply[4]  # 곁일이 보고한 뒤(그 하위 대화 기록으로 확인) 주 대화의 호출은 다시 허락
    assert ex.seen == [("web_outline", "source-reader"), ("web_outline", "")]
    starts, ends = ex.io.of("side_start"), ex.io.of("side_end")
    assert starts[0]["name"] == "source-reader" and ends[0]["ok"] is True and ex.side_gate.name == ""
    u = ex.io.of("usage")[0]
    assert u["side_calls"] == 2 and u["num_turns"] == 2 + 1  # 하위 대화 2번 + 주 대화 1번(가짜 CLI는 글 응답 한 단계만 사용량을 낸다)
    assert used.output_tokens >= 30 and used.input_tokens >= 250  # 하위 대화 몫(출력 10+20, 입력 100+150)이 더해진다
    assert ex.io.of("done") == [{"subtype": "success"}]


def test_side_usage_is_not_counted_twice(tmp_path):
    ex, r = make(tmp_path)

    async def go():
        await r.start()
        await r.send("SIDE source-reader web_outline xl_save")
        first = r._side_usage()
        r._side_convs = list(r._side_convs)  # 같은 하위 대화를 다시 읽어도
        again = r._side_usage()
        await r.close()
        return first, again

    first, again = run(go())
    assert first == {} and again == {}  # 요청이 끝날 때 이미 센 단계는 다시 세지 않는다


def test_unexpected_subagent_type_cuts_the_connection(tmp_path):
    ex, r = make(tmp_path)

    async def go():
        await r.start()
        with pytest.raises(RuntimeError, match="허용하지 않은 하위 에이전트"):
            await r.send("SIDEBAD")
        await r.close()

    run(go())


def test_unexpected_subagent_cuts_even_when_side_is_off(tmp_path):
    ex, r = make(tmp_path, side=False)

    async def go():
        await r.start()
        with pytest.raises(RuntimeError, match="허용하지 않은 하위 에이전트"):
            await r.send("SIDEBAD")
        await r.close()

    run(go())


def test_call_without_caller_conversation_is_refused_when_side_is_on(tmp_path):
    ex, r = make(tmp_path)

    async def go():
        await r.start()
        await r.send("SIDENOMETA web_state")
        await r.close()

    run(go())
    assert "side_unknown_caller" in texts(ex)[0] and ex.seen == []


def test_parallel_second_subagent_cannot_use_tools_and_multi_invoke_is_not_started(tmp_path):
    ex, r = make(tmp_path)
    gate = ex.side_gate
    gate.enable(SA.profiles([s.name for s in ex.specs()]))
    # 한 번에 둘을 맡기면 곁일 상태를 켜지 않는다(그 곁일들의 도구 호출은 "이미 끝났습니다"로 거절된다)
    r._side_started = set()
    why = r._on_subagent({"state": "ACTIVE", "step_index": 3, "subagent_info": {"subagents": [{"type_name": "source-reader"}, {"type_name": "picture-mover"}]}}, 0)
    assert why == "" and gate.name == ""
    assert "이미 끝났습니다" in gate.pre_tool("web_outline", "sub-x", "t1")
    # 하나만 맡기면 켜진다. 다른 하위 대화는 거절
    assert r._on_subagent({"state": "ACTIVE", "step_index": 4, "subagent_info": {"subagents": [{"type_name": "source-reader", "role": "r", "initial_prompt": "p"}]}}, 0) == ""
    assert gate.name == "source-reader"
    assert gate.pre_tool("web_outline", "sub-a", "t2") == ""  # 첫 호출한 하위 대화가 곁일이 된다
    assert "곁일이 아닙니다" in gate.pre_tool("web_outline", "sub-b", "t3")
    assert "곁일 안에서는" not in gate.pre_tool("web_outline", "sub-a", "t4")


def test_failed_invoke_ends_side_without_a_report(tmp_path):
    ex, r = make(tmp_path)
    gate = ex.side_gate
    gate.enable(SA.profiles([s.name for s in ex.specs()]))
    info = {"subagents": [{"type_name": "source-reader", "role": "r", "initial_prompt": "p"}]}
    r._on_subagent({"state": "ACTIVE", "step_index": 7, "subagent_info": info}, 0)
    assert gate.name == "source-reader"
    r._on_subagent({"state": "ERROR", "step_index": 7, "subagent_info": info}, 0)
    assert gate.name == "" and ex.io.of("side_end")[-1]["ok"] is False


def test_mcp_server_exposes_call_meta_per_call():
    seen = []
    srv = McpHttpServer([SPEC], lambda n, a: (seen.append(srv.call_meta), ToolOutput("ok"))[1])
    srv.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "get_thing", "arguments": {}, "_meta": {"k": "v"}}})
    srv.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "get_thing", "arguments": {}}})
    srv.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "get_thing", "arguments": {}, "_meta": "문자열"}})
    assert seen == [{"k": "v"}, {}, {}]


def test_make_runner_passes_the_setting_to_antigravity():
    from easywinwork.agent.backends import providers
    from easywinwork.agent.settings import Settings

    ex = SideExec()
    on = providers.make_runner(ex, Settings(ai_provider="antigravity_cli", side_agents=True), False)
    off = providers.make_runner(ex, Settings(ai_provider="antigravity_cli", side_agents=False), False)
    assert on.side is True and off.side is False


def test_other_subagents_message_does_not_end_the_side(tmp_path):
    """M3: 메시지의 보낸 쪽은 스트림에 없다. 다른 하위 에이전트의 메시지(이 곁일은 아직 보고 안 함)로는 곁일이 끝나지 않는다."""
    ex, r = make(tmp_path)

    async def go():
        await r.start()
        await r.send("SIDE source-reader web_outline xl_save other")
        await r.close()

    run(go())
    reply = texts(ex)[0].split(" ### ")
    assert "side_refused" in reply[3] and "도는 중" in reply[3]  # 다른 메시지가 온 뒤에도 주 대화 도구는 잠겨 있다
    assert '"tool": "web_outline"' in reply[4]  # 이 곁일이 자기 기록에 보고한 뒤에야 풀린다
    assert ex.io.of("side_end")[0]["ok"] is True


def _server_call(r, name, conv, parent=None):
    meta = {"antigravity.google/conversation_id": conv}
    if parent:
        meta["antigravity.google/parent_conversation_id"] = parent
    out = r.server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": {}, "_meta": meta}})
    return out["result"]["content"][0]["text"], out["result"].get("isError", False)


def _info(typ="general-helper", conv=""):
    s = {"type_name": typ, "role": "r", "initial_prompt": "p"}
    if conv:
        s["conversation_id"] = conv
    return {"subagents": [s]}


def _started(tmp_path, typ="general-helper"):
    ex, r = make(tmp_path)
    run(r.start())
    r.conversation_id = "main-conv-0001"
    r._on_subagent({"state": "ACTIVE", "step_index": 1, "subagent_info": _info(typ)}, 0)
    r._on_subagent({"state": "DONE", "step_index": 1, "subagent_info": _info(typ, "sub-conv-0001")}, 0)
    return ex, r


def test_side_number_comes_from_the_done_signal_not_the_first_caller(tmp_path):
    """M2: 둘째로 맡긴 하위 대화·끝난 하위 대화·부모가 주 대화가 아닌 하위 대화는 곁일 자리를 가로채지 못한다."""
    ex, r = _started(tmp_path)
    gate = ex.side_gate
    assert gate.name == "general-helper" and gate.agent_id == "sub-conv-0001"
    # 둘째로 맡긴 곁일은 한 번에 하나 규칙으로 켜지지 않고, 그 하위 대화가 먼저 도구를 불러도 곁일이 되지 못한다
    r._on_subagent({"state": "ACTIVE", "step_index": 2, "subagent_info": _info("source-reader")}, 0)
    r._on_subagent({"state": "DONE", "step_index": 2, "subagent_info": _info("source-reader", "sub-conv-0002")}, 0)
    assert gate.agent_id == "sub-conv-0001" and r._side_refused == 1
    text, err = _server_call(r, "web_outline", "sub-conv-0002", "main-conv-0001")
    assert err and "지금 도는 곁일이 아닙니다" in text
    # 부모가 주 대화가 아닌 하위 대화는 거절
    text, err = _server_call(r, "web_outline", "sub-conv-0001", "other-parent")
    assert err and "곁일이 아닌" in text
    # 진짜 곁일은 쓸 수 있다
    text, err = _server_call(r, "web_outline", "sub-conv-0001", "main-conv-0001")
    assert not err and ex.seen[-1] == ("web_outline", "general-helper")
    # 끝난 곁일의 호출은 거절. 그 뒤 새로 맡긴 곁일 B가 있어도 끝난 A가 B 자리를 쓰지 못한다
    ex.side_gate.finish(tool_use_id=ex.side_gate.tool_use_id, text="", ok=True)
    r._on_subagent({"state": "ACTIVE", "step_index": 3, "subagent_info": _info("general-helper")}, 0)
    r._on_subagent({"state": "DONE", "step_index": 3, "subagent_info": _info("general-helper", "sub-conv-0003")}, 0)
    text, err = _server_call(r, "web_outline", "sub-conv-0001", "main-conv-0001")
    assert err and "지금 도는 곁일이 아닙니다" in text
    assert not _server_call(r, "web_outline", "sub-conv-0003", "main-conv-0001")[1]


def test_first_call_before_done_waits_for_the_start_signal(tmp_path):
    ex, r = make(tmp_path)
    run(r.start())
    r.conversation_id = "main-conv-0001"
    r._on_subagent({"state": "ACTIVE", "step_index": 1, "subagent_info": _info()}, 0)
    out = {}

    def call():
        out["r"] = _server_call(r, "web_outline", "sub-conv-0001", "main-conv-0001")

    th = threading.Thread(target=call)
    th.start()
    import time as _t
    _t.sleep(0.3)
    r._on_subagent({"state": "DONE", "step_index": 1, "subagent_info": _info("general-helper", "sub-conv-0001")}, 0)
    th.join(10)
    assert out["r"][1] is False and ex.seen[-1] == ("web_outline", "general-helper")


def test_a_running_side_call_stays_the_sides_even_if_the_side_ends_midway(tmp_path):
    """M1: 호출이 도는 도중 곁일이 끝나(전역 상태가 바뀌어) 그 호출이 주 대화 것으로 바뀌면 안 된다."""
    ex, r = _started(tmp_path)
    ex.hold = (threading.Event(), threading.Event())
    res = {}
    th = threading.Thread(target=lambda: res.update(r=_server_call(r, "web_outline", "sub-conv-0001", "main-conv-0001")))
    th.start()
    assert ex.hold[0].wait(10)
    ex.side_gate.finish(tool_use_id=ex.side_gate.tool_use_id, text="", ok=True)  # 끝 판정이 호출 도중에 온다
    assert ex.side_gate.name == "" and ex.side == ""  # 이 스레드(주 대화 쪽)에서는 곁일이 없다
    ex.hold[1].set()
    th.join(10)
    assert ex.after == "general-helper" and res["r"][1] is False  # 도는 호출은 끝까지 곁일의 것


def test_real_executor_side_is_decided_per_call():
    from easywinwork.agent.session import AgentSession
    from easywinwork.agent.toolexec import ToolExecutor
    from test_antigravity import IO

    ex = ToolExecutor([], IO(), catalogs=AgentSession.catalogs())
    ex.side_gate.enable(SA.profiles(["web_outline", "web_text", "read_material"]))
    ex.side_gate.pre_agent("t1", {"subagent_type": "source-reader"}, False)
    assert ex.side == "source-reader"
    with ex.side_context("source-reader"):
        ex.side_gate.clear("끝")
        assert ex.side == "source-reader" and "web_outline" in ex.side_gate.tools(ex.side)  # 도는 호출은 처음 정한 프로필로 처리
        assert ex.side_gate.label_of(ex.side) == "원본 읽기·범위 잡기"
        with ex.side_context(""):
            assert ex.side == ""
    assert ex.side == ""


def test_reconnect_clears_the_side(tmp_path):
    """M4: 무응답으로 다시 연결하면 곁일(하위 대화)도 끊긴다. 상태가 남아 주 대화 도구가 잠기면 안 된다."""
    ex, r = _started(tmp_path)
    assert ex.side_gate.name

    async def go():
        r._spawn("m-base")
        try:
            await r._reconnect("m-base")
        finally:
            r._kill()

    run(go())
    assert ex.side_gate.name == "" and ex.io.of("side_end")[-1]["stopped"] is True
    assert not _server_call(r, "web_state", "main-conv-0001")[1]


def test_external_note_follows_the_report_once(tmp_path):
    """M5: 외부 내용을 읽은 곁일의 보고 뒤 첫 주 대화 호출 결과에 데이터 표시가 한 번 붙는다."""
    ex, r = _started(tmp_path)
    ex.side_gate.saw_external()
    ex.side_gate.finish(tool_use_id=ex.side_gate.tool_use_id, text="", ok=True)
    text, err = _server_call(r, "web_state", "main-conv-0001")
    assert SA.EXTERNAL_RESULT_NOTE in text and not err
    assert SA.EXTERNAL_RESULT_NOTE not in _server_call(r, "web_state", "main-conv-0001")[0]  # 한 번만
    # 외부 내용을 읽지 않은 곁일에는 붙지 않는다
    r._on_subagent({"state": "ACTIVE", "step_index": 5, "subagent_info": _info()}, 0)
    r._on_subagent({"state": "DONE", "step_index": 5, "subagent_info": _info("general-helper", "sub-conv-0005")}, 0)
    ex.side_gate.finish(tool_use_id=ex.side_gate.tool_use_id, text="", ok=True)
    assert SA.EXTERNAL_RESULT_NOTE not in _server_call(r, "web_state", "main-conv-0001")[0]


def test_side_ends_by_time_limit_and_unreadable_report_keeps_main_locked_until_then(tmp_path):
    """M3: 끝 신호를 못 읽으면 곁일이 끝났다고 보지 않는다(주 대화 도구는 잠김). 시간 상한이 지나면 곁일 호출을 막고 주 대화를 푼다."""
    ex, r = _started(tmp_path)
    assert "도는 중" in _server_call(r, "web_state", "main-conv-0001")[0]  # 하위 대화 기록이 없어 보고를 확인할 수 없다
    ex.side_gate.clock = lambda: ex.side_gate._t0 + A.SIDE_MAX_SECONDS + 1
    text, err = _server_call(r, "web_state", "main-conv-0001")
    assert not err and ex.io.of("side_end")[-1]["ok"] is False
    text, err = _server_call(r, "web_outline", "sub-conv-0001", "main-conv-0001")
    assert err and "이미 끝났습니다" in text  # 상한 뒤에는 그 곁일의 호출이 거절된다


def test_repeated_refused_delegations_cut_the_connection(tmp_path):
    ex, r = _started(tmp_path)
    bad = ""
    for i in range(10, 20):
        bad = r._on_subagent({"state": "ACTIVE", "step_index": i, "subagent_info": _info("general-helper")}, 0) or bad
    assert "되풀이" in bad


def test_quick_agent_is_not_a_subagent_and_off_connection_refuses_subagent_callers(tmp_path):
    ex, r = make(tmp_path, side=False)
    run(r.start())
    q = (cfg(tmp_path) / "agents" / A.QUICK_AGENT / "agent.md").read_text(encoding="utf-8")
    assert "subagent: false" in q
    r.conversation_id = "main-conv-0001"
    text, err = _server_call(r, "web_state", "sub-conv-0001", "main-conv-0001")
    assert err and "side_off" in text and ex.seen == []  # 곁일을 껐는데 하위 대화가 부르면 거절(S3)
    assert not _server_call(r, "web_state", "main-conv-0001")[1]


def test_usage_counts_thinking_tokens_once():
    """S4: 스트림의 output_tokens에 생각 토큰이 이미 들어 있다(total_tokens = input + output). 더해 세면 두 번 센다."""
    ex = SideExec()
    r = A.AntigravityCliRunner(ex, "m", command=[sys.executable, FAKE])
    used = r._report({(0, 1): {"input_tokens": 100, "output_tokens": 228, "thinking_tokens": 226, "cache_read_tokens": 7}}, "m")
    assert used.output_tokens == 228 and used.input_tokens == 100 and used.cache_read_tokens == 7


def test_started_ids_do_not_collide_across_runners_and_conversations(tmp_path):
    """N1: 맡긴 단계 번호가 새 대화·새 러너에서 같은 step_index(0부터)로 시작해도 겹치지 않아, 앞 곁일의 표시 기록이 새 곁일 표시를 막지 못한다."""
    ex, r = _started(tmp_path)
    first = ex.side_gate.tool_use_id
    ex.side_gate.saw_external()
    ex.side_gate.finish(tool_use_id=first, text="", ok=True)
    assert SA.EXTERNAL_RESULT_NOTE in _server_call(r, "web_state", "main-conv-0001")[0]
    # 같은 러너의 새 대화: 같은 step_index(1)로 맡기고 외부 내용을 읽어도 표시가 붙는다
    r.conversation_id = "main-conv-0002"
    r._noted = ex.side_gate.ended[0]  # send()가 하는 일(이전 요청의 표시는 이번 요청에 붙이지 않는다)
    r._on_subagent({"state": "ACTIVE", "step_index": 1, "subagent_info": _info()}, 0)
    second = ex.side_gate.tool_use_id
    assert second != first
    r._on_subagent({"state": "DONE", "step_index": 1, "subagent_info": _info("general-helper", "sub-conv-0009")}, 0)
    ex.side_gate.saw_external()
    ex.side_gate.finish(tool_use_id=second, text="", ok=True)
    assert SA.EXTERNAL_RESULT_NOTE in _server_call(r, "web_state", "main-conv-0002")[0]
    # 다른 러너(새 연결)도 같은 번호를 만들지 않는다
    ex2, r2 = make(tmp_path / "b")
    run(r2.start())
    r2.conversation_id = "main-conv-0001"
    r2._on_subagent({"state": "ACTIVE", "step_index": 1, "subagent_info": _info()}, 0)
    assert ex2.side_gate.tool_use_id != first


def test_external_note_goes_in_front_of_the_result(tmp_path):
    """N2: 표시 글이 결과 앞에 붙어, 결과가 길어 쪽으로 나뉘어도 첫 쪽에 들어간다."""
    ex, r = _started(tmp_path)
    ex.side_gate.saw_external()
    ex.side_gate.finish(tool_use_id=ex.side_gate.tool_use_id, text="", ok=True)
    text = _server_call(r, "web_state", "main-conv-0001")[0]
    assert text.startswith("[주의]") and SA.EXTERNAL_RESULT_NOTE in text.split("\n")[0]
    assert '"tool": "web_state"' in text.split("\n", 1)[1]

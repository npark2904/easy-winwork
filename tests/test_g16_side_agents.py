"""곁일 에이전트(G16): 프로필·연결 옵션·실행층의 곁일 상태(한 번에 하나, 묻는 도구 거절, 승인 카드 줄)·사용량·화면 묶음.
실제 CLI는 부르지 않는다(실험은 설계서 4-1대로 손으로 했다: doc/WORKLOG.md). 가짜 워커·가짜 SDK 클라이언트로 시험."""
from __future__ import annotations

import asyncio
import json
import struct
import subprocess
import sys
import zlib
from pathlib import Path

import pytest

pytest.importorskip("claude_agent_sdk")

from claude_agent_sdk import AssistantMessage, ResultMessage, TextBlock  # noqa: E402

from easywinwork.agent import prompt as P  # noqa: E402
from easywinwork.agent import sideagents as SA  # noqa: E402
from easywinwork.agent import toolexec as TX  # noqa: E402
from easywinwork.agent.backends import claude_cli as C  # noqa: E402
from easywinwork.agent.session import AgentSession  # noqa: E402
from easywinwork.agent.settings import Settings  # noqa: E402
from easywinwork.agent.toolexec import Target, ToolExecutor  # noqa: E402
from easywinwork.agent.types import Event  # noqa: E402
from easywinwork.automation.tools import TOOL_SPECS  # noqa: E402

MAPPED = [{"name": n, "description": d, "input_schema": s} for n, d, s in TOOL_SPECS]
ALL_PROFILES = {"source-reader", "editor-filler", "picture-mover", "general-helper"}


def j(out):
    return json.loads(out.text)


def png(w=40, h=20) -> bytes:
    raw = b"".join(b"\0" + bytes((200, 40, 40)) * w for _ in range(h))

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


class IO:
    def __init__(self, approve=True):
        self.events: list[Event] = []
        self.asked, self.cards = [], []
        self._approve = approve

    def event(self, e):
        self.events.append(e)

    def of(self, kind):
        return [e.data for e in self.events if e.kind == kind]

    def ask(self, q, options):
        self.asked.append((q, options))
        return options[0] if options else ""

    def approve(self, title, lines, reject="action"):
        self.cards.append((title, list(lines)))
        return self._approve, "" if self._approve else "아니오"


class Worker:
    """화면 지도 창: '등록'은 승인 토큰이 있어야 눌린다."""

    def __init__(self):
        self.calls, self.tokens = [], set()

    def request(self, method, **p):
        if method == "list_tools":
            return MAPPED
        if method == "issue_approval":
            tok = "tok%d" % len(self.tokens)
            self.tokens.add((tok, p["action"]))
            return {"token": tok}
        return {}

    def call_tool(self, name, **a):
        self.calls.append((name, a))
        if name == "click":
            action = "click:" + a["button"]
            if a["button"] == "등록" and (a.get("approval"), action) not in self.tokens:
                return {"ok": False, "error": {"code": "needs_approval", "message": "승인 필요", "action": action}}
            return {"ok": True, "clicked": a["button"]}
        return {"ok": True}


def mapped_exec(approve=True):
    io = IO(approve)
    w = Worker()
    ex = ToolExecutor([Target("t0", w, "접수 창")], io)
    ex.side_gate.enable(SA.profiles([s.name for s in ex.specs()]))
    return ex, io, w


def dyn_exec():
    return ToolExecutor([], IO(), catalogs=AgentSession.catalogs())


def start_side(ex, name="general-helper", tid="tu1", aid="ag1"):
    assert ex.side_gate.pre_agent(tid, {"subagent_type": name, "description": "맡긴 일", "prompt": "목표: …"}, from_side=False) == ""
    ex.side_gate.started(aid, name)


# ------------------------------------------------------------------ 프로필
def test_profiles_never_hold_delegation_asking_mail_or_save_tools():
    names = [s.name for s in dyn_exec().specs()] + ["Agent", "Task"]
    items = SA.profiles(names)
    assert {p.name for p, _ in items} == ALL_PROFILES
    for p, tools in items:
        assert tools and not set(tools) & SA.FORBIDDEN, (p.name, set(tools) & SA.FORBIDDEN)
        assert set(tools) <= set(names)
    assert {"ask_user", "propose_plan", "propose_batch", "pick_target", "request_window", "save_rule", "mail_send", "Agent",
            "Task"} <= SA.FORBIDDEN
    common = dict((p.name, t) for p, t in items)["general-helper"]
    assert "web_insert_rich" in common and "run_python" in common and "mail_send" not in common and "export_file" not in common


def test_profile_prompts_carry_the_io_contract():
    for p in SA.PROFILES:
        text = p.prompt()
        for word in ("입력 부족", "2천 자", "묻지 않는다", "사용자에게 물어야 할 것", "만든 자료 이름", "데이터", "게시·저장·보내기"):
            assert word in text, (p.name, word)
        assert p.name == p.name.lower() and p.description
    assert SA.by_name("picture-mover").view_captures and not SA.by_name("editor-filler").view_captures


# ------------------------------------------------------------------ 연결 옵션
def test_options_with_side_agents_open_only_the_delegation_tool():
    ex = dyn_exec()
    o = C.make_options(ex, side=True)
    assert o.tools == ["Agent"] and o.setting_sources == [] and o.strict_mcp_config and o.permission_mode == "dontAsk"
    assert set(o.allowed_tools) == set(C.tool_names(ex)) | {"Agent"}
    for name in ("Bash", "PowerShell", "Read", "Write", "Edit", "Glob", "Grep", "WebFetch", "WebSearch", "Agent(fork)"):
        assert name in o.disallowed_tools
    assert set(o.agents) == ALL_PROFILES
    for name, d in o.agents.items():
        assert d.tools and all(t.startswith("mcp__eww__") for t in d.tools), name
        assert not {t[len("mcp__eww__"):] for t in d.tools} & SA.FORBIDDEN, name
        assert d.background is False and d.model == "inherit" and d.maxTurns and "Bash" in d.disallowedTools
    for k, v in C.SIDE_ENV.items():
        assert o.env[k] == v
    assert o.env["CLAUDE_AGENT_SDK_DISABLE_BUILTIN_AGENTS"] == "1" and o.env["CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH"] == "1"
    assert o.env["CLAUDE_CODE_DISABLE_BACKGROUND_TASKS"] == "1"
    assert set(o.hooks) == {"PreToolUse", "PostToolUse", "PostToolUseFailure", "SubagentStart", "SubagentStop"}
    assert o.hooks["PreToolUse"][0].on_failure == "block"  # 훅이 실패하면 그 호출을 막는다
    assert o.system_prompt == P.system_for(ex) + "\n" + P.SIDE
    assert set(ex.side_gate.enabled) == ALL_PROFILES


def test_options_without_side_agents_are_the_same_as_before():
    ex = dyn_exec()
    o = C.make_options(ex)
    assert o.tools == [] and o.agents is None and o.hooks is None
    assert o.allowed_tools == C.tool_names(ex) and o.system_prompt == P.system_for(ex)
    assert not set(C.SIDE_ENV) & set(o.env)
    assert o.disallowed_tools == C.BLOCKED_BUILTINS  # 둘째 방어선은 곁일과 상관없이(내장 도구가 하나도 없으니 동작은 같다)
    assert "Agent" not in o.disallowed_tools  # 맡기는 도구는 켤 때만 tools에 넣는다(끄면 아예 없다)
    assert not ex.side_gate.enabled
    # 설정이 꺼져 있으면 연결도 끈 채로 만든다
    from easywinwork.agent.backends import providers

    r = providers.make_runner(ex, Settings(side_agents=False), False)
    assert r.options.tools == [] and r.options.agents is None and not r.side
    r = providers.make_runner(ex, Settings(), False)  # 기본은 켬
    assert r.options.tools == ["Agent"] and r.side


def test_side_guide_is_short_and_only_on_claude():
    assert len(P.SIDE) < 400, len(P.SIDE)  # 주 대화에 늘 실리므로 짧게(2026-12-16: 323자)
    assert P.SIDE.strip() not in P.system_for(dyn_exec())  # 공통 안내문(두 연결이 함께 씀)에는 곁일 안내가 없다


def test_antigravity_gets_no_delegation_even_when_the_setting_is_on(tmp_path):
    from easywinwork.agent.backends import antigravity_cli as A
    from easywinwork.agent.backends import providers

    ex = dyn_exec()
    r = providers.make_runner(ex, Settings(ai_provider="antigravity_cli", side_agents=True), False)
    assert isinstance(r, A.AntigravityCliRunner) and not ex.side_gate.enabled
    specs = ex.specs() + [A.IMAGES_TOOL]
    full = A._guides(ex, specs, {"mapped", "generic", "web", "excel"}, True)
    assert P.SIDE.strip() not in full and "곁일" not in full
    assert A.ALLOWED_STEPS == {"call_mcp_tool", "list_resources", "read_resource", "manage_task"}
    A.write_agent(tmp_path, full)
    head = next((tmp_path / ".gemini" / "config" / "agents").rglob("agent.md")).read_text(encoding="utf-8").split("---")[1]
    assert "tools: []" in head


# ------------------------------------------------------------------ 실행층
def test_side_refuses_asking_tools_mail_and_save_in_code():
    ex, io, w = mapped_exec()
    start_side(ex)
    assert ex.side == "general-helper"
    for name, args in (("ask_user", {"question": "어느 것?", "options": ["A", "B"]}), ("propose_plan", {"summary": "s", "items": []}),
                       ("request_window", {"hint": "x"}), ("save_rule", {"kind": "synonym", "match": ["a"], "to": "b"}),
                       ("pick_target", {"field": "x"}), ("propose_batch", {"rows": []})):
        r = j(ex.run(name, args))
        assert r["error"]["code"] == "side_refused" and r["error"]["message"] == SA.ASK_REFUSED, (name, r)
    assert j(ex.run("mail_send", {}))["error"]["message"] == SA.MAIL_REFUSED
    assert j(ex.run("export_file", {"file": "out/a.csv"}))["error"]["message"] == SA.SAVE_REFUSED
    assert io.asked == [] and io.cards == []
    assert ex.side_gate.finish(tool_use_id="tu1", text="결과: 성공\n한 일: 읽기", ok=True)
    assert ex.side == "" and j(ex.run("ask_user", {"question": "어느 것?", "options": ["A", "B"]}))["answer"] == "A"
    assert io.of("side_start")[0]["label"] == "공통 곁일" and io.of("side_end")[0]["result"] == "결과: 성공"


def test_side_approval_card_names_the_side_and_danger_still_needs_approval():
    ex, io, w = mapped_exec(approve=False)
    start_side(ex)
    r = j(ex.run("click", {"button": "등록"}))
    assert r["error"]["code"] == "user_declined", r
    assert not any(n == "click" and a.get("approval") for n, a in w.calls)  # 거절하면 토큰 없이 끝: 누르지 않았다
    title, lines = io.cards[0]
    assert lines[0].startswith("대상:") and lines[1] == "곁일: 공통 곁일이(가) 요청", lines
    io._approve = True
    r = j(ex.run("click", {"button": "등록"}))
    assert r["ok"] and r["clicked"] == "등록"
    assert w.calls[-1][1].get("approval")  # 승인 토큰으로만 눌렸다
    assert "곁일: 공통 곁일이(가) 요청" in io.cards[1][1]
    ex.side_gate.finish(agent_id="ag1", text="결과: 성공")
    ex.run("click", {"button": "등록"})
    assert not any(x.startswith("곁일:") for x in io.cards[2][1])  # 주 대화의 카드에는 없다


def test_auto_mode_judge_is_told_the_side_asked(tmp_path, monkeypatch):
    monkeypatch.setattr(TX, "QUICK_LOG", tmp_path / "q.jsonl")
    seen = []

    class Web:
        def __init__(self):
            self.calls = []

        def request(self, method, **p):
            return {"token": "tok"} if method == "issue_approval" else {}

        def call_tool(self, name, **a):
            self.calls.append((name, a))
            if a.get("approval") != "tok":
                return {"ok": False, "error": {"code": "needs_approval", "action": "web_click:'임시 저장' 단추", "detail": ["단추: 임시 저장"]}}
            return {"ok": True}

    io = IO(approve=False)
    ex = ToolExecutor([Target("편집기", Web(), "웹 창", generic=True, web=True)], io, catalogs=AgentSession.catalogs())
    ex.approval_level = "auto"
    ex.quick = lambda system, prompt, timeout: seen.append(prompt) or '{"severity": "high", "requested": false, "reason": "모름"}'
    ex.side_gate.enable(SA.profiles([s.name for s in ex.specs()]))
    start_side(ex, "editor-filler")
    r = j(ex.run("web_click", {"ref": 3}))
    assert r["error"]["code"] == "user_declined"  # 판단 AI가 높다고 했으니 카드로 물었고, 사용자가 거절했다
    assert "곁일 에이전트('편집기에 넣기')" in seen[0], seen
    assert any(x == "곁일: 편집기에 넣기이(가) 요청" for x in io.cards[0][1]), io.cards


def test_side_state_is_cleared_at_request_end_and_stop_and_mixed_state_is_reset():
    ex, io, w = mapped_exec()
    ex._repeat = ("sig", 3)
    ex._previewed = {("t0", "r"): (0.0, "AAAA")}
    start_side(ex)
    assert ex._repeat == ("", 0) and ex._previewed == {}  # 곁일 시작: 주 대화가 본 그림으로 곁일이 붙이지 않게
    ex._previewed = {("t0", "r"): (0.0, "BBBB")}
    ex.end_request()  # 중지하면 CLI는 끝 소식을 주지 않는다(실험 7): 요청 끝에서 끈다
    assert ex.side == "" and ex._previewed == {}
    end = io.of("side_end")[-1]
    assert end["ok"] is False and end["result"] == "중지됨"
    start_side(ex, tid="tu2", aid="ag2")
    ex.begin_request()
    assert ex.side == ""
    # 이미 끝난 곁일의 늦은 소식은 아무것도 바꾸지 않는다
    assert not ex.side_gate.finish(tool_use_id="tu2", text="x")


def test_hooks_allow_only_one_side_at_a_time_and_split_main_and_side_calls():
    ex = dyn_exec()
    C.make_options(ex, side=True)
    hooks = C.side_hooks(ex)
    pre, post_fail = hooks["PreToolUse"][0].hooks[0], hooks["PostToolUseFailure"][0].hooks[0]
    start, stop = hooks["SubagentStart"][0].hooks[0], hooks["SubagentStop"][0].hooks[0]

    def call(fn, **inp):
        return asyncio.run(fn(inp, inp.get("tool_use_id"), None))

    def denied(out):
        return (out.get("hookSpecificOutput") or {}).get("permissionDecision") == "deny"

    agent = {"tool_name": "Agent", "tool_input": {"subagent_type": "editor-filler", "description": "본문 넣기", "prompt": "목표…"}}
    assert call(pre, tool_use_id="a1", **agent) == {}
    call(start, agent_id="ag1", agent_type="editor-filler")
    assert ex.side == "editor-filler"
    second = call(pre, tool_use_id="a2", **agent)
    assert denied(second) and "한 번에 하나" in second["hookSpecificOutput"]["permissionDecisionReason"]
    call(post_fail, tool_name="Agent", tool_use_id="a2", error="거절")  # 거절된 둘째의 실패 소식이 첫째를 끄지 않는다
    assert ex.side == "editor-filler"
    assert denied(call(pre, tool_use_id="a3", agent_id="ag1", **agent))  # 곁일 안에서 다시 맡기기
    assert call(pre, tool_name="mcp__eww__web_insert_rich", tool_use_id="t1", agent_id="ag1", tool_input={}) == {}
    assert denied(call(pre, tool_name="mcp__eww__xl_write", tool_use_id="t2", agent_id="ag1", tool_input={}))  # 프로필에 없는 도구
    out = call(pre, tool_name="mcp__eww__ask_user", tool_use_id="t3", agent_id="ag1", tool_input={})
    assert denied(out) and out["hookSpecificOutput"]["permissionDecisionReason"] == SA.ASK_REFUSED
    assert denied(call(pre, tool_name="mcp__eww__web_snapshot", tool_use_id="t4", tool_input={}))  # 곁일 도중 주 대화의 호출
    assert denied(call(pre, tool_name="Bash", tool_use_id="t5", agent_id="ag1", tool_input={"command": "dir"}))
    assert denied(call(pre, tool_name="Read", tool_use_id="t6", tool_input={}))
    call(stop, agent_id="ag1", agent_type="editor-filler", last_assistant_message="결과: 일부\n남은 일: 표 1개")
    assert ex.side == "" and ex.io.of("side_end")[-1]["result"] == "결과: 일부"
    assert call(pre, tool_name="mcp__eww__web_snapshot", tool_use_id="t7", tool_input={}) == {}
    # 주 대화의 도구가 도는 동안에는 맡기지 않는다(끝난 뒤에는 된다)
    assert denied(call(pre, tool_use_id="a4", **agent))
    asyncio.run(hooks["PostToolUse"][0].hooks[0]({"tool_name": "mcp__eww__web_snapshot", "tool_use_id": "t7"}, "t7", None))
    assert call(pre, tool_use_id="a5", **{**agent, "tool_input": {"subagent_type": "Explore"}}) != {}  # 없는 종류
    assert call(pre, tool_use_id="a6", **{**agent, "tool_input": {**agent["tool_input"], "run_in_background": True}}) != {}
    assert call(pre, tool_use_id="a7", **agent) == {}


def test_picture_mover_sees_element_capture_once_and_grabbed_rule_is_shared(tmp_path):
    """결정 2: 요소만 찍은 그림은 그림 옮기기 곁일에게 한 번 보여 준다. 곁일이 받은 그림도 실행층의 하나뿐인 기록(_grabbed)에 들어가
    주 대화가 넣을 때 같은 규칙(받아 둔 그림은 묻지 않음, 그 밖의 작업 폴더 파일은 올리기처럼 승인)을 따른다."""
    from easywinwork.agent import attach_store as S

    calls = []

    class Web:
        def request(self, method, **p):
            return {"token": "tok"} if method == "issue_approval" else {}

        def call_tool(self, name, **a):
            calls.append((name, a))
            if name == "web_grab_image":
                folder = Path(a["save_to"])
                folder.mkdir(parents=True, exist_ok=True)
                (folder / "찍은.png").write_bytes(png(1600, 40))
                return {"ok": True, "how": "capture", "file": "pictures/찍은.png", "w": 1600, "h": 40}
            return {"ok": True, "verified": True}

    io = IO()
    ex = ToolExecutor([Target("편집기", Web(), "웹 창", generic=True, web=True)], io, catalogs=AgentSession.catalogs())
    ex.store = S.AttachmentStore(tmp_path / "work")
    ex.side_gate.enable(SA.profiles([s.name for s in ex.specs()]))
    start_side(ex, "picture-mover")
    out = ex.run("web_grab_image", {"ref": 5})
    assert len(out.images) == 1 and "view_note" in j(out)  # 곁일에게만 실린다(주 대화에는 곁일의 도구 결과가 가지 않는다)
    from easywinwork.web.cdp import png_size
    assert max(png_size(out.images[0][1])) <= TX.SIDE_VIEW_MAX
    ex.side_gate.finish(tool_use_id="tu1", text="결과: 성공")
    out2 = ex.run("web_grab_image", {"ref": 5})  # 주 대화에서는 그림을 싣지 않는다(지금처럼)
    assert out2.images == [] and "view_note" not in j(out2)
    (ex.store.root / "downloads").mkdir()
    (ex.store.root / "downloads" / "사진.png").write_bytes(png())
    calls.clear()
    j(ex.run("web_insert_rich", {"ref": 3, "html": '<p><img data-pic="1"></p><p><img data-pic="2"></p>',
                                 "pictures": ["pictures/찍은.png", "downloads/사진.png"]}))
    pics = next(a for n, a in calls if n == "web_insert_rich")["pictures"]
    assert [p["upload"] for p in pics] == [False, True], pics


# ------------------------------------------------------------------ 사용량(가짜 SDK)
class FakeSDK:
    def __init__(self, msgs):
        self.msgs = msgs

    async def set_model(self, m): ...

    async def query(self, q): ...

    async def receive_response(self):
        for m in self.msgs:
            yield m


def test_usage_adds_the_side_share_and_side_text_is_not_shown():
    io = IO()
    ex = ToolExecutor([Target("t", Worker(), "d")], io, worker_specs=MAPPED)
    r = C.ClaudeCliRunner(ex, "claude-haiku-5-5", "high", side=True)
    H = "claude-haiku-5-5"
    main = AssistantMessage(content=[TextBlock(text="맡깁니다")], model=H, usage={"input_tokens": 4, "cache_creation_input_tokens": 2511,
                                                                               "cache_read_input_tokens": 5863, "output_tokens": 575},
                            message_id="m1")
    side = AssistantMessage(content=[TextBlock(text="결과: 성공 (곁일의 글)")], model=H, parent_tool_use_id="tu1",
                            usage={"input_tokens": 4, "cache_creation_input_tokens": 2988, "cache_read_input_tokens": 2797,
                                   "output_tokens": 465}, message_id="s1")
    res = ResultMessage(subtype="success", duration_ms=1, duration_api_ms=1, is_error=False, num_turns=2, session_id="s",
                        total_cost_usd=0.00148, usage={"input_tokens": 4, "cache_creation_input_tokens": 2511,
                                                       "cache_read_input_tokens": 5863, "output_tokens": 575},
                        model_usage={H: {"inputTokens": 8, "outputTokens": 1040, "cacheReadInputTokens": 8660,
                                         "cacheCreationInputTokens": 5499, "costUSD": 0.00148}})
    r.client = FakeSDK([main, side, res])
    asyncio.run(r.send("해 줘"))
    u = io.of("usage")[0]
    t = u["turn"]
    assert (t.input_tokens, t.output_tokens, t.cache_read_tokens, t.cache_write_tokens) == (8, 1040, 8660, 5499)  # 곁일 몫까지
    assert u["num_turns"] == 3 and u["side_calls"] == 1
    assert u["last_context"] == 4 + 5863 + 2511  # 마지막 문맥은 주 대화의 것
    live = io.of("usage_live")[-1]
    assert live["calls"] == 2 and live["output"] == 1040
    assert [d["text"] for d in io.of("text")] == ["맡깁니다"]  # 곁일의 글은 화면에 내지 않는다


def test_dropping_a_stalled_connection_ends_the_side():
    """무응답으로 연결을 끊고 다시 붙으면(G2) 끊긴 연결의 곁일은 끝난 것: 새 연결에서 주 대화의 도구가 막히지 않는다."""
    io = IO()
    ex = ToolExecutor([], io, catalogs=AgentSession.catalogs())
    r = C.ClaudeCliRunner(ex, "claude-haiku-5-5", "high", side=True)

    class Dead:
        async def disconnect(self): ...
    r.client = Dead()
    start_side(ex, "editor-filler")
    asyncio.run(r._drop_client())
    assert ex.side == "" and io.of("side_end")[-1]["ok"] is False


# ------------------------------------------------------------------ 화면(별도 프로세스, tests/test_app_ui.py와 같은 방식)
def _ui(name: str):
    script = Path(__file__).with_name("ui_scenarios.py")
    r = subprocess.run([sys.executable, str(script), name], capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=180, stdin=subprocess.DEVNULL)
    assert r.returncode == 0 and ("OK " + name) in r.stdout, (r.stdout[-3000:] + "\n" + r.stderr[-3000:])


def test_ui_side_progress_group_has_title_and_result():
    _ui("side_progress")


def test_ui_side_group_ends_as_stopped_when_request_ends():
    _ui("side_stopped")

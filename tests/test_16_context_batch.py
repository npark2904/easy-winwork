"""16번 묶음: Claude 연결이 지금 쓰는 창 종류의 도구·안내만 싣기, 창 종류가 바뀔 때 같은 대화로 다시 열기, 압축 기준, 사용 기록 요약(diag).
실제 CLI는 부르지 않는다(실측은 .tmp/devrun/measure16.py 등으로 손으로 했다). 가짜 SDK 클라이언트로 시험."""
from __future__ import annotations

import asyncio
import json
import sqlite3
import threading
import time

import pytest

pytest.importorskip("claude_agent_sdk")

from claude_agent_sdk import AssistantMessage, ResultMessage, SystemMessage, TextBlock, ToolUseBlock, UserMessage  # noqa: E402

from easywinwork import diag  # noqa: E402
from easywinwork.agent import prompt as P  # noqa: E402
from easywinwork.agent.backends import claude_cli as C  # noqa: E402
from easywinwork.agent.session import AgentSession  # noqa: E402
from easywinwork.agent.toolexec import Target, ToolExecutor  # noqa: E402
from easywinwork.agent.usage import UsageStore  # noqa: E402


class IO:
    def __init__(self):
        self.events = []

    def event(self, e):
        self.events.append(e)

    def of(self, kind):
        return [e.data for e in self.events if e.kind == kind]

    def ask(self, q, options):
        return options[0] if options else ""

    def approve(self, title, lines, reject="action"):
        return True, ""


class Worker:
    def request(self, method, **p):
        return []

    def call_tool(self, name, **a):
        return {"ok": True}


def target(kind: str) -> Target:
    return {"web": Target("웹 — 시험", Worker(), "웹", generic=True, web=True),
            "excel": Target("엑셀 — 시험", Worker(), "엑셀", generic=True, excel=True),
            "generic": Target("일반 — 시험", Worker(), "일반", generic=True)}[kind]


def dyn(*kinds: str) -> ToolExecutor:
    ex = ToolExecutor([], IO(), catalogs=AgentSession.catalogs())
    for k in kinds:
        ex.add_target(target(k))
    return ex


def names(o) -> set[str]:
    return {n[len("mcp__%s__" % C.SERVER):] for n in o.allowed_tools}


def weight(o, ex) -> int:
    """연결이 매 호출에 싣는 고정분의 글자 수(도구 설명·입력 형식 + 안내문)."""
    specs = {s.name: s for s in ex.specs()}
    return len(o.system_prompt) + sum(len(s.description) + len(json.dumps(s.input_schema, ensure_ascii=False))
                                      for n, s in specs.items() if n in names(o))


# ------------------------------------------------------------------ A. 지금 창 종류의 도구·안내만
def test_dynamic_connection_carries_only_the_kinds_in_use():
    none, web, excel, both = (C.make_options(dyn(*k)) for k in ((), ("web",), ("excel",), ("web", "excel")))
    assert "web_snapshot" not in names(none) and "xl_plan" not in names(none) and "win_click" not in names(none)
    assert "ask_user" in names(none) and "request_window" in names(none) and "run_python" in names(none)  # 창이 없어도 쓰는 것은 있다
    assert "web_snapshot" in names(web) and "xl_plan" not in names(web) and "win_click" not in names(web)
    assert "xl_plan" in names(excel) and "web_snapshot" not in names(excel)
    assert {"web_snapshot", "xl_plan"} <= names(both) and "win_click" not in names(both) and "get_state" not in names(both)
    assert "web_fill" in web.system_prompt and "xl_state" not in web.system_prompt  # 안내도 지금 종류만
    assert "xl_state" in excel.system_prompt and "web_snapshot" not in excel.system_prompt
    assert "web_snapshot" not in none.system_prompt and "xl_state" not in none.system_prompt
    assert len(names(none)) < len(names(web)) < len(names(both))


def test_connection_size_drops_a_lot_for_web_and_excel_and_for_no_window():
    full = dyn("web", "excel", "generic")
    full.add_target(Target("접수 — 시험", Worker(), "화면 지도 창"))
    everything = C.make_options(full)  # 모든 종류가 붙은 연결 = 고치기 전 dynamic 연결과 같은 도구 수
    both = C.make_options(dyn("web", "excel"))
    none = C.make_options(dyn())
    assert len(names(everything)) >= 85 and len(names(both)) <= 45 and len(names(none)) <= 10
    # 글자 수(고정분 근사): {엑셀, 웹}은 전부의 절반 안팎 이하, 창 없음은 6분의 1 이하(실측 토큰: 44.5k → 22.1k → 7.9k)
    assert weight(both, dyn("web", "excel")) < 0.62 * weight(everything, full)
    assert weight(none, dyn()) < 0.2 * weight(everything, full)
    assert weight(both, dyn("web", "excel")) < 36000  # 상한: 늘어나면 이 시험이 알려 준다


def test_fixed_target_connection_is_unchanged():
    """명령줄로 대상을 고정한 연결(dynamic이 아님)은 지금까지와 같다: 도구 목록도 안내도 줄이지 않는다."""
    ex = ToolExecutor([Target("t", Worker(), "d")], IO(), worker_specs=[{"name": "get_state", "description": "d", "input_schema": {"type": "object", "properties": {}}}])
    o = C.make_options(ex)
    assert o.allowed_tools == ["mcp__eww__get_state"] + [n for n in o.allowed_tools[1:]]
    assert set(o.allowed_tools) == {"mcp__eww__%s" % s.name for s in ex.specs()} and o.system_prompt == P.system_for(ex)
    assert P.window_signature(ex) == (frozenset(), True)


def test_measure_switch_loads_every_kind_and_is_off_without_it(monkeypatch):
    """측정용 EWW_LOAD_ALL_KINDS=1(6차 20번): 창 종류와 상관없이 도구·안내를 전부 싣는다. 환경변수가 없으면 지금 동작 그대로."""
    monkeypatch.delenv(C.LOAD_ALL_ENV, raising=False)
    off = C.make_options(dyn("web"))
    assert not C.load_all_kinds() and "xl_plan" not in names(off) and "xl_state" not in off.system_prompt
    monkeypatch.setenv(C.LOAD_ALL_ENV, "0")
    assert not C.load_all_kinds() and names(C.make_options(dyn("web"))) == names(off)
    monkeypatch.setenv(C.LOAD_ALL_ENV, "1")
    on = C.make_options(dyn("web"))
    ex = dyn("web")
    assert names(on) == {sp.name for sp in ex.specs()} and {"web_snapshot", "xl_plan", "win_click"} <= names(on)
    assert len(names(on)) > len(names(off)) + 40 and "xl_state" in on.system_prompt and on.system_prompt == P.system_for(ex)
    # 다 실었으니 요청 사이에 창이 늘어도 다시 연결하지 않는다
    assert not C.ClaudeCliRunner(ex, "claude-haiku-5-5", "high")._windows_added()


def test_attachment_viewer_is_listed_only_when_there_are_attachments():
    ex = dyn("web")
    assert "view_attachment" not in names(C.make_options(ex))

    class Store:
        items = [object()]

    ex.store = Store()
    o = C.make_options(ex)
    assert "view_attachment" in names(o) and "## 첨부 파일 (run_python" in o.system_prompt


def test_side_agent_tools_follow_the_connection_tools():
    ex = dyn("web")
    o = C.make_options(ex, side=True)
    allowed = names(o)
    assert o.agents and "editor-filler" in o.agents
    for name, d in o.agents.items():
        have = {t[len("mcp__eww__"):] for t in d.tools}
        assert have and have <= allowed, (name, have - allowed)  # 곁일이 쓰는 도구가 연결에 없어 깨지지 않는다
    none = C.make_options(dyn(), side=True)  # 창이 없으면 곁일에게 맡길 일도 없다: 맡기는 도구·정의·안내를 싣지 않는다
    assert not none.agents and none.tools == [] and P.SIDE not in none.system_prompt and "Agent" not in none.allowed_tools
    assert C.make_options(dyn("excel"), side=True).agents  # 창이 하나라도 있으면 싣는다
    assert "picture-mover" not in C.make_options(dyn("excel"), side=True).agents  # 웹 도구가 없으니 웹 곁일은 없다


def test_compaction_window_leaves_room_under_the_100k_rule():
    assert C.AUTO_COMPACT_WINDOW == "110000"
    assert C.make_options(dyn()).env["CLAUDE_CODE_AUTO_COMPACT_WINDOW"] == "110000"
    assert int(C.AUTO_COMPACT_WINDOW) - 33000 + 23000 <= 100000 + 1000  # 정리 직전 한 호출에 큰 도구 결과(약 2.3만)가 붙어도 10만 안팎


# ------------------------------------------------------------------ 가짜 SDK 클라이언트
class Fake:
    made: list = []

    def __init__(self, options, rounds):
        self.options, self.rounds, self.queries, self.closed = options, list(rounds), [], False
        self.interrupts, self.on_interrupt = 0, None
        Fake.made.append(self)

    async def connect(self):
        pass

    async def disconnect(self):
        self.closed = True

    async def set_model(self, m):
        pass

    async def interrupt(self):
        self.interrupts += 1
        if self.on_interrupt:
            self.on_interrupt()

    async def query(self, q):
        self.queries.append(q if isinstance(q, str) else "…")

    async def receive_response(self):
        for item in self.rounds.pop(0):
            if callable(item):
                item()
            elif item == "hang":
                await asyncio.sleep(60)  # 계속 진행 중인 CLI(연결을 끊기 전까지 소식이 없다)
            else:
                yield item


def init(sid="sess-1"):
    return SystemMessage(subtype="init", data={"session_id": sid})


def result(sid="sess-1"):
    return ResultMessage(subtype="success", duration_ms=1, duration_api_ms=1, is_error=False, num_turns=1, session_id=sid, total_cost_usd=None,
                         usage={"input_tokens": 5, "output_tokens": 7}, model_usage=None)


def tool_result():
    return UserMessage(content=[{"type": "tool_result", "tool_use_id": "t1", "content": "ok"}], parent_tool_use_id=None)


def asst(*ids, mid="m1", usage=None):
    """도구를 부르는 AI 응답(한 응답에 여러 도구 가능)."""
    return AssistantMessage(content=[ToolUseBlock(id=i, name="mcp__eww__xl_state", input={}) for i in ids], model="claude-haiku-5-5",
                            usage=usage or {"input_tokens": 3, "output_tokens": 2}, message_id=mid)


def tool_result_of(tid):
    return UserMessage(content=[{"type": "tool_result", "tool_use_id": tid, "content": "ok"}], parent_tool_use_id=None)


def make(monkeypatch, ex, *rounds_per_client):
    monkeypatch.setattr(C, "hide_child_consoles", lambda: None)
    monkeypatch.setattr(C, "TICK", 0.05)
    monkeypatch.setattr(C, "WINDOW_DRAIN", 2.0)
    monkeypatch.setattr(C, "WINDOW_TOOL_WAIT", 5.0)
    Fake.made = []
    r = C.ClaudeCliRunner(ex, "claude-haiku-5-5", "high")
    seq = list(rounds_per_client)
    r._new_client = lambda options: Fake(options, seq.pop(0))
    return r


def run(coro):
    return asyncio.run(asyncio.wait_for(coro, 30))


def test_windows_changed_between_requests_reopens_the_same_conversation(monkeypatch):
    ex = dyn()
    r = make(monkeypatch, ex, [[init(), result()]], [[init(), result()]])

    async def go():
        await r.start()
        await r.send("첫 요청")
        first = Fake.made[0]
        assert not first.closed and len(Fake.made) == 1
        ex.add_target(target("web"))  # 요청 사이에 사용자가 웹 창을 더했다
        await r.send("둘째 요청")
        return first

    first = run(go())
    second = Fake.made[1]
    assert first.closed and r.client is second
    assert second.options.resume == "sess-1"  # 같은 대화 번호로
    assert "mcp__eww__web_snapshot" in second.options.allowed_tools and "web_fill" in second.options.system_prompt
    assert "mcp__eww__web_snapshot" not in first.options.allowed_tools
    assert second.queries[0].startswith("둘째 요청")
    assert not ex.io.of("ai_stall") and ex.io.of("done")[-1] == {"subtype": "success"}


def test_unchanged_windows_do_not_reopen(monkeypatch):
    ex = dyn("web")
    r = make(monkeypatch, ex, [[init(), result()], [result()]])

    async def go():
        await r.start()
        await r.send("하나")
        await r.send("둘")

    run(go())
    assert len(Fake.made) == 1 and not Fake.made[0].closed


def test_windows_changed_before_the_first_answer_starts_a_new_conversation(monkeypatch):
    ex = dyn()
    r = make(monkeypatch, ex, [[result()]], [[init("sess-2"), result("sess-2")]])

    async def go():
        await r.start()
        ex.add_target(target("excel"))  # 아직 대화 번호가 없을 때 바뀌었다
        await r.send("요청")

    run(go())
    assert len(Fake.made) == 2 and Fake.made[0].closed and Fake.made[1].options.resume is None
    assert "mcp__eww__xl_plan" in Fake.made[1].options.allowed_tools and r.session_ref == "sess-2"


def test_a_new_kind_in_the_middle_of_a_request_reconnects_with_the_new_tools(monkeypatch):
    ex = dyn()
    io = ex.io
    r = make(monkeypatch, ex,
             [[init(), lambda: ex.add_target(target("web")), tool_result(), result()]],  # 도구 결과가 CLI로 넘어간 직후에 새 종류가 붙어 있다
             [[init(), result()]])

    async def go():
        await r.start()
        return await r.send("웹 창을 더해 달라고 한 요청")

    run(go())
    first, second = Fake.made
    assert first.closed and r.client is second and second.options.resume == "sess-1"
    assert first.interrupts == 1  # 끊기 전에 멈추라고 하고 결과 메시지까지 받았다(S1)
    assert "mcp__eww__web_snapshot" in second.options.allowed_tools
    assert second.queries and second.queries[0].startswith("[알림: 창 종류가 바뀌어") and "사용자가 중지한 것이 아닙니다" in second.queries[0]
    assert not io.of("ai_stall") and not io.of("error")  # 무응답 알림·오류를 내지 않는다
    assert io.of("done")[-1] == {"subtype": "success"} and len(io.of("usage")) == 1
    assert r._sig[0] == frozenset({"web"})


def test_a_window_removed_in_the_middle_of_a_request_keeps_the_connection(monkeypatch):
    ex = dyn("web")
    r = make(monkeypatch, ex, [[init(), lambda: ex.remove_target("웹 — 시험"), tool_result(), result()]])

    async def go():
        await r.start()
        await r.send("요청")

    run(go())
    assert len(Fake.made) == 1 and not Fake.made[0].closed  # 줄어든 것은 실행층이 막는다. 다시 열지 않는다


def test_no_reconnect_while_a_tool_is_still_running(monkeypatch):
    ex = dyn()
    r = make(monkeypatch, ex, [[init(), lambda: (ex.add_target(target("web")), setattr(ex, "tool_active", 1)), tool_result(),
                                lambda: setattr(ex, "tool_active", 0), result()]])

    async def go():
        await r.start()
        await r.send("요청")

    run(go())
    assert len(Fake.made) == 1  # 다른 도구가 도는 중에는 연결을 끊지 않는다(끝난 뒤 다음 요청이 다시 연다)
    assert r._windows_added()


def test_sidechain_user_messages_do_not_trigger_a_reconnect(monkeypatch):
    ex = dyn()
    side_msg = UserMessage(content=[{"type": "tool_result", "tool_use_id": "t9", "content": "ok"}], parent_tool_use_id="agent-1")
    r = make(monkeypatch, ex, [[init(), lambda: ex.add_target(target("web")), side_msg, result()]])

    async def go():
        await r.start()
        await r.send("요청")

    run(go())
    assert len(Fake.made) == 1


# ---- 검토 16r 반영: 도구가 여럿인 응답, interrupt로 깨끗이 멈추기, 중지·횟수 기록
def _finish_b(ex, ran):
    """승인 카드를 기다리던 둘째 도구가 끝났다: 실제 동작은 한 번(ran)이고 실행층은 '마지막으로 끝난 도구'로 기억한다."""
    ran.append("B")
    ex._last_done = ("xl_plan", "{}", True, "저장 완료")
    ex.tool_active = 0


def test_two_tools_in_one_response_reconnect_only_after_the_last_result(monkeypatch):
    """M1: 한 응답에 도구 둘. 첫 결과에서 끊으면 둘째가 주인 없이 실행돼 두 번 실행될 수 있다. 둘째가 승인 대기 중이면 끝날 때까지 기다린다."""
    ex = dyn()
    ran, seen = [], {}

    def a_done_b_waiting():  # A는 끝나 결과가 왔고 B는 승인 카드를 기다리는 중(도는 도구가 있다). 이때 새 종류의 창이 붙었다
        ex.add_target(target("web"))
        ex.tool_active = 1

    def check_not_cut_yet():
        seen["interrupts_before_b"] = Fake.made[0].interrupts
        seen["closed_before_b"] = Fake.made[0].closed
        _finish_b(ex, ran)  # 사용자가 승인했고 B가 실행돼 끝났다

    r = make(monkeypatch, ex,
             [[init(), asst("A", "B"), a_done_b_waiting, tool_result_of("A"), check_not_cut_yet, tool_result_of("B"), result()]],
             [[init(), result()]])

    async def go():
        await r.start()
        return await r.send("저장까지 해 달라는 요청")

    run(go())
    first, second = Fake.made
    assert seen == {"interrupts_before_b": 0, "closed_before_b": False}  # 첫 결과(A)에서는 끊지 않았다
    assert first.interrupts == 1 and first.closed and r.client is second
    assert ran == ["B"]  # B는 한 번만 실행됐다
    assert second.queries and "xl_plan" in second.queries[0] and "이미 실행됐습니다" in second.queries[0]  # 알림 글이 B를 끝난 일로 알린다
    assert len(second.queries) == 1 and io_of(ex, "done")[-1] == {"subtype": "success"}


def io_of(ex, kind):
    return ex.io.of(kind)


def test_a_tool_that_starts_while_cutting_is_waited_for_before_the_note(monkeypatch):
    """경쟁: A의 결과가 오고 B의 호출이 막 들어와 아직 tool_active를 올리기 전에 끊었다. B가 끊는 도중 시작·끝나도 알림 글에 B가 담긴다."""
    ex = dyn()
    ran = []

    def b_starts_during_interrupt():
        ex.tool_active = 1
        threading.Timer(0.6, _finish_b, (ex, ran)).start()  # 승인을 기다리다 0.6초 뒤 끝난다

    r = make(monkeypatch, ex,
             [[init(), asst("A"), lambda: (ex.add_target(target("web")), setattr(Fake.made[0], "on_interrupt", b_starts_during_interrupt)),
               tool_result_of("A"), result()]],
             [[init(), result()]])

    async def go():
        await r.start()
        t0 = time.monotonic()
        await r.send("요청")
        return time.monotonic() - t0

    waited = run(go())
    first, second = Fake.made
    assert ran == ["B"] and ex.tool_active == 0 and waited >= 0.5  # B가 끝나기를 기다렸다
    assert "xl_plan" in second.queries[0]  # 알림 글은 B가 끝난 뒤에 만들었다


def test_usage_during_the_clean_stop_is_counted(monkeypatch):
    """S1: 끊기 전 CLI가 이미 시작한 모델 호출의 사용량도 센다."""
    ex = dyn()
    drain = {"input_tokens": 111, "output_tokens": 22}
    r = make(monkeypatch, ex,
             [[init(), asst("A", usage={"input_tokens": 50, "output_tokens": 5}), lambda: ex.add_target(target("web")), tool_result_of("A"),
               asst(mid="m2", usage=drain), result()]],
             [[init(), result()]])

    async def go():
        await r.start()
        return await r.send("요청")

    total = run(go())
    assert total.input_tokens >= 50 + 111 + 5 and total.output_tokens >= 5 + 22 + 7
    assert ex.io.of("usage")[-1]["num_turns"] >= 3  # 끊긴 연결의 두 호출 + 새 연결의 한 호출


def test_clean_stop_gives_up_after_the_limit_and_still_reconnects(monkeypatch):
    ex = dyn()
    monkeypatch.setattr(C, "WINDOW_DRAIN", 0.4)
    r = make(monkeypatch, ex, [[init(), lambda: ex.add_target(target("web")), tool_result(), "hang"]], [[init(), result()]])
    monkeypatch.setattr(C, "WINDOW_DRAIN", 0.4)

    async def go():
        await r.start()
        t0 = time.monotonic()
        await r.send("요청")
        return time.monotonic() - t0

    assert run(go()) < 5
    assert len(Fake.made) == 2 and Fake.made[0].closed and Fake.made[1].queries[0].startswith("[알림: 창 종류가 바뀌어")


def test_stall_path_does_not_interrupt_first(monkeypatch):
    """무응답(stall) 경로는 지금대로: interrupt를 먼저 보내지 않는다(CLI가 멈췄을 수 있다)."""
    ex = dyn("web")
    r = make(monkeypatch, ex, [[init(), "hang"]], [[init(), result()]])

    async def go():
        await r.start()
        await r.live.tick()  # 시계만 건드린다
        r.live.ask_after = 0.0
        ex.approval_level = "auto"
        return await r.send("요청")

    run(go())
    assert Fake.made[0].interrupts == 0 and len(Fake.made) == 2


def test_stop_pressed_while_reconnecting_between_requests_is_not_lost(monkeypatch):
    """S2: 요청 사이에 다시 연결하는 동안 누른 중지가 사라지지 않는다: 요청을 보내지 않고 중지로 끝낸다."""
    ex = dyn()
    r = make(monkeypatch, ex)

    class StopWhileConnecting(Fake):
        async def connect(self):
            await r.interrupt()  # 다시 연결하는 사이에 사용자가 중지를 눌렀다

    def new_client(options):
        return Fake(options, [[init(), result()]]) if not Fake.made else StopWhileConnecting(options, [[init(), result()]])

    r._new_client = new_client

    async def go():
        await r.start()
        await r.send("첫 요청")
        ex.add_target(target("web"))
        ex.io.events.clear()
        return await r.send("둘째 요청")

    run(go())
    second = Fake.made[1]
    assert second.queries == [] and ex.io.of("done")[-1] == {"subtype": "interrupted"}
    assert not ex.io.of("usage")


def test_stale_stop_does_not_cancel_the_next_request(monkeypatch):
    ex = dyn("web")
    r = make(monkeypatch, ex, [[init(), result()], [result()]])

    async def go():
        await r.start()
        await r.send("하나")
        r._stop_at = time.monotonic()  # 앞 요청 끝에 남은 중지 표시
        await r.send("둘")

    run(go())
    assert Fake.made[0].queries[-1].startswith("둘")


def test_windows_removed_between_requests_keeps_the_connection(monkeypatch):
    """S3: 요청 사이에 창이 줄기만 했으면 다시 연결하지 않는다(Antigravity와 같게). 늘면 다시 연결한다."""
    ex = dyn("web", "excel")
    r = make(monkeypatch, ex, [[init(), result()], [result()], [result()]], [[init(), result()]])

    async def go():
        await r.start()
        await r.send("하나")
        ex.remove_target("엑셀 — 시험")
        await r.send("둘")  # 줄기만 했다
        assert len(Fake.made) == 1 and not Fake.made[0].closed
        ex.add_target(target("generic"))  # 새 종류
        await r.send("셋")

    run(go())
    assert len(Fake.made) == 2 and Fake.made[0].closed
    assert r._sig[0] == frozenset({"web", "generic"})


def test_window_reconnects_are_counted_in_the_request_record(monkeypatch, tmp_path):
    """S5: 창 때문에 다시 연결한 횟수가 요청 기록(usage의 live)과 요청 사용 기록 표·diag에 남는다."""
    ex = dyn()
    r = make(monkeypatch, ex, [[init(), result()]], [[init(), result()], [init(), lambda: ex.add_target(target("excel")), tool_result(), result()]],
             [[result()]])

    async def go():
        await r.start()
        await r.send("하나")
        ex.add_target(target("web"))
        await r.send("요청 사이에 다시 연결")
        first = dict(ex.io.of("usage")[-1]["live"])
        await r.send("요청 도중에 다시 연결")
        return first, ex.io.of("usage")[-1]["live"]

    between, during = run(go())
    assert between["win_reconnects"] == 1 and during["win_reconnects"] == 1 and during["reconnects"] == 0
    assert "win_reconnects" not in r.live.record() or r.live.record()["win_reconnects"] == 1
    st = UsageStore(tmp_path / "u.db")
    st.record_meta({"provider": "claude_cli", "model": "m", "model_calls": 2, "win_reconnects": 1, "ended": "success"})
    st.record_meta({"provider": "claude_cli", "model": "m", "model_calls": 1, "ended": "success"}, ts=time.time() + 5)
    rows = st.recent_requests(5)
    assert [x["win_reconnects"] for x in rows] == [0, 1]
    st.close()


def test_usage_db_from_before_gets_the_new_column_and_diag_prints_it(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    con = sqlite3.connect(str(data / "usage.db"))
    con.execute("CREATE TABLE request(ts REAL, provider TEXT, model TEXT, new_in INTEGER, cread INTEGER, outp INTEGER, model_calls INTEGER,"
                " tool_calls INTEGER, last_ctx INTEGER, seconds INTEGER, max_quiet INTEGER, stalls INTEGER, reconnects INTEGER, ended TEXT)")
    con.execute("INSERT INTO request VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (time.time(), "claude_cli", "m", 1, 2, 3, 4, 5, 6, 7, 0, 0, 0, "success"))
    con.commit()
    con.close()
    text = diag.build(data, tmp_path / "none", limit=3)  # 옛 파일을 읽기 전용으로 읽어도 깨지지 않는다
    assert "창재연결" in text and "합계 0회" in text
    st = UsageStore(data / "usage.db")  # 열면 칸을 더한다
    st.record_meta({"provider": "claude_cli", "model": "m", "model_calls": 1, "win_reconnects": 2}, ts=time.time() + 5)
    assert [x["win_reconnects"] for x in st.recent_requests(5)] == [2, 0]
    st.close()
    assert "합계 2회" in diag.build(data, tmp_path / "none", limit=3)


# ------------------------------------------------------------------ C. 안내 글
def test_guide_text_pushes_batch_input_and_fewer_pictures():
    web = P.WEB
    assert "칸마다 따로 확인하지 않습니다" in web and "web_do" in web
    assert "요소 번호가 없는 곳" in web and "web_screenshot(그림)은" in web
    assert "원본에서 필요한 값을 한 번에 읽고" in P.MULTI and "web_do·win_do 한 번" in P.MULTI
    assert len(P.MULTI) < 1500  # 모든 여러 창 연결에 실리므로 짧게


# ------------------------------------------------------------------ D. 사용 기록 요약은 내용을 내지 않는다
SECRET = ["비밀고객명", "SECRET-TOKEN-9", "C:\\Users\\홍길동\\문서", "계약서_최종.xlsx", "창제목-급여대장", "사번12345"]


def fake_data(tmp_path):
    data = tmp_path / "data"
    (data / "logs").mkdir(parents=True)
    now = time.time()
    st = UsageStore(data / "usage.db")
    st.record_meta({"provider": "claude_cli", "model": "claude-haiku-5-5", "new_input": 1200, "cache_read": 34000, "output": 560,
                    "model_calls": 7, "tool_calls": 6, "last_context": 52000, "seconds": 40, "ended": "success"}, ts=now - 10)
    st.record_meta({"provider": "비밀고객명 연결", "model": "창제목-급여대장", "model_calls": 1, "seconds": 1, "ended": "C:\\Users\\홍길동"}, ts=now - 100)
    st.close()
    import datetime as dt

    def action(tool, ago, ok=True):
        return json.dumps({"time": dt.datetime.fromtimestamp(now - ago).isoformat(timespec="milliseconds"), "tool": tool, "ok": ok,
                           "elapsed_ms": 5, "sealed": "SECRET-TOKEN-9 사번12345 " + SECRET[2]}, ensure_ascii=False)
    lines = [action("web_screenshot", 30), action("web_fill", 25), action("win_screenshot", 20), action("web_do", 15, False),
             action("계약서_최종.xlsx 열기", 12)]
    (data / "logs" / ("actions-%s.jsonl" % time.strftime("%Y%m%d"))).write_text("\n".join(lines) + "\n", encoding="utf-8")
    sdir = tmp_path / "sessions"
    sdir.mkdir()

    def ass(mid, ctx, text, tool=None, side=False):
        content = [{"type": "text", "text": text}]
        if tool:
            content.append({"type": "tool_use", "id": "x", "name": tool, "input": {"path": SECRET[3], "q": SECRET[0]}})
        return json.dumps({"type": "assistant", "timestamp": "2026-12-18T10:00:00.000Z", "isSidechain": side,
                           "message": {"id": mid, "content": content,
                                       "usage": {"input_tokens": 100, "cache_read_input_tokens": ctx - 100, "cache_creation_input_tokens": 0, "output_tokens": 9}}},
                          ensure_ascii=False)
    comp = json.dumps({"type": "system", "subtype": "compact_boundary", "timestamp": "2026-12-18T10:05:00.000Z", "content": SECRET[1],
                       "compactMetadata": {"trigger": "auto", "preTokens": 66600, "postTokens": 4400, "summary": SECRET[4]}}, ensure_ascii=False)
    rows = [ass("m1", 43000, SECRET[0], "mcp__eww__web_screenshot"), ass("m1", 43000, SECRET[0]), ass("m2", 50000, SECRET[1], "mcp__eww__web_do"), comp,
            ass("m3", 9000, SECRET[2]), ass("s1", 30000, SECRET[5], side=True)]
    (sdir / "11111111-aaaa.jsonl").write_text("\n".join(rows) + "\n", encoding="utf-8")
    sub = sdir / "11111111-aaaa" / "subagents"
    sub.mkdir(parents=True)
    (sub / "agent-1.jsonl").write_text(ass("sa1", 21000, SECRET[4], "mcp__eww__web_snapshot", side=True) + "\n", encoding="utf-8")
    return data, sdir


def test_diag_summary_has_numbers_and_no_content(tmp_path):
    data, sdir = fake_data(tmp_path)
    text = diag.build(data, sdir, limit=10)
    for s in SECRET:
        assert s not in text, s
    assert "홍길동" not in text and str(tmp_path) not in text  # 경로(사용자 이름)도 싣지 않는다
    assert "34,000" in text and "52,000" in text  # 요청별 다시 읽음·마지막 문맥
    assert "그림 도구(screenshot) 2회" in text and "실패 1회" in text and "web_do" in text
    assert "43,000" in text and "66,600 → 직후 4,400" in text  # 첫 호출 문맥, 자동 정리 직전·직후
    assert "곁일 호출 2회" in text  # 곁일(sidechain + subagents 폴더)
    assert "주 대화 모델 호출 3회" in text  # 한 응답이 여러 줄로 나뉘어도 한 번
    assert "web_screenshot 1" in text and "web_snapshot 1" in text  # 도구 이름만


def test_diag_runs_as_a_program_and_saves_a_file(tmp_path, capsys):
    data, sdir = fake_data(tmp_path)
    assert diag.main(["--data", str(data), "--sessions", str(sdir), "--limit", "5"]) == 0
    out = capsys.readouterr().out
    saved = list(data.glob("diag-요약-*.txt"))
    assert len(saved) == 1 and "사용 기록 요약" in out
    body = saved[0].read_text(encoding="utf-8")
    assert all(s not in body for s in SECRET) and all(s not in out for s in SECRET)


def test_diag_with_no_records_does_not_fail(tmp_path):
    text = diag.build(tmp_path / "nothing", tmp_path / "none", limit=3)
    assert text.count("(기록 없음)") == 3
    sqlite3.connect(str(tmp_path / "x.db")).close()

"""16번 묶음: Claude 연결이 지금 쓰는 창 종류의 도구·안내만 싣기, 창 종류가 바뀔 때 같은 대화로 다시 열기, 압축 기준, 사용 기록 요약(diag).
실제 CLI는 부르지 않는다(실측은 .tmp/devrun/measure16.py 등으로 손으로 했다). 가짜 SDK 클라이언트로 시험."""
from __future__ import annotations

import asyncio
import json
import sqlite3
import time

import pytest

pytest.importorskip("claude_agent_sdk")

from claude_agent_sdk import AssistantMessage, ResultMessage, SystemMessage, TextBlock, UserMessage  # noqa: E402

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
        Fake.made.append(self)

    async def connect(self):
        pass

    async def disconnect(self):
        self.closed = True

    async def set_model(self, m):
        pass

    async def interrupt(self):
        pass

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


def make(monkeypatch, ex, *rounds_per_client):
    monkeypatch.setattr(C, "hide_child_consoles", lambda: None)
    monkeypatch.setattr(C, "TICK", 0.05)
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
             [[init(), lambda: ex.add_target(target("web")), tool_result(), "hang"]],  # 도구 결과가 CLI로 넘어간 직후에 새 종류가 붙어 있다
             [[init(), result()]])

    async def go():
        await r.start()
        return await r.send("웹 창을 더해 달라고 한 요청")

    run(go())
    first, second = Fake.made
    assert first.closed and r.client is second and second.options.resume == "sess-1"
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

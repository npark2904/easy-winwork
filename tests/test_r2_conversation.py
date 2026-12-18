"""R2·R3: 대화 길이·기록은 CLI 기본 동작을 따른다(자동 정리, 저장·이어받기, 보관 기간 정리), 호출 상한은 '계속할까요?'로."""
from __future__ import annotations

import asyncio
import os
import time

import pytest

pytest.importorskip("claude_agent_sdk")

from claude_agent_sdk import ResultMessage, SystemMessage  # noqa: E402

from easywinwork.agent.backends import claude_cli as CC  # noqa: E402
from easywinwork.agent.backends import providers  # noqa: E402
from easywinwork.agent.history import HistoryStore  # noqa: E402
from test_escalate import IO, SPEC, FakeWorker, Target, ToolExecutor, err  # noqa: E402


def test_options_keep_cli_history_and_set_compact_window():
    ex = ToolExecutor([Target("t", FakeWorker(err("x")), "d")], IO(), worker_specs=SPEC)
    o = CC.make_options(ex)
    assert "no-session-persistence" not in (o.extra_args or {})  # CLI 기본 정책대로 대화를 저장(2026-12-15 사용자 결정)
    assert o.env["CLAUDE_CODE_AUTO_COMPACT_WINDOW"] == "110000"  # 약 7.7만 토큰에서 CLI가 스스로 정리(요청 1회 10만 이하, 2026-12-18 상향)
    assert o.resume is None and o.max_turns == CC.MAX_TURNS
    assert CC.make_options(ex, resume="abc-123").resume == "abc-123"


def test_session_files_are_purged_by_retention_and_forgotten(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    d = CC.sessions_dir()
    assert d.parent == tmp_path / "projects" and d.name.endswith("-data-agent")
    d.mkdir(parents=True)
    old, new = d / "11111111-aaaa.jsonl", d / "22222222-bbbb.jsonl"
    for f in (old, new):
        f.write_text("{}\n", encoding="utf-8")
    (d / "11111111-aaaa").mkdir()
    t = time.time() - 40 * 86400
    os.utime(old, (t, t))
    os.utime(d / "11111111-aaaa", (t, t))
    assert CC.purge_sessions(30) == 1 and not old.exists() and new.exists() and not (d / "11111111-aaaa").exists()
    providers.forget_session({"provider": "claude_cli", "id": "22222222-bbbb"})
    assert not new.exists()
    CC.forget_session("../../x")  # 이상한 번호는 무시(폴더 밖을 지우지 않음)


def test_history_store_keeps_cli_session_ref(tmp_path):
    st = HistoryStore(tmp_path / "h.db")
    cid = st.new_conversation("t")
    assert st.cli_session(cid) is None
    st.set_cli_session(cid, {"provider": "claude_cli", "id": "abc"})
    assert st.cli_session(cid) == {"provider": "claude_cli", "id": "abc"} and st.cli_sessions() == [{"provider": "claude_cli", "id": "abc"}]
    st.close()


# ------------------------------------------------------------------ 가짜 SDK 클라이언트: 요청마다 메시지 목록을 돌려준다
class Script:
    def __init__(self, rounds):
        self.rounds, self.queries = list(rounds), []

    async def set_model(self, m):
        pass

    async def query(self, q):
        self.queries.append(q)

    async def receive_response(self):
        for m in self.rounds.pop(0):
            yield m


def result(subtype="success", sid="sess-9", is_error=False):
    return ResultMessage(subtype=subtype, duration_ms=1, duration_api_ms=1, is_error=is_error, num_turns=60, session_id=sid,
                         total_cost_usd=None, usage={"input_tokens": 5, "output_tokens": 7}, model_usage=None)


class AskIO(IO):
    def __init__(self, answer):
        super().__init__()
        self.answer, self.questions = answer, []

    def ask(self, q, options):
        self.questions.append((q, list(options)))
        return self.answer


def runner(io, rounds):
    ex = ToolExecutor([Target("t", FakeWorker(err("x")), "d")], io, worker_specs=SPEC)
    r = CC.ClaudeCliRunner(ex, "claude-haiku-5-5", "high")
    r.client = Script(rounds)
    return r


@pytest.mark.parametrize("answer,follow", [(CC.CONTINUE, "계속하라고"), (CC.STOP_AND_REPORT, "멈추라고")])
def test_max_turns_asks_to_continue_in_same_conversation(answer, follow):
    io = AskIO(answer)
    r = runner(io, [[result("error_max_turns", is_error=True)], [result()]])
    asyncio.run(r.send("긴 작업"))
    assert len(io.questions) == 1 and "계속할까요" in io.questions[0][0]
    assert r.client.queries[0] == "긴 작업" and follow in r.client.queries[1]  # 같은 연결(같은 대화)에 이어 보낸다
    assert not [e for e in io.events if e.kind == "error"]  # 오류로 끝내지 않는다
    assert r.session_ref == "sess-9"


def test_compact_boundary_shows_a_notice_and_session_id_is_kept():
    io = AskIO("")
    sys_msg = SystemMessage(subtype="compact_boundary", data={"session_id": "sess-7", "compact_metadata": {"trigger": "auto"}})
    r = runner(io, [[sys_msg, result(sid="sess-7")]])
    asyncio.run(r.send("x"))
    notes = [e.data["text"] for e in io.events if e.kind == "notice"]
    assert any("자동으로 정리" in t for t in notes) and r.session_ref == "sess-7"


# ------------------------------------------------------------------ R3: 같은 동작 반복 가드(두 CLI가 함께 쓰는 실행층)
def test_same_call_repeated_is_stopped_but_other_calls_reset():
    calls = []

    class W(FakeWorker):
        def call_tool(self, name, **a):
            calls.append(name)
            return {"ok": True}

    io = IO()
    ex = ToolExecutor([Target("t", W(None), "d")], io, worker_specs=SPEC)
    ex.begin_request()
    outs = [ex.run("get_state", {"approval": "tok%d" % i}) for i in range(6)]  # 승인 토큰만 다른 것은 같은 동작
    assert [o.is_error for o in outs] == [False] * 5 + [True]
    assert "반복" in outs[-1].text and len(calls) == 5
    assert ex.run("get_state", {}).is_error  # 계속 같은 것을 부르면 계속 막는다
    assert not ex.run("get_state", {"other": 1}).is_error  # 다른 동작이 끼면 다시 센다
    assert not ex.run("get_state", {}).is_error
    ex.begin_request()  # 새 요청이면 처음부터
    assert all(not ex.run("get_state", {"n": 1}).is_error for _ in range(5))

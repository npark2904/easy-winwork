"""에이전트 코어: 도구 실행층(승인·계획·여러 대상)과 Claude CLI 방식 설정. AI·MockApp 없이 가짜 워커로 시험."""
from __future__ import annotations

import json

import pytest

from easywinwork.agent.toolexec import Target, ToolExecutor
from easywinwork.agent.types import Event
from easywinwork.automation.tools import TOOL_SPECS

SPECS = [{"name": n, "description": d, "input_schema": s} for n, d, s in TOOL_SPECS]


class FakeWorker:
    def __init__(self):
        self.values = {"접수바이어": ""}
        self.tokens = set()
        self.calls = []

    def request(self, method, **p):
        if method == "list_tools":
            return SPECS
        if method == "issue_approval":
            tok = "tok%d" % len(self.tokens)
            self.tokens.add((tok, p["action"]))
            return {"token": tok}
        raise AssertionError(method)

    def call_tool(self, name, **a):
        self.calls.append((name, a))
        if name == "read_field":
            return {"ok": True, "field": a["field"], "value": self.values.get(a["field"], "")}
        if name == "set_field":
            self.values[a["field"]] = a["value"]
            return {"ok": True, "verified": True}
        if name == "set_fields":
            for it in a["items"]:
                self.values[it["field"]] = it["value"]
            return {"ok": True, "count": len(a["items"]), "failed": []}
        if name == "click":
            action = "click:" + a["button"]
            if a["button"] == "등록" and (a.get("approval"), action) not in self.tokens:
                return {"ok": False, "error": {"code": "needs_approval", "message": "승인 필요", "action": action}}
            self.tokens.discard((a.get("approval"), action))
            return {"ok": True, "clicked": a["button"]}
        if name == "screenshot":
            return {"ok": True, "png_base64": "AAAA", "w": 1, "h": 1}
        return {"ok": True}


class FakeIO:
    def __init__(self, approve=True, answer="1"):
        self.events: list[Event] = []
        self.approvals = []
        self._approve = approve
        self._answer = answer

    def event(self, ev):
        self.events.append(ev)

    def ask(self, q, options):
        return options[0] if options else self._answer

    def approve(self, title, lines, reject="action"):
        self.approvals.append((title, lines))
        return self._approve, "" if self._approve else "값 확인 필요"


def make(approve=True, n=1):
    workers = [FakeWorker() for _ in range(n)]
    io = FakeIO(approve)
    ex = ToolExecutor([Target("t%d" % i, w) for i, w in enumerate(workers)], io)
    return ex, io, workers


def j(out):
    return json.loads(out.text)


def test_specs_hide_approval_token_and_add_interactive():
    ex, _, _ = make()
    specs = {s.name: s for s in ex.specs()}
    assert "approval" not in specs["click"].input_schema["properties"]
    assert "approval" not in specs["answer_dialog"].input_schema["properties"]
    assert {"ask_user", "propose_plan"} <= set(specs)
    assert "program" not in specs["click"].input_schema["properties"]  # 대상 하나면 program 인자 없음


def test_danger_click_asks_user_then_runs():
    ex, io, (w,) = make(approve=True)
    out = ex.run("click", {"button": "등록", "approval": "지어낸토큰"})
    assert j(out)["ok"] and j(out)["user_approved"]
    assert len(io.approvals) == 1
    assert w.calls[0][1].get("approval") is None  # AI가 넘긴 토큰은 버림


def test_danger_click_declined_is_not_executed():
    ex, io, (w,) = make(approve=False)
    out = ex.run("click", {"button": "등록"})
    assert out.is_error and j(out)["error"]["code"] == "user_declined"
    assert [c for c in w.calls if c[1].get("approval")] == []


def test_plan_shows_screen_values_and_preapproves_final_action():
    ex, io, (w,) = make(approve=True)
    ex.run("set_field", {"field": "접수바이어", "value": "가나상사"})
    out = ex.run("propose_plan", {"summary": "등록할까요?", "items": [{"field": "접수바이어", "value": "다른값"}],
                                  "final_action": "등록"})
    assert j(out)["approved"]
    lines = io.approvals[-1][1]
    assert "화면: 가나상사" in lines[0] and "다름" in lines[0]  # AI 요약과 실제 화면 값이 다르면 표시
    ex.run("read_field", {"field": "접수바이어"})  # 읽기는 계획 승인을 깨지 않음
    out = ex.run("click", {"button": "등록"})
    assert j(out)["ok"] and len(io.approvals) == 1  # 다시 묻지 않음


def test_write_after_plan_cancels_preapproval():
    ex, io, _ = make(approve=True)
    ex.run("propose_plan", {"summary": "s", "items": [], "final_action": "등록"})
    ex.run("set_field", {"field": "접수바이어", "value": "바뀐값"})
    ex.run("click", {"button": "등록"})
    assert len(io.approvals) == 2  # 승인 후 값이 바뀌었으므로 다시 물음


def test_screenshot_becomes_image():
    ex, _, (w,) = make()
    out = ex.run("screenshot", {"target": "form"})
    assert out.images == [("image/png", "AAAA")] and "png_base64" not in out.text
    assert w.calls[-1] == ("screenshot", {"target": "form"})  # 캡처 영역 인자가 워커까지 감


def test_multiple_targets_route_by_name():
    ex, _, (w0, w1) = make(n=2)
    specs = {s.name: s for s in ex.specs()}
    assert specs["read_field"].input_schema["properties"]["program"]["enum"] == ["t0", "t1"]
    assert "target" in specs["screenshot"].input_schema["properties"]  # 캡처 영역 인자는 그대로
    ex.run("read_field", {"field": "접수바이어", "program": "t1"})
    ex.run("read_field", {"field": "접수바이어"})
    assert len(w1.calls) == 1 and len(w0.calls) == 1
    out = ex.run("read_field", {"field": "x", "program": "없음"})
    assert out.is_error


def test_ask_user_and_unknown_tool():
    ex, _, _ = make()
    assert j(ex.run("ask_user", {"question": "어느 것?", "options": ["A", "B"]}))["answer"] == "A"
    assert ex.run("format_disk", {}).is_error


def test_cli_options_are_locked_down():
    pytest.importorskip("claude_agent_sdk")
    from easywinwork.agent.backends.claude_cli import SERVER, make_options

    ex, _, _ = make()
    o = make_options(ex)
    assert o.tools == [] and o.setting_sources == [] and o.strict_mcp_config
    assert o.permission_mode == "dontAsk"
    assert o.model == "claude-haiku-5-5" and o.effort == "high"
    assert "no-session-persistence" in o.extra_args  # 화면 데이터가 든 대화 기록을 디스크에 남기지 않음
    assert set(o.allowed_tools) == {"mcp__%s__%s" % (SERVER, s.name) for s in ex.specs()}

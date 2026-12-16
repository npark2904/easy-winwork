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
    assert "no-session-persistence" not in (o.extra_args or {})  # 대화 기록은 CLI 기본 정책대로 저장(2026-12-15 사용자 결정, R2)
    assert set(o.allowed_tools) == {"mcp__%s__%s" % (SERVER, s.name) for s in ex.specs()}
    # 곁일 에이전트(G16)를 켜지 않으면 맡기는 도구·하위 에이전트·훅이 없다. 셸·파일·웹 내장 도구는 이름으로도 막는다(둘째 방어선)
    assert o.agents is None and o.hooks is None and "CLAUDE_AGENT_SDK_DISABLE_BUILTIN_AGENTS" not in o.env
    assert {"Bash", "PowerShell", "Read", "Write", "Edit", "Glob", "Grep", "WebFetch", "WebSearch"} <= set(o.disallowed_tools)
    # CLI 자동 메모리는 끈다: 작업 폴더가 git 저장소 안이면 setting_sources=[]여도 그 저장소의 메모리가 실린다(2026-12-16 실측)
    assert o.env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] == "1"


def test_plan_approval_is_not_inherited_by_a_new_window_with_the_same_name():
    ex, io, (w,) = make(approve=True)
    ex.run("propose_plan", {"summary": "s", "items": [], "final_action": "등록"})
    assert len(io.approvals) == 1
    ex.remove_target("t0")
    ex.targets = {"t0": Target("t0", FakeWorker())}  # 다시 띄운 같은 제목의 다른 창
    ex.target_tools["t0"] = {d["name"] for d in SPECS}
    ex.default = "t0"
    ex.run("click", {"button": "등록"})
    assert len(io.approvals) == 2  # 이전 창의 계획 승인으로 묻지 않고 누르면 안 된다


def test_at_mention_picks_only_the_longest_window_name():
    from easywinwork.agent.toolexec import mentioned

    names = ["시험 접수 — fiti", "시험 접수 — fiti 2"]
    assert mentioned("@시험 접수 — fiti 2 에 넣어 줘", names) == {"시험 접수 — fiti 2"}
    assert mentioned("@시험 접수 — fiti 에서 읽고 @시험 접수 — fiti 2 에 넣어 줘", names) == set(names)
    assert mentioned("이메일 a@b.com", names) == set()


def test_rule_saved_with_two_windows_is_used_on_the_next_request(tmp_path):
    from easywinwork.knowledge.rules import RuleStore

    ex, io, workers = make(approve=True, n=2)
    ex.targets["t0"].program, ex.targets["t1"].program = "Chrome", "메모장"
    ex.rules = RuleStore(tmp_path / "r.json")
    ex.run("save_rule", {"kind": "synonym", "match": ["주간보고"], "to": "Weekly Report", "program": "t0"})
    assert [r.app for r in ex.rules.search("")] == ["Chrome"]
    assert "Weekly Report" in ex.augment_request("주간보고 이슈 만들어 줘")


def _howto_exec(tmp_path, approve=True):
    from easywinwork.knowledge.rules import RuleStore

    ex, io, (w,) = make(approve=approve)
    t = ex.targets["t0"]
    t.generic, t.program = True, "Code"
    ex._versions["t0"] = "1.150.0"
    ex.rules = RuleStore(tmp_path / "r.json")
    return ex, io, w


def test_howto_saved_after_approval_and_loaded_once_per_connection(tmp_path):
    """작업 요령: 승인해야 저장, 그 프로그램 창을 쓸 때 코드가 요청 앞에 싣고(말 일치 없이), 같은 연결에는 한 번만."""
    ex, io, _ = _howto_exec(tmp_path)
    tip = "- 메뉴 열기: File 메뉴는 win_click으로 연다\n- 줄 읽기: 편집기 본문은 pagedown으로 넘기며 캡처로 읽는다"
    out = j(ex.run("save_rule", {"kind": "howto", "note": tip, "match": ["아무말"], "program": "t0"}))
    assert out["saved"] and io.approvals[-1][0] == "이 작업 요령을 저장할까요?"
    r = ex.rules.all()[0]
    assert (r.kind, r.app, r.version, r.match) == ("howto", "Code", "1.150.0", [])
    first = ex.augment_request("줄 하나 읽어 줘")
    assert first.startswith("[작업 메모") and tip in first and first.rstrip().endswith("줄 하나 읽어 줘")
    assert tip not in ex.augment_request("다른 요청")  # 같은 연결: 대화에 이미 있음
    assert ex.rules.all()[0].uses == 1
    ex._howto_sent.clear()  # 새 AI 연결(session.make_runner가 비움)
    assert tip in ex.augment_request("또 다른 요청")


def test_howto_declined_or_with_values_is_not_saved(tmp_path):
    ex, io, _ = _howto_exec(tmp_path, approve=False)
    assert not j(ex.run("save_rule", {"kind": "howto", "note": "- 메뉴: 메뉴로 연다", "match": [], "program": "t0"}))["saved"]
    ex, io, _ = _howto_exec(tmp_path / "b")
    for bad in ("접수번호 20261214를 넣는다", "(120, 45)를 누른다", "x=300 위치", "a@b.com 으로", "https://x.y 열기", "가" * 601):
        out = j(ex.run("save_rule", {"kind": "howto", "note": bad, "match": [], "program": "t0"}))
        assert out["error"]["code"] == "bad_rule", bad
    assert ex.rules.all() == [] and io.approvals == []


def test_howto_other_major_version_is_marked(tmp_path):
    ex, _, _ = _howto_exec(tmp_path)
    ex.rules.add("howto", [], app="Code", note="Edit > Replace 뒤 Replace All", version="0.9.1", by="user")
    text = ex.augment_request("바꿔 줘")
    assert "버전 0.9.1에서 저장, 지금 1.150.0" in text and "확인 필요" in text


def test_howto_not_for_mapped_or_web_windows(tmp_path):
    ex, _, _ = _howto_exec(tmp_path)
    ex.targets["t0"].generic = False  # 화면 지도 창
    out = j(ex.run("save_rule", {"kind": "howto", "note": "- 메뉴: 메뉴로 연다", "match": [], "program": "t0"}))
    assert out["error"]["code"] == "bad_rule"
    ex.rules.add("howto", [], app="Code", note="메뉴로 연다", by="user")
    assert "작업 메모" not in ex.augment_request("해 줘")


def test_howto_save_hint_after_many_calls_once(tmp_path):
    ex, _, _ = _howto_exec(tmp_path)
    ex.suggest_howto = False  # 끄면 안내하지 않는다
    ex.begin_request()
    assert not any("save_howto" in j(ex.run("read_field", {"field": "접수바이어", "n": i})) for i in range(ex.HOWTO_HINT_CALLS + 3))
    ex.suggest_howto = True  # 기본(4차 F17): 켬
    ex.begin_request()
    outs = [j(ex.run("read_field", {"field": "접수바이어", "n": i})) for i in range(ex.HOWTO_HINT_CALLS + 3)]  # 인자가 달라 반복 가드에 안 걸림
    hinted = [i for i, o in enumerate(outs) if "save_howto" in o]
    assert hinted == [ex.HOWTO_HINT_CALLS] and "kind='howto'" in outs[hinted[0]]["save_howto"]
    ex.rules.add("howto", [], app="Code", note="- 줄 읽기: pagedown", by="user")
    ex.begin_request()  # 요령이 이미 있어도 다음 요청에서 길게 걸리면 다시 안내(합쳐 쓰라고)
    assert any("save_howto" in j(ex.run("read_field", {"field": "접수바이어", "n": i})) for i in range(ex.HOWTO_HINT_CALLS + 1))


def test_ai_howto_for_same_program_is_merged_not_added(tmp_path):
    """AI가 저장하는 같은 프로그램·주 버전의 요령은 하나로 바뀐다(카드에 기존 요령도 보임). 사용자가 쓴 요령은 그대로."""
    ex, io, _ = _howto_exec(tmp_path)
    ex.rules.add("howto", [], app="Code", note="- 직접 쓴 요령", by="user", version="1.150.0")
    ex.run("save_rule", {"kind": "howto", "note": "- 줄 읽기: pagedown", "match": [], "program": "t0"})
    ex.begin_request()  # 다음 요청
    ex.run("save_rule", {"kind": "howto", "note": "- 바꾸기: Edit > Replace", "match": [], "program": "t0"})  # 이번 줄만
    ex.begin_request()
    ex.run("save_rule", {"kind": "howto", "note": "- 줄 읽기: 상태 표시줄 Ln으로 확인", "match": [], "program": "t0"})  # 같은 종류는 바뀜
    ai = [r for r in ex.rules.all() if r.source.get("by") == "ai_approved"]
    assert len(ai) == 1 and ai[0].version == "1.150.0"
    assert ai[0].note == "- 바꾸기: Edit > Replace\n- 줄 읽기: 상태 표시줄 Ln으로 확인"  # 코드가 합침: 기존 줄을 빠뜨리지 않음
    assert io.approvals[-1][0] == "이 프로그램의 작업 요령을 바꿀까요?" and "- 바꾸기: Edit > Replace" in io.approvals[-1][1]
    ex.begin_request()
    bad = j(ex.run("save_rule", {"kind": "howto", "note": "그냥 메뉴로 하면 됨", "match": [], "program": "t0"}))
    assert bad["error"]["code"] == "bad_rule"  # 형식이 다른 글
    ex.begin_request()
    long = j(ex.run("save_rule", {"kind": "howto", "note": "- 긴 작업: " + "가" * 560, "match": [], "program": "t0"}))
    assert long["error"]["code"] == "bad_rule" and "합치면" in long["error"]["message"]
    assert len(ex.rules.all()) == 2


def test_howto_proposed_once_per_request(tmp_path):
    ex, io, _ = _howto_exec(tmp_path)
    ex.begin_request()
    assert j(ex.run("save_rule", {"kind": "howto", "note": "- 줄 읽기: pagedown", "match": [], "program": "t0"}))["saved"]
    again = j(ex.run("save_rule", {"kind": "howto", "note": "- 줄 읽기: pagedown 2", "match": [], "program": "t0"}))
    assert again["error"]["code"] == "already_proposed" and len(io.approvals) == 1
    ex.begin_request()
    assert j(ex.run("save_rule", {"kind": "howto", "note": "- 줄 읽기: pagedown 3", "match": [], "program": "t0"}))["saved"]


def test_howto_line_must_name_the_task(tmp_path):
    ex, _, _ = _howto_exec(tmp_path)
    out = j(ex.run("save_rule", {"kind": "howto", "note": "- 작업 종류: Edit > Replace", "match": [], "program": "t0"}))
    assert out["error"]["code"] == "bad_rule" and "실제 작업 이름" in out["error"]["message"]

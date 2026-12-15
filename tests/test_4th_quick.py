"""4차 4묶음: 짧은 AI 호출 통로를 쓰는 F13(코드 요약 카드)·F15(자동 모드). 실제 AI 대신 가짜 통로 함수를 끼운다."""
from __future__ import annotations

import json

import pytest

LONG_CODE = "\n".join(["# 불합격 표시"] + ["ws.Cells(%d, 4).Value = '재시험'" % r for r in range(2, 14)] + ["ws.Rows(41).Delete()"])
SUMMARY = {"summary": "불합격 행 D열에 '재시험'", "groups": [{"title": "시트 접수", "items": [
    {"effect": "바꾸기", "target": "D2:D13", "detail": "'재시험'", "count": 12}]}], "unsure": []}


class _Client:
    """xl_run을 받으면 처음엔 승인을 요구하고, 토큰이 오면 실행한 척한다."""

    def __init__(self):
        self.calls = []

    def call_tool(self, name, **a):
        self.calls.append((name, a))
        if a.get("approval"):
            return {"ok": True, "ran": True}
        code = a.get("code", "")
        return {"ok": False, "error": {"code": "needs_approval", "message": "코드 실행 승인", "action": "xl_run:불합격 표시 #ab12",
                                       "detail": ["하는 일: 불합격 표시", "코드:"] + ["    " + ln for ln in code.splitlines()]}}

    def request(self, method, **p):
        return {"token": "tok"} if method == "issue_approval" else {}


class _GuiIO:
    """화면 쪽 IO처럼 changes 인자를 받는다."""

    def __init__(self, ok=True):
        self.cards, self.events, self.ok = [], [], ok

    def event(self, ev):
        self.events.append(ev)

    def ask(self, q, options):
        return options[0] if options else ""

    def approve(self, title, lines, reject="action", changes=None):
        self.cards.append({"title": title, "lines": lines, "changes": changes})
        return self.ok, ""


class _OldIO(_GuiIO):
    def approve(self, title, lines, reject="action"):  # 예전 형식(changes를 모름)
        self.cards.append({"title": title, "lines": lines, "changes": None})
        return True, ""


def _exec(io, quick=None, tmp_path=None):
    from easywinwork.agent import toolexec as TE
    from easywinwork.agent.session import AgentSession

    if tmp_path is not None:
        TE.QUICK_LOG = tmp_path / "quick.jsonl"
    c = _Client()
    t = TE.Target("접수.xlsx — excel", c, "엑셀 통합 문서 '접수.xlsx'", generic=True, excel=True, access="write", program="excel")
    ex = TE.ToolExecutor([t], io, catalogs=AgentSession.catalogs())
    ex.quick = quick
    return ex, c


def test_long_code_card_shows_changes_and_folds_code(tmp_path):
    seen = {}

    def quick(system, prompt, timeout):
        seen["prompt"] = prompt
        return json.dumps(SUMMARY, ensure_ascii=False)

    io = _GuiIO()
    ex, c = _exec(io, quick, tmp_path)
    out = ex.run("xl_run", {"program": "접수.xlsx — excel", "code": LONG_CODE, "description": "불합격 표시"})
    assert not out.is_error, out.text
    ch = io.cards[-1]["changes"]
    assert ch["summary"].startswith("불합격") and ch["groups"][0]["items"][0]["count"] == 12
    assert ch["risks"] == ["삭제"] and ch["warn"] == ["삭제"]  # 요약이 행 삭제를 빠뜨림 → 경고(카드가 코드를 펼쳐 둠)
    assert "# 불합격 표시" not in seen["prompt"] and "Delete()" in seen["prompt"]  # 주석은 빼고 넘긴다
    assert c.calls[-1][1]["approval"] == "tok"  # 승인·토큰 흐름은 그대로
    log = [json.loads(x) for x in (tmp_path / "quick.jsonl").read_text(encoding="utf-8").splitlines()]
    assert log[-1]["use"] == "code_summary" and log[-1]["status"] == "ok" and "prompt" not in log[-1]


@pytest.mark.parametrize("reply", ["엉터리", '{"summary": 3}', None])
def test_bad_or_failed_summary_falls_back_to_plain_code_card(tmp_path, reply):
    def quick(system, prompt, timeout):
        if reply is None:
            raise TimeoutError("느림")
        return reply

    io = _GuiIO()
    ex, _ = _exec(io, quick, tmp_path)
    out = ex.run("xl_run", {"program": "접수.xlsx — excel", "code": LONG_CODE, "description": "불합격 표시"})
    assert not out.is_error and io.cards[-1]["changes"] is None
    assert any(ln.startswith("    ws.Rows(41)") for ln in io.cards[-1]["lines"])  # 코드가 그대로 보인다


def test_short_code_and_old_io_skip_the_summary(tmp_path):
    calls = []

    def quick(system, prompt, timeout):
        calls.append(1)
        return json.dumps(SUMMARY, ensure_ascii=False)

    io = _GuiIO()
    ex, _ = _exec(io, quick, tmp_path)
    ex.run("xl_run", {"program": "접수.xlsx — excel", "code": "ws.Range('A1').Value = 1", "description": "한 칸"})
    assert not calls and io.cards[-1]["changes"] is None  # 10줄 이하: 요약 안 함
    old = _OldIO()
    ex2, _ = _exec(old, quick, tmp_path)
    out = ex2.run("xl_run", {"program": "접수.xlsx — excel", "code": LONG_CODE, "description": "불합격 표시"})
    assert not out.is_error and old.cards  # changes를 모르는 IO에도 카드는 뜬다


# ---------------------------------------------------------------- F15 자동 모드
class _ActClient:
    """승인을 요구하는 동작(action 글은 시험이 정함)을 흉내 낸다."""

    def __init__(self, action):
        self.action, self.calls = action, []

    def call_tool(self, name, **a):
        self.calls.append((name, a))
        if a.get("approval"):
            return {"ok": True}
        return {"ok": False, "error": {"code": "needs_approval", "message": "승인 필요", "action": self.action, "detail": ["누를 것: 게시"]}}

    def request(self, method, **p):
        return {"token": "tok"} if method == "issue_approval" else {}


def _auto(action, verdict=None, kind="web", level="auto", tmp_path=None):
    from easywinwork.agent import toolexec as TE
    from easywinwork.agent.session import AgentSession

    if tmp_path is not None:
        TE.QUICK_LOG = tmp_path / "quick.jsonl"
    asked = []

    def quick(system, prompt, timeout):
        asked.append(prompt)
        if verdict is None:
            raise RuntimeError("통로 실패")
        return json.dumps(verdict, ensure_ascii=False)

    c = _ActClient(action)
    flags = {"web": dict(generic=True, web=True), "mapped": {}, "excel": dict(generic=True, excel=True)}[kind]
    t = TE.Target("편집기 — chrome", c, "창", access="write", **flags)
    io = _GuiIO()
    ex = TE.ToolExecutor([t], io, catalogs=AgentSession.catalogs())
    ex.quick, ex.approval_level = quick, level
    ex.augment_request("보고서를 편집기에 올려 줘")
    return ex, c, io, asked


def _click(ex, label="게시"):
    tool = "web_click" if "web" in ex.targets["편집기 — chrome"].description or True else "click"
    return ex.run(tool, {"program": "편집기 — chrome", "ref": 5, "label": label})


LOW_OK = {"severity": "low", "requested": True, "reason": "요청한 게시"}


def test_auto_mode_proceeds_when_judge_says_low_and_requested(tmp_path):
    ex, c, io, asked = _auto("web_click:게시", LOW_OK, tmp_path=tmp_path)
    out = _click(ex)
    assert not out.is_error and not io.cards and c.calls[-1][1]["approval"] == "tok"
    assert any("자동 승인: 게시" in e.data.get("text", "") for e in io.events if e.kind == "notice")
    assert "보고서를 편집기에 올려 줘" in asked[0] and "하려는 동작: 게시" in asked[0]


@pytest.mark.parametrize("verdict", [{"severity": "high", "requested": True, "reason": "되돌릴 수 없음"},
                                     {"severity": "low", "requested": False, "reason": "초안만 요청"},
                                     {"severity": "low"}, None])
def test_auto_mode_asks_when_judge_is_unsure_or_fails(tmp_path, verdict):
    ex, c, io, asked = _auto("web_click:게시", verdict, tmp_path=tmp_path)
    _click(ex)
    assert len(io.cards) == 1 and any("자동 판단" in ln for ln in io.cards[0]["lines"])


@pytest.mark.parametrize("action,kind,external,why", [
    ("mail_send:보고 메일", "web", False, "메일 보내기"),
    ("click:등록", "mapped", False, "화면 지도"),
    ("web_click:게시", "web", True, "외부 내용"),
])
def test_four_exceptions_always_ask_without_the_judge(tmp_path, action, kind, external, why):
    ex, c, io, asked = _auto(action, LOW_OK, kind=kind, tmp_path=tmp_path)
    ex.external_seen = external
    if kind == "mapped":
        out = ex.run("click", {"program": "편집기 — chrome", "button": "등록"})
    else:
        out = _click(ex)
    assert len(io.cards) == 1 and not asked, (out.text, io.cards)
    assert any(why in ln for ln in io.cards[0]["lines"])


def test_view_only_to_operate_change_always_asks():
    from easywinwork.agent import automode as AM

    assert AM.always_ask("upgrade:창", False, False) == "보기만 → 조작 권한 바꾸기"
    assert AM.always_ask("web_session:탭", True, True, "게시") == "외부 내용을 읽은 뒤의 전송·게시"
    assert AM.always_ask("web_click:다음", False, True, "다음") == ""


def test_first_operation_passes_without_judge_and_normal_mode_asks(tmp_path):
    ex, c, io, asked = _auto("web_session:'편집기' 탭에서 클릭·입력을 시작(10분간)", LOW_OK, tmp_path=tmp_path)
    out = _click(ex, "다음")
    assert not out.is_error and not io.cards and not asked
    ex2, c2, io2, asked2 = _auto("web_click:게시", LOW_OK, level="normal", tmp_path=tmp_path)
    _click(ex2)
    assert len(io2.cards) == 1 and not asked2


# ---------------------------------------------------------------- 4묶음: 짧은 AI 호출 통로
def test_quick_ask_json_parses_checks_and_fails_soft():
    from easywinwork.agent import quick as Q

    good = '앞말 ```json\n{"summary": "D열 채우기", "groups": [{"title": "시트 접수", "items": [{"effect": "바꾸기", "target": "D2:D9", "detail": "재시험", "count": 3}, {"effect": "날리기", "target": "x"}]}]}\n```'
    logs = []
    r = Q.ask_json(lambda s, p, t: good, "sys", "p", 5, Q.check_summary, logs.append)
    assert r["summary"] == "D열 채우기" and r["groups"][0]["items"][0]["count"] == 3
    assert r["groups"][0]["items"][1]["effect"] == "기타" and logs[0]["status"] == "ok"
    assert Q.ask_json(lambda s, p, t: "형식 없음", "s", "p", 5, Q.check_summary, logs.append) is None and logs[-1]["status"] == "bad_format"

    def boom(s, p, t):
        raise TimeoutError("느림")
    assert Q.ask_json(boom, "s", "p", 5, Q.check_summary, logs.append) is None and logs[-1]["status"] == "error:TimeoutError"
    assert Q.ask_json(None, "s", "p", 5, Q.check_summary) is None
    code = "# 주석\nws.Rows(3).Delete()  # 지움\nwb.Save()\nx = '#그대로'"
    assert Q.strip_comments(code) == "ws.Rows(3).Delete()\nwb.Save()\nx = '#그대로'"
    assert Q.code_risks(code) == ["삭제", "저장"] and Q.mismatch(r, ["삭제"]) == ["삭제"]


def test_antigravity_quick_call_uses_a_toolless_agent_and_forgets_the_conversation(tmp_path, monkeypatch):
    import sys
    from pathlib import Path

    from easywinwork.agent.backends import antigravity_cli as A

    fake = [sys.executable, str(Path(__file__).with_name("fake_agy.py"))]
    home = tmp_path / "home"
    A.write_quick_agent(home)
    monkeypatch.setenv("FAKE_QUICK_REPLY", '{"summary": "요약"}')
    assert A.quick_call(fake, home, str(tmp_path), "m", "지침", "요청", 20) == '{"summary": "요약"}'
    brain = home / ".gemini" / "antigravity-cli" / "brain"
    assert not brain.exists() or not any(brain.iterdir())  # 짧은 호출의 대화 기록은 남기지 않는다
    monkeypatch.setenv("FAKE_AGY", "quicktool")
    with pytest.raises(RuntimeError, match="도구"):
        A.quick_call(fake, home, str(tmp_path), "m", "지침", "요청", 20)

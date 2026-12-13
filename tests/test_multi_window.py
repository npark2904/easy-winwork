"""여러 창 동시 사용(동적 모드): 창을 더하고 빼도 AI 연결을 새로 만들지 않고, 창마다 도구·권한을 검사한다. 가짜 워커로 시험."""
from __future__ import annotations

import json

from easywinwork.agent.session import AgentSession
from easywinwork.agent.toolexec import Target, ToolExecutor
from easywinwork.agent.types import Event
from easywinwork.automation.generic import TOOL_SPECS as G
from easywinwork.automation.tools import TOOL_SPECS as M
from easywinwork.web.tools import TOOL_SPECS as W


def conv(specs):
    return [{"name": n, "description": d, "input_schema": s} for n, d, s in specs]


CAT = {"mapped": conv(M), "generic": conv(G), "web": conv(W)}


class FW:
    def __init__(self, tag):
        self.tag, self.calls = tag, []

    def request(self, method, **p):
        if method == "issue_approval":
            return {"token": "tok"}
        raise AssertionError(method)

    def call_tool(self, name, **a):
        self.calls.append((name, a))
        return {"ok": True, "who": self.tag}


class IO:
    def __init__(self, answer=None):
        self.events, self.asked, self.answer = [], [], answer

    def event(self, e: Event):
        self.events.append(e)

    def ask(self, q, options):
        self.asked.append((q, options))
        return self.answer if self.answer in options else options[0]

    def approve(self, title, lines):
        return True, ""


class Svc:
    def __init__(self, ex):
        self.ex, self.attached = ex, []

    def candidates(self, hint=""):
        return [{"id": 11, "label": "메모장 — notepad.exe"}, {"id": 12, "label": "계산기 — calc.exe"}]

    def attach(self, wid, access):
        self.attached.append((wid, access))
        self.ex.add_target(Target("notepad", FW("notepad"), "창 '메모장'", generic=True, access=access, hwnd=wid))
        return {"name": "notepad", "description": "창 '메모장'"}


def j(out):
    return json.loads(out.text)


def make(targets=()):
    io = IO()
    return ToolExecutor(list(targets), io, catalogs=CAT), io


def test_empty_start_and_add_remove_without_rebuilding():
    ex, _ = make()
    names0 = [s.name for s in ex.specs()]
    assert "request_window" in names0 and "win_click" in names0 and "web_snapshot" in names0 and "get_state" in names0
    assert j(ex.run("get_state", {}))["error"]["code"] == "internal" or ex.run("get_state", {}).is_error  # 창이 없으면 오류
    fiti, kk = FW("fiti"), FW("kakao")
    ex.add_target(Target("fiti", fiti, "창 '시험관리'"))
    ex.add_target(Target("kakao", kk, "창 '카톡'", generic=True))
    assert [s.name for s in ex.specs()] == names0  # 도구 목록은 창을 더해도 그대로(= AI 연결을 새로 만들 필요 없음)
    assert j(ex.run("get_state", {"program": "fiti"}))["who"] == "fiti"
    assert j(ex.run("win_state", {"program": "kakao"}))["who"] == "kakao"
    # 창이 둘이면 program 필수
    assert ex.run("get_state", {}).is_error
    # 그 창에 없는 종류의 도구
    r = ex.run("win_state", {"program": "fiti"})
    assert r.is_error and j(r)["error"]["code"] == "wrong_program"
    ex.remove_target("kakao")
    assert ex.run("win_state", {"program": "kakao"}).is_error
    assert j(ex.run("get_state", {}))["who"] == "fiti"  # 하나 남으면 program 생략 가능


def test_read_only_window_blocks_changes_in_executor():
    ex, _ = make([Target("fiti", FW("fiti"), "x", access="read"), Target("memo", FW("memo"), "y", generic=True, access="write")])
    r = ex.run("set_field", {"program": "fiti", "field": "a", "value": "1"})
    assert r.is_error and j(r)["error"]["code"] == "read_only_window"
    assert not j(ex.run("get_state", {"program": "fiti"})).get("error")  # 읽기는 된다
    assert ex.run("click", {"program": "fiti", "button": "x"}).is_error
    assert j(ex.run("win_click", {"program": "memo", "label": "ok"}))["ok"]
    ex.set_access("fiti", "write")  # 사용자가 조작으로 올리면 바로 적용(연결 재생성 없음)
    assert j(ex.run("set_field", {"program": "fiti", "field": "a", "value": "1"}))["ok"]
    ex.set_access("fiti", "read")
    assert ex.run("set_field", {"program": "fiti", "field": "a", "value": "1"}).is_error


def test_brief_is_attached_only_when_changed():
    ex, _ = make()
    t = ex.augment_request("안녕")
    assert "[사용 중인 창] 없음" in t
    assert "[사용 중인 창]" not in ex.augment_request("다시")  # 바뀐 게 없으면 다시 붙이지 않는다
    ex.add_target(Target("fiti", FW("f"), "창 '시험관리'", access="read"))
    t = ex.augment_request("조회해 줘")
    assert "- fiti: 창 '시험관리'" in t and "참조 전용" in t
    ex.set_access("fiti", "write")
    assert "참조 전용" not in ex.augment_request("입력해 줘")


def test_request_window_asks_user_and_attaches_picked_only():
    ex, io = make()
    ex.windows = Svc(ex)
    io.answer = "메모장 — notepad.exe"
    out = ex.run("request_window", {"reason": "메모 내용을 읽으려고", "hint": "메모", "mode": "read"})
    assert j(out)["attached"] and j(out)["name"] == "notepad" and ex.windows.attached == [(11, "read")]
    q, options = io.asked[0]
    assert "읽기만" in q and options[-1] == "찾는 창이 없음" and "계산기 — calc.exe" in options
    assert ex.targets["notepad"].access == "read"
    # 읽기 전용으로 붙은 창은 변경 도구가 막힌다
    assert ex.run("win_click", {"program": "notepad", "label": "x"}).is_error
    # 사용자가 '없음'을 고르면 아무것도 붙지 않는다
    ex2, io2 = make()
    ex2.windows = Svc(ex2)
    io2.answer = "찾는 창이 없음"
    out = ex2.run("request_window", {"reason": "r"})
    assert j(out)["attached"] is False and not ex2.targets and ex2.windows.attached == []


def test_pick_and_plan_refused_on_generic_window():
    ex, _ = make([Target("memo", FW("m"), "y", generic=True)])
    for name, args in (("propose_plan", {"summary": "s", "items": []}), ("pick_target", {"question": "q"})):
        r = ex.run(name, {"program": "memo", **args})
        assert r.is_error and j(r)["error"]["code"] == "wrong_program"


def test_session_unique_names_and_remove(monkeypatch):
    ses = AgentSession(IO())
    ses.execu = ex = ToolExecutor([], ses.io, catalogs=CAT)
    a = ses._register(Target("notepad", FW("a"), "", generic=True, hwnd=1))
    b = ses._register(Target("notepad", FW("b"), "", generic=True, hwnd=2))
    assert (a.name, b.name) == ("notepad", "notepad 2") and set(ex.targets) == {"notepad", "notepad 2"}
    assert ses.set_access("notepad 2", "read") and ex.targets["notepad 2"].access == "read"
    closed = []
    b.client.close = lambda: closed.append(1)
    assert ses.remove_target("notepad 2") and closed and set(ex.targets) == {"notepad"}
    assert not ses.remove_target("없음")


def test_two_real_windows_at_once_with_real_workers(mock, mock_general):
    """MockApp 두 개를 한 대화에서 동시에: 하나는 화면 지도(조작), 하나는 일반 모드(참조 전용). 연결을 새로 만들지 않고 권한을 바꾼다."""
    ses = AgentSession(IO())
    try:
        r1 = ses.add_target(mock.frame, "mockapp", title_hint="MockApp 1")
        r2 = ses.add_target(mock_general.frame, None, title_hint="MockApp 2", access="read")
        # 이름 = 창 제목 — 프로그램(제목에 프로그램 이름이 이미 있으면 제목만). 규칙 사전용 프로그램 이름은 따로 유지
        assert r1["name"] == "MockApp 1" and ses.find_target(r1["name"]).program == "mockapp"
        assert r2["name"].startswith("MockApp 2") and r2["name"] != r1["name"] and r2["access"] == "read"
        assert ses.find_target(r2["name"]).program
        # 같은 창을 또 추가해도 새 워커를 만들지 않는다
        again = ses.add_target(mock.frame, "mockapp", title_hint="MockApp 1")
        assert again.get("already") and len(ses.targets) == 2 and len(ses.clients) == 2
        ses.make_runner(stream=False, dynamic=True)  # AI 없이 실행층만 만든다
        ex = ses.execu
        a = j(ex.run("get_state", {"program": r1["name"]}))
        assert a.get("ok") is not False and "error" not in a
        b = j(ex.run("win_state", {"program": r2["name"]}))
        assert "error" not in b
        # 참조 전용 창은 실행층이 입력을 막는다(워커까지 가지 않는다)
        blocked = ex.run("win_type", {"program": r2["name"], "text": "x", "label": "x"})
        assert blocked.is_error and j(blocked)["error"]["code"] == "read_only_window"
        # 창을 하나 빼도 다른 창은 그대로
        assert ses.remove_target(r2["name"]) and ex.run("win_state", {"program": r2["name"]}).is_error
        assert "error" not in j(ex.run("get_state", {}))
    finally:
        ses.clear_targets()

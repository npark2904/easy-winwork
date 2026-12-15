"""엑셀 COM 도구(N2) 시험. 이 PC에는 엑셀이 없어 가짜 COM 객체(fake_excel)로 도구 논리·승인·사본·실행층 연결을 시험한다.
실제 엑셀에 붙는 부분(attach_window)은 시험하지 못했다(doc/USER_CHECKLIST A9)."""
from __future__ import annotations

import json
import threading
import time

import pytest

from easywinwork.agent.session import AgentSession
from easywinwork.agent.toolexec import Target, ToolExecutor
from easywinwork.automation import excel as X
from easywinwork.automation.safety import Approvals
from easywinwork.agent.types import Event

from fake_excel import FakeBook, FakeWindow


def make_tb(tmp_path, book=None, **kw):
    book = book or FakeBook(sheets=("접수", "메모"))
    tb = X.ExcelToolbox(window=FakeWindow(book), backup_dir=str(tmp_path / "bk"), sleep=lambda s: None, **kw)
    return tb, book


def approve(tb, name, args, res):
    tok = tb.approvals.issue(res["error"]["action"], "")
    return tb.call(name, {**args, "approval": tok})


# ------------------------------------------------------------------ 읽기
def test_state_and_read(tmp_path):
    tb, book = make_tb(tmp_path)
    book.fill("접수", "A1", [["회사", "수량"], ["가상상사", 3], ["예시무역", 4.0]])
    st = tb.call("xl_state")
    assert st["ok"] and st["workbook"]["name"] == "시험.xlsx" and [s["name"] for s in st["sheets"]] == ["접수", "메모"]
    assert st["sheets"][0]["used_range"] == "A1:B3" and st["protected_view"] is False
    r = tb.call("xl_read", {"sheet": "접수", "range": "A1:B3"})
    assert r["values"] == [["회사", "수량"], ["가상상사", 3], ["예시무역", 4]]  # 4.0은 4로
    assert tb.call("xl_read", {"range": "A2"})["values"] == [["가상상사"]]
    assert tb.call("xl_read", {"sheet": "없는시트"})["error"]["code"] == "no_sheet"


def test_read_truncates_and_gives_next_range(tmp_path):
    tb, book = make_tb(tmp_path)
    book.fill("접수", "A1", [[i, i + 1, i + 2, i + 3] for i in range(3000)])  # 12000칸
    r = tb.call("xl_read", {"sheet": "접수", "range": "A1:D3000"})
    assert r["truncated"] and r["rows"] == 1000 and r["next_range"] == "A1001:D3000"
    assert len(json.dumps(r, ensure_ascii=False)) < X.MAX_CHARS
    r2 = tb.call("xl_read", {"sheet": "접수", "range": r["next_range"]})
    assert r2["rows"] == 1000 and r2["next_range"] == "A2001:D3000"
    r3 = tb.call("xl_read", {"sheet": "접수", "range": r2["next_range"]})
    assert not r3.get("truncated") and r3["rows"] == 1000  # 3000행을 세 번에


def test_read_cuts_long_text_by_chars(tmp_path):
    tb, book = make_tb(tmp_path)
    book.fill("접수", "A1", [["가" * 2000] for _ in range(100)])
    r = tb.call("xl_read", {"sheet": "접수", "range": "A1:A100"})
    assert r["truncated"] and len(json.dumps(r, ensure_ascii=False, default=str)) <= X.MAX_CHARS + 200 and r["next_range"].startswith("A")


# ------------------------------------------------------------------ 쓰기
def test_write_needs_approval_backs_up_and_verifies(tmp_path):
    tb, book = make_tb(tmp_path)
    book.fill("접수", "A1", [["가상상사", 1], ["예시무역", 2]])
    args = {"sheet": "접수", "range": "B1:B2", "values": [[10], [20]]}
    res = tb.call("xl_write", args)
    assert res["error"]["code"] == "needs_approval" and res["error"]["action"].startswith("xl_write:접수!B1:B2")
    assert any("B1: 1 → 10" in ln for ln in res["error"]["detail"])
    assert book.app.edits == 0 and not book.copies  # 승인 전에는 아무것도 하지 않는다
    ok = approve(tb, "xl_write", args, res)
    assert ok["ok"] and ok["verified"] and ok["cells"] == 2 and len(book.copies) == 1 and book.copies[0].exists()
    assert tb.call("xl_read", {"sheet": "접수", "range": "B1:B2"})["values"] == [[10], [20]]
    assert book.Saved is False  # 저장은 하지 않는다


def test_write_token_only_for_same_content(tmp_path):
    tb, book = make_tb(tmp_path)
    args = {"sheet": "접수", "range": "A1", "values": "가"}
    res = tb.call("xl_write", args)
    tok = tb.approvals.issue(res["error"]["action"], "")
    other = tb.call("xl_write", {**args, "values": "나", "approval": tok})  # 다른 값에 쓰려는 토큰
    assert other["error"]["code"] == "needs_approval" and book.app.edits == 0
    assert tb.call("xl_write", {**args, "approval": tok})["ok"]  # 같은 내용에는 통한다(토큰은 한 번만)
    again = tb.call("xl_write", {**args, "approval": tok})
    assert again["error"]["code"] == "needs_approval"


def test_equals_text_is_not_formula_unless_asked(tmp_path):
    tb, book = make_tb(tmp_path)
    args = {"sheet": "접수", "range": "A1", "values": "=1+1"}
    ok = approve(tb, "xl_write", args, tb.call("xl_write", args))
    assert ok["ok"] and ok["verified"]
    assert tb.call("xl_read", {"sheet": "접수", "range": "A1"})["values"] == [["=1+1"]]  # 글자 그대로
    assert book.sheets[0].cells[(1, 1)][1] is None
    args2 = {"sheet": "접수", "range": "A2", "values": "=1+1", "formulas": True}
    res = tb.call("xl_write", args2)
    assert any("수식 1개" in ln for ln in res["error"]["detail"])
    assert approve(tb, "xl_write", args2, res)["ok"]
    assert tb.call("xl_read", {"sheet": "접수", "range": "A2", "what": "formulas"})["values"] == [["=1+1"]]


def test_write_shape_and_limits(tmp_path):
    tb, _ = make_tb(tmp_path)
    r = tb.call("xl_write", {"sheet": "접수", "range": "A1:B2", "values": [[1, 2, 3]]})
    assert r["error"]["code"] == "shape_mismatch"
    r = tb.call("xl_write", {"sheet": "접수", "range": "A1:Z400", "values": 1})
    assert r["error"]["code"] == "too_big"
    # 값 하나는 범위 전체에 채운다
    args = {"sheet": "접수", "range": "A1:A3", "values": "x"}
    assert approve(tb, "xl_write", args, tb.call("xl_write", args))["cells"] == 3


def test_write_blocked_cases(tmp_path):
    book = FakeBook(read_only=True)
    tb, _ = make_tb(tmp_path, book)
    assert tb.call("xl_write", {"range": "A1", "values": 1})["error"]["code"] == "read_only"
    book2 = FakeBook()
    book2.sheets[0].protected = True
    tb2, _ = make_tb(tmp_path, book2)
    assert tb2.call("xl_write", {"range": "A1", "values": 1})["error"]["code"] == "sheet_protected"
    book3 = FakeBook()
    book3.app.ProtectedViewWindows.Count = 1
    tb3, _ = make_tb(tmp_path, book3)
    assert tb3.call("xl_state")["protected_view"] is True
    assert tb3.call("xl_write", {"range": "A1", "values": 1})["error"]["code"] == "protected_view"
    assert tb3.call("xl_run", {"code": "x = 1", "description": "d"})["error"]["code"] == "protected_view"


def test_verify_failure_is_reported(tmp_path):
    tb, book = make_tb(tmp_path)
    orig = book.sheets[0]._put
    book.sheets[0]._put = lambda r, c, v, k: orig(r, c, "엑셀이 바꿈", k)  # 입력을 엑셀이 다른 값으로 바꾼 상황
    args = {"sheet": "접수", "range": "A1", "values": "2026-01-01"}
    res = approve(tb, "xl_write", args, tb.call("xl_write", args))
    assert res["error"]["code"] == "verify_failed" and res["error"]["mismatch"] == ["A1"] and res["error"]["actual"] == {"A1": "엑셀이 바꿈"}


def test_busy_is_retried_then_reported(tmp_path):
    tb, book = make_tb(tmp_path)
    book.fill("접수", "A1", [[1]])
    book.app.busy = 2  # 두 번 거절되고 세 번째에 성공
    assert tb.call("xl_read", {"sheet": "접수", "range": "A1"})["ok"]
    book.app.busy = 99
    res = tb.call("xl_read", {"sheet": "접수", "range": "A1"})
    assert res["error"]["code"] == "excel_busy" and "편집" in res["error"]["message"]


def test_attach_failure_is_a_clear_error(tmp_path):
    def boom(h):
        raise RuntimeError("EXCEL7 없음")

    tb = X.ExcelToolbox(hwnd=1, attach_fn=boom, backup_dir=str(tmp_path))
    r = tb.call("xl_state")
    assert r["error"]["code"] == "attach_failed" and "제한된 보기" in r["error"]["message"]


# ------------------------------------------------------------------ 코드 실행
RUN = {"code": "ws.Range('A1').Value = 5\nresult = ws.Range('A1').Value\nprint('끝')", "description": "A1에 5"}


def test_run_needs_approval_every_time_and_backs_up(tmp_path):
    tb, book = make_tb(tmp_path)
    res = tb.call("xl_run", RUN)
    assert res["error"]["code"] == "needs_approval" and any("ws.Range('A1')" in ln for ln in res["error"]["detail"])
    assert not book.copies and book.app.edits == 0
    ok = approve(tb, "xl_run", RUN, res)
    assert ok["ok"] and ok["result"] == 5 and ok["output"].strip() == "끝" and len(book.copies) == 1 and ok["backup"]
    again = tb.call("xl_run", RUN)  # 같은 코드라도 다시 승인이 필요하다
    assert again["error"]["code"] == "needs_approval"


@pytest.mark.parametrize("code", ["import os", "open('x')", "wb.Save()", "wb.SaveAs('a')", "app.Run('m')", "__import__('os')",
                                  "eval('1')", "app.Workbooks.Open('x')", "app.Quit()", "getattr(wb, 'Save')()", "wb.SaveCopyAs('c:/x')"])
def test_run_blocks_dangerous_names(tmp_path, code):
    tb, book = make_tb(tmp_path)
    assert tb.call("xl_run", {"code": code, "description": "d"})["error"]["code"] == "blocked_code"
    assert book.save_calls == 0 and not book.copies


def test_run_disabled_by_setting(tmp_path):
    tb, _ = make_tb(tmp_path, allow_code=False)
    assert tb.call("xl_run", RUN)["error"]["code"] == "code_disabled"


def test_run_error_and_timeout_and_stop(tmp_path, monkeypatch):
    tb, book = make_tb(tmp_path)
    bad = {"code": "x = 1 / 0", "description": "오류"}
    r = approve(tb, "xl_run", bad, tb.call("xl_run", bad))
    assert r["error"]["code"] == "excel_error" and "ZeroDivisionError" in r["error"]["message"] and r["error"]["code"]
    monkeypatch.setattr(X, "RUN_SECONDS", 0.2)
    loop = {"code": "while True:\n    pass", "description": "무한"}
    r = approve(tb, "xl_run", loop, tb.call("xl_run", loop))
    assert r["error"]["code"] == "timeout" and r["error"]["backup"]
    monkeypatch.setattr(X, "RUN_SECONDS", 60.0)
    threading.Timer(0.2, tb.stop.trigger if hasattr(tb.stop, "trigger") else tb.stop.stop).start()
    r = approve(tb, "xl_run", loop, tb.call("xl_run", loop))
    assert r["error"]["code"] == "stopped"


# ------------------------------------------------------------------ 저장
def test_save_needs_approval(tmp_path):
    tb, book = make_tb(tmp_path)
    res = tb.call("xl_save")
    assert res["error"]["code"] == "needs_approval" and book.save_calls == 0
    assert approve(tb, "xl_save", {}, res)["saved"] and book.save_calls == 1
    ro = FakeBook(read_only=True)
    tb2, _ = make_tb(tmp_path, ro)
    assert tb2.call("xl_save")["error"]["code"] == "read_only"


def test_backups_are_pruned(tmp_path):
    tb, book = make_tb(tmp_path)
    for i in range(X.KEEP_BACKUPS + 5):
        a = {"sheet": "접수", "range": "A1", "values": i}
        assert approve(tb, "xl_write", a, tb.call("xl_write", a))["ok"]
    assert len(list((tmp_path / "bk").glob("*"))) == X.KEEP_BACKUPS


# ------------------------------------------------------------------ 실행층(ToolExecutor) 연결
class IO:
    def __init__(self, ok=True):
        self.events, self.cards, self.ok = [], [], ok

    def event(self, e: Event):
        self.events.append(e)

    def ask(self, q, options):
        return options[0]

    def approve(self, title, lines, reject="action"):
        self.cards.append((title, lines))
        return self.ok, ""


class InProc:
    """워커 대신 같은 프로세스의 ExcelToolbox를 부르는 가짜 워커 클라이언트(승인 토큰 발급 방식은 실제 워커와 같다)."""

    def __init__(self, tb):
        self.tb = tb

    def request(self, method, **p):
        if method == "issue_approval":
            return {"token": self.tb.approvals.issue(p["action"], "")}
        raise AssertionError(method)

    def call_tool(self, name, **a):
        return self.tb.call(name, a)


def make_exec(tmp_path, ok=True, access="write"):
    tb, book = make_tb(tmp_path)
    io = IO(ok)
    ex = ToolExecutor([], io, catalogs=AgentSession.catalogs())
    ex.backup_dir = str(tmp_path / "bk2")
    ex.add_target(Target("접수표 — excel", InProc(tb), "엑셀", generic=True, excel=True, access=access, program="excel"))
    return ex, io, tb, book


def j(out):
    return json.loads(out.text)


def test_executor_excel_family_tools_and_card(tmp_path):
    ex, io, tb, book = make_exec(tmp_path)
    assert ex.target_tools["접수표 — excel"] == {"xl_state", "xl_read", "xl_write", "xl_plan", "xl_undo", "xl_run", "xl_save"}
    assert j(ex.run("xl_state", {}))["ok"]
    out = ex.run("xl_write", {"sheet": "접수", "range": "A1", "values": "가", "backup_dir": "C:/etc"})  # AI가 정한 사본 폴더는 무시
    assert not out.is_error and j(out)["user_approved"]
    assert len(io.cards) == 1 and any("A1" in ln and "가" in ln for ln in io.cards[0][1])  # 승인 카드에 바뀌는 칸이 보인다
    assert len(book.copies) == 1 and str(tmp_path / "bk2") in str(book.copies[0])


def test_executor_declined_does_nothing(tmp_path):
    ex, io, tb, book = make_exec(tmp_path, ok=False)
    out = ex.run("xl_run", RUN)
    assert j(out)["error"]["code"] == "user_declined" and not book.copies and book.app.edits == 0


def test_executor_read_only_window_blocks_write_but_allows_read(tmp_path):
    ex, io, tb, book = make_exec(tmp_path, access="read")
    assert j(ex.run("xl_read", {"sheet": "접수"}))["ok"]
    for name, a in (("xl_write", {"range": "A1", "values": 1}), ("xl_run", RUN), ("xl_save", {})):
        assert ex.run(name, a).is_error
    assert not io.cards and book.app.edits == 0


def test_executor_cannot_use_other_family_tools_on_excel(tmp_path):
    ex, *_ = make_exec(tmp_path)
    assert ex.run("win_click", {"x": 1}).is_error and ex.run("web_click", {"ref": 1}).is_error


# ------------------------------------------------------------------ 워커·설정·프롬프트
def test_worker_attach_excel_and_tools(tmp_path, monkeypatch):
    from easywinwork.automation.worker import Worker

    book = FakeBook(sheets=("접수",))
    book.fill("접수", "A1", [["가상상사", 1]])
    monkeypatch.setattr(X, "attach_window", lambda hwnd: FakeWindow(book))
    wk = Worker(app="generic", log_dir=None, hotkey=False)
    res = wk.m_attach_excel(hwnd=1234, backup_dir=str(tmp_path / "bk"))
    assert res["connected"] and res["workbook"] == "시험.xlsx" and res["sheets"] == ["접수"] and wk.mode == "excel"
    assert {d["name"] for d in wk.m_list_tools()} == set(X.TOOL_NAMES)
    assert wk.m_call_tool("xl_read", {"range": "A1:B1"})["values"] == [["가상상사", 1]]
    tok = wk.m_issue_approval("xl_save:시험.xlsx")["token"]  # 같은 승인 장치(Approvals)를 쓴다
    assert wk.m_call_tool("xl_save", {"approval": tok})["saved"]
    assert wk.m_set_excel_options(allow_code=False) == {"allow_code": False}
    assert wk.m_call_tool("xl_run", RUN)["error"]["code"] == "code_disabled"
    assert wk.m_attach_excel(hwnd=1) and True


def test_worker_attach_excel_failure_keeps_mode(tmp_path, monkeypatch):
    from easywinwork.automation.worker import Worker

    def boom(h):
        raise RuntimeError("EXCEL7 없음")

    monkeypatch.setattr(X, "attach_window", boom)
    wk = Worker(app="generic", log_dir=None, hotkey=False)
    res = wk.m_attach_excel(hwnd=5)
    assert res["connected"] is False and "붙지" in res["adapter"] and wk.mode == "mapped"


def test_settings_and_prompt(tmp_path):
    from easywinwork.agent.prompt import system_prompt
    from easywinwork.agent.settings import Settings

    assert Settings().allow_excel_code is True
    p = system_prompt("x", excel=True)
    assert "xl_state" in p and "xl_run" in p and "데이터" in p
    assert "xl_state" not in system_prompt("x")
    assert "excel" in AgentSession.catalogs() and {d["name"] for d in AgentSession.catalogs()["excel"]} == set(X.TOOL_NAMES)


def test_timeout_is_not_swallowed_by_except_exception(tmp_path, monkeypatch):
    tb, book = make_tb(tmp_path)
    monkeypatch.setattr(X, "RUN_SECONDS", 0.2)
    loop = {"code": "while True:\n    try:\n        x = 1\n    except Exception:\n        pass", "description": "삼키는 무한"}
    t0 = time.time()
    r = approve(tb, "xl_run", loop, tb.call("xl_run", loop))
    assert r["error"]["code"] == "timeout" and time.time() - t0 < 5


@pytest.mark.parametrize("code", ["try:\n    x = 1\nexcept:\n    pass", "try:\n    x = 1\nexcept BaseException:\n    pass"])
def test_catch_all_except_is_blocked(tmp_path, code):
    tb, _ = make_tb(tmp_path)
    assert tb.call("xl_run", {"code": code, "description": "d"})["error"]["code"] == "blocked_code"

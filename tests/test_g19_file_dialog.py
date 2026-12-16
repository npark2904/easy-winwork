"""파일로 주고받기(5차 G19): 표준 열기·저장 대화상자에 작업 폴더의 경로를 넣는 win_file_dialog.

모의 폼(tests/mock_forms/EwwMockFileForm.cs)은 '내보내기'(저장 대화상자 → CSV 쓰기)와 '가져오기'(열기 대화상자 → 줄 수 적기)를 가진다.
새 방식(Vista 이후 공용 대화상자)과 옛 방식 대화상자를 둘 다 띄워 본다. 창은 이 시험이 띄운 것만 pid로 정리한다.
실행층 시험은 가짜 워커로 '경로는 실행층이 정한다'를 본다(작업 폴더 밖은 워커까지 가지 않는다).
"""
from __future__ import annotations

import ctypes
import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))

import mock_form as M  # noqa: E402

from easywinwork.automation import filedialog as FD  # noqa: E402
from easywinwork.automation import win32 as w  # noqa: E402
from easywinwork.automation.generic import GenericToolbox  # noqa: E402

u32 = ctypes.windll.user32
STYLES = ["new", "old"]


@pytest.fixture
def form(tmp_path):
    procs = []

    def start(style="new"):
        state = tmp_path / ("state_%s.json" % style)
        p = subprocess.Popen(M.file_command(state, style))
        procs.append(p)
        h = 0
        for _ in range(200):
            h = u32.FindWindowW(None, M.FILE_TITLE)
            if h and state.exists() and w.pid_of(h) == p.pid:
                break
            time.sleep(0.1)
        assert h and state.exists(), "모의 폼이 뜨지 않았다"
        time.sleep(0.3)
        g = GenericToolbox()
        g.defer_when_user_active = False
        g.attach(h)
        g.grant_until = time.time() + 600  # 클릭 시작 승인은 받은 것으로(이 시험의 관심사가 아니다)
        return g, state

    yield start
    for p in procs:
        if p.poll() is None:
            subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)


@pytest.fixture
def work(tmp_path):
    root = tmp_path / "work"
    (root / "out").mkdir(parents=True)
    return root


def ok(res):
    assert res.get("ok"), res
    return res


def refused(res, code):
    assert res.get("ok") is False and res["error"]["code"] == code, res
    return res["error"]


def state(path, cond=lambda s: True, seconds=6.0):
    end, st = time.time() + seconds, {}
    while time.time() < end:
        st = M.read_state(path)
        if st and cond(st):
            return st
        time.sleep(0.1)
    return st


def approved(g, name, args):
    """승인 없이 불러 needs_approval을 받고, 그 동작에 묶인 토큰으로 다시 부른다(실행층이 하는 것과 같다)."""
    err = refused(g.call(name, args), "needs_approval")
    tok = g.approvals.issue(err["action"])
    return err, g.call(name, {**args, "approval": tok})


def open_dialog(g, button):
    ok(g.call("win_click", {"target": button}))


def no_dialog_left(g):
    return not g._file_dialogs()


# ------------------------------------------------------------------ 저장(내보내기)
@pytest.mark.parametrize("style", STYLES)
def test_save_needs_approval_then_writes_a_new_file_into_exports(form, work, style):
    g, st = form(style)
    exports = work / "exports"
    open_dialog(g, "내보내기")
    args = {"action": "save", "name": "거래 목록", "save_dir": str(exports)}
    err, res = approved(g, "win_file_dialog", args)
    # 승인 문구에 프로그램 창 이름, 동작, 파일 이름이 보이고 토큰은 그 문구에 묶인다
    assert err["action"].startswith("win_file_dialog:") and M.FILE_TITLE in err["action"] and "저장" in err["action"], err
    assert "exports/거래 목록" in err["action"] and any("exports/거래 목록" in d for d in err["detail"]), err
    ok(res)
    assert res["file"] == "exports/거래 목록.csv" and res["verified"] is True and res["size"] > 0 and res["closed"], res
    assert (exports / "거래 목록.csv").read_text(encoding="utf-8").splitlines()[0] == "품명,수량"
    s = state(st, lambda s: s["exports"] == 1)
    assert Path(s["exported"]) == exports / "거래 목록.csv" and s["result"] == "save:OK", s
    assert str(work) not in json.dumps(res, ensure_ascii=False) and str(work).replace("\\", "\\\\") not in json.dumps(res)  # 전체 경로는 돌려주지 않는다


def test_save_without_approval_or_with_a_wrong_token_writes_nothing(form, work):
    g, st = form("new")
    exports = work / "exports"
    open_dialog(g, "내보내기")
    args = {"action": "save", "name": "보고서.csv", "save_dir": str(exports)}
    err = refused(g.call("win_file_dialog", args), "needs_approval")
    other = g.approvals.issue(err["action"].replace("보고서", "다른것"))  # 다른 파일 이름에 묶인 토큰은 쓰이지 않는다
    refused(g.call("win_file_dialog", {**args, "approval": other}), "needs_approval")
    refused(g.call("win_file_dialog", {**args, "approval": "지어낸토큰"}), "needs_approval")
    assert not list(exports.glob("*")) and g._file_dialogs(), "승인 없이 저장했다"
    assert state(st)["exports"] == 0
    ok(g.call("win_file_dialog", {"action": "cancel"}))


@pytest.mark.parametrize("style", STYLES)
def test_same_name_twice_gets_a_new_name_and_never_overwrites(form, work, style):
    g, st = form(style)
    exports = work / "exports"
    exports.mkdir(parents=True)
    (exports / "보고서.csv").write_text("원래 내용\n", encoding="utf-8")  # 확장자 없이 '보고서'라 해도 프로그램이 .csv를 붙이면 겹친다
    open_dialog(g, "내보내기")
    _, res = approved(g, "win_file_dialog", {"action": "save", "name": "보고서", "save_dir": str(exports)})
    assert ok(res)["file"] == "exports/보고서-2.csv" and res["verified"], res
    assert (exports / "보고서.csv").read_text(encoding="utf-8") == "원래 내용\n"
    open_dialog(g, "내보내기")
    _, res = approved(g, "win_file_dialog", {"action": "save", "name": "보고서", "save_dir": str(exports)})
    assert ok(res)["file"] == "exports/보고서-3.csv", res


def test_folder_letters_and_drive_marks_in_the_name_stay_inside_exports(form, work):
    g, st = form("new")
    exports = work / "exports"
    open_dialog(g, "내보내기")
    err, res = approved(g, "win_file_dialog", {"action": "save", "name": "..\\..\\C:밖\\evil.csv", "save_dir": str(exports)})
    ok(res)
    made = [f for f in work.rglob("*") if f.is_file()]
    assert len(made) == 1 and made[0].parent == exports and res["file"] == "exports/" + made[0].name, (made, res)
    assert not any(ch in made[0].name for ch in "\\/:") and not (work.parent / "evil.csv").exists(), made
    open_dialog(g, "내보내기")
    refused(g.call("win_file_dialog", {"action": "save", "name": "run.exe", "save_dir": str(exports)}), "blocked_type")
    ok(g.call("win_file_dialog", {"action": "cancel"}))


def test_overwrite_question_is_reported_not_answered(form, work, monkeypatch):
    """덮어쓰지 않는 이름을 골라도 그 사이 같은 이름이 생기면 프로그램이 묻는다: 누르지 않고 그 창을 알린다(경로는 지운다)."""
    g, st = form("old")
    exports = work / "exports"
    exports.mkdir(parents=True)
    (exports / "겹침.csv").write_text("원래 내용\n", encoding="utf-8")
    monkeypatch.setattr(FD, "unique_name", lambda folder, name: name)  # 번호 붙이기를 끈다(그 사이 파일이 생긴 것과 같다)
    open_dialog(g, "내보내기")
    _, res = approved(g, "win_file_dialog", {"action": "save", "name": "겹침.csv", "save_dir": str(exports)})
    refused(res, "popup_open")
    assert res["popup"]["buttons"] and str(work) not in json.dumps(res, ensure_ascii=False), res
    time.sleep(0.5)
    assert (exports / "겹침.csv").read_text(encoding="utf-8") == "원래 내용\n" and state(st)["exports"] == 0
    refused(g.call("win_file_dialog", {"action": "cancel"}), "popup_open")  # 물음 창이 떠 있는 동안은 아무것도 하지 않는다


# ------------------------------------------------------------------ 열기(가져오기)
@pytest.mark.parametrize("style", STYLES)
def test_open_puts_the_work_file_in_and_the_program_reads_it(form, work, style):
    g, st = form(style)
    src = work / "out" / "넣을 목록.csv"
    src.write_text("품명,수량\n원단C,3\n원단D,9\n", encoding="utf-8")
    open_dialog(g, "가져오기")
    err, res = approved(g, "win_file_dialog", {"action": "open", "file": "out/넣을 목록.csv", "path": str(src)})
    assert "열기" in err["action"] and "out/넣을 목록.csv" in err["action"] and M.FILE_TITLE in err["action"], err
    assert ok(res)["opened"] == "out/넣을 목록.csv" and res["closed"] and res["via"] == "message", res
    s = state(st, lambda s: s["imports"] == 1)
    assert Path(s["imported"]) == src and s["lines"] == 3, s
    assert str(work) not in json.dumps(res, ensure_ascii=False)


def test_open_refuses_missing_files_and_shortcuts_even_with_a_path(form, work):
    g, st = form("new")
    lnk = work / "바로가기.lnk"
    lnk.write_bytes(b"x")
    open_dialog(g, "가져오기")
    refused(g.call("win_file_dialog", {"action": "open", "file": "바로가기.lnk", "path": str(lnk)}), "bad_file")
    refused(g.call("win_file_dialog", {"action": "open", "file": "없음.csv", "path": str(work / "없음.csv")}), "bad_file")
    refused(g.call("win_file_dialog", {"action": "open", "file": "x"}), "unsupported")  # 경로는 실행층만 넣는다
    assert state(st)["imports"] == 0
    ok(g.call("win_file_dialog", {"action": "cancel"}))


# ------------------------------------------------------------------ 대화상자가 없을 때, 닫기
def test_no_dialog_and_cancel(form, work, monkeypatch):
    g, st = form("new")
    monkeypatch.setattr(FD, "DIALOG_WAIT", 0.3)
    refused(g.call("win_file_dialog", {"action": "save", "name": "a", "save_dir": str(work / "exports")}), "no_dialog")
    refused(g.call("win_file_dialog", {"action": "cancel"}), "no_dialog")
    refused(g.call("win_file_dialog", {"action": "지우기"}), "bad_args")
    open_dialog(g, "내보내기")
    res = ok(g.call("win_file_dialog", {"action": "cancel"}))  # 닫기는 묻지 않는다
    assert res["closed"] and no_dialog_left(g), res
    assert state(st, lambda s: s["result"])["result"] == "save:Cancel"


def test_the_dialog_is_not_treated_as_an_unexpected_window(form, work):
    """AI가 띄운 파일 대화상자를 이 도구로 다룬 뒤 다른 동작이 '예상하지 못한 창'으로 멈추지 않는다."""
    g, st = form("new")
    open_dialog(g, "가져오기")
    ok(g.call("win_file_dialog", {"action": "cancel"}))
    time.sleep(0.3)
    res = g.call("win_click", {"target": "가져오기"})
    assert res.get("ok"), res
    ok(g.call("win_file_dialog", {"action": "cancel"}))


# ------------------------------------------------------------------ 실행층: 경로는 AI가 아니라 실행층이 정한다
class _Client:
    def __init__(self):
        self.calls = []

    def call_tool(self, tool, /, **a):  # 실제 워커 연결처럼 도구 이름은 자리로만 받는다(인자 name과 겹치지 않게)
        self.calls.append((tool, a))
        return {"ok": True}

    def request(self, method, **p):
        return {}


class _IO:
    def event(self, ev):
        pass

    def ask(self, q, options):
        return options[0] if options else ""

    def approve(self, title, lines, reject="action"):
        return True, ""


class _Store:
    def __init__(self, root: Path):
        self.root = root

    def get(self, no):
        class Item:
            path = self.root / "att1.csv"
        return Item() if no == 1 else None


def _exec(root):
    from easywinwork.agent.session import AgentSession
    from easywinwork.agent.toolexec import Target, ToolExecutor

    c = _Client()
    t = Target("거래 — mock", c, "일반 창", generic=True, access="write")
    ex = ToolExecutor([t], _IO(), catalogs=AgentSession.catalogs())
    ex.store = _Store(root)
    return ex, c


def test_executor_sets_the_open_path_inside_the_work_folder_only(work, tmp_path):
    (work / "att1.csv").write_text("a\n", encoding="utf-8")
    (work / "out" / "rows.csv").write_text("b\n", encoding="utf-8")
    (work / "바로가기.lnk").write_bytes(b"x")
    (tmp_path / "밖.csv").write_text("z\n", encoding="utf-8")
    ex, c = _exec(work)
    for f, rel in (("att1", "att1.csv"), ("out/rows.csv", "out/rows.csv"), (1, "att1.csv")):
        out = ex.run("win_file_dialog", {"action": "open", "file": f, "path": "C:/Windows/win.ini", "save_dir": "C:/Users/Public"})
        assert not out.is_error, out.text
        name, a = c.calls[-1]
        assert name == "win_file_dialog" and a["path"] == str((work / rel).resolve()) and a["file"] == rel and "save_dir" not in a, a
    for bad in ("../밖.csv", str(tmp_path / "밖.csv"), "C:/Windows/win.ini", "없음.csv", "", "out", "바로가기.lnk", ["att1", "out/rows.csv"]):
        n = len(c.calls)
        out = ex.run("win_file_dialog", {"action": "open", "file": bad})
        assert out.is_error and "bad_file" in out.text and len(c.calls) == n, (bad, out.text)
    ex.store = None
    n = len(c.calls)
    assert ex.run("win_file_dialog", {"action": "open", "file": "att1"}).is_error and len(c.calls) == n


def test_executor_sets_the_save_folder_itself(work):
    ex, c = _exec(work)
    ex.run("win_file_dialog", {"action": "save", "name": "보고서", "save_dir": "C:/Users/Public", "path": "C:/x.csv"})
    name, a = c.calls[-1]
    assert a["save_dir"] == str(work.resolve() / "exports") and "path" not in a and a["name"] == "보고서", a
    ex.run("win_file_dialog", {"action": "cancel", "save_dir": "C:/Users/Public", "path": "C:/x.csv"})
    assert "save_dir" not in c.calls[-1][1] and "path" not in c.calls[-1][1]
    ex.store = None
    ex.run("win_file_dialog", {"action": "save", "name": "보고서", "save_dir": "C:/Users/Public"})
    assert "save_dir" not in c.calls[-1][1]


def test_auto_mode_always_asks_for_file_dialogs_after_outside_content():
    from easywinwork.agent import automode as AM

    for act in ("win_file_dialog:'거래' 창에서 파일 저장(exports/a.csv)", "win_file_dialog:'거래' 창에서 파일 열기(out/a.csv)"):
        assert AM.always_ask(act, False, True, act.split(":")[-1]) == "외부 내용을 읽은 뒤의 전송·게시"
        assert AM.always_ask(act, False, False, act.split(":")[-1]) == ""  # 외부 내용을 읽기 전에는 판단 AI가 본다(승인 자체는 늘 필요)
        assert not AM.auto_pass(act)


def test_tool_is_listed_with_a_label_and_is_not_read_only():
    from easywinwork.agent.toolexec import READ_ONLY
    from easywinwork.app.controller import TOOL_LABEL
    from easywinwork.automation.generic import ACT_TOOLS, READ_ONLY as G_READ_ONLY, TOOL_NAMES

    assert "win_file_dialog" in TOOL_NAMES and "win_file_dialog" in TOOL_LABEL
    assert "win_file_dialog" not in READ_ONLY and "win_file_dialog" not in G_READ_ONLY and "win_file_dialog" not in ACT_TOOLS


def test_dialog_parts_ignore_message_boxes(form):
    """알림·물음 창(#32770이지만 파일 이름 칸이 없음)은 파일 대화상자로 보지 않는다."""
    g, st = form("new")
    assert FD.dialog_parts(g.frame) is None
    open_dialog(g, "내보내기")
    found = []
    for _ in range(30):
        found = g._file_dialogs()
        if found:
            break
        time.sleep(0.1)
    assert len(found) == 1
    dlg, edit, okb, cancel = found[0]
    assert w.class_name(dlg) == "#32770" and w.class_name(edit) == "Edit" and w.GetDlgCtrlID(okb) == 1 and cancel
    ok(g.call("win_file_dialog", {"action": "cancel"}))


class _Live:
    """실행층 → 실제 도구 상자(모의 폼): 승인 토큰은 도구 상자가 낸다(워커의 issue_approval과 같다)."""

    def __init__(self, g):
        self.g = g

    def call_tool(self, tool, /, **a):
        return self.g.call(tool, a)

    def request(self, method, **p):
        assert method == "issue_approval"
        return {"token": self.g.approvals.issue(p["action"])}


class _CardIO(_IO):
    def __init__(self, answer=True):
        self.cards, self.answer = [], answer

    def approve(self, title, lines, reject="action"):
        self.cards.append((title, list(lines)))
        return self.answer, ""


@pytest.mark.parametrize("answer", [True, False])
def test_executor_asks_every_time_and_the_card_names_window_action_and_file(form, work, answer):
    from easywinwork.agent.session import AgentSession
    from easywinwork.agent.toolexec import Target, ToolExecutor

    g, st = form("new")
    io = _CardIO(answer)
    ex = ToolExecutor([Target("거래 — mock", _Live(g), "일반 창", generic=True, access="write")], io, catalogs=AgentSession.catalogs())
    ex.store = _Store(work)
    for n in (1, 2):
        open_dialog(g, "내보내기")
        out = ex.run("win_file_dialog", {"action": "save", "name": "목록", "save_dir": "C:/Users/Public"})
        res = json.loads(out.text)
        assert len(io.cards) == n, io.cards  # 두 번째도 다시 묻는다(승인은 한 번 쓰고 끝)
        title, lines = io.cards[-1]
        assert "저장" in title and M.FILE_TITLE in title and any("파일: exports/목록" in x for x in lines), io.cards
        if answer:
            assert res["ok"] and res["file"] == ("exports/목록.csv" if n == 1 else "exports/목록-2.csv") and res["user_approved"], res
        else:
            assert res["error"]["code"] == "user_declined", res
            assert not (work / "exports").exists() or not list((work / "exports").glob("*"))  # 거절하면 아무것도 쓰지 않는다
            ok(g.call("win_file_dialog", {"action": "cancel"}))
    assert not (Path("C:/Users/Public") / "목록.csv").exists()

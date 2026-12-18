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
from conftest import fake_real_input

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
    # 승인 문구에 대화상자(제목·핸들), 동작, 파일 이름이 보이고 토큰은 그 문구에 묶인다. 프로그램 창 이름은 카드 줄에
    assert err["action"].startswith("win_file_dialog:'내보내기' 대화상자(#") and "저장" in err["action"], err
    assert any(M.FILE_TITLE in d for d in err["detail"]) and any(d == "확인 단추: 저장" for d in err["detail"]), err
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
    assert str(work) not in w.get_text(g._file_dialogs()[0][1])  # 남은 대화상자의 이름 칸에 전체 경로를 두지 않는다(검토 5)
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
    assert "열기" in err["action"] and "out/넣을 목록.csv" in err["action"] and "'가져오기' 대화상자(#" in err["action"], err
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
        assert "저장" in title and "'내보내기' 대화상자" in title and any("파일: exports/목록" in x for x in lines), io.cards
        assert any(M.FILE_TITLE in x for x in lines), io.cards
        if answer:
            assert res["ok"] and res["file"] == ("exports/목록.csv" if n == 1 else "exports/목록-2.csv") and res["user_approved"], res
        else:
            assert res["error"]["code"] == "user_declined", res
            assert not (work / "exports").exists() or not list((work / "exports").glob("*"))  # 거절하면 아무것도 쓰지 않는다
            ok(g.call("win_file_dialog", {"action": "cancel"}))
    assert not (Path("C:/Users/Public") / "목록.csv").exists()


# ------------------------------------------------------------------ 검토 반영(03b): 일반 도구로 확정하는 길, 종류 맞추기, 막는 이름, 경로 새는 곳
def into_dialog(g, titles=("가져오기", "내보내기", "스크립트 내보내기")):
    """AI처럼 win_windows로 대화상자 번호를 보고 그 창으로 옮긴다."""
    d = None
    for _ in range(40):
        d = next((x for x in ok(g.call("win_windows"))["windows"] if x["title"] in titles), None)
        if d:
            break
        time.sleep(0.1)
    assert d, "대화상자가 창 목록에 없다"
    ok(g.call("win_use_window", {"n": d["n"]}))
    time.sleep(0.3)


def find_n(g, query, pred):
    items = ok(g.call("win_find", {"query": query}))["items"]
    hit = next((i for i in items if pred(i)), None)
    assert hit, items
    return hit["n"]


def name_box(g):
    """파일 이름 칸: 입력칸이 따로 잡히면 그것, 아니면 글을 치는 콤보(옛 방식은 바깥 ComboBoxEx32 다음에 잡힌다)."""
    items = ok(g.call("win_find", {"query": "파일 이름"}))["items"]
    edits = [i for i in items if i["kind"] == "edit"] or [i for i in items if i["kind"] == "combo"][-1:]
    assert edits, items
    return edits[0]["n"]


def ok_button(g, word):
    return find_n(g, word, lambda i: i["kind"] in ("button", "splitbutton") and str(i.get("name") or "").startswith(word + "("))


def shown(p):
    return str(p).replace(":", "：")  # 동작 글에서 쌍점은 비슷한 글자로 바뀐다


def typed_path(g, p):
    """이름 칸에 경로를 넣는 것 자체는 묻지 않는다."""
    ok(g.call("win_type", {"control": name_box(g), "text": str(p)}))
    edit = g._file_dialogs()[0][1]
    assert w.get_text(edit) == str(p), w.get_text(edit)


@pytest.mark.parametrize("style", STYLES)
def test_general_click_on_the_ok_button_asks_every_time_and_shows_the_typed_path(form, work, tmp_path, style):
    """검토 1: win_file_dialog가 아닌 일반 도구로 작업 폴더 밖 파일을 열게 하는 길은 막지 않고 매번 묻는다(카드에 이름 칸의 글 전체)."""
    g, st = form(style)
    outside = tmp_path / "밖의 파일.csv"
    outside.write_text("a\nb\n", encoding="utf-8")
    open_dialog(g, "가져오기")
    into_dialog(g)
    typed_path(g, outside)
    btn = ok_button(g, "열기")
    err = refused(g.call("win_click", {"control": btn}), "needs_approval")
    assert err["action"].startswith("win_file_confirm:'가져오기' 대화상자(#") and shown(outside) in err["action"], err
    assert "파일 이름 칸: %s" % outside in err["detail"] and any(d.startswith("누르는 단추: 열기") for d in err["detail"]), err
    assert "win_file_dialog" in err["how"]
    time.sleep(0.4)
    assert state(st)["imports"] == 0 and g._file_dialogs(), "승인 없이 눌렀다"
    res = ok(g.call("win_click", {"control": btn, "approval": g.approvals.issue(err["action"])}))
    assert "win_file_dialog" in res.get("how", ""), res
    s = state(st, lambda s: s["imports"] == 1)
    assert Path(s["imported"]) == outside and s["lines"] == 2, s


def test_confirm_token_is_bound_to_the_name_box_text(form, work, tmp_path):
    """승인 뒤(카드가 떠 있는 동안) 이름 칸의 글이 바뀌면 그 토큰으로는 누르지 않고 바뀐 글로 다시 묻는다."""
    g, st = form("old")
    a, b = tmp_path / "a.csv", tmp_path / "b.csv"
    for p in (a, b):
        p.write_text("x\n", encoding="utf-8")
    open_dialog(g, "가져오기")
    into_dialog(g)
    typed_path(g, a)
    btn = ok_button(g, "열기")
    err = refused(g.call("win_click", {"control": btn}), "needs_approval")
    tok = g.approvals.issue(err["action"])
    w.set_text(g._file_dialogs()[0][1], str(b))
    err2 = refused(g.call("win_click", {"control": btn, "approval": tok}), "needs_approval")
    assert shown(b) in err2["action"] and err2["action"] != err["action"], err2
    time.sleep(0.4)
    assert state(st)["imports"] == 0 and g._file_dialogs()
    ok(g.call("win_file_dialog", {"action": "cancel"}))


@pytest.mark.parametrize("style", STYLES)
def test_enter_and_shortcut_keys_in_a_file_dialog_confirm_too(form, work, tmp_path, style, monkeypatch):
    g, st = form(style)
    outside = tmp_path / "밖.csv"
    outside.write_text("a\n", encoding="utf-8")
    open_dialog(g, "가져오기")
    into_dialog(g)
    typed_path(g, outside)
    box = name_box(g)
    refused(g.call("win_type", {"control": box, "text": "x\n"}), "bad_args")  # 줄바꿈(Enter)을 글로 넣어 확정하지 않는다
    refused(g.call("win_key", {"key": "alt+o", "control": box}), "needs_foreground")  # Alt 조합은 실제 입력이 필요: 설정이 꺼져 있으면 승인 전에 거절
    fake_real_input(g, monkeypatch)  # 실제 키는 보내지 않는다
    err = refused(g.call("win_key", {"key": "alt+o", "control": box}), "needs_approval")
    assert err["action"].startswith("win_file_confirm:") and shown(outside) in err["action"], err
    err = refused(g.call("win_key", {"key": "enter", "control": box}), "needs_approval")
    assert err["action"].startswith("win_file_confirm:") and shown(outside) in err["action"], err
    time.sleep(0.4)
    assert state(st)["imports"] == 0
    ok(g.call("win_key", {"key": "enter", "control": box, "approval": g.approvals.issue(err["action"])}))
    s = state(st, lambda s: s["imports"] == 1)
    assert Path(s["imported"]) == outside, s


def test_uia_click_on_the_ok_button_is_a_confirm(form, work, tmp_path):
    g, st = form("new")
    outside = tmp_path / "밖.csv"
    outside.write_text("a\n", encoding="utf-8")
    open_dialog(g, "가져오기")
    into_dialog(g)
    typed_path(g, outside)
    els = ok(g.call("win_uia_tree", {"query": "열기"}))["elements"]
    n = next(e["n"] for e in els if e["name"].startswith("열기("))
    err = refused(g.call("win_uia_do", {"element": n, "action": "click", "label": "열기"}), "needs_approval")
    assert err["action"].startswith("win_file_confirm:") and shown(outside) in err["action"], err
    time.sleep(0.4)
    assert state(st)["imports"] == 0
    ok(g.call("win_file_dialog", {"action": "cancel"}))


@pytest.mark.parametrize("word,button", [("가져오기", "열기"), ("내보내기", "저장")])
def test_win_do_stops_at_the_confirm_step_even_with_the_list_approved(form, work, tmp_path, word, button):
    """동작 목록 안에서도 같은 규칙: 확정 단계는 목록 승인으로 넘어가지 않고 그 단계에서 멈춘다(카드에 경로가 보여야 하므로)."""
    g, st = form("old")
    target = tmp_path / "목록 밖.csv"
    target.write_text("a\n", encoding="utf-8") if word == "가져오기" else None
    open_dialog(g, word)
    into_dialog(g)
    steps = [{"do": "type", "control": name_box(g), "text": str(target)}, {"do": "click", "control": ok_button(g, button)}]
    res = g.call("win_do", {"steps": steps})
    if not res.get("ok") and res["error"]["code"] == "needs_approval":  # 위험 단어 단추('저장')가 든 목록은 목록 승인부터
        res = g.call("win_do", {"steps": steps, "approval": g.approvals.issue(res["error"]["action"])})
    e = refused(res, "step_needs_approval")
    assert res["done"] == 1 and e["step"] == 2 and e["step_action"].startswith("win_file_confirm:"), res
    time.sleep(0.4)
    s = state(st)
    assert s["imports"] == 0 and s["exports"] == 0 and g._file_dialogs(), s
    ok(g.call("win_file_dialog", {"action": "cancel"}))


@pytest.mark.parametrize("style", STYLES)
def test_open_in_a_save_dialog_and_save_in_an_open_dialog_are_refused(form, work, style):
    """검토 2: 대화상자 종류(확인 단추 글·새 방식 저장의 구조)와 action이 다르면 아무것도 넣지 않는다."""
    g, st = form(style)
    src = work / "out" / "x.csv"
    src.write_text("a\n", encoding="utf-8")
    open_dialog(g, "내보내기")
    e = refused(g.call("win_file_dialog", {"action": "open", "file": "out/x.csv", "path": str(src)}), "wrong_dialog")
    assert e["button"] == "저장", e
    assert str(src) not in w.get_text(g._file_dialogs()[0][1])
    ok(g.call("win_file_dialog", {"action": "cancel"}))
    open_dialog(g, "가져오기")
    e = refused(g.call("win_file_dialog", {"action": "save", "name": "a", "save_dir": str(work / "exports")}), "wrong_dialog")
    assert e["button"] == "열기", e
    ok(g.call("win_file_dialog", {"action": "cancel"}))
    time.sleep(0.3)
    assert state(st)["imports"] == 0 and state(st)["exports"] == 0 and not (work / "exports").exists()


def test_unknown_dialog_kind_shows_the_button_and_never_opens(form, work, monkeypatch):
    g, st = form("old")
    src = work / "out" / "x.csv"
    src.write_text("a\n", encoding="utf-8")
    monkeypatch.setattr(FD, "button_text", lambda ok: "확인")
    open_dialog(g, "가져오기")
    refused(g.call("win_file_dialog", {"action": "open", "file": "out/x.csv", "path": str(src)}), "wrong_dialog")
    err = refused(g.call("win_file_dialog", {"action": "save", "name": "a", "save_dir": str(work / "exports")}), "needs_approval")
    assert "확인 단추: 확인" in err["detail"], err  # 알 수 없으면 단추 글을 그대로 보이고 사용자가 본다
    ok(g.call("win_file_dialog", {"action": "cancel"}))


def test_a_token_does_not_work_on_another_dialog(form, work):
    """검토 3: 승인은 그 대화상자(핸들·제목)에 묶인다. 카드가 떠 있는 동안 대화상자가 바뀌면 다시 묻는다."""
    g, st = form("new")
    exports = work / "exports"
    args = {"action": "save", "name": "보고서", "save_dir": str(exports)}
    open_dialog(g, "내보내기")
    err = refused(g.call("win_file_dialog", args), "needs_approval")
    tok = g.approvals.issue(err["action"])
    ok(g.call("win_file_dialog", {"action": "cancel"}))
    open_dialog(g, "내보내기")
    err2 = refused(g.call("win_file_dialog", {**args, "approval": tok}), "needs_approval")
    assert err2["action"] != err["action"] and "#" in err2["action"], (err, err2)
    assert not exports.exists() or not list(exports.glob("*"))
    ok(g.call("win_file_dialog", {"action": "cancel"}))


@pytest.mark.parametrize("style", STYLES)
def test_a_blocked_extension_added_by_the_program_is_renamed_and_reported(form, work, style):
    """검토 4: 프로그램이 막는 종류(.bat)를 붙여 저장했으면 verified로 돌려주지 않고 이름 뒤에 .blocked를 붙인다(지우지 않음)."""
    g, st = form(style)
    exports = work / "exports"
    open_dialog(g, "스크립트 내보내기")
    _, res = approved(g, "win_file_dialog", {"action": "save", "name": "run", "save_dir": str(exports)})
    refused(res, "blocked_type")
    assert res["file"] == "exports/run.bat.blocked" and res["verified"] is False, res
    assert (exports / "run.bat.blocked").is_file() and not (exports / "run.bat").exists()


def test_short_names_and_more_blocked_types_are_refused(form, work):
    """검토 7·8: '~숫자' 짧은 이름 꼴은 받지 않고, 바로 가기로 다뤄지는 종류(.pif 등)도 막는다. 매크로 문서는 막지 않는다."""
    from easywinwork.automation.filenames import BLOCKED_EXT, blocked

    for ext in (".pif", ".appref-ms", ".website", ".url", ".vbe", ".wsh", ".cpl", ".scf", ".msc", ".jar", ".chm"):
        assert ext in BLOCKED_EXT and blocked("a" + ext), ext
    assert not blocked("표.xlsm") and not blocked("글.docm")
    g, st = form("new")
    exports = work / "exports"
    open_dialog(g, "내보내기")
    for bad in ("LONGFI~1.CSV", "보고~2"):
        refused(g.call("win_file_dialog", {"action": "save", "name": bad, "save_dir": str(exports)}), "bad_args")
    refused(g.call("win_file_dialog", {"action": "save", "name": "a.pif", "save_dir": str(exports)}), "blocked_type")
    refused(g.call("win_file_dialog", {"action": "save", "name": "a", "save_dir": str(work / "다른곳")}), "unsupported")
    err = refused(g.call("win_file_dialog", {"action": "save", "name": "%TEMP%", "save_dir": str(exports)}), "needs_approval")
    assert "%" not in err["action"], err  # 새 방식 대화상자가 환경 변수로 펼치지 않게
    ok(g.call("win_file_dialog", {"action": "cancel"}))


def test_after_a_failure_the_name_box_holds_no_path(form, work, monkeypatch):
    """검토 5: 확인을 누르지 못하고 대화상자가 남으면 이름 칸을 넣기 전의 글로 되돌린다(전체 경로가 win_find·win_read로 읽히지 않게)."""
    g, st = form("new")
    open_dialog(g, "내보내기")
    for _ in range(30):
        if g._file_dialogs():
            break
        time.sleep(0.1)
    time.sleep(FD.SETTLE)
    edit = g._file_dialogs()[0][1]
    orig = w.get_text(edit)

    def changed(self, *a):
        raise FD._Changed()

    monkeypatch.setattr(FD.FileDialogMixin, "_confirm", changed)
    _, res = approved(g, "win_file_dialog", {"action": "save", "name": "남김", "save_dir": str(work / "exports")})
    refused(res, "input_failed")
    assert w.get_text(edit) == orig and str(work) not in w.get_text(edit), w.get_text(edit)
    monkeypatch.undo()
    ok(g.call("win_file_dialog", {"action": "cancel"}))


def test_late_program_windows_do_not_show_full_paths(form, work):
    """검토 5 ②: 알림 창 내용(popup)에 파일 대화상자에 넣었던 전체 경로가 있으면 작업 폴더 기준 이름으로 바꿔 싣는다."""
    g, st = form("new")
    g._remember_paths([(str(work / "exports" / "a.csv"), "exports/a.csv"), (str(work / "exports"), "exports"), (str(work), "작업 폴더")])
    d = g._scrub({"title": "완료", "text": "%s 저장 완료\n%s" % (str(work / "exports" / "a.csv").upper(), work), "buttons": ["확인"]})
    assert d["text"] == "exports/a.csv 저장 완료\n작업 폴더" and str(work) not in json.dumps(d, ensure_ascii=False), d


def test_another_unexpected_window_stops_the_file_dialog_tool(form, work):
    """검토 6: 파일 대화상자 말고 아직 알리지 않은 창(주인 창 쪽의 경고 등)이 떠 있으면 다른 동작 도구처럼 멈춘다."""
    g, st = form("new")
    exports = work / "exports"
    ok(g.call("win_click", {"target": "경고 후 내보내기"}))
    for _ in range(50):
        if u32.FindWindowW(None, "세션 경고 - 모의"):
            break
        time.sleep(0.1)
    time.sleep(0.3)
    args = {"action": "save", "name": "a", "save_dir": str(exports)}
    e = refused(g.call("win_file_dialog", args), "popup_open")
    assert e["popup"]["title"] == "세션 경고 - 모의", e
    refused(g.call("win_file_dialog", args), "needs_approval")  # 알린 뒤에는 같은 동작을 다시 부르면 진행한다(승인 묻기)
    assert not exports.exists()
    ok(g.call("win_file_dialog", {"action": "cancel"}))


def test_cancel_needs_the_session_grant(form, work):
    """검토 9: 닫기도 조작이다(사용자가 쓰던 대화상자일 수 있음). 조작 시작 승인(10분)이 없으면 묻는다."""
    g, st = form("new")
    open_dialog(g, "내보내기")
    g.grant_until = 0
    err = refused(g.call("win_file_dialog", {"action": "cancel"}), "needs_approval")
    assert err["action"].startswith("win_session:") and g._file_dialogs(), err
    g.grant_until = time.time() + 600
    ok(g.call("win_file_dialog", {"action": "cancel"}))


def test_wait_file_reports_a_file_still_being_written(tmp_path, monkeypatch):
    """검토 10·11: 크기가 멈추지 않으면 verified로 알리지 않고, 파일이 사라져도 경로가 든 오류로 끝나지 않는다."""
    monkeypatch.setattr(FD, "FILE_WAIT", 1.0)
    f = tmp_path / "big.csv"
    f.write_text("a", encoding="utf-8")

    class _Grow(FD.FileDialogMixin):
        pass

    import threading

    stop = threading.Event()

    def grow():
        while not stop.is_set():
            with f.open("a", encoding="utf-8") as fh:
                fh.write("b" * 100)
            time.sleep(0.05)

    t = threading.Thread(target=grow)
    t.start()
    try:
        got = _Grow()._wait_file(tmp_path, "big", {})
    finally:
        stop.set()
        t.join()
    assert got is not None and got[0] == "big.csv" and got[2] is False, got
    f.unlink()
    assert _Grow()._wait_file(tmp_path, "big", {}) is None


def test_auto_mode_always_asks_for_a_general_confirm():
    from easywinwork.agent import automode as AM

    act = "win_file_confirm:'가져오기' 대화상자(#1A2B)에서 '열기' — 파일 이름 칸 «C：\\x.csv»"
    for ext in (False, True):
        assert AM.always_ask(act, False, ext, act.split(":")[-1]) == "일반 도구로 파일 열기·저장 확정"


@pytest.mark.parametrize("answer", [True, False])
def test_executor_card_for_a_general_confirm_shows_the_path_even_in_auto_mode(form, work, tmp_path, answer):
    from easywinwork.agent.session import AgentSession
    from easywinwork.agent.toolexec import Target, ToolExecutor

    g, st = form("old")
    outside = tmp_path / "밖.csv"
    outside.write_text("a\n", encoding="utf-8")
    open_dialog(g, "가져오기")
    into_dialog(g)
    typed_path(g, outside)
    btn = ok_button(g, "열기")
    io = _CardIO(answer)
    ex = ToolExecutor([Target("거래 — mock", _Live(g), "일반 창", generic=True, access="write")], io, catalogs=AgentSession.catalogs())
    ex.approval_level = "auto"  # 자동 모드에서도 판단 AI 없이 묻는다
    out = json.loads(ex.run("win_click", {"control": btn}).text)
    assert len(io.cards) == 1, io.cards
    title, lines = io.cards[0]
    assert "열거나 저장" in title and "파일 이름 칸: %s" % outside in lines and any("늘 묻는" in x for x in lines), io.cards
    if answer:
        assert out["ok"] and state(st, lambda s: s["imports"] == 1)["imports"] == 1, out
    else:
        assert out["error"]["code"] == "user_declined", out
        time.sleep(0.3)
        assert state(st)["imports"] == 0
        ok(g.call("win_file_dialog", {"action": "cancel"}))

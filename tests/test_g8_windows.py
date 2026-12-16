"""G8 창 인식과 대화별 창: 고르기 규칙(is_pickable·숨은 창), 창 다시 찾기 규칙, 알림 문구, 기록 저장, 다시 붙이기의 안전 규칙.

실제 창을 만들거나 건드리지 않는다: 창 정보는 가짜 표로, 워커는 가짜 연결로 바꿔 끼운다.
화면 제어기(ChatController) 시험은 이 파일을 별도 프로세스로 다시 실행한다(python tests/test_g8_windows.py <이름>, 화면 없음).
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from easywinwork.agent import winmemo as WM
from easywinwork.agent.history import HistoryStore
from easywinwork.agent.session import AgentSession
from easywinwork.agent.settings import Settings
from easywinwork.agent.toolexec import Target
from easywinwork.winpick import wininfo as wi


# ---------------------------------------------------------------- 고르기 규칙
class W:
    def __init__(self, title="창", visible=True, rect=(0, 0, 800, 600), owner=0, ex=0, cls="Cls", cloaked=False, iconic=False, pid=10):
        self.title, self.visible, self.rect, self.owner, self.ex = title, visible, rect, owner, ex
        self.cls, self.cloaked, self.iconic, self.pid = cls, cloaked, iconic, pid


@pytest.fixture()
def table(monkeypatch):
    """가짜 창 표: 창 번호 → W. wininfo가 Windows에 묻는 함수들을 이 표를 읽도록 바꾼다."""
    t: dict[int, W] = {}
    monkeypatch.setattr(wi, "IsWindowVisible", lambda h: h in t and t[h].visible)
    monkeypatch.setattr(wi, "is_cloaked", lambda h: t[h].cloaked)
    monkeypatch.setattr(wi, "class_of", lambda h: t[h].cls)
    monkeypatch.setattr(wi, "GetWindowLongW", lambda h, i: t[h].ex)
    monkeypatch.setattr(wi, "GetWindow", lambda h, cmd: t[h].owner)
    monkeypatch.setattr(wi, "text_of", lambda h: t[h].title)
    monkeypatch.setattr(wi, "window_rect", lambda h: t[h].rect)
    monkeypatch.setattr(wi, "IsIconic", lambda h: t[h].iconic)
    monkeypatch.setattr(wi, "pid_of", lambda h: t[h].pid)
    monkeypatch.setattr(wi, "window_info", lambda h, count_children=False: wi.WinInfo(hwnd=h, title=t[h].title, cls=t[h].cls, pid=t[h].pid))
    monkeypatch.setattr(wi, "EnumWindows", lambda proc, _: all(proc(h, 0) for h in list(t)))
    return t


def test_main_window_with_visible_zero_size_owner_is_pickable(table):
    # 주인 창에 보임 표시는 있지만 크기가 0(Delphi의 TApplication 등): 본 창이 목록에 나와야 한다(G8에서 고친 것)
    table[1] = W(title="", rect=(500, 400, 500, 400))
    table[2] = W(title="업무 프로그램", owner=1)
    assert wi.is_pickable(2) and not wi.is_pickable(1)
    # 주인 창이 숨어 있는 경우(VB6의 ThunderRT6Main)는 전과 같이 나온다
    table[3] = W(title="", visible=False)
    table[4] = W(title="시험관리", owner=3)
    assert wi.is_pickable(4)


def test_dialog_of_a_real_window_is_still_not_pickable(table):
    table[1] = W(title="본 창")
    table[2] = W(title="찾기", owner=1)
    assert wi.is_pickable(1) and not wi.is_pickable(2)
    # 주인이 최소화돼 있어도 사람이 아는 창이다(크기가 없어도 대화상자는 대화상자)
    table[1].iconic, table[1].rect = True, (-32000, -32000, -32000, -32000)
    assert not wi.is_pickable(2)
    # 작업 표시줄에 따로 나오게 한 창(WS_EX_APPWINDOW)은 주인이 있어도 나온다
    table[2].ex = wi.WS_EX_APPWINDOW
    assert wi.is_pickable(2)


def test_other_pick_rules_are_unchanged(table):
    table[1] = W(title="도구 창", ex=wi.WS_EX_TOOLWINDOW)
    table[2] = W(title="")
    table[3] = W(title="숨은 창", visible=False)
    table[4] = W(title="다른 데스크톱", cloaked=True)
    table[5] = W(title="바탕 화면", cls="Progman")
    table[6] = W(title="크기 없음", rect=(0, 0, 0, 0))
    table[7] = W(title="최소화", rect=(0, 0, 0, 0), iconic=True)
    assert [h for h in table if wi.is_pickable(h)] == [7]


def test_show_hidden_adds_only_recognizable_filtered_windows(table):
    table[1] = W(title="본 창")
    table[2] = W(title="찾기", owner=1)  # 대화상자
    table[3] = W(title="도구 창", ex=wi.WS_EX_TOOLWINDOW)
    table[4] = W(title="다른 데스크톱", cloaked=True)
    table[5] = W(title="", rect=(0, 0, 400, 300))  # 제목은 없지만 큰 창
    table[6] = W(title="", rect=(0, 0, 60, 20))  # 제목 없는 작은 창
    table[7] = W(title="속으로만 쓰는 창", visible=False)
    table[8] = W(title="바탕 화면", cls="Progman")
    table[9] = W(title="크기 없음", rect=(0, 0, 0, 0))
    assert [i.hwnd for i in wi.list_windows(exclude_pids=set())] == [1]  # 평소 목록의 규칙은 그대로
    got = wi.list_windows(exclude_pids=set(), include_hidden=True)
    assert [(i.hwnd, i.filtered) for i in got] == [(1, False), (2, True), (3, True), (4, True), (5, True)]


# ---------------------------------------------------------------- 창 다시 찾기 규칙
def win(hwnd, title, exe="note.exe", cls="Notepad", pid=0):
    return SimpleNamespace(hwnd=hwnd, title=title, exe_name=exe, cls=cls, pid=pid)


def spec(**kw):
    base = {"kind": "generic", "name": "문서 — note", "access": "write", "exe": "note.exe", "cls": "Notepad", "title": "문서 - 메모",
            "app": "", "hwnd": 100, "pid": 7}
    return dict(base, **kw)


def test_make_spec_keeps_only_refindable_facts():
    t = Target("접수 — fiti", None, "설명", generic=True, access="read", hwnd=321, title="접수", program="fiti")
    s = WM.make_spec(t, win(321, "시험관리  -  접수", exe="Fiti.EXE", cls="ThunderRT6FormDC", pid=55))
    assert s == {"kind": "generic", "name": "접수 — fiti", "access": "read", "exe": "fiti.exe", "cls": "ThunderRT6FormDC",
                 "title": "시험관리 - 접수", "app": "", "hwnd": 321, "pid": 55}
    mapped = Target("mockapp", None, "", access="write", hwnd=5, title="시험관리시스템", program="mockapp")
    assert WM.make_spec(mapped, win(5, "시험관리시스템", exe="python.exe", cls="X"))["app"] == "mockapp"
    web = Target("웹 브라우저", None, "", generic=True, web=True, title="전용 웹 브라우저")
    assert WM.make_spec(web)["kind"] == WM.WEB_BROWSER
    assert WM.make_spec(Target("mock", None, "시험")) is None  # 창 번호도 없고 웹 브라우저도 아니면 기록하지 않는다


def test_resolve_same_window_then_exactly_one_candidate():
    s = spec()
    # 적어 둔 바로 그 창(창 번호·프로세스 번호·프로그램·클래스 같음): 제목이 바뀌었어도 그 창이다
    assert WM.resolve(s, [win(100, "다른 제목", pid=7)])[0] == "same"
    # 창 번호가 다른 프로그램 것으로 다시 쓰였으면 같은 창이 아니다
    assert WM.resolve(s, [win(100, "문서 - 메모", exe="calc.exe", pid=7)])[0] == "missing"
    assert WM.resolve(s, [win(100, "남의 창", pid=8)])[0] == "missing"
    # 프로그램을 다시 켜서 창 번호가 바뀜: 프로그램·클래스·제목이 같은 창이 정확히 하나일 때만 찾은 것
    st, w, n = WM.resolve(s, [win(200, "문서 - 메모", exe="NOTE.EXE"), win(201, "다른 문서 - 메모"), win(202, "문서 - 메모", cls="Other")])
    assert (st, w.hwnd, n) == ("found", 200, 1)
    # 여럿이면 고르지 않는다(추측 금지)
    st, w, n = WM.resolve(s, [win(200, "문서 - 메모"), win(201, "문서 - 메모")])
    assert (st, w, n) == ("ambiguous", None, 2)
    # 제목이 다른 창 하나만 있다고 해서 붙이지 않는다(다른 문서일 수 있다)
    assert WM.resolve(s, [win(200, "다른 문서 - 메모")])[0] == "missing"
    # 프로그램 이름을 모르거나 제목이 없던 창은 이름으로 찾지 않는다
    assert WM.resolve(spec(exe=""), [win(200, "문서 - 메모")])[0] == "missing"
    assert WM.resolve(spec(title="", hwnd=0), [win(200, "")])[0] == "missing"
    # 평소 목록에 없는 창(extra)은 '바로 그 창'인지 볼 때만 쓴다
    assert WM.resolve(s, [], extra=[win(100, "문서 - 메모", pid=7)])[0] == "same"
    assert WM.resolve(spec(hwnd=0), [], extra=[win(300, "문서 - 메모")])[0] == "missing"


def test_resolve_mapped_app_by_screen_map_not_title():
    s = spec(kind="mapped", app="fiti", exe="fiti.exe", cls="Frm", title="시험관리 - [접수]", hwnd=1, pid=1)
    app_of = lambda cls, title: "fiti" if title.startswith("시험관리") else None  # noqa: E731
    wins = [win(9, "시험관리 - [조회]", exe="fiti.exe", cls="Frm"), win(10, "메모", exe="fiti.exe", cls="Frm")]
    assert WM.resolve(s, wins, app_of=app_of)[:1] == ("found",) and WM.resolve(s, wins, app_of=app_of)[1].hwnd == 9
    assert WM.resolve(s, wins + [win(11, "시험관리 - [등록]", exe="fiti.exe", cls="Frm")], app_of=app_of)[0] == "ambiguous"
    assert WM.resolve(s, wins)[0] == "missing"  # 화면 지도를 볼 수 없으면 찾지 않는다


def test_plan_does_not_give_one_window_to_two_records():
    a, b = spec(hwnd=100, pid=7, name="A"), spec(hwnd=555, pid=9, name="B")  # 조건이 같은 창 둘을 기억
    res = WM.plan([b, a], [win(100, "문서 - 메모", pid=7), win(200, "문서 - 메모", pid=11)])
    assert [(r["spec"]["name"], r["status"], r["win"].hwnd) for r in res] == [("B", "found", 200), ("A", "same", 100)]
    # 둘 다 다시 켠 뒤라면 어느 것이 어느 것인지 알 수 없다
    res = WM.plan([spec(hwnd=1, name="A"), spec(hwnd=2, name="B")], [win(300, "문서 - 메모"), win(301, "문서 - 메모")])
    assert [r["status"] for r in res] == ["ambiguous", "ambiguous"]
    web = {"kind": WM.WEB_BROWSER, "name": "웹 브라우저", "access": "write", "hwnd": 0}
    assert WM.plan([web], [])[0]["status"] == WM.WEB_BROWSER


def test_merge_keeps_closed_windows_and_forget_drops_released_ones():
    old = [spec(name="닫힌 창", hwnd=100, pid=7), spec(name="옛 계산기", exe="calc.exe", cls="Calc", title="계산기", hwnd=50, pid=3)]
    cur = [spec(name="다시 켠 계산기", exe="calc.exe", cls="Calc", title="계산기", hwnd=77, pid=30),
           spec(name="같은 제목 둘째", exe="calc.exe", cls="Calc", title="계산기", hwnd=78, pid=30)]
    got = WM.merge(old, cur)
    # 지금 붙어 있는 창은 조건이 같아도 둘 다 남고, 같은 창의 옛 기록은 새 것으로 바뀌며, 닫혀서 지금 없는 창의 기록은 남는다
    assert [s["name"] for s in got] == ["다시 켠 계산기", "같은 제목 둘째", "닫힌 창"]
    assert [s["name"] for s in WM.forget(got, spec(hwnd=100, pid=7))] == ["다시 켠 계산기", "같은 제목 둘째"]
    assert len(WM.merge([spec(hwnd=1000 + i, pid=i, title="t%d" % i) for i in range(40)], [])) == WM.MAX_SPECS


def test_notes_state_facts_only():
    on = {"name": "접수 — fiti", "state": "on", "access": "write"}
    ro = {"name": "메모 — note", "state": "on", "access": "read"}
    text, bad = WM.window_note([on, ro])
    assert text == "연결된 창: '접수 — fiti'(조작 가능), '메모 — note'(참조 전용)." and bad is False
    assert WM.window_note([]) == ("이 대화에서 쓰던 창이 없고, 지금 연결된 창도 없습니다.", False)
    text, bad = WM.window_note([on, {"name": "보고서", "state": "missing"}, {"name": "메모", "state": "ambiguous", "count": 2}])
    assert bad and "'보고서' 창은 지금 열려 있지 않거나 제목이 바뀌어 찾지 못했습니다." in text
    assert "창이 2개라 어느 것인지 알 수 없어 연결하지 않았습니다." in text and text.endswith("필요하면 '＋ 창 추가'로 다시 골라 주세요.")
    text, bad = WM.window_note([{"name": "보고서", "state": "missing"}])
    assert text.startswith("지금 연결된 창은 없습니다.") and bad
    text, bad = WM.window_note([on], recorded=False)
    assert text.startswith("이 대화에는 창 기록이 없어 지금 쓰던 창을 그대로 둡니다. 연결된 창:") and not bad
    text, _ = WM.window_note([], pending=2)
    assert text == "이 대화에서 쓰던 창 2개를 다시 연결하는 중입니다(끝나면 알립니다)."
    for state, word in (("admin", "관리자 권한 확인"), ("browser", "브라우저의 허용 창"), ("failed", "다시 연결하지 못했습니다(워커 오류)")):
        text, bad = WM.window_note([{"name": "X", "state": state, "error": "워커 오류"}])
        assert bad and word in text, text
    text, bad = WM.window_note([{"name": "웹 브라우저", "state": WM.WEB_BROWSER}])
    assert bad and "전용 웹 브라우저는 꺼져 있어" in text and "다시 골라" not in text
    # 사실과 다른 옛 문구는 어디에도 없다
    assert "연결되어 있지 않으니" not in WM.window_note([on])[0]
    # AI 기억: 이어받기 참조가 있고 같은 AI 연결일 때만 '이어받습니다'
    ref = {"provider": "claude_cli", "id": "s1"}
    assert "AI가 이 대화를 이어받습니다" in WM.memory_note(ref, "claude_cli")
    assert "다른 AI 연결로 한 것이라 이어받지 못합니다" in WM.memory_note(ref, "antigravity_cli")
    assert "이어받을 AI 쪽 대화 기록이 없습니다" in WM.memory_note(None, "claude_cli")
    assert "이어받을 AI 쪽 대화 기록이 없습니다" in WM.memory_note({"provider": "claude_cli", "id": ""}, "claude_cli")


# ---------------------------------------------------------------- 기록 저장
def test_history_store_keeps_windows_per_conversation_encrypted(tmp_path):
    st = HistoryStore(tmp_path / "h.db")
    a, b = st.new_conversation("가"), st.new_conversation("나")
    assert st.windows(a) is None  # 적은 적 없음(이 기능 전의 대화)과
    st.set_windows(a, [])
    assert st.windows(a) == []  # '창 없음'은 다르다
    specs = [spec(title="비밀문서 - 메모"), spec(name="둘째", access="read", hwnd=0, pid=0)]
    st.set_windows(b, specs)
    assert st.windows(b) == specs and st.windows(a) == []
    st.close()
    raw = (tmp_path / "h.db").read_bytes()
    assert "비밀문서".encode("utf-8") not in raw and b"note.exe" not in raw  # 창 제목·프로그램 이름은 내용처럼 암호화
    st2 = HistoryStore(tmp_path / "h.db")  # 다시 열어도 그대로(칸을 다시 만들지 않는다)
    assert st2.windows(b) == specs
    st2.delete(b)
    assert st2.windows(b) is None
    st2.close()


# ---------------------------------------------------------------- 다시 붙이기의 안전 규칙
def make_session(monkeypatch, browser=None):
    from easywinwork.agent import session as S

    ses = AgentSession(SimpleNamespace(event=lambda ev: None), Settings())
    calls = []

    def add_target(hwnd, app, elevated=False, name=None, title_hint="", access="write"):
        calls.append(("add", hwnd, app, elevated, access))
        return {"name": "창%d" % hwnd, "access": access}

    def connect(hwnd, title_hint="", wait=90.0, status_fn=None, access="write"):
        calls.append(("web", hwnd, wait, access))
        return {"name": "웹%d" % hwnd, "access": access}

    ses.add_target, ses.connect_my_browser = add_target, connect
    monkeypatch.setattr(S, "browser_kind", lambda h: browser)
    monkeypatch.setattr(S, "find_app_for_window", lambda cls, title: "fiti" if cls == "Frm" else None)
    return ses, calls


def test_reattach_uses_saved_access_and_never_elevates(monkeypatch):
    ses, calls = make_session(monkeypatch)
    assert ses.reattach(11, spec(access="read"), "Notepad", "문서")["access"] == "read"
    monkeypatch.setattr(AgentSession, "_exact", staticmethod(lambda hwnd, s: True))  # 적어 둔 바로 그 창
    assert ses.reattach(12, spec(access="write"), "Frm", "접수")["access"] == "write"
    assert ses.reattach(13, {"kind": "generic"}, "Notepad", "권한을 모르는 기록")["access"] == "read"  # 적힌 권한이 없으면 보기만
    assert calls == [("add", 11, None, False, "read"), ("add", 12, "fiti", False, "write"), ("add", 13, None, False, "read")]
    # 관리자 권한 창은 붙이지 않는다(윈도우 확인 창을 앱이 스스로 띄우지 않는다)
    assert ses.reattach(14, spec(), "Notepad", "문서", needs_admin=True) == {"skipped": "admin"}
    assert len(calls) == 3


def test_reattach_gives_write_only_to_the_very_window_that_was_recorded(monkeypatch):
    """결정 1: 조작 권한은 적어 둔 바로 그 창(창 번호·프로세스 번호가 같음)에만 되살린다. 조건이 같아 다시 찾은 창은 보기만."""
    import ctypes
    import os

    ses, calls = make_session(monkeypatch)
    mine = ctypes.windll.kernel32.GetConsoleWindow() or ctypes.windll.user32.GetDesktopWindow()
    pid = ctypes.c_ulong(0)
    ctypes.windll.user32.GetWindowThreadProcessId(ctypes.c_void_p(mine), ctypes.byref(pid))
    same = spec(access="write", hwnd=mine, pid=pid.value)
    res = ses.reattach(mine, same, "Notepad", "문서")
    assert res["access"] == "write" and "lowered" not in res
    # 창 번호는 같아도 프로세스가 다르면(번호가 다른 창에 다시 쓰인 경우) 바로 그 창이 아니다
    res = ses.reattach(mine, dict(same, pid=pid.value + 1 if pid.value != os.getpid() else 1), "Notepad", "문서")
    assert res["access"] == "read" and res["lowered"] is True
    # 프로그램을 다시 켜 창 번호가 바뀐 창
    res = ses.reattach(mine, dict(same, hwnd=mine + 4), "Notepad", "문서")
    assert res["access"] == "read" and res["lowered"] is True
    assert [c[4] for c in calls] == ["write", "read", "read"]
    # 보기만이던 기록은 낮춘 것이 아니다
    assert "lowered" not in ses.reattach(mine, dict(same, access="read", hwnd=mine + 4), "Notepad", "문서")
    # 붙이지 않고 건너뛴 것에는 표시를 달지 않는다
    assert ses.reattach(mine, dict(same, hwnd=mine + 4), "Notepad", "문서", needs_admin=True) == {"skipped": "admin"}


def test_keep_access_never_raises_a_refound_window_to_write(monkeypatch):
    """이미 붙어 있는 창의 권한을 대화 기록에 맞출 때: 기록을 넘지 않고, 조작은 바로 그 창이거나 사용자가 지금 조작으로 둔 창만."""
    ses, _ = make_session(monkeypatch)
    t = ses._register(Target("문서", FakeWorker(), "", generic=True, access="read", hwnd=777))
    rec = spec(access="write", hwnd=555, pid=1)  # 다른 창 번호로 적힌 기록(다시 찾은 창)
    assert ses.keep_access("문서", rec) is True and t.access == "read"  # 보기만으로 붙어 있던 것을 올리지 않는다
    t.access = "write"  # 사용자가 지금 조작으로 붙여 둔 창
    assert ses.keep_access("문서", rec) is False and t.access == "write"
    assert ses.keep_access("문서", dict(rec, access="read")) is False and t.access == "read"  # 기록이 보기만이면 낮춘다(낮춘 표시는 없음)
    monkeypatch.setattr(AgentSession, "_exact", staticmethod(lambda hwnd, s: True))
    assert ses.keep_access("문서", rec) is False and t.access == "write"  # 바로 그 창이면 기록대로


def test_window_note_tells_why_a_window_came_back_read_only():
    note, bad = WM.window_note([{"name": "문서", "state": "on", "access": "read", "lowered": True},
                                {"name": "표", "state": "on", "access": "write", "lowered": False}])
    assert "'문서' 창은 프로그램을 다시 켠 창이라 참조 전용으로 연결했습니다" in note and "창 칩에서" in note and not bad
    assert "'표' 창은 프로그램" not in note


def test_reattach_never_triggers_browser_allow_prompt(monkeypatch):
    ses, calls = make_session(monkeypatch, browser="chrome")
    ready = lambda kind: {"state": "ready", "port": 1, "path": "", "name": "Chrome"}  # noqa: E731
    off = lambda kind: {"state": "need_setup", "port": 0, "path": "", "name": "Chrome"}  # noqa: E731
    ses.browser_open = lambda hwnd, status_fn=None: False
    # 연결 준비는 돼 있는데 아직 허용받은 연결이 없다: 지금 붙이면 허용 창이 뜨므로 하지 않는다
    assert ses.reattach(21, spec(kind="web"), "Chrome_WidgetWin_1", "포털", status_fn=ready) == {"skipped": "browser"}
    assert calls == []
    # 허용받은 연결이 살아 있으면 웹 모드로, 적힌 권한 그대로
    ses.browser_open = lambda hwnd, status_fn=None: True
    assert ses.reattach(21, spec(kind="web", access="read"), "Chrome_WidgetWin_1", "포털", status_fn=ready)["access"] == "read"
    assert calls == [("web", 21, 0, "read")]  # 0 = 새로 연결하지 않는다
    # 브라우저 연결을 켜지 않은 PC: 허용 창이 뜰 일이 없으니 보통 창처럼 붙인다(권한은 그대로 넘기고, 조작 제한은 add_target이 한다)
    ses.browser_open = lambda hwnd, status_fn=None: False
    ses.reattach(22, spec(kind="generic", access="read"), "Chrome_WidgetWin_1", "포털", status_fn=off)
    assert calls[-1] == ("add", 22, None, False, "read")


def test_reattach_does_not_launch_dedicated_browser(monkeypatch):
    from easywinwork.web import browser as B

    ses, calls = make_session(monkeypatch)
    opened = []
    ses.open_web_browser = lambda url=None: (opened.append(url), {"name": "웹 브라우저", "access": "write"})[1]
    ses.set_access = lambda name, access: opened.append((name, access)) or True
    web = {"kind": WM.WEB_BROWSER, "name": "웹 브라우저", "access": "read", "hwnd": 0}
    monkeypatch.setattr(B, "running_port", lambda profile: None)
    assert ses.reattach(0, web) == {"skipped": WM.WEB_BROWSER} and opened == []  # 꺼져 있으면 새로 띄우지 않는다
    monkeypatch.setattr(B, "running_port", lambda profile: 9333)
    assert ses.reattach(0, web)["access"] == "read"  # 떠 있으면 붙기만 하고, 적힌 권한(보기만)으로 맞춘다
    assert opened == [None, ("웹 브라우저", "read")]


def test_window_choices_marks_hidden_rows():
    ses = AgentSession(SimpleNamespace(event=lambda ev: None), Settings())
    ses.window_name = staticmethod(lambda h, app=None: "note")
    w1 = SimpleNamespace(hwnd=1, title="문서", cls="Zz-없는-클래스", exe_name="note.exe", elevated=False, minimized=False, badges=lambda: [])
    w2 = SimpleNamespace(hwnd=2, title="찾기", cls="Zz-없는-클래스", exe_name="note.exe", elevated=False, minimized=False, badges=lambda: [],
                         filtered=True)
    rows = ses.window_choices([w1, w2], known={})
    assert [(r["hwnd"], r["hidden"]) for r in rows] == [(1, False), (2, True)]


# ================================================================ 검토에서 찾은 것 고치기(2026-12-16)
class FakeWorker:
    """가짜 워커 연결. attach_gate를 닫아 두면 붙기가, close_gate를 닫아 두면 닫기가 끝나지 않는다."""

    def __init__(self, attach_gate=None, close_gate=None):
        self.attach_gate, self.close_gate = attach_gate, close_gate
        self.log, self.closed_in, self.closed, self.killed = [], None, threading.Event(), threading.Event()
        self.proc = SimpleNamespace(kill=self.killed.set)
        self.web_ok = True

    def wait(self, gate, limit):
        end = time.time() + limit
        while gate is not None and not gate.wait(0.01) and time.time() < end:
            if self.killed.is_set():
                raise EOFError("워커가 끝났습니다")

    def request(self, method, **kw):
        self.log.append((method, kw))
        if method.startswith("attach"):
            self.wait(self.attach_gate, 20)
            if method == "attach_mybrowser" and not self.web_ok:
                return {"connected": False, "error": "not_allowed", "adapter": "브라우저가 연결을 받아 주지 않았습니다"}
            return {"connected": True, "adapter": "가짜", "generic": True, "web": method != "attach_generic", "extension": {"browser": "x"}}
        return {"open": True}

    control = request

    def call_tool(self, name, **a):
        return {"ok": True}

    def close(self):
        self.closed_in = threading.current_thread()
        try:
            self.wait(self.close_gate, 4)
        except EOFError:
            return
        self.closed.set()


def wait_for(cond, timeout=5.0, what="조건"):
    end = time.time() + timeout
    while not cond():
        assert time.time() < end, "시간 초과: " + what
        time.sleep(0.005)


def worker_session(monkeypatch, browser=None):
    """진짜 AgentSession + 가짜 워커. (세션, 띄운 워커 목록, 다음 워커에 물릴 문)"""
    from easywinwork.agent import session as S

    launched, gates = [], {"attach": None, "close": None}

    def launch(*a, **k):
        launched.append(FakeWorker(gates["attach"], gates["close"]))
        return launched[-1]

    monkeypatch.setattr(S, "launch_worker", launch)
    monkeypatch.setattr(S, "browser_kind", lambda h: browser)
    monkeypatch.setattr(S, "is_browser_window", lambda h: bool(browser))
    monkeypatch.setattr(S, "is_excel_window", lambda h: False)
    monkeypatch.setattr(S, "find_app_for_window", lambda cls, title: None)
    ses = AgentSession(SimpleNamespace(event=lambda ev: None), Settings())
    ses.window_name = lambda h, app=None: "note"
    return ses, launched, gates


def in_thread(fn):
    """fn을 다른 스레드에서 돌린다. (스레드, 난 예외 목록)"""
    errs = []

    def work():
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            errs.append(e)

    th = threading.Thread(target=work, daemon=True)
    th.start()
    return th, errs


# ---------------------------------------------------------------- 1·6: 시작한 대화가 아니면 넣지 않는다
def test_attach_finished_after_conversation_changed_is_not_added_and_worker_is_closed(monkeypatch):
    from easywinwork.agent.session import AttachDropped

    ses, launched, gates = worker_session(monkeypatch)
    dropped = []
    ses.on_attach_dropped = lambda job, t: dropped.append((job.conv.cid, t.hwnd, t.access))
    ses.start_conversation("a")
    job, gates["attach"] = ses.new_job(11, "문서"), threading.Event()

    def add():
        with ses.running(job):
            ses.add_target(11, None, title_hint="문서", access="write")

    th, errs = in_thread(add)
    wait_for(lambda: launched, what="워커 띄우기")
    ses.start_conversation("b")
    assert not ses.accepts(job)
    gates["attach"].set()
    th.join(5)
    assert ses.targets == [] and ses.clients == [] and launched[0].closed.is_set()
    assert len(errs) == 1 and isinstance(errs[0], AttachDropped) and dropped == [("a", 11, "write")]
    # 시작한 대화로 되돌아와 있으면 그 대화의 창이다: 받는다
    job = ses.new_job(12, "둘째")  # b에서 시작
    ses.start_conversation("a")
    ses.start_conversation("b")
    with ses.running(job):
        assert ses.add_target(12, None, title_hint="둘째")["name"]
    assert [t.hwnd for t in ses.targets] == [12]


def test_ai_requested_window_follows_the_same_rule(monkeypatch):
    """AI의 request_window로 붙이는 중에 대화가 바뀌었거나, 중지한 요청의 도구가 뒤늦게 창을 붙이려 하면 넣지 않는다."""
    from easywinwork.agent.session import AttachDropped
    from easywinwork.automation.client import WorkerError

    ses, launched, gates = worker_session(monkeypatch)
    monkeypatch.setattr(wi, "window_info", lambda h, count_children=False: wi.WinInfo(hwnd=h, title="문서", cls="Notepad", pid=1))
    ses.start_conversation("a")
    gates["attach"] = threading.Event()
    th, errs = in_thread(lambda: ses.attach(21, "write"))
    wait_for(lambda: launched, what="워커 띄우기")
    ses.start_conversation("b")
    gates["attach"].set()
    th.join(5)
    assert len(errs) == 1 and isinstance(errs[0], AttachDropped) and ses.targets == [] and launched[0].closed.is_set()
    ses.execu = SimpleNamespace(halted=True, add_target=lambda t: None, remove_target=lambda n: None)
    with pytest.raises(WorkerError) as ei:
        ses.attach(22, "write")
    assert ei.value.code == "stopped" and len(launched) == 1  # 워커도 띄우지 않는다


def test_late_job_cannot_change_access_or_replace_windows_of_another_conversation(monkeypatch):
    from easywinwork.agent.session import AttachDropped
    from easywinwork.web import browser as B

    ses, launched, _ = worker_session(monkeypatch)
    monkeypatch.setattr(B, "launch", lambda url=None: {"port": 1, "browser": "x"})
    ses.start_conversation("a")
    job = ses.new_job(0, "웹 브라우저")
    ses.start_conversation("b")
    mine = ses._register(Target("웹 브라우저", FakeWorker(), "", generic=True, web=True, access="read"))
    with ses.running(job):
        assert ses.set_access("웹 브라우저", "write") is False  # 이름이 같아도 지금 대화의 창 권한은 그대로
        with pytest.raises(AttachDropped):
            ses.open_web_browser(None)
    assert ses.targets == [mine] and mine.access == "read" and not mine.client.closed.is_set() and launched[-1].closed.is_set()


def test_cancelled_attach_never_appears_in_targets(monkeypatch):
    """시간 초과로 그만둔 연결은 잠깐이라도 목록·실행층에 들어가지 않는다(들어가면 그 사이 지금 대화의 기록에 적힌다)."""
    from easywinwork.agent.session import AttachDropped

    ses, launched, _ = worker_session(monkeypatch)
    seen = []
    ses.execu = SimpleNamespace(halted=False, add_target=lambda t: seen.append(t.name), remove_target=lambda n: None, set_access=lambda n, a: None)
    job = ses.new_job(31, "문서", auto=True)
    assert ses.cancel(job) is True
    with ses.running(job), pytest.raises(AttachDropped):
        ses.add_target(31, None, title_hint="문서")
    assert seen == [] and ses.targets == [] and launched[0].closed.is_set()
    job = ses.new_job(32, "둘째", auto=True)
    with ses.running(job):
        ses.add_target(32, None, title_hint="둘째")
    assert ses.cancel(job) is False and [t.hwnd for t in ses.targets] == [32]  # 이미 붙은 창은 그만둘 것이 없다


# ---------------------------------------------------------------- 2: 닫기는 뒤에서, 앱을 끌 때는 기다린다
def test_remove_target_without_waiting_takes_it_out_first_and_close_waits_at_exit(monkeypatch):
    ses, launched, gates = worker_session(monkeypatch)
    order = []
    ses.execu = SimpleNamespace(add_target=lambda t: None, remove_target=lambda n: order.append(launched[0].closed_in))
    gates["close"] = threading.Event()
    name = ses.add_target(41, None, title_hint="문서")["name"]
    t0 = time.time()
    assert ses.remove_target(name, wait=False) and time.time() - t0 < 1
    assert ses.targets == [] and ses.clients == [] and order == [None]  # 닫기를 시작하기 전에 실행층에서 먼저 빠졌다
    wait_for(lambda: launched[0].closed_in is not None, what="뒤에서 닫기 시작")
    assert launched[0].closed_in is not threading.current_thread() and not launched[0].closed.is_set()
    threading.Timer(0.3, gates["close"].set).start()
    ses.execu = None
    ses.close()
    assert launched[0].closed.is_set() and not launched[0].killed.is_set()  # 앱 종료는 닫기를 기다렸다


def test_exit_kills_workers_that_do_not_close_or_are_still_attaching(monkeypatch):
    from easywinwork.agent import session as S

    monkeypatch.setattr(S, "CLOSE_WAIT", 0.3)
    monkeypatch.setattr(S, "CLOSING_WAIT", 0.05)
    ses, launched, gates = worker_session(monkeypatch)
    gates["close"] = threading.Event()  # 끝까지 열리지 않는다
    ses.remove_target(ses.add_target(42, None, title_hint="멈춘 창")["name"], wait=False)
    gates["close"], gates["attach"] = None, threading.Event()
    job = ses.new_job(43, "붙는 중")

    def add():
        with ses.running(job):
            ses.add_target(43, None, title_hint="붙는 중")

    th, _ = in_thread(add)
    wait_for(lambda: len(launched) == 2 and launched[1].log, what="붙기 시작")
    ses.close()
    th.join(5)
    assert launched[0].killed.is_set() and launched[1].killed.is_set() and ses.targets == []


def test_browser_window_closed_in_background_does_not_detach_the_same_window_attached_again(monkeypatch):
    """대화를 갔다가 돌아오면 같은 브라우저 창을 떼고 곧바로 다시 붙인다: 늦게 도는 떼기가 새로 붙인 창을 떼면 안 된다."""
    ses, launched, _ = worker_session(monkeypatch, browser="chrome")
    ready = lambda k: {"state": "ready", "port": 1, "path": "/p", "name": "Chrome"}  # noqa: E731
    old = ses.find_target(ses.connect_my_browser(51, "가", status_fn=ready)["name"])
    ses._take(old)  # 목록에서 뺐고, 닫기는 아직 돌지 않았다
    ses.connect_my_browser(51, "가", status_fn=ready)
    ses._close_client(old.client)
    assert "detach_window" not in [m for m, _ in launched[0].log]
    ses.remove_target(ses.targets[0].name)
    assert launched[0].log[-1] == ("detach_window", {"window": 51})


# ---------------------------------------------------------------- 7: 목록 고치기는 한 번에 하나씩
def test_targets_changed_from_two_threads_stay_consistent(monkeypatch):
    ses, _, _ = worker_session(monkeypatch)
    reading, added, main = threading.Event(), threading.Event(), threading.current_thread()

    class Slow(list):  # 목록을 다 읽고 새 목록으로 바꾸기 직전에 다른 스레드가 끼어들 틈을 준다
        def __iter__(self):
            yield from list.__iter__(self)
            if threading.current_thread() is main and not reading.is_set():
                reading.set()
                added.wait(0.3)

    ses._register(Target("가", FakeWorker(), "", generic=True, hwnd=1))
    gone = ses.targets[0]
    ses.find_target = lambda name: gone
    ses.targets = Slow(ses.targets)

    def add():
        reading.wait(5)
        ses._register(Target("나", FakeWorker(), "", generic=True, hwnd=2))
        added.set()

    th, _ = in_thread(add)
    assert ses.remove_target("가")
    th.join(5)
    assert [t.name for t in list(ses.targets)] == ["나"]


# ---------------------------------------------------------------- 5: 자동 연결은 허용 창을 띄우지 않는다
def test_reattach_connects_only_over_a_connection_that_is_really_alive(monkeypatch):
    ready = lambda k: {"state": "ready", "port": 1, "path": "/p", "name": "Chrome"}  # noqa: E731
    ses, launched, _ = worker_session(monkeypatch, browser="chrome")
    ses.connect_my_browser(61, "가", status_fn=ready)
    for s in (spec(kind="web"), spec(kind="generic", access="read")):
        res = ses.reattach(62, s, "Chrome_WidgetWin_1", "포털", status_fn=ready)
        waits = [kw["wait"] for m, kw in launched[0].log if m == "attach_mybrowser"]
        assert res["web"] and waits[-1] == 0  # 0 = 새로 연결하지 않는다(허용 창이 뜨지 않는다)
        ses.remove_target(res["name"])
    # 상태는 '열림'인데 실제로는 끊긴 연결: 붙이지 않고 다시 골라 달라고 알린다. 새 워커를 띄워 다시 연결하지도 않는다
    launched[0].web_ok = False
    assert ses.reattach(62, spec(kind="web"), "Chrome_WidgetWin_1", "포털", status_fn=ready) == {"skipped": "browser"}
    assert len(launched) == 1 and [t.hwnd for t in ses.targets] == [61]
    text, bad = WM.window_note([{"name": "포털", "state": "browser"}])
    assert bad and text.endswith("필요하면 '＋ 창 추가'로 다시 골라 주세요.")


def test_worker_sends_no_handshake_when_wait_is_zero():
    """wait=0으로 부르면 워커가 끊긴 연결을 보고도 브라우저에 새로 접속하지 않는다(접속 요청이 가면 허용 창이 뜬다)."""
    from easywinwork.automation.worker import Worker

    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(5)
    srv.settimeout(0.5)
    port, got = srv.getsockname()[1], []

    def serve():
        while True:
            try:
                c, _ = srv.accept()
            except OSError:
                return
            c.settimeout(0.5)
            try:
                got.append(c.recv(100))
            except OSError:
                got.append(b"")
            c.close()

    class Dead:
        ws, stop_event = SimpleNamespace(closed=False), None

        def call(self, *a, **k):
            raise OSError("끊김")

        def close(self): ...

    wk = Worker("generic", log_dir=None, hotkey=False)
    wk.browser_root = (port, "/devtools/browser/x", Dead())
    assert wk.m_browser_state(port, "/devtools/browser/x")["open"]  # 겉으로는 열려 있다고 나온다
    th, _ = in_thread(serve)
    r = wk.handle({"id": 1, "method": "attach_mybrowser", "params": {"port": port, "path": "/devtools/browser/x", "hwnd": 1, "wait": 0}})
    th.join(5)
    srv.close()
    assert r["result"]["connected"] is False and r["result"]["error"] == "not_allowed", r
    assert not any(got), got  # 접속 요청(핸드셰이크)이 한 글자도 가지 않았다
    wk.m_shutdown()


# ---------------------------------------------------------------- 4: 알림, 8: 후보 세기
def test_note_says_window_is_being_attached_and_names_the_ones_given_up():
    text, bad = WM.window_note([{"name": "문서", "state": "attaching"}])
    assert "쓰던 창이 없고" not in text and "연결하는 중인 창: '문서'" in text and not bad
    text, bad = WM.window_note([{"name": "문서", "state": "timeout"}])
    assert bad and "'문서' 창은 연결하는 데 오래 걸려 그만두었습니다." in text and text.endswith("다시 골라 주세요.")


def test_same_window_outside_the_normal_list_makes_it_ambiguous():
    s = spec()
    here, there = win(200, "문서 - 메모"), win(300, "문서 - 메모")  # there: 다른 가상 데스크톱 등 평소 목록에 없는 창
    assert WM.resolve(s, [here], extra=[there]) == ("ambiguous", None, 2)
    assert WM.resolve(s, [here], extra=[here])[0] == "found"  # 같은 창을 두 번 세지 않는다
    assert WM.resolve(s, [here], extra=[win(300, "다른 문서 - 메모")])[0] == "found"
    assert WM.resolve(s, [here], extra=[there], taken={300})[0] == "found"  # 다른 기록이 차지한 창은 후보가 아니다
    assert WM.resolve(s, [], extra=[there])[0] == "missing"  # 평소 목록에 없는 창에는 붙이지 않는다


# ---------------------------------------------------------------- 13: 크기 0인 주인을 둔 표준 대화상자
def test_message_box_of_zero_size_owner_app_is_not_listed_when_main_window_exists(table):
    table[1] = W(title="", rect=(500, 400, 500, 400))  # Delphi의 TApplication
    table[2] = W(title="업무 프로그램", owner=1, cls="TMainForm")
    table[3] = W(title="확인", owner=1, cls="#32770", rect=(0, 0, 300, 150))
    assert wi.is_pickable(2) and not wi.is_pickable(3)
    assert [(i.hwnd, i.filtered) for i in wi.list_windows(exclude_pids=set(), include_hidden=True)] == [(2, False), (3, True)]
    # 그 프로그램의 창이 표준 대화상자뿐이면(대화상자로 만든 프로그램) 그것이 본 창이다: 빼지 않는다
    del table[2]
    assert wi.is_pickable(3)
    # 숨은 주인(VB6)의 규칙은 그대로
    table[4], table[5] = W(title="", visible=False), W(title="본 창", owner=4, cls="Frm")
    table[6] = W(title="알림", owner=4, cls="#32770")
    assert wi.is_pickable(5) and wi.is_pickable(6)


def test_window_info_survives_process_cache_cleanup_by_another_thread(monkeypatch):
    class Cache(dict):  # 넣자마자 다른 스레드의 목록 정리가 지운 것처럼
        def __setitem__(self, k, v): ...

    monkeypatch.setattr(wi, "_proc_cache", Cache())
    assert wi.window_info(0).hwnd == 0


# ---------------------------------------------------------------- 화면 제어기(별도 프로세스)
def run_child(name: str) -> None:
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONIOENCODING="utf-8")
    r = subprocess.run([sys.executable, str(Path(__file__).resolve()), name], capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=120, stdin=subprocess.DEVNULL, env=env)
    assert r.returncode == 0 and ("OK " + name) in r.stdout, r.stdout[-3000:] + "\n" + r.stderr[-3000:]


def test_window_added_in_one_conversation_never_lands_in_another():
    run_child("inflight")


def test_web_browser_opened_in_one_conversation_never_lands_in_another():
    run_child("inflight_web")


def test_switching_conversation_does_not_wait_for_workers_to_close():
    run_child("switch_fast")


def test_restore_timeout_frees_windows_and_names_them():
    run_child("timeout")


def test_window_already_being_attached_is_reported_as_such():
    run_child("already_attaching")


def test_windows_outside_the_normal_list_are_counted():
    run_child("other_desktop")


def test_unreadable_conversation_leaves_everything_as_it_was():
    run_child("unreadable")


def test_refound_window_comes_back_read_only_until_user_raises_it():
    run_child("refound")


def test_record_without_access_means_read_only():
    run_child("no_access")


def test_attach_time_log_has_program_name_not_title():
    run_child("attach_log")


def test_windows_used_while_history_is_off_are_not_saved_later():
    run_child("history_off")


class Env:
    """가짜 창·가짜 워커를 물린 ChatController. 열린 창은 wins, 워커를 붙잡아 둘 문은 gates(plan이 있으면 띄우는 차례대로 하나씩)."""

    def __init__(self, tmp: Path):
        os.environ["CLAUDE_CONFIG_DIR"] = str(tmp / "claude")
        from PySide6.QtCore import QCoreApplication
        from PySide6.QtWidgets import QApplication

        self.app, self.events = QApplication.instance() or QApplication([]), QCoreApplication.processEvents
        from easywinwork.agent import session as S
        from easywinwork.app import controller as C

        self.C, self.launched, self.gates, self.plan, self.closed = C, [], {"attach": None, "close": None}, [], False
        C.ATTACH_LOG = tmp / "attach.jsonl"

        def launch(*a, **k):
            self.launched.append(FakeWorker(self.plan.pop(0) if self.plan else self.gates["attach"], self.gates["close"]))
            return self.launched[-1]

        S.launch_worker = launch
        S.browser_kind = C.browser_kind = lambda h: None
        S.is_browser_window = S.is_excel_window = lambda h: False
        S.find_app_for_window = C.find_app_for_window = lambda cls, title: None
        # 가짜 창의 '바로 그 창' 판정: 창 번호와 가짜 프로세스 번호(9000+창 번호)가 기록과 같을 때
        S.AgentSession._exact = staticmethod(lambda hwnd, s: bool(hwnd) and int(s.get("hwnd") or 0) == int(hwnd)
                                             and int(s.get("pid") or 0) == 9000 + int(hwnd)
                                             and any(w.hwnd == int(hwnd) for w in self.wins))
        self.ctl = ctl = C.ChatController(settings=Settings(), store=HistoryStore(tmp / "h.db"), settings_path=tmp / "s.json",
                                          rules_path=tmp / "rules.json")
        self.wins = [self.win(101, "문서 가", "note.exe"), self.win(102, "문서 나", "note.exe"), self.win(103, "계산기", "calc.exe")]
        ctl._lister = lambda: list(self.wins)
        ctl._alive = lambda h: any(w.hwnd == h for w in self.wins)
        ctl.session.window_name = lambda h, app=None: next((w.exe_name[:-4] for w in self.wins if w.hwnd == h), None)
        self.toasts = []
        ctl.toast.connect(self.toasts.append)
        ctl.refreshWindows()
        self.pump(lambda: len(ctl.openwins.items) == 3, "열린 창 목록")

    @staticmethod
    def win(hwnd, title, exe, filtered=False):
        return SimpleNamespace(hwnd=hwnd, title=title, exe_name=exe, cls="Cls", pid=9000 + hwnd, elevated=False, needs_admin=False,
                               minimized=False, filtered=filtered, badges=lambda: [])

    def pump(self, cond, what="조건", timeout=8.0):
        end = time.time() + timeout
        while True:
            self.events()
            if cond():
                return
            assert time.time() < end, "시간 초과: " + what
            time.sleep(0.005)

    def idle(self, sec=0.15):
        end = time.time() + sec
        self.pump(lambda: time.time() >= end, "잠시")

    def conv(self, *specs):
        """저장된 대화 하나를 만든다(창 기록과 함께)."""
        st = self.ctl._store
        cid = st.new_conversation("대화")
        st.append(cid, "user", {"text": "요청", "attachments": []})
        st.set_windows(cid, list(specs))
        return cid

    def open(self, cid):
        self.ctl.openConversation(cid)
        self.pump(lambda: not self.ctl._restoring and not self.ctl.attachingHwnds, "창 다시 연결")
        self.idle(0.05)

    def use(self, hwnd, access):
        """창 추가 팝업에서 고르기(목록에 보일 때까지 기다렸다가)."""
        self.pump(lambda: hwnd in [r["hwnd"] for r in self.ctl.openwins.items] or self.ctl.refreshWindows(), "목록에 보이기")
        self.ctl.useWindow(hwnd, access)

    @staticmethod
    def spec(w, access="write", **kw):
        return dict({"kind": "generic", "name": w.title, "access": access, "exe": w.exe_name, "cls": w.cls, "title": w.title, "app": "",
                     "hwnd": w.hwnd, "pid": w.pid}, **kw)

    def chips(self):
        return sorted((t.hwnd, t.access) for t in self.ctl.session.targets)

    def recs(self, cid):
        return sorted((s["hwnd"], s["access"]) for s in self.ctl._store.windows(cid) or [])

    def texts(self):
        return [it.get("text") or "" for it in self.ctl.chat.items if it["kind"] in ("notice", "error")]


def c_inflight(e):
    ctl = e.ctl
    a, b = e.conv(), e.conv(e.spec(e.wins[0], "read"))
    e.open(a)
    gate = e.gates["attach"] = threading.Event()
    e.use(101, "write")  # A에서 '조작'으로 추가하기 시작
    e.pump(lambda: e.launched and e.launched[0].log, "붙기 시작")
    assert ctl.attachingHwnds == [101]
    e.gates["attach"] = None
    e.open(b)  # 붙기 전에 B로: B는 자기 기록대로 같은 창을 따로 붙인다
    assert e.chips() == [(101, "read")], e.chips()
    n = len(ctl.chat.items)
    gate.set()
    e.pump(lambda: e.launched[0].closed.is_set(), "늦은 연결 닫기")
    e.pump(lambda: e.recs(a) == [(101, "write")], "시작한 대화의 기록에 적기")
    e.idle()
    assert e.chips() == [(101, "read")] and e.recs(b) == [(101, "read")] and not e.launched[1].closed.is_set()
    assert len(ctl.chat.items) == n and any("연결을 시작한 대화" in t for t in e.toasts), (e.texts(), e.toasts)  # B의 대화 글에는 적지 않는다
    e.open(a)
    assert e.chips() == [(101, "write")]  # A를 열면 A의 권한으로

    # 새 대화를 눌러도 같다: 붙는 중이던 창은 시작한 대화의 것이다
    gate = e.gates["attach"] = threading.Event()
    e.use(102, "write")
    assert ctl.attachingHwnds == [102]
    ctl.newChat()
    assert ctl.attachingHwnds == []
    gate.set()
    e.pump(lambda: e.recs(a) == [(101, "write"), (102, "write")], "A에 적기")
    e.idle()
    assert e.chips() == [(101, "write")]

    # 아직 보내지 않은 새 대화에서 또 '새 대화'를 누른 것은 같은 대화다: 붙는 중인 창을 버리지 않는다
    gate = e.gates["attach"] = threading.Event()
    e.use(103, "read")
    ctl.newChat()
    assert ctl.attachingHwnds == [103]
    gate.set()
    e.pump(lambda: (103, "read") in e.chips(), "새 대화에 붙음")

    # 붙자마자(화면이 알기 전에) 대화를 바꿔도 떠나는 대화의 기록에 남는다
    e.gates["attach"] = None
    e.open(b)
    e.use(102, "write")
    wait_for(lambda: 102 in [t.hwnd for t in ctl.session.targets], what="작업 스레드에서 붙음")
    e.open(a)
    assert e.recs(b) == [(101, "read"), (102, "write")], e.recs(b)

    # 지운 대화에서 시작한 연결은 어디에도 적지 않는다
    gate = e.gates["attach"] = threading.Event()
    e.use(103, "write")
    e.pump(lambda: e.launched[-1].log, "붙기 시작")
    ctl.deleteConversation(a)
    gate.set()
    e.pump(lambda: e.launched[-1].closed.is_set(), "늦은 연결 닫기")
    e.idle()
    assert e.chips() == [(101, "write"), (102, "write")] and ctl._store.windows(a) is None and e.recs(b) == [(101, "read"), (102, "write")]


def c_inflight_web(e):
    from easywinwork.web import browser as B

    ctl, gate = e.ctl, threading.Event()
    B.launch = lambda url=None: gate.wait(10) and {"port": 1, "browser": "x"}
    a, b = e.conv(), e.conv()
    e.open(a)
    ctl.openWebBrowser("")
    e.open(b)
    gate.set()
    e.pump(lambda: e.launched and e.launched[0].closed.is_set(), "늦은 연결 닫기")
    e.pump(lambda: [s["kind"] for s in ctl._store.windows(a)] == [WM.WEB_BROWSER], "시작한 대화의 기록")
    e.idle()
    assert e.chips() == [] and ctl._store.windows(b) == [] and not any("추가했습니다" in t for t in e.texts())


def c_switch_fast(e):
    ctl = e.ctl
    a, b = e.conv(e.spec(e.wins[0]), e.spec(e.wins[1])), e.conv()
    e.gates["close"] = threading.Event()
    e.open(a)
    assert len(e.chips()) == 2
    t0 = time.time()
    ctl.openConversation(b)  # 워커가 닫히지 않아도 화면은 바로 돌아온다
    assert time.time() - t0 < 2 and e.chips() == [] and ctl.session.clients == []
    e.pump(lambda: all(w.closed_in is not None for w in e.launched), "뒤에서 닫기")
    assert all(w.closed_in is not threading.main_thread() and not w.closed.is_set() for w in e.launched)
    # 칩에서 빼기도 화면을 붙잡지 않는다
    e.use(103, "read")
    e.pump(lambda: ctl.use.items, "창 추가")
    t0 = time.time()
    ctl.releaseWindow(ctl.use.items[0]["name"])
    assert time.time() - t0 < 2 and e.chips() == [] and e.recs(b) == []
    threading.Timer(0.3, e.gates["close"].set).start()
    e.closed = True
    ctl.shutdown()
    assert all(w.closed.is_set() and not w.killed.is_set() for w in e.launched)  # 앱 종료는 닫기를 기다렸다


def c_timeout(e):
    ctl = e.ctl
    a = e.conv(e.spec(e.wins[0]), e.spec(e.wins[1], "read"), e.spec(e.wins[2], "read"))
    ctl.RESTORE_WAIT_MS = 10 ** 8  # 시간 초과는 시험이 직접 부른다
    stuck = threading.Event()
    e.plan[:] = [None, stuck]  # 첫 창은 붙고, 둘째 창에서 멈추고, 셋째 창은 시작도 못 한다
    ctl.openConversation(a)
    e.pump(lambda: len(e.launched) == 2 and e.launched[1].log and 101 not in ctl.attachingHwnds, "둘째 창에서 멈춤")
    assert ctl._restoring and sorted(ctl.attachingHwnds) == [102, 103]
    ctl._restore_timeout(ctl._restore_gen - 1)  # 앞 차례의 시계는 무시한다
    assert ctl._restoring
    ctl._restore_timeout(ctl._restore_gen)
    assert not ctl._restoring and ctl.attachingHwnds == [] and ctl.attaching == []
    text = ctl.chat.items[-1]["text"]
    assert "오래 걸려 더 기다리지 않습니다" in text and "연결된 창: '문서 가 — note'(조작 가능)" in text, text
    assert "'문서 나' 창은 연결하는 데 오래 걸려" in text and "'계산기' 창은 연결하는 데 오래 걸려" in text, text
    e.use(102, "read")  # 알림대로 바로 다시 고를 수 있다
    e.pump(lambda: e.chips() == [(101, "write"), (102, "read")], "다시 고른 창")
    stuck.set()
    e.pump(lambda: e.launched[1].closed.is_set(), "늦은 연결 닫기")
    e.idle()
    assert e.chips() == [(101, "write"), (102, "read")] and len(e.launched) == 3  # 남은 창은 붙이지 않았다
    assert not e.launched[2].closed.is_set()
    assert e.recs(a) == [(101, "write"), (102, "read"), (103, "read")]  # 기록은 그대로 남아 다음에 다시 찾는다


def c_already_attaching(e):
    ctl = e.ctl
    a, b = e.conv(e.spec(e.wins[0], "read")), e.conv()
    w = e.wins.pop(0)
    e.open(a)  # 창이 닫혀 있어 못 붙음
    assert e.chips() == []
    e.wins.insert(0, w)
    gate = e.gates["attach"] = threading.Event()
    e.use(101, "write")  # 다시 켠 창을 사용자가 직접 붙이는 중에
    assert ctl.attachingHwnds == [101]
    ctl.openConversation(b)
    assert ctl.attachingHwnds == []
    ctl.openConversation(a)  # 다른 대화에 갔다가 돌아옴: 그 연결은 여전히 A의 것이다
    assert ctl.attachingHwnds == [101] and not ctl._restoring
    text = ctl.chat.items[-1]["text"]
    assert "쓰던 창이 없고" not in text and "연결하는 중인 창: '문서 가'" in text, text
    gate.set()
    e.pump(lambda: e.chips() == [(101, "write")] and e.recs(a) == [(101, "write")], "사용자가 고른 권한으로 붙음")
    assert len(e.launched) == 1


def c_other_desktop(e):
    e.wins[:] = [e.win(301, "문서 가", "note.exe"), e.win(302, "문서 가", "note.exe", filtered=True)]
    e.open(e.conv(dict(e.spec(e.wins[0]), hwnd=7, pid=7)))  # 프로그램을 다시 켜기 전의 창 번호
    assert e.chips() == [] and "창이 2개라" in e.ctl.chat.items[-1]["text"], e.texts()


def c_unreadable(e):
    ctl = e.ctl
    a, b = e.conv(e.spec(e.wins[0])), e.conv(e.spec(e.wins[1]))
    e.open(a)
    rows, real = len(ctl.chat.items), ctl._store.load

    def broken(cid):
        raise ValueError("깨진 기록")

    ctl._store.load = broken
    try:
        ctl.openConversation(b)
    except ValueError:
        pass
    assert ctl._conv_id == a and len(ctl.chat.items) == rows and e.chips() == [(101, "write")] and "읽지 못했습니다" in e.toasts[-1]
    ctl.setAccess(ctl.session.targets[0].name, "read")
    assert e.recs(a) == [(101, "read")] and e.recs(b) == [(102, "write")]  # B의 기록은 그대로
    ctl._store.load = real
    e.open(b)  # 다시 누르면 열린다
    assert ctl._conv_id == b and e.chips() == [(102, "write")]


def c_no_access(e):
    broken = e.spec(e.wins[0])
    del broken["access"]
    a, b = e.conv(e.spec(e.wins[0], "read")), e.conv(broken)
    e.open(a)
    e.open(b)
    assert e.chips() == [(101, "read")] and "참조 전용" in e.ctl.chat.items[-1]["text"]


def c_refound(e):
    """결정 1: 프로그램을 다시 켜 다시 찾은 창은 기록이 조작이어도 보기만으로 붙고, 사용자가 칩에서 올린 뒤에는 그대로 간다."""
    ctl, w = e.ctl, e.wins[0]
    a, b = e.conv(e.spec(w, hwnd=901, pid=9901)), e.conv()  # 옛 창 번호로 적힌 '조작' 기록
    e.open(a)
    assert e.chips() == [(101, "read")], e.chips()
    assert any("프로그램을 다시 켠 창이라 참조 전용으로 연결했습니다" in t for t in e.texts()), e.texts()
    assert e.recs(a) == [(101, "read")]  # 옛 조작 기록이 남아 나중에 되살아나지 않는다
    e.open(b)
    e.open(a)
    assert e.chips() == [(101, "read")] and e.recs(a) == [(101, "read")]  # 오가도 저절로 올라가지 않는다
    ctl.setAccess(ctl.session.targets[0].name, "write")  # 사용자가 칩에서 조작으로 올림
    e.pump(lambda: e.recs(a) == [(101, "write")], "권한 기록")
    n = len(e.texts())
    e.open(b)
    e.open(a)
    assert e.chips() == [(101, "write")]  # 이제는 적어 둔 바로 그 창이다
    assert not any("프로그램을 다시 켠 창" in t for t in e.texts()[n:])


def c_attach_log(e):
    e.open(e.conv(e.spec(e.wins[0])))
    e.use(103, "read")
    e.pump(lambda: len(e.chips()) == 2 and not e.ctl.attachingHwnds, "창 추가")
    raw = e.C.ATTACH_LOG.read_text(encoding="utf-8")
    rows = [json.loads(x) for x in raw.splitlines()]
    assert "문서" not in raw and "계산기" not in raw and all("title" not in r for r in rows), raw
    assert [r["program"] for r in rows] == ["note", "calc"]


def c_history_off(e):
    ctl = e.ctl
    a = e.conv(e.spec(e.wins[0]))
    e.open(a)
    ctl.settings.history_enabled = False
    e.use(102, "write")
    e.pump(lambda: len(e.chips()) == 2, "끈 동안 추가")
    e.use(103, "write")
    e.pump(lambda: len(e.chips()) == 3, "끈 동안 추가 2")
    e.idle()
    e.wins[:] = [w for w in e.wins if w.hwnd != 102]  # 끈 동안 쓰고 닫은 창
    e.pump(lambda: ctl.refreshWindows() or len(e.chips()) == 2, "닫힌 창 정리")
    assert e.recs(a) == [(101, "write")]
    ctl.settings.history_enabled = True
    e.pump(lambda: ctl.refreshWindows() or len(e.recs(a)) > 1, "다시 켠 뒤")
    assert e.recs(a) == [(101, "write"), (103, "write")]  # 지금 쓰는 창만. 끈 동안 쓰고 닫은 창은 적지 않는다


if __name__ == "__main__":
    import shutil
    import traceback

    root, code = Path(tempfile.mkdtemp(prefix="eww-g8-")), 1
    child = Env(root)
    try:
        globals()["c_" + sys.argv[1]](child)
        code = 0
        print("OK " + sys.argv[1], flush=True)
    except BaseException:  # noqa: BLE001
        traceback.print_exc()
    finally:
        for g in [w.attach_gate for w in child.launched] + list(child.gates.values()):
            if g is not None:
                g.set()
        if not child.closed:
            child.ctl.shutdown()
        shutil.rmtree(root, ignore_errors=True)
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(code)

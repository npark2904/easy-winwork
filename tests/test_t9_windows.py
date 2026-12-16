"""새 창 자동 추가·구멍 막기(2026-12-15): 일반 모드는 고른 창 + 그 창의 팝업 + AI 동작 직후 생긴 같은 프로그램 창만 다룬다.
가짜 창 목록(win32 함수 바꿔 끼우기)으로 시험한다. 창 제목은 가상."""
from __future__ import annotations

import pytest

from easywinwork.automation import generic as G


class FakeDesk:
    def __init__(self):
        self.wins = {100: ("대화방 A", 0), 200: ("대화방 B", 0), 300: ("설정", 100)}  # hwnd: (제목, 주인)
        self.tick = 1

    def install(self, mp):
        w = G.w
        mp.setattr(w, "top_windows", lambda pid=None, visible_only=True: list(self.wins))
        mp.setattr(w, "class_name", lambda h: "Win")
        mp.setattr(w, "rect", lambda h: (0, 0, 300, 200))
        mp.setattr(w, "owner", lambda h: self.wins.get(h, ("", 0))[1])
        mp.setattr(w, "caption", lambda h: self.wins.get(h, ("", 0))[0])
        mp.setattr(w, "IsWindow", lambda h: h in self.wins)
        mp.setattr(w, "last_input_tick", lambda: self.tick)
        # 동작 전 "입력을 받는 창인가" 검사(5차 G23, 6020bcd의 _popup_stop)가 진짜 창 함수를 부르므로 가짜 창에 맞춘다:
        # 목록에 있는 창은 보이고 입력을 받으며 스스로가 맨 위 창이고, 대화 상자 모양(제목 표시줄)은 아니다
        mp.setattr(w, "IsWindowEnabled", lambda h: h in self.wins)
        mp.setattr(w, "IsWindowVisible", lambda h: h in self.wins)
        mp.setattr(w, "root_of", lambda h: h)
        mp.setattr(w, "style", lambda h: 0)


@pytest.fixture
def tb(monkeypatch):
    d = FakeDesk()
    d.install(monkeypatch)
    t = G.GenericToolbox()
    t.frame = t.cur = 100
    t.pid = 7
    t.allowed = {100}
    t._known = set(t._raw_windows())
    # 조작 동작 흉내: 'win_scroll' 대신 쓸 수 있는 가짜 동작 하나를 끼운다
    monkeypatch.setattr(t, "_call_once", lambda name, args: (args.get("fn") or (lambda: None))() or {"ok": True})
    return t, d


def titles(t):
    return [x["title"] for x in t.t_windows()["windows"]]


def test_other_existing_windows_of_same_program_are_hidden_and_refused(tb):
    t, d = tb
    assert titles(t) == ["대화방 A", "설정"]  # B는 사용자가 고르지 않은 창
    assert "고르지 않은 창이 1개" in t.t_windows()["other_windows"]
    assert t.t_use_window(3)["error"]["code"] == "not_found"


def test_window_opened_by_ai_action_is_adopted(tb):
    t, d = tb
    r = t.call("win_click", {"fn": lambda: d.wins.__setitem__(400, ("새 채팅창", 0))})
    assert r["adopted_windows"]["titles"] == ["새 채팅창"]
    assert "새 채팅창" in titles(t)


def test_window_opened_while_user_typed_is_not_adopted(tb):
    t, d = tb

    def user_opens():
        d.wins[500] = ("사용자가 연 창", 0)
        d.tick += 1
    r = t.call("win_click", {"fn": user_opens})
    assert "adopted_windows" not in r and "사용자가 연 창" not in titles(t)


def test_late_window_after_action_is_adopted_but_not_after_user_input(tb):
    t, d = tb
    t.call("win_click", {})
    d.wins[600] = ("늦게 뜬 창", 0)  # 동작이 끝난 뒤 늦게 뜸, 사용자 입력 없음
    r = t.call("win_state", {})
    assert r.get("adopted_windows", {}).get("titles") == ["늦게 뜬 창"]
    t.call("win_click", {})
    d.tick += 1
    d.wins[700] = ("사용자 창", 0)
    t.call("win_state", {})
    assert "사용자 창" not in titles(t)


def test_reading_tools_do_not_adopt(tb):
    t, d = tb
    r = t.call("win_windows", {"fn": lambda: d.wins.__setitem__(800, ("우연한 창", 0))})
    assert "adopted_windows" not in r


# ------------------------------------------------------------------ 다른 프로그램의 새 창(실행층, 두 CLI 공통)
class Probe:
    def __init__(self):
        self.wins = {10: (1000, "시험 프로그램"), 20: (2000, "메신저")}  # 10 = 대상 창(pid 1000)
        self.parent = {3000: 1000, 4000: 555}
        self.tick = 1


def make_exec(access="write"):
    import json as _j

    from easywinwork.agent.toolexec import Target, ToolExecutor
    from test_multi_window import CAT, FW, IO

    pr = Probe()

    class OpenW(FW):
        def __init__(self, tag):
            super().__init__(tag)
            self.opens = None

        def call_tool(self, name, **a):
            self.calls.append((name, a))
            if self.opens:
                self.opens()
            return {"ok": True}

    class WinIO(IO):
        def __init__(self):
            super().__init__()
            self.cards = []

        def ask_window(self, payload):
            self.cards.append(payload)
            return "__none__"

    class Svc:
        def __init__(self):
            self.attached = []

        def candidates(self, hint=""):
            return [{"id": h, "label": t, "title": t, "exe": "", "hit": False, "badges": ""} for h, (p, t) in pr.wins.items() if h != 10]

        def attach(self, hwnd, access):
            self.attached.append((hwnd, access))
            return {"name": pr.wins[hwnd][1]}

    io, wk = WinIO(), OpenW("t")
    ex = ToolExecutor([Target("t", wk, "", generic=True, hwnd=10, access=access)], io, catalogs=CAT)
    ex.windows = Svc()
    ex.probe, ex.parent_of, ex.input_tick = (lambda: dict(pr.wins)), (lambda pid: pr.parent.get(pid, 0)), (lambda: pr.tick)
    return ex, io, wk, pr, _j


def test_program_launched_by_target_is_auto_added_with_same_access():
    ex, io, wk, pr, j = make_exec("write")
    wk.opens = lambda: pr.wins.__setitem__(30, (3000, "뷰어"))
    r = j.loads(ex.run("win_click", {"x": 1, "y": 1}).text)
    assert ex.windows.attached == [(30, "write")] and r["adopted_windows"]["names"] == ["뷰어"]
    assert any("사용 목록에 넣었습니다" in str(e.data) for e in io.events)


def test_other_program_window_is_only_recommended_in_window_card():
    ex, io, wk, pr, j = make_exec()
    wk.opens = lambda: pr.wins.__setitem__(40, (4000, "메일 작성"))  # 이미 실행 중인 다른 프로그램이 연 창(부모가 대상 아님)
    r = j.loads(ex.run("win_click", {"x": 1, "y": 1}).text)
    assert not ex.windows.attached and r["opened_elsewhere"]["titles"] == ["메일 작성"]
    ex.run("request_window", {"reason": "메일 쓰기", "mode": "write"})
    rows = io.cards[-1]["rows"]
    assert rows[0]["title"] == "메일 작성" and rows[0]["hit"] and "방금 열림" in rows[0]["badges"]


def test_nothing_happens_when_user_typed_or_window_is_target_program():
    ex, io, wk, pr, j = make_exec()

    def user():
        pr.wins[40] = (4000, "사용자가 연 창")
        pr.wins[11] = (1000, "대상 프로그램의 새 창")  # 대상 프로그램 자신의 창은 워커가 다룬다
        pr.tick += 1
    wk.opens = user
    r = j.loads(ex.run("win_click", {"x": 1, "y": 1}).text)
    assert "opened_elsewhere" not in r and "adopted_windows" not in r and not ex._recent


def test_late_window_after_action_is_seen_on_next_call():
    ex, io, wk, pr, j = make_exec()
    ex.run("win_click", {"x": 1, "y": 1})
    pr.wins[30] = (3000, "늦게 뜬 뷰어")  # 동작이 끝난 뒤 뜸, 사용자 입력 없음
    ex.run("win_key", {"key": "tab"})
    assert ex.windows.attached == [(30, "write")]

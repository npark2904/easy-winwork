"""6차 17번: 메뉴가 두 번 실행되던 문제(qt_menu)와 크롬 엔진 창(VS Code)에서 키가 글자로 들어가던 문제(vsc_line·vsc_replace).

- 메뉴: 실행했으면 `executed`를 분명히 알리고, 실행 뒤에 남은 메뉴 창을 '새 창·메뉴가 열렸습니다'로 알리지 않으며(그 안내가 AI에게 같은 항목을
  다시 누르게 했다), 같은 항목을 짧은 시간 안에 다시 실행하면 한 번 멈춘다. 판정은 모의 폼이 센 실행 횟수로 한다.
- 키: 크롬 엔진 창은 키 누름만 받아도 글자를 만들어 내므로 글자(WM_CHAR)를 따로 보내면 두 번 들어간다(실측: VS Code에서 137 → ':113377',
  Enter 한 번 → 줄바꿈 두 번). 조합키는 글자를 보내지 않고 실제 입력으로만 보낸다.
창은 이 시험이 띄운 것만 pid로 정리한다. 실제 키보드·마우스는 쓰지 않는다.
"""
from __future__ import annotations

import contextlib
import ctypes
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))

import mock_form as M  # noqa: E402

from easywinwork.automation import generic as G  # noqa: E402
from easywinwork.automation import generic_actions as A  # noqa: E402
from easywinwork.automation import win32 as w  # noqa: E402
from easywinwork.automation.generic import GenericToolbox  # noqa: E402

u32 = ctypes.windll.user32
KINDS = ["winforms", "wpf", "qt"]


@pytest.fixture
def form(tmp_path):
    procs = []

    def start(kind):
        path = tmp_path / (kind + ".json")
        p = subprocess.Popen(M.command(kind, path, 0))
        procs.append(p)
        hwnd = 0
        for _ in range(300):
            hwnd = u32.FindWindowW(None, M.TITLES[kind])
            if hwnd and path.exists():
                break
            time.sleep(0.1)
        assert hwnd and path.exists(), "모의 폼(%s)이 뜨지 않았다" % kind
        time.sleep(0.5)
        g = GenericToolbox()
        g.defer_when_user_active = False
        g.attach(hwnd)
        g.grant_until = time.time() + 600
        return g, path

    yield start
    for p in procs:
        if p.poll() is None:
            subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)


def exports(path, at_least=0, seconds=3.0):
    end = time.time() + seconds
    n = 0
    while time.time() < end:
        st = M.read_state(path)
        n = (st or {}).get("clicks", {}).get("내보내기", 0)
        if n >= at_least:
            break
        time.sleep(0.1)
    return n


# ------------------------------------------------------------------ 메뉴: 실행 알림·남은 메뉴 창·되풀이 막기
@pytest.mark.parametrize("kind", KINDS)
def test_menu_says_it_ran_once_and_a_second_call_stops_before_running_again(form, kind):
    g, path = form(kind)
    g.call("win_menu", {"path": "파일", "list": True})  # 보기만 한 뒤 실행(Qt는 이때 실행 뒤에도 메뉴 창이 잠깐 남았다)
    r = g.call("win_menu", {"path": "파일 > 내보내기"})
    assert r["ok"] and "내보내기" in r["invoked"], r
    assert r["executed"] in (True, "sent"), r  # 접근성은 True(받았다고 답함), 표준 메뉴 메시지는 'sent'(받았는지 모름)
    assert "다시 누르지" in r["hint"], r
    assert "new_windows" not in r and "menu" not in r, r  # 남은 메뉴 창을 '메뉴가 열렸습니다. win_menu로 고르세요'로 알리지 않는다
    assert exports(path, 1) == 1
    # 같은 항목을 다시: 멈춘다(실행하지 않는다)
    again = g.call("win_menu", {"path": "파일 > 내보내기"})
    assert again["ok"] is False and again["error"]["code"] == "repeat" and again["error"]["already_run"] is True, again
    assert "확인하세요" in again["error"]["message"]
    time.sleep(0.8)
    assert exports(path) == 1
    # 멈춘 뒤 같은 호출을 다시 하면 실행된다(정말 한 번 더 해야 하는 경우)
    third = g.call("win_menu", {"path": "파일 > 내보내기"})
    assert third["ok"] and third["executed"] in (True, "sent"), third
    assert exports(path, 2) == 2
    st = M.read_state(path)
    assert M.wrong_targets(st, clicks=("내보내기",)) == 0, st["clicks"]


def test_qt_menu_leaves_no_phantom_popup_in_the_result_even_when_listing_came_first(form):
    """실측 재현: 목록을 본 뒤 실행하면 Qt 메뉴 창이 실행 0.4초 뒤에도 떠 있어 결과에 new_windows·menu가 실렸다."""
    g, path = form("qt")
    for _ in range(3):
        g.call("win_menu", {"path": "파일", "list": True})
        r = g.call("win_menu", {"path": "파일 > 내보내기"})
        assert r["ok"] and r["executed"] is True and "new_windows" not in r and "menu" not in r, r
        g._menu_runs.clear()  # 이 시험은 되풀이 막기가 아니라 결과의 모양을 본다
    assert exports(path, 3) == 3


def test_repeat_guard_rules_without_a_window(monkeypatch):
    g = GenericToolbox()
    g.cur = 0
    assert g._menu_repeat_stop("내보내기") is None  # 아직 실행한 적 없음
    g._menu_ran("내보내기…")
    stop = g._menu_repeat_stop("내보내기")  # 말줄임·단축키 글은 같은 항목으로 본다
    assert stop["error"]["code"] == "repeat"
    assert g._menu_repeat_stop("내보내기") is None  # 한 번만 멈춘다
    assert g._menu_repeat_stop("끝내기") is None  # 다른 항목은 막지 않는다
    g._menu_ran("내보내기")
    real = time.time
    monkeypatch.setattr(time, "time", lambda: real() + A.MENU_REPEAT_SECS + 1)
    assert g._menu_repeat_stop("내보내기") is None  # 시간이 지나면 막지 않는다


def test_asked_name_and_actual_name_both_count_for_the_guard():
    g = GenericToolbox()
    g.cur = 0
    g._menu_ran("export", "내보내기")  # 부분 이름으로 실행해도 실제 항목 이름으로 누르는 것을 막는다
    assert g._menu_repeat_stop("내보내기")["error"]["code"] == "repeat"


# ------------------------------------------------------------------ 키: 크롬 엔진 창
CHROME = "Chrome_WidgetWin_1"


def test_chromium_class_detection():
    for c in ("Chrome_WidgetWin_1", "Chrome_RenderWidgetHostHWND", "Chrome_WidgetWin_0", "CefBrowserWindow"):
        assert G.is_chromium_class(c), c
    for c in ("Notepad", "Edit", "Qt6121QWindowIcon", "WindowsForms10.EDIT.app.0.1", "", None):
        assert not G.is_chromium_class(c), c


def _record_posts(monkeypatch, cls):
    posts = []
    monkeypatch.setattr(w, "class_name", lambda h: cls)
    monkeypatch.setattr(w, "MapVirtualKeyW", lambda vk, t: 1)
    monkeypatch.setattr(w, "post", lambda h, msg, wp, lp: posts.append((msg, wp)))
    return posts


@pytest.mark.parametrize("cls", [CHROME, "Notepad", "Edit", "Qt6121QWindowIcon", "WindowsForms10.EDIT.app.0.1", "ThunderRT6TextBox", "HwndWrapper[x]"])
@pytest.mark.parametrize("vk,ch", [(0x31, ord("1")), (0x41, ord("a")), (0xBE, ord("."))])
def test_printable_keys_send_only_the_char_message_to_every_program(monkeypatch, cls, vk, ch):
    """키 누름과 글자를 같이 보내면 프로그램의 TranslateMessage가 글자를 한 번 더 만들어 두 번 들어간다(5종 프로그램 실측)."""
    posts = _record_posts(monkeypatch, cls)
    GenericToolbox()._post_key(5, vk, ch)
    assert posts == [(0x0102, ch)], posts


@pytest.mark.parametrize("cls", [CHROME, "Notepad", "Qt6121QWindowIcon", "WindowsForms10.EDIT.app.0.1", "ThunderRT6TextBox", "HwndWrapper[x]"])
@pytest.mark.parametrize("vk,ch", [(0x0D, 13), (0x09, 9), (0x20, 32), (0x08, 8), (0x1B, 27), (0x26, None), (0x2E, None), (0x70, None)])
def test_special_keys_send_only_key_down_and_up(monkeypatch, cls, vk, ch):
    """Enter·Tab·Space·Backspace·Esc·방향·Delete·F키: Qt·WPF·크롬 엔진은 글자 메시지로는 받지 않고(Enter 0번, Backspace 안 지워짐), 키 누름은 글자를 스스로 만든다."""
    posts = _record_posts(monkeypatch, cls)
    GenericToolbox()._post_key(5, vk, ch)
    assert posts == [(0x0100, vk), (0x0101, vk)], posts


class _Real:
    def __init__(self):
        self.chords, self.posted = [], []


def _combo_box(monkeypatch, cls, allow_real):
    """_key_combo가 부르는 바깥 부분을 가짜로 갈아 끼운 도구 상자: 창에 닿는 것(글자 보내기·실제 키)만 기록한다."""
    rec = _Real()
    g = GenericToolbox()
    g.allow_real = allow_real
    g.cur = 5
    monkeypatch.setattr(w, "class_name", lambda h: cls)
    monkeypatch.setattr(w, "IsWindow", lambda h: True)
    monkeypatch.setattr(w, "focus", lambda h: None)
    monkeypatch.setattr(w, "chord", lambda *keys: rec.chords.append(keys))
    monkeypatch.setattr(w, "hands_down", lambda: None)
    monkeypatch.setattr(g, "_key_target", lambda control: (5, False))
    monkeypatch.setattr(g, "_secret_target", lambda h: False)
    monkeypatch.setattr(g, "_session_gate", lambda a: None)
    monkeypatch.setattr(g, "_fd_of", lambda h: None)
    monkeypatch.setattr(g, "_key_bound", lambda *a: "")
    monkeypatch.setattr(g, "_raw_windows", lambda: [])
    monkeypatch.setattr(g, "_other_windows", lambda: [])
    monkeypatch.setattr(g, "_adopt", lambda s: None)
    monkeypatch.setattr(g, "_refuse_secret_focus", lambda: None)
    monkeypatch.setattr(g, "_real_input", lambda: contextlib.nullcontext())
    monkeypatch.setattr(g, "_post_key", lambda h, vk, ch: rec.posted.append((vk, ch)))
    monkeypatch.setattr(time, "sleep", lambda s: None)
    return g, rec


@pytest.mark.parametrize("key", ["ctrl+g", "ctrl+h", "ctrl+shift+p", "ctrl+1", "alt+f", "ctrl+shift+f"])
def test_chromium_combo_is_refused_without_typing_anything_when_real_input_is_off(monkeypatch, key):
    g, rec = _combo_box(monkeypatch, CHROME, allow_real=False)
    r = g.t_key(key)
    assert r["error"]["code"] == "needs_foreground" and r["error"]["retry_real"] is True, r
    assert r["error"]["nothing_typed"] is True and "allow_real_input" in r["error"]["setting"], r
    assert "win_click" in r["error"]["message"]  # 접근성·다른 길 안내
    assert not rec.posted and not rec.chords  # 글자도, 실제 키도 보내지 않았다


@pytest.mark.parametrize("key", ["ctrl+g", "ctrl+h", "ctrl+shift+p"])
def test_chromium_combo_goes_by_real_input_only_when_it_is_on(monkeypatch, key):
    g, rec = _combo_box(monkeypatch, CHROME, allow_real=True)
    r = g.t_key(key)
    assert "error" not in r and r.get("real") is True, r
    assert rec.posted == [] and len(rec.chords) == 1, (rec.posted, rec.chords)  # 창 메시지(글자) 없이 실제 입력 한 번


@pytest.mark.parametrize("cls", ["Notepad", "Qt6121QWindowIcon", "WindowsForms10.EDIT.app.0.1", "ThunderRT6TextBox", "HwndWrapper[x]"])
@pytest.mark.parametrize("key", ["ctrl+b", "ctrl+e", "ctrl+z", "alt+d"])
def test_ctrl_alt_letters_are_never_sent_as_window_messages_in_any_program(monkeypatch, cls, key):
    """창 메시지로는 Ctrl·Alt 상태가 안 전해져 칸에 'b'·'ce'가 들어간다(모의 폼 실측). 설정이 꺼져 있으면 글자 없이 거절한다."""
    g, rec = _combo_box(monkeypatch, cls, allow_real=False)
    r = g.t_key(key)
    assert r["error"]["code"] == "needs_foreground" and r["error"]["nothing_typed"] and r["error"]["retry_real"], r
    assert not rec.posted and not rec.chords
    g, rec = _combo_box(monkeypatch, cls, allow_real=True)
    r = g.t_key(key)
    assert "error" not in r and r.get("real") is True and not rec.posted and len(rec.chords) == 1, (r, rec.posted)


@pytest.mark.parametrize("combo,msg", [("ctrl+a", 0x00B1), ("ctrl+c", 0x0301), ("ctrl+x", 0x0300), ("ctrl+v", 0x0302), ("ctrl+z", 0x00C7)])
def test_standard_edit_keeps_the_sure_edit_message_for_ctrl_combos(monkeypatch, combo, msg):
    g, rec = _combo_box(monkeypatch, "Edit", allow_real=False)
    monkeypatch.setattr(G, "_kind", lambda cls, h, by=False: "edit")
    g.cur = 6  # 키를 받는 칸(5)은 창 자신(6)이 아니다
    monkeypatch.setattr(g, "_edit_lines", lambda h: "abc")
    monkeypatch.setattr(g, "allow_paste", True, raising=False)
    monkeypatch.setattr(g, "_paste_blocked_here", lambda: False)
    sent = []
    monkeypatch.setattr(w, "send", lambda h, m, wp, lp, *a: sent.append(m) or 0)
    r = g.t_key(combo)
    assert "error" not in r and sent == [msg] and not rec.posted and not rec.chords, (r, sent)


def test_ctrl_v_on_a_standard_edit_follows_the_clipboard_rules(monkeypatch):
    g, rec = _combo_box(monkeypatch, "Edit", allow_real=False)
    monkeypatch.setattr(G, "_kind", lambda cls, h, by=False: "edit")
    g.cur = 6  # 키를 받는 칸(5)은 창 자신(6)이 아니다
    monkeypatch.setattr(g, "allow_paste", False, raising=False)
    sent = []
    monkeypatch.setattr(w, "send", lambda h, m, wp, lp, *a: sent.append(m) or 0)
    r = g.t_key("ctrl+v")
    assert r["error"]["code"] == "paste_off" and not sent, r


def test_chromium_char_key_reply_says_where_it_went(monkeypatch):
    g, rec = _combo_box(monkeypatch, CHROME, allow_real=False)
    monkeypatch.setattr(g, "_main_edit", lambda: 0)
    r = g.t_key("1")
    assert "error" not in r and "포커스" in r["note"] and rec.posted == [(0x31, ord("1"))], (r, rec.posted)
    r = g.t_key("left")
    assert "error" not in r and "note" not in r  # 방향키 같은 키는 글자를 만들지 않는다


def test_repeat_guard_does_not_stop_a_planned_repeat_inside_an_approved_do_list():
    g = GenericToolbox()
    g.cur = 0
    g._menu_ran("행 추가")
    g._steps = object()  # 동작 목록 실행 중(사용자가 그 목록을 승인함)
    assert g._menu_repeat_stop("행 추가") is None
    g._steps = None
    assert g._menu_repeat_stop("행 추가")["error"]["code"] == "repeat"


# ------------------------------------------------------------------ 키: 실제 모의 폼에서 글자 수·줄바꿈 수(5종 실측의 고정)
@pytest.mark.parametrize("kind", ["winforms", "qt"])
def test_win_key_types_each_digit_once_and_enter_makes_one_line_break(form, kind):
    g, path = form(kind)
    assert g.call("win_click", {"target": "거래처"})["ok"]
    for k in "137":
        assert g.call("win_key", {"key": k})["ok"]
    assert g.call("win_key", {"key": "backspace"})["ok"]
    end = time.time() + 3
    while time.time() < end and M.read_state(path)["fields"]["거래처"] != "13":
        time.sleep(0.1)
    assert M.read_state(path)["fields"]["거래처"] == "13"  # 137 → 113377이던 것이 한 번씩, 지우기도 한 글자
    assert g.call("win_click", {"target": "비고"})["ok"]
    assert g.call("win_key", {"key": "enter"})["ok"]
    end = time.time() + 3
    while time.time() < end and "\n" not in M.read_state(path)["fields"]["비고"]:
        time.sleep(0.1)
    assert M.read_state(path)["fields"]["비고"].replace("\r\n", "\n") == "\n"


def test_win_key_on_a_standard_edit_reports_the_value_it_read_back(form):
    g, path = form("winforms")
    assert g.call("win_click", {"target": "거래처"})["ok"]
    r = g.call("win_key", {"key": "7"})
    assert r["ok"] and r["value"] == "7" and r["chars"] == 1, r
    r = g.call("win_key", {"key": "ctrl+e"})  # 일반 프로그램도 Ctrl 조합을 글자로 보내지 않는다
    assert r["ok"] is False and r["error"]["code"] == "needs_foreground", r
    time.sleep(0.5)
    assert M.read_state(path)["fields"]["거래처"] == "7"


# ------------------------------------------------------------------ 검토 재확인(M3·M4): 붙여넣기 규칙·터미널 Ctrl+C·승인과 실제 입력 순서
TERM_CLASSES = ["ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS", "TscShellContainerClass"]


def _combo_env(monkeypatch, cls, allow_real, exe=""):
    g, rec = _combo_box(monkeypatch, cls, allow_real)
    monkeypatch.setattr(w, "root_of", lambda h: h)  # 가짜 창: 맨 위 창이 곧 자기 자신
    monkeypatch.setattr(G, "adapter_exe_name", lambda h: exe)
    g.allow_paste = True
    return g, rec


@pytest.mark.parametrize("cls", TERM_CLASSES)
@pytest.mark.parametrize("key", ["ctrl+v", "ctrl+shift+v"])
@pytest.mark.parametrize("allow_real", [False, True])
def test_paste_combos_are_blocked_in_command_and_remote_windows_on_the_real_input_path(monkeypatch, cls, key, allow_real):
    """실제 입력 경로로 가는 붙여넣기 조합도 win_type·win_paste_from과 같은 붙여넣기 규칙을 지난다(줄바꿈이 곧 실행, 클립보드가 저쪽 것일 수 있음)."""
    g, rec = _combo_env(monkeypatch, cls, allow_real)
    r = g.t_key(key)
    assert r["error"]["code"] == "paste_blocked" and "retry_real" not in r["error"], r
    assert not rec.chords and not rec.posted


@pytest.mark.parametrize("key", ["ctrl+v", "ctrl+shift+v"])
@pytest.mark.parametrize("allow_real", [False, True])
def test_paste_combos_follow_the_paste_setting_before_asking_for_real_input(monkeypatch, key, allow_real):
    g, rec = _combo_env(monkeypatch, "Notepad", allow_real)
    g.allow_paste = False
    r = g.t_key(key)
    assert r["error"]["code"] == "paste_off" and not rec.chords, r  # 실제 입력을 켜자고 하기 전에 설정이 막는다(켜 봐야 붙지 않는다)
    g.allow_paste = True
    r = g.t_key(key)
    if allow_real:
        assert "error" not in r and r["real"] is True and len(rec.chords) == 1, r
    else:
        assert r["error"]["code"] == "needs_foreground" and r["error"]["retry_real"] and not rec.chords, r


@pytest.mark.parametrize("cls,exe", [("ConsoleWindowClass", ""), ("Notepad", "windowsterminal.exe"), ("Notepad", "cmd.exe"), ("TscShellContainerClass", "")])
def test_ctrl_c_in_a_terminal_needs_approval_every_time(monkeypatch, cls, exe):
    """명령 창·터미널의 Ctrl+C는 실행 중인 일을 끊는다: 실제 입력이 켜져 있어도 그때마다 승인을 받는다."""
    g, rec = _combo_env(monkeypatch, cls, True, exe)
    action = "win_key:CTRL+C 키 입력"
    for n in (1, 2):
        r = g.t_key("ctrl+c")
        assert r["error"]["code"] == "needs_approval" and r["error"]["action"] == action and len(rec.chords) == n - 1, r
        r = g.t_key("ctrl+c", approval=g.approvals.issue(action))
        assert "error" not in r and r["real"] is True and len(rec.chords) == n, r  # 토큰은 한 번만 통한다


def test_ctrl_c_in_an_ordinary_window_is_not_asked(monkeypatch):
    g, rec = _combo_env(monkeypatch, "Notepad", True)
    r = g.t_key("ctrl+c")
    assert "error" not in r and r["real"] is True and len(rec.chords) == 1, r


@pytest.mark.parametrize("cls", ["Notepad", "ThunderRT6TextBox", CHROME])
@pytest.mark.parametrize("key,bound", [("ctrl+s", ""), ("ctrl+w", ""), ("ctrl+e", "'행 삭제' 메뉴")])
def test_needs_real_input_is_refused_before_approval_so_it_cannot_loop(monkeypatch, cls, key, bound):
    """실제 입력이 필요한데 설정이 꺼져 있으면 승인을 묻기 전에 needs_foreground로 돌려준다. 승인 뒤에 거절하면 승인 → 거절 → 다시 승인 →
    다시 거절을 되풀이하고 끝내 실행되지 않는다(실행층은 승인 전에 받은 needs_foreground만 실제 입력 허용으로 이어 준다)."""
    g, rec = _combo_env(monkeypatch, cls, False)
    monkeypatch.setattr(g, "_key_bound", lambda *a: bound)
    for _ in range(2):  # 몇 번을 불러도 승인 요청이 아니라 같은 거절이다
        r = g.t_key(key)
        assert r["error"]["code"] == "needs_foreground" and r["error"]["retry_real"] and r["error"]["nothing_typed"], r
    assert not rec.chords and not rec.posted
    g.allow_real = True  # 실행층이 이 요청 동안 켠 뒤 다시 부르면 그때 승인을 한 번 묻고, 승인하면 실행된다
    r = g.t_key(key, real=True)
    assert r["error"]["code"] == "needs_approval" and not rec.chords, r
    r = g.t_key(key, real=True, approval=g.approvals.issue(r["error"]["action"]))
    assert "error" not in r and r["real"] is True and len(rec.chords) == 1, r
    r = g.t_key(key)  # 승인을 한 번 쓰면 다음 호출은 다시 묻는다(승인은 호출마다)
    assert r["error"]["code"] == "needs_approval", r


def test_ctrl_s_on_a_standard_edit_is_refused_before_approval_too(monkeypatch):
    g, rec = _combo_env(monkeypatch, "ThunderRT6TextBox", False)
    monkeypatch.setattr(G, "_kind", lambda cls, h, by=False: "edit")
    g.cur = 6
    r = g.t_key("ctrl+s")
    assert r["error"]["code"] == "needs_foreground" and not rec.chords, r


class _KeyClient:
    """실행층과 진짜 GenericToolbox(창 접촉만 가짜)를 한 프로세스에서 잇는다: 승인 토큰·실제 입력 한 번 켜기는 워커 코드 그대로."""

    def __init__(self, g):
        self.g, self.requests, self.calls = g, [], []

    def call_tool(self, name, **a):
        self.calls.append((name, dict(a)))
        return self.g.t_key(a["key"], real=bool(a.get("real")), approval=a.get("approval"))

    def request(self, method, **p):
        self.requests.append((method, p))
        if method == "issue_approval":
            return {"token": self.g.approvals.issue(p["action"], p.get("screen", ""))}
        if method == "set_allow_foreground":
            from types import SimpleNamespace

            from easywinwork.automation.worker import Worker
            return Worker.m_set_allow_foreground(SimpleNamespace(tools=SimpleNamespace(), generic=self.g), **p)
        return {}


class _CardIO:
    def __init__(self, ok=True):
        self.ok, self.cards = ok, []

    def event(self, ev):
        pass

    def ask(self, q, options):
        return options[0] if options else ""

    def approve(self, title, lines, reject="action", changes=None):
        self.cards.append(title)
        return self.ok, ""


@pytest.mark.parametrize("key,bound", [("ctrl+s", ""), ("ctrl+e", "'행 삭제' 메뉴")])
def test_executor_turns_on_real_input_first_then_asks_once_and_the_key_goes_out(monkeypatch, key, bound):
    """기본 설정(실제 입력 꺼짐)에서 승인이 필요한 조합키: 실행층이 실제 입력을 켠 뒤 카드를 한 장만 내고, 승인하면 그 키가 실제로 나간다."""
    import json

    from easywinwork.agent import toolexec as TE
    from easywinwork.agent.session import AgentSession

    g, rec = _combo_env(monkeypatch, "Notepad", False)
    monkeypatch.setattr(g, "_key_bound", lambda *a: bound)
    c = _KeyClient(g)
    io = _CardIO(ok=True)
    t = TE.Target("메모 — memo", c, "일반 모드 창", generic=True, access="write", program="Memo")
    ex = TE.ToolExecutor([t], io, catalogs=AgentSession.catalogs())
    ex.augment_request("저장해 줘")
    out = ex.run("win_key", {"key": key})
    r = json.loads(out.text)
    assert "error" not in r and r.get("real") is True, out.text
    assert len(io.cards) == 1, io.cards  # 카드 한 장(승인 거절 되풀이 없음)
    assert len(rec.chords) == 1, rec.chords
    assert ("set_allow_foreground", {"allow": True, "once": True}) in c.requests
    # 첫 호출은 승인 전에 거절돼야 실행층이 이어 준다
    assert c.calls[0][1].get("real") is None and c.calls[1][1].get("real") is True
    # 사용자가 거절하면 키는 나가지 않고 같은 카드를 되풀이해 내지도 않는다
    rec.chords.clear()
    g.allow_real = False
    io.ok, io.cards[:] = False, []
    r = json.loads(ex.run("win_key", {"key": key}).text)
    assert r["error"]["code"] == "user_declined" and len(io.cards) == 1 and not rec.chords, r

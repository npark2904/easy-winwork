"""프로그램 사이 복사해 붙이기(win_paste_from): 순번 비교와 사용자 클립보드 되돌리기가 핵심이다.

사용자 클립보드·키보드는 건드리지 않는다: 클립보드 함수와 실제 입력은 모두 가짜로 바꿔 시험한다(가상 메모장·가짜 엑셀·가짜 워커).
"""
from __future__ import annotations

import contextlib
import json
import time

import pytest

from easywinwork.agent.toolexec import Target, ToolExecutor
from easywinwork.automation import clipcopy as C
from easywinwork.automation import generic as gen
from easywinwork.automation import win32 as w
from easywinwork.automation.generic import GenericToolbox
from test_multi_window import CAT, IO as _IO
from test_r7_generic import _box, note  # noqa: F401  (가상 메모장 장치를 같이 쓴다)


OWN_PID = 100  # 가짜 원본 프로그램의 프로세스 번호
OWN = {OWN_PID}


# ------------------------------------------------------------------ 가짜 클립보드
class Clip:
    """순번이 있는 가짜 시스템 클립보드. 시험이 자기 클립보드로 바꿔 끼운다(사용자 것은 건드리지 않는다)."""

    def __init__(self, snap=None, seq=5):
        self.seq, self.snap, self.puts, self.formats = seq, [] if snap is None else snap, [], [(13, "")]
        self.owner = OWN_PID  # 클립보드 주인(원본 프로그램이면 OWN_PID)
        self.busy = 0  # 앞으로 이만큼은 클립보드가 열리지 않는다(되돌리기가 실패)

    def put(self, items):
        if self.busy > 0:
            self.busy -= 1
            return False
        self.puts.append(list(items))
        self.seq += 1
        return True


@pytest.fixture
def clip(monkeypatch):
    c = Clip()
    monkeypatch.setattr(w, "clipboard_snapshot", lambda: c.snap)
    monkeypatch.setattr(w, "clipboard_put", c.put)
    monkeypatch.setattr(w, "GetClipboardSequenceNumber", lambda: c.seq)
    monkeypatch.setattr(w, "clipboard_format_list", lambda: c.formats)
    monkeypatch.setattr(w, "clipboard_owner_pid", lambda: c.owner)
    monkeypatch.setattr(C, "RESTORE_PAUSE", 0)
    return c


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


# ------------------------------------------------------------------ 순수 함수
@pytest.mark.parametrize("cls,exe,title,ok", [
    ("Notepad", "", "", True), ("OpusApp", "", "", True), ("Chrome_WidgetWin_1", "", "", True), ("rctrl_renwnd32", "", "", True),
    ("XMainFrame", "winword.exe", "", True), ("ApplicationFrameWindow", "applicationframehost.exe", "OneNote for Windows 10", True),
    ("ApplicationFrameWindow", "applicationframehost.exe", "계산기", False),
    ("ThunderRT6FormDC", "legacy.exe", "접수", False), ("#32770", "", "추가", False), ("", "", "", False),
])
def test_ctrl_a_only_for_documents_and_editors(cls, exe, title, ok):
    assert C.ctrl_a_allowed(cls, exe, title) is ok


def test_format_kinds_names_only_kinds():
    assert C.format_kinds([(13, ""), (49300, "HTML Format"), (49301, "Rich Text Format")]) == ["글", "서식 글(HTML)", "서식 글(RTF)"]
    excel = [(13, ""), (49300, "HTML Format"), (2, ""), (49400, "Biff12"), (49401, "Embed Source"), (49402, "Object Descriptor"), (16, "")]
    assert C.format_kinds(excel) == ["글", "서식 글(HTML)", "그림", "오피스 개체"]
    assert C.format_kinds([(8, ""), (49500, "PNG")]) == ["그림"]
    assert C.format_kinds([(15, "")]) == ["파일"]
    assert C.format_kinds([(49999, "Unknown Thing"), (16, "")]) == [] and C.format_kinds(None) == []


def test_wait_seq_change_waits_then_settles(monkeypatch):
    clock = Clock()
    seqs = lambda: 5 if clock.t < 0.3 else (6 if clock.t < 0.4 else 7)  # noqa: E731  엑셀처럼 순번이 여러 번 오른다
    monkeypatch.setattr(w, "GetClipboardSequenceNumber", seqs)
    assert C.wait_seq_change(5, sleep=clock.sleep, clock=clock) == 7
    clock2 = Clock()
    monkeypatch.setattr(w, "GetClipboardSequenceNumber", lambda: 5)
    assert C.wait_seq_change(5, sleep=clock2.sleep, clock=clock2) is None and clock2.t >= C.SEQ_WAIT  # 안 바뀌면 약 2초 뒤 포기


# ------------------------------------------------------------------ ClipKeeper: 순번이 같을 때만 되돌린다
def test_keeper_restores_only_when_seq_is_ours(clip):
    k = C.ClipKeeper()
    snap = [(13, b"u\x00s\x00e\x00r\x00\x00\x00")]
    k.begin(snap)
    clip.seq = 8
    k.arm(8)
    assert k.restore(8) == {"restored": True, "why": "", "restore": "done"} and clip.puts == [snap] and not k.holding
    assert k.restore(8)["why"] == "none"  # 맡은 것은 한 번 되돌리면 버린다
    k.begin(snap)  # 이번에는 그 사이 사용자가 다른 것을 복사했다
    k.arm(clip.seq)
    clip.seq += 1
    n = len(clip.puts)
    assert k.restore() == {"restored": False, "why": "user_copied", "restore": "skipped"} and len(clip.puts) == n and not k.holding


def test_keeper_restores_empty_clipboard_as_empty(clip):
    k = C.ClipKeeper()
    k.begin([])  # 원래 클립보드가 비어 있었다
    k.arm(clip.seq)
    assert k.restore()["restored"] is True and clip.puts == [[]]


def test_keeper_cleanup_runs_before_put_and_does_not_fool_the_seq_check(clip):
    k, order = C.ClipKeeper(), []
    k.begin([(13, b"x")], cleanup=lambda: (order.append("cleanup"), setattr(clip, "seq", clip.seq + 1)))  # 정리가 순번을 올려도
    k.arm(clip.seq)
    assert k.restore()["restored"] is True and clip.puts == [[(13, b"x")]] and order == ["cleanup"]  # 정리 전의 순번으로 비교했다


def test_keeper_drop_keeps_clipboard_and_runs_cleanup(clip):
    k, ran = C.ClipKeeper(), []
    k.begin([(13, b"x")], cleanup=lambda: ran.append(1))
    k.drop()
    assert ran == [1] and clip.puts == [] and not k.holding


def test_keeper_new_begin_settles_the_old_one_by_the_same_rule(clip):
    k = C.ClipKeeper()
    k.begin([(13, b"old")])
    k.arm(clip.seq)  # 되돌리기를 못 부른 채 남아 있다
    k.begin([(13, b"new")])
    assert clip.puts == [[(13, b"old")]]  # 순번이 같았으므로 먼저 되돌렸다
    k.arm(clip.seq)
    clip.seq += 1  # 사용자가 복사했다
    k.begin([(13, b"third")])
    assert clip.puts == [[(13, b"old")]]  # 덮어쓰지 않는다


def test_keeper_expires_by_itself_with_the_same_seq_rule(clip):
    k = C.ClipKeeper(hold=0.05)
    k.begin([(13, b"a")])
    k.arm(clip.seq)
    time.sleep(0.4)
    assert clip.puts == [[(13, b"a")]] and not k.holding  # 60초(여기서는 0.05초) 뒤 스스로 되돌리고 버렸다
    k.begin([(13, b"b")])
    k.arm(clip.seq)
    clip.seq += 1  # 그 사이 사용자가 복사
    time.sleep(0.4)
    assert clip.puts == [[(13, b"a")]] and not k.holding  # 덮어쓰지 않고 버리기만


# ------------------------------------------------------------------ run_copy
def _run(clip, do_copy, keeper=None, owner=OWN, **kw):
    clock = Clock()
    return C.run_copy(keeper or C.ClipKeeper(), do_copy, owner, sleep=clock.sleep, clock=clock, **kw)


def test_run_copy_success_keeps_user_clipboard_for_the_restore(clip):
    snap = [(13, b"user")]
    clip.snap, k = snap, C.ClipKeeper()
    clip.formats = [(13, ""), (49300, "HTML Format")]
    res = _run(clip, lambda: setattr(clip, "seq", clip.seq + 1), k)
    assert res["ok"] and res["seq"] == clip.seq and res["formats"] == ["글", "서식 글(HTML)"] and set(res) == {"ok", "seq", "formats"}
    assert k.holding and clip.puts == []
    assert k.restore(res["seq"])["restored"] is True and clip.puts == [snap]


def test_run_copy_refuses_when_user_has_a_picture_in_the_clipboard(clip):
    clip.snap = None  # clipboard_snapshot이 None: 사용자 그림·파일이 있다
    called = []
    res = _run(clip, lambda: called.append(1))
    assert res["error"]["code"] == "clipboard_in_use" and not called and clip.puts == []


def test_run_copy_when_nothing_was_copied_leaves_user_clipboard_alone(clip):
    k = C.ClipKeeper()
    res = _run(clip, lambda: None, k)  # 순번이 안 바뀐다
    assert res["error"]["code"] == "copy_failed" and clip.puts == [] and not k.holding


def test_run_copy_restores_when_copy_dies_halfway(clip):
    k = C.ClipKeeper()
    clip.snap = [(13, b"user")]

    def half():
        clip.seq += 1
        raise RuntimeError("복사하다 멈춤")
    with pytest.raises(RuntimeError):
        _run(clip, half, k)
    assert clip.puts == [[(13, b"user")]] and not k.holding  # 바뀐 클립보드를 사용자 것으로 되돌렸다
    clip.puts.clear()

    def early():
        raise RuntimeError("클립보드가 바뀌기 전에 실패")
    with pytest.raises(RuntimeError):
        _run(clip, early, k)
    assert clip.puts == [] and not k.holding


@pytest.mark.parametrize("formats,code", [([(15, "")], "copy_files"), ([(49999, "Unknown Thing")], "copy_failed")])
def test_run_copy_restores_when_the_copy_is_not_usable(clip, formats, code):
    clip.snap, clip.formats = [(13, b"user")], formats
    k = C.ClipKeeper()
    res = _run(clip, lambda: setattr(clip, "seq", clip.seq + 1), k)
    assert res["error"]["code"] == code and clip.puts == [[(13, b"user")]] and not k.holding  # 파일은 붙이지 않는다(파일 올리기와 같다)


# ------------------------------------------------------------------ 일반 창(GenericToolbox)
@pytest.fixture
def keys(monkeypatch, clip):
    """실제 입력을 가짜로: 눌린 조합을 기록하고, Ctrl+C면 클립보드가 바뀐다."""
    log = {"chords": [], "sends": [], "copy_on_ctrl_c": True}

    def chord(*k):
        log["chords"].append(k)
        if k == (w.VK_CONTROL, ord("C")) and log["copy_on_ctrl_c"]:
            clip.seq += 1

    monkeypatch.setattr(w, "chord", chord)
    monkeypatch.setattr(w, "hands_down", lambda: None)
    monkeypatch.setattr(w, "focus", lambda h: None)
    monkeypatch.setattr(gen, "PASTE_WAIT", 0)
    monkeypatch.setattr(gen, "PASTE_CONFIRM_MAX", 0)  # 붙은 것을 기다리는 시간(따로 시험한다)
    monkeypatch.setattr(GenericToolbox, "_real_input", contextlib.contextmanager(lambda self: (yield)))
    monkeypatch.setattr(GenericToolbox, "_refuse_secret_focus", lambda self: None)
    monkeypatch.setattr(C, "wait_seq_change", lambda before, **kw: (clip.seq if clip.seq != before else None))
    monkeypatch.setattr(GenericToolbox, "_owner_pids", lambda self: OWN)
    return log


def _src(h, **kw):
    g, _ = _box(h)
    g.allow_real = kw.get("allow_real", True)
    return g


def test_clip_copy_real_input_current_and_all(note, clip, keys, monkeypatch):
    h, _ = note
    g, k = _src(h), C.ClipKeeper()
    clip.snap = [(13, b"user")]
    r = g.clip_copy(k, "current")
    assert r["ok"] and r["real"] and r["formats"] == ["글"] and keys["chords"] == [(w.VK_CONTROL, ord("C"))]
    assert k.holding and k.restore(r["seq"])["restored"] is True  # 되돌리기는 부르는 쪽의 일
    keys["chords"].clear()
    r = g.clip_copy(k, "all")  # 가상 메모장은 문서·글 편집 프로그램으로 알아볼 수 없다
    assert r["error"]["code"] == "select_all_unsafe" and keys["chords"] == [] and not k.holding
    monkeypatch.setattr(gen, "adapter_exe_name", lambda hwnd: "notepad.exe")  # 메모장류로 알아볼 수 있으면 Ctrl+A 뒤 Ctrl+C
    r = g.clip_copy(k, "all")
    assert r["ok"] and keys["chords"] == [(w.VK_CONTROL, ord("A")), (w.VK_CONTROL, ord("C"))]
    k.restore(r["seq"])


def test_clip_copy_without_real_input_setting_asks_for_it_before_touching_anything(note, clip, keys):
    h, _ = note
    g, k = _src(h, allow_real=False), C.ClipKeeper()
    r = g.clip_copy(k, "current")
    assert r["error"]["code"] == "needs_foreground" and r["error"]["retry_real"] is True
    assert keys["chords"] == [] and clip.puts == [] and not k.holding


def test_clip_copy_nothing_selected_is_copy_failed_and_clipboard_untouched(note, clip, keys):
    h, _ = note
    g, k = _src(h), C.ClipKeeper()
    keys["copy_on_ctrl_c"] = False
    r = g.clip_copy(k, "current")
    assert r["error"]["code"] == "copy_failed" and clip.puts == [] and not k.holding


def test_clip_copy_never_copies_in_command_windows(note, clip, keys, monkeypatch):
    h, _ = note
    g, k = _src(h), C.ClipKeeper()
    monkeypatch.setattr(w, "class_name", lambda hh, _orig=w.class_name: "ConsoleWindowClass" if hh == w.root_of(g.cur) else _orig(hh))
    r = g.clip_copy(k, "current")
    assert r["error"]["code"] == "copy_blocked" and keys["chords"] == [] and clip.puts == []  # 명령 창의 Ctrl+C는 실행 중인 일을 끊는다


def test_clip_copy_item_is_for_excel_only_and_bad_select(note, clip, keys):
    h, _ = note
    g, k = _src(h), C.ClipKeeper()
    assert g.clip_copy(k, "current", "A1:B2")["error"]["code"] == "bad_args"
    assert g.clip_copy(k, "everything")["error"]["code"] == "bad_args" and keys["chords"] == []


def test_clip_copy_standard_edit_uses_window_messages_without_keys(note, clip, keys, monkeypatch):
    h, _ = note
    g, k = _src(h), C.ClipKeeper()
    sends = []
    monkeypatch.setattr(g, "_key_target", lambda control: (999, False))
    monkeypatch.setattr(g, "_secret_target", lambda hh: False)
    monkeypatch.setattr(w, "IsWindow", lambda hh: True)
    monkeypatch.setattr(gen, "_kind", lambda cls, hh, _by_name=False: "edit")
    monkeypatch.setattr(w, "class_name", lambda hh: "Edit")
    monkeypatch.setattr(w, "send", lambda hh, msg, wp=0, lp=0, *a, **kw: (sends.append((hh, msg, wp, lp)), clip.__setattr__("seq", clip.seq + 1))[1])
    r = g.clip_copy(k, "all")  # 표준 입력칸은 Ctrl+A 없이도 전체를 복사한다
    assert r["ok"] and "real" not in r and sends == [(999, 0x00B1, 0, -1), (999, 0x0301, 0, 0)] and keys["chords"] == []
    k.restore(r["seq"])


def test_clip_copy_refuses_password_fields(note, clip, keys, monkeypatch):
    h, _ = note
    g, k = _src(h), C.ClipKeeper()
    monkeypatch.setattr(g, "_secret_target", lambda hh: True)
    assert g.clip_copy(k, "current")["error"]["code"] == "secret" and keys["chords"] == []


# ------------------------------------------------------------------ 붙이는 쪽(t_paste_from)
def _shot(W=100, H=80, spots=0):
    img = bytearray(bytes((10, 20, 30, 255)) * (W * H))
    for i in range(spots):
        img[i * 4:i * 4 + 3] = b"\xff\xff\xff"
    return (W, H, bytes(img))


def _dst(h, shots=None):
    g, _ = _box(h)
    g.allow_real = g.allow_paste = True
    it = iter(shots if shots is not None else [_shot(), _shot(spots=3000)])
    g._grab_screen = lambda: next(it)
    return g


PASTE = {"mode": "cursor"}


def test_paste_from_sends_only_ctrl_v_and_never_touches_the_clipboard(note, clip, keys):
    h, _ = note
    g = _dst(h)
    r = g.call("win_paste_from", {**PASTE, "expect_seq": clip.seq})
    assert r["pasted"] is True and r["verified"] == "screen_changed" and r["real"] is True
    assert keys["chords"] == [(w.VK_CONTROL, ord("V"))] and clip.puts == []  # 클립보드를 쓰지도 되돌리지도 않는다(되돌리기는 원본 워커)
    assert "Ctrl+V를 보냈다는 뜻" in r["note"]


def test_paste_from_reports_when_nothing_changed_and_when_text_grew(note, clip, keys):
    h, _ = note
    g = _dst(h, [_shot(), _shot()])
    r = g.call("win_paste_from", {**PASTE, "expect_seq": clip.seq})
    assert r["pasted"] is True and r["verified"] is False and "화면이 바뀌지 않았습니다" in r["warning"]
    g = _dst(h, [_shot(), _shot()])
    texts = iter(["안녕", "안녕 붙인 글"])  # 붙이기 앞뒤로 읽은 글
    g._rich_text = lambda it, hh: next(texts)
    r = g.call("win_paste_from", {**PASTE, "expect_seq": clip.seq})
    assert r["verified"] is True and "warning" not in r
    g = _dst(h, [None, None])
    r = g.call("win_paste_from", {**PASTE, "expect_seq": clip.seq})
    assert r["pasted"] is True and r["verified"] is None and "win_screenshot" in r["hint"]


def test_paste_from_refuses_when_the_clipboard_changed(note, clip, keys):
    h, _ = note
    g = _dst(h)
    r = g.call("win_paste_from", {**PASTE, "expect_seq": clip.seq - 1})  # 복사한 뒤 사용자가 다른 것을 복사했다
    assert r["error"]["code"] == "clipboard_changed" and keys["chords"] == [] and clip.puts == []
    seqs = iter([clip.seq, clip.seq + 1])  # 자리를 잡는 사이에 복사했다: 마지막 순간에 한 번 더 본다
    clip_seq = clip.seq
    import easywinwork.automation.win32 as win
    win.GetClipboardSequenceNumber = lambda: next(seqs, clip_seq + 1)  # monkeypatch가 되돌려 준다(clip 고정이 먼저 걸림)
    r = g.call("win_paste_from", {**PASTE, "expect_seq": clip_seq})
    assert r["error"]["code"] == "clipboard_changed" and all(k != (w.VK_CONTROL, ord("V")) for k in keys["chords"])


def test_paste_from_gates_come_before_anything(note, clip, keys, monkeypatch):
    h, _ = note
    seq = clip.seq
    g = _dst(h)
    g.grant_until = 0.0
    r = g.call("win_paste_from", {**PASTE, "preflight": True})  # 이 창을 처음 조작: 승인이 필요하다(복사 전에 알아낸다)
    assert r["error"]["code"] == "needs_approval"
    g = _dst(h)
    assert g.call("win_paste_from", {**PASTE, "preflight": True}) == {"ok": True, "preflight": True}
    assert keys["chords"] == [] and clip.puts == []  # 점검만 한다
    assert g.call("win_paste_from", PASTE)["error"]["code"] == "bad_args"  # 순번 없이는 붙이지 않는다(실행층만 정한다)
    g.allow_real = False
    assert g.call("win_paste_from", {**PASTE, "expect_seq": seq})["error"]["code"] == "needs_foreground"
    g.allow_real, g.allow_paste = True, False
    assert g.call("win_paste_from", {**PASTE, "expect_seq": seq})["error"]["code"] == "paste_off"
    g.allow_paste = True
    monkeypatch.setattr(g, "_paste_blocked_here", lambda: True)
    assert g.call("win_paste_from", {**PASTE, "expect_seq": seq})["error"]["code"] == "paste_blocked"
    monkeypatch.undo()
    g = _dst(h)
    g.last_point = None
    assert g.call("win_paste_from", {"expect_seq": seq})["error"]["code"] == "no_target"
    assert keys["chords"] == []


def test_paste_from_is_an_act_tool_alone_in_the_tool_list():
    assert "win_paste_from" in gen.TOOL_NAMES and "win_paste_from" in gen.ACT_TOOLS and "win_paste_from" not in gen.READ_ONLY
    assert "paste_from" in GenericToolbox.STEP_ALONE
    spec = dict((n, sc) for n, _, sc in gen.TOOL_SPECS)["win_paste_from"]
    assert spec["required"] == ["window"] and "expect_seq" not in spec["properties"] and "preflight" not in spec["properties"]


# ------------------------------------------------------------------ 엑셀 원본
def _fake_excel(monkeypatch, clip):
    from fake_excel import FakeBook, FakeRange, FakeShape, FakeWindow
    from easywinwork.automation import excel as X

    for cls in (FakeRange, FakeShape):  # 엑셀의 Copy는 클립보드를 바꾼다
        orig = cls.Copy
        monkeypatch.setattr(cls, "Copy", lambda self, *a, _o=orig, **kw: (_o(self, *a, **kw), setattr(clip, "seq", clip.seq + 1))[0])
    book = FakeBook(sheets=("접수", "메모"))
    book.fill("접수", "A1", [["가상상사", 1], ["둘째", 2]])
    book.sheets[0].shapes.append(FakeShape(book.sheets[0], "매출 차트", 3, 3))
    tb = X.ExcelToolbox(window=FakeWindow(book), sleep=lambda s: None)
    monkeypatch.setattr(tb, "_owner_pids", lambda: OWN)
    monkeypatch.setattr(C, "wait_seq_change", lambda before, **kw: (clip.seq if clip.seq != before else None))
    return tb, book


def test_excel_copies_range_chart_selection_and_whole_sheet(monkeypatch, clip):
    tb, book = _fake_excel(monkeypatch, clip)
    k = C.ClipKeeper()
    r = tb.clip_copy(k, "current", "접수!A1:B2")
    assert r["ok"] and r["formats"] == ["글"] and book.app.clip[0] == "range" and book.app.clip[1].Address == "$A$1:$B$2"
    assert k.restore(r["seq"])["restored"] is True and book.app.CutCopyMode is False  # 복사 점선을 끄고 되돌린다
    assert tb.clip_copy(k, "current", "B1")["ok"] and book.app.clip[1].Address == "$B$1"  # 시트 생략: 지금 시트
    k.drop()
    r = tb.clip_copy(k, "current", "'접수'!매출 차트")
    assert r["ok"] and book.app.clip[0] == "shape" and book.app.clip[1].Name == "매출 차트"
    k.drop()
    book.win_selection = book.sheets[0].Range("A2:B2")
    assert tb.clip_copy(k, "current")["ok"] and book.app.clip[1].Address == "$A$2:$B$2"  # 엑셀의 현재 선택
    k.drop()
    assert tb.clip_copy(k, "all")["ok"] and book.app.clip[1].Address == "$A$1:$B$2"  # 지금 시트의 사용 범위
    k.drop()


def test_excel_errors_leave_the_clipboard_alone(monkeypatch, clip):
    tb, book = _fake_excel(monkeypatch, clip)
    k = C.ClipKeeper()
    assert tb.clip_copy(k, "current", "접수!없는도형")["error"]["code"] == "not_found"
    assert tb.clip_copy(k, "current", "없는시트!A1")["error"]["code"] == "no_sheet"
    assert tb.clip_copy(k, "weird")["error"]["code"] == "bad_args"
    book.win_selection = None
    assert tb.clip_copy(k, "current")["error"]["code"] == "no_selection"
    assert clip.puts == [] and not k.holding


def test_excel_copy_that_never_starts_leaves_the_clipboard_alone(monkeypatch, clip):
    tb, book = _fake_excel(monkeypatch, clip)
    clip.snap = [(13, b"user")]
    k = C.ClipKeeper()
    book.app.busy = 99  # 엑셀이 계속 호출을 거절한다: 복사가 시작되지도 않았다
    r = tb.clip_copy(k, "current", "접수!A1")
    assert r["ok"] is False and clip.puts == [] and not k.holding


def test_excel_copy_that_dies_after_changing_the_clipboard_restores_it(monkeypatch, clip):
    from fake_excel import FakeComError, FakeRange

    tb, book = _fake_excel(monkeypatch, clip)
    clip.snap = [(13, b"user")]

    def half(self, *a, **kw):
        clip.seq += 1  # 클립보드를 바꾼 뒤 엑셀이 오류를 낸다
        raise FakeComError(-2147417851, "복사 중 오류")
    monkeypatch.setattr(FakeRange, "Copy", half)
    k = C.ClipKeeper()
    r = tb.clip_copy(k, "current", "접수!A1")
    assert r["ok"] is False and clip.puts == [[(13, b"user")]] and not k.holding


# ------------------------------------------------------------------ 워커(원본 쪽 메서드)
def test_worker_clip_methods_are_privileged_not_tools(monkeypatch, clip):
    from easywinwork.automation.worker import Worker

    wk = Worker(app="generic", log_dir=None, hotkey=False)
    got = []
    wk.mode = "generic"
    monkeypatch.setattr(wk.generic, "clip_copy", lambda keeper, select, item, keys_ok, approval: got.append((keeper, select, item, keys_ok, approval)) or {"ok": True, "seq": 1, "formats": ["글"]})
    assert wk.m_clip_copy(select="all", keys_ok=False)["ok"] and got == [(wk.clip, "all", None, False, None)]
    assert wk.m_clip_copy(window=3, select="current")["error"]["code"] == "unsupported"  # 창을 고르는 워커(내 브라우저)는 지원하지 않는다
    for mode in ("web", "mapped"):
        wk.mode = mode
        assert wk.m_clip_copy()["error"]["code"] == "unsupported"
    wk.mode = "generic"
    wk.stop.stop("시험")
    assert wk.m_clip_copy()["error"]["code"] == "stopped"
    wk.stop.resume()
    assert wk.m_call_tool("clip_copy", {})["ok"] is False  # AI 도구 목록에도 call_tool에도 없다
    assert "clip_copy" not in {d["name"] for d in wk.m_list_tools()}
    # 되돌리기: 순번 비교, JSON으로 보낼 수 있는 결과(내용 없음)
    wk.clip.begin([(13, b"user")])
    wk.clip.arm(clip.seq)
    res = wk.m_clip_restore(seq=clip.seq)
    assert res == {"restored": True, "why": "", "restore": "done"} and json.dumps(res) and clip.puts == [[(13, b"user")]]
    assert wk.m_clip_restore()["why"] == "none"


# ------------------------------------------------------------------ 실행층
class IO(_IO):
    """승인 카드를 기록하고 answer대로 승인·거절하는 입출력."""

    def __init__(self, ok=True):
        super().__init__()
        self.ok, self.cards = ok, []

    def approve(self, title, lines, reject="action"):
        self.cards.append((title, lines))
        return self.ok, ""


class Rec:
    """워커 호출 순서를 기록하는 가짜 워커."""

    def __init__(self, tag, log, **cfg):
        self.tag, self.log, self.cfg = tag, log, cfg
        self.copies = list(cfg.get("copies", []))

    def request(self, method, **p):
        self.log.append((self.tag, method, p))
        if method == "issue_approval":
            return {"token": "tok"}
        if method == "clip_copy":
            if "copy_error" in self.cfg:
                raise self.cfg["copy_error"]
            return self.copies.pop(0) if self.copies else {"ok": True, "seq": 42, "formats": ["서식 글(HTML)", "그림"]}
        if method == "clip_restore":
            if self.cfg.get("restore_error"):
                raise OSError("끊김")
            return self.cfg.get("restore_result", {"restored": True, "why": "", "restore": "done"})
        if method == "set_allow_foreground":
            return {"allow_foreground": True}
        raise AssertionError(method)

    def call_tool(self, name, **a):
        self.log.append((self.tag, name, a))
        if "paste" in self.cfg:
            return self.cfg["paste"](a)
        if a.get("preflight"):
            return {"ok": True, "preflight": True}
        return {"ok": True, "pasted": True, "verified": True}


def make(tmp=None, src_kw=None, dst_kw=None, src_target=None, dst_access="write", src_access="write"):
    log = []
    ex = ToolExecutor([], IO(), catalogs=CAT)
    src, dst = Rec("src", log, **(src_kw or {})), Rec("dst", log, **(dst_kw or {}))
    ex.add_target(Target("원본", src, "원본 창", generic=True, access=src_access, **(src_target or {})))
    ex.add_target(Target("대상", dst, "대상 창", generic=True, access=dst_access))
    return ex, log, src, dst


def run(ex, **kw):
    out = ex.run("win_paste_from", {"program": "대상", "window": "원본", **kw})
    return json.loads(out.text), out


def steps(log):
    return [(t, m if isinstance(m, str) else m) for t, m, _ in log]


def test_executor_copies_pastes_then_restores_in_order():
    ex, log, *_ = make()
    res, out = run(ex, target="본문", expect_seq=999, preflight=False)  # AI가 준 순번은 버린다
    assert res["ok"] and res["pasted"] and res["formats"] == ["서식 글(HTML)", "그림"] and res["clipboard_restored"] is True and not out.is_error
    seq = [(t, m) for t, m, _ in log if m != "issue_approval"]
    assert seq == [("dst", "win_paste_from"), ("src", "clip_copy"), ("dst", "win_paste_from"), ("src", "clip_restore")]
    pre, copy, paste, restore = (a for _, _, a in log)
    assert pre["preflight"] is True and pre["target"] == "본문" and "expect_seq" not in pre
    assert copy == {"select": "current", "item": None, "keys_ok": True}
    assert paste["expect_seq"] == 42 and "preflight" not in paste and paste["target"] == "본문" and "window" not in paste and "select" not in paste
    assert restore == {"seq": 42}
    assert set(res) <= {"ok", "pasted", "verified", "formats", "source", "clipboard_restored", "user_approved"}  # 내용은 결과에 없다


def test_executor_passes_select_and_item_and_allows_a_read_only_source():
    ex, log, *_ = make(src_target={"excel": True}, src_access="read")
    res, _ = run(ex, select="all", item="시트1!A1:D10")
    assert res["ok"]
    assert [a for _, m, a in log if m == "clip_copy"] == [{"select": "all", "item": "시트1!A1:D10", "keys_ok": False}]  # 창 메시지·COM 복사는 읽기라 되고, 실제 키는 keys_ok=False로 막는다


def test_executor_refuses_a_read_only_target_before_any_copy():
    ex, log, *_ = make(dst_access="read")
    res, out = run(ex)
    assert out.is_error and res["error"]["code"] == "read_only_window" and log == []


def test_executor_refuses_sources_it_cannot_copy_from():
    ex, log, *_ = make(src_target={"web": True})
    res, out = run(ex)
    assert res["error"]["code"] == "unsupported" and "web_read_blocks" in res["error"]["message"] and "web_grab_image" in res["error"]["message"] and log == []
    ex, log, *_ = make()
    ex.targets["원본"].generic = False  # 화면 지도 창
    assert run(ex)[0]["error"]["code"] == "unsupported" and log == []
    ex, log, *_ = make()
    assert run(ex, item="A1")[0]["error"]["code"] == "bad_args"  # item은 엑셀 원본만
    assert run(ex, select="전부")[0]["error"]["code"] == "bad_args"
    assert run(ex, window="없는 창")[0]["error"]["code"] == "bad_args"
    out = ex.run("win_paste_from", {"program": "대상"})
    assert json.loads(out.text)["error"]["code"] == "bad_args" and log == []


def test_executor_other_window_kinds_do_not_have_the_tool():
    log = []
    ex = ToolExecutor([], IO(), catalogs=CAT)
    ex.add_target(Target("원본", Rec("src", log), "원본", generic=True))
    ex.add_target(Target("웹", Rec("web", log), "웹", generic=True, web=True))
    ex.add_target(Target("엑셀", Rec("xl", log), "엑셀", generic=True, excel=True))
    for name in ("웹", "엑셀"):
        assert json.loads(ex.run("win_paste_from", {"program": name, "window": "원본"}).text)["error"]["code"] == "wrong_program"
    assert log == []


def test_executor_copy_failure_never_pastes_and_still_restores():
    ex, log, *_ = make(src_kw={"copies": [{"ok": False, "error": {"code": "copy_failed", "message": "복사되지 않았습니다"}}]})
    res, out = run(ex)
    assert out.is_error and res["error"]["code"] == "copy_failed" and res["error"]["source"] == "원본"
    assert [m for _, m, a in log if m == "win_paste_from" and "expect_seq" in a] == []  # 붙이지 않았다
    assert [a for _, m, a in log if m == "clip_restore"] == [{"seq": None}]  # 그래도 되돌리기를 불렀다(워커는 맡은 것이 없다고 답한다)


def test_executor_restores_even_if_the_copy_request_raises():
    ex, log, *_ = make(src_kw={"copy_error": OSError("끊김")})
    res, _ = run(ex)
    assert res["error"]["code"] == "copy_failed" and [a for _, m, a in log if m == "clip_restore"] == [{"seq": None}]


@pytest.mark.parametrize("how", ["error", "raise"])
def test_executor_restores_when_the_paste_fails(how):
    def paste(a):
        if a.get("preflight"):
            return {"ok": True}
        if how == "raise":
            raise TimeoutError("워커 응답 없음")
        return {"ok": False, "error": {"code": "clipboard_changed", "message": "사용자가 다른 것을 복사했습니다"}}
    ex, log, *_ = make(dst_kw={"paste": paste})
    res, out = run(ex)
    assert out.is_error and res["error"]["code"] in ("clipboard_changed", "internal")
    assert [a for _, m, a in log if m == "clip_restore"] == [{"seq": 42}]  # 붙이기가 실패·예외여도 항상 되돌린다


def test_executor_warns_when_restore_could_not_be_called():
    ex, log, *_ = make(src_kw={"restore_error": True})
    res, _ = run(ex)
    assert res["ok"] and "되돌리지 못했을 수" in res["warning"] and "clipboard_restored" not in res


def test_executor_approval_comes_before_the_copy():
    state = {"n": 0}

    def paste(a):
        if a.get("preflight") and not a.get("approval"):
            return {"ok": False, "error": {"code": "needs_approval", "message": "승인 필요", "action": "win_session:'대상' 창에서 클릭·입력을 시작(10분간)"}}
        return {"ok": True, "pasted": True} if not a.get("preflight") else {"ok": True}
    ex, log, *_ = make(dst_kw={"paste": paste})
    res, _ = run(ex)
    assert res["ok"] and res["user_approved"] is True
    order = [(t, m) for t, m, _ in log if m != "issue_approval"]
    assert order[0] == ("dst", "win_paste_from") and order[1] == ("dst", "win_paste_from")  # 승인 카드를 거친 뒤에야
    assert order[2] == ("src", "clip_copy") and order[-1] == ("src", "clip_restore")  # 복사를 시작한다(카드가 뜨는 동안 사용자 클립보드를 잡지 않는다)
    assert [m for _, m, _ in log].count("clip_copy") == 1
    declined = IO()
    declined.approve = lambda title, lines, reject="action": (False, "")
    ex, log, *_ = make(dst_kw={"paste": paste})
    ex.io = declined
    res, _ = run(ex)
    assert res["error"]["code"] == "user_declined" and not [1 for _, m, _ in log if m in ("clip_copy", "clip_restore")]


def test_source_real_keys_are_never_auto_enabled_and_target_is_not_confused():
    need = {"ok": False, "error": {"code": "needs_foreground", "message": "실제 입력 필요", "setting": "allow_real_input", "retry_real": True}}
    ex, log, *_ = make(src_kw={"copies": [need]})
    res, out = run(ex)
    assert out.is_error and res["error"]["code"] == "source_needs_foreground" and "retry_real" not in res["error"]  # 대상의 실제 입력 요구로 읽히지 않는다
    assert res["error"]["setting"] == "allow_real_input" and "켜야" in res["error"]["message"]
    assert [m for _, m, _ in log if m == "set_allow_foreground"] == []  # 앱이 대신 켜지 않는다(요청 한 번 자동 허락 없음)
    assert [m for t, m, _ in log if t == "src"] == ["clip_copy", "clip_restore"]


def test_source_read_only_gets_keys_ok_false_and_the_refusal_is_passed_on():
    refuse = {"ok": False, "error": {"code": "source_read_only", "message": "원본이 참조 전용이라 실제 키로 복사하지 않았습니다. request_window(mode='write')"}}
    ex, log, *_ = make(src_access="read", src_kw={"copies": [refuse]})
    res, out = run(ex)
    assert out.is_error and res["error"]["code"] == "source_read_only" and "request_window" in res["error"]["message"]
    assert [a["keys_ok"] for _, m, a in log if m == "clip_copy"] == [False]
    assert not [1 for _, m, a in log if m == "win_paste_from" and "expect_seq" in a]  # 붙이지 않았다
    ex, log, *_ = make(src_target={"browser": "chrome"})  # 웹 모드가 아닌 브라우저는 읽기만 한다
    run(ex)
    assert [a["keys_ok"] for _, m, a in log if m == "clip_copy"] == [False]
    ex, log, *_ = make()
    run(ex)
    assert [a["keys_ok"] for _, m, a in log if m == "clip_copy"] == [True]


def test_source_first_action_approval_goes_through_the_card_before_copying():
    need = {"ok": False, "error": {"code": "needs_approval", "message": "승인 필요", "action": "win_session:'원본 창' 창에서 클릭·입력을 시작(10분간)"}}
    ex, log, *_ = make(src_kw={"copies": [need]})
    cards = ex.io.cards
    res, _ = run(ex)
    assert res["ok"] and res["user_approved"] is True and len(cards) == 1 and "클릭·입력" in cards[0][0]
    src = [(m, a) for t, m, a in log if t == "src"]
    copies = [a for m, a in src if m == "clip_copy"]
    assert len(copies) == 2 and "approval" not in copies[0] and copies[1]["approval"] == "tok"
    ex, log, *_ = make(src_kw={"copies": [need]})
    ex.io = IO(ok=False)
    res, out = run(ex)
    assert out.is_error and res["error"]["code"] == "user_declined"
    assert [m for t, m, _ in log if t == "src" and m == "clip_copy"] == ["clip_copy"]  # 거절하면 복사를 시키지 않는다
    assert not [1 for _, m, a in log if m == "win_paste_from" and "expect_seq" in a]


def test_executor_target_real_input_retry_runs_the_whole_flow_again():
    calls = {"n": 0}

    def paste(a):
        if a.get("preflight") and not a.get("real"):
            return {"ok": False, "error": {"code": "needs_foreground", "message": "실제 입력 필요", "retry_real": True}}
        return {"ok": True, "pasted": True}
    ex, log, *_ = make(dst_kw={"paste": paste})
    res, _ = run(ex)
    assert res["ok"] and [t for t, m, _ in log if m == "set_allow_foreground"] == ["dst"]
    assert [m for _, m, _ in log].count("clip_copy") == 1


def test_tool_is_in_the_list_for_both_cli_backends():
    ex, *_ = make()
    spec = next(s for s in ex.specs() if s.name == "win_paste_from")
    assert "window" in spec.input_schema["properties"] and "program" in spec.input_schema["properties"] and "approval" not in spec.input_schema["properties"]
    assert "win_paste_from" in ex.target_tools["대상"]
    from easywinwork.agent import prompt
    assert "win_paste_from" in prompt.GENERIC
    from easywinwork.app.controller import TOOL_LABEL
    assert "win_paste_from" in TOOL_LABEL


# ================================================================== 검토 반영 시험
# ---- M1: 복사 성공은 순번 변화만으로 판정하지 않는다(클립보드 주인이 원본 프로그램이어야 한다)
def test_m1_someone_elses_copy_is_not_taken_for_ours_and_not_overwritten(clip):
    clip.snap = [(13, b"old")]
    k = C.ClipKeeper()

    def nothing_selected_but_other_program_copies():
        clip.seq += 1  # 원본은 아무것도 복사하지 못했는데 사용자·클립보드 관리자가 그 사이 복사했다
        clip.owner = 999
    res = _run(clip, nothing_selected_but_other_program_copies, k)
    assert res["error"]["code"] == "copy_failed" and "원본에서 복사된 것이 아닙니다" in res["error"]["message"]
    assert clip.puts == [] and not k.holding  # 붙이지 않았고, 남의 새 복사를 옛 스냅숏으로 덮지도 않았다
    clip.owner = 0  # 주인 창이 없으면 확인할 수 없어 같은 취급
    res = _run(clip, lambda: setattr(clip, "seq", clip.seq + 1), k)
    assert res["error"]["code"] == "copy_failed" and clip.puts == [] and not k.holding


def test_m1_mismatch_keeps_excel_copy_mode_cleanup_out_of_it(clip):
    ran, k = [], C.ClipKeeper()
    clip.owner = 999
    res = _run(clip, lambda: setattr(clip, "seq", clip.seq + 1), k)
    assert res["error"]["code"] == "copy_failed"
    k.begin([(13, b"x")], cleanup=lambda: ran.append(1))
    k.arm(clip.seq)
    clip.seq += 1  # 사용자가 복사: 정리(복사 점선 끄기)가 그 복사를 해치지 않게 하지 않는다
    assert k.restore()["why"] == "user_copied" and ran == []


def test_m1_dying_copy_with_a_foreign_owner_is_not_restored_over_it(clip):
    clip.snap = [(13, b"old")]
    k = C.ClipKeeper()

    def half():
        clip.seq += 1
        clip.owner = 999
        raise RuntimeError("복사하다 멈춤")
    with pytest.raises(RuntimeError):
        _run(clip, half, k)
    assert clip.puts == [] and not k.holding


def test_m1_seq_is_read_before_the_snapshot_and_a_changed_one_is_retaken(clip, monkeypatch):
    takes = []

    def snap():
        takes.append(clip.seq)
        if len(takes) == 1:  # 뜨는 사이 사용자가 복사했다
            clip.seq += 1
            return [(13, b"stale")]
        return [(13, b"fresh")]
    monkeypatch.setattr(w, "clipboard_snapshot", snap)
    k = C.ClipKeeper()
    res = _run(clip, lambda: setattr(clip, "seq", clip.seq + 1), k)
    assert res["ok"] and len(takes) == 2
    assert k.restore(res["seq"])["restored"] is True and clip.puts == [[(13, b"fresh")]]  # 옛 스냅숏이 아니라 다시 뜬 것으로 되돌린다
    clip.puts.clear()
    monkeypatch.setattr(w, "clipboard_snapshot", lambda: (setattr(clip, "seq", clip.seq + 1), [(13, b"x")])[1])  # 계속 바뀌는 클립보드
    res = _run(clip, lambda: None, C.ClipKeeper())
    assert res["error"]["code"] == "clipboard_busy" and clip.puts == []


def test_m1_generic_source_refuses_a_copy_owned_by_another_program(note, clip, keys):
    h, _ = note
    g, k = _src(h), C.ClipKeeper()
    clip.owner = 4242
    r = g.clip_copy(k, "current")
    assert r["error"]["code"] == "copy_failed" and clip.puts == [] and not k.holding


def test_m1_owner_pids_include_children_for_store_apps(monkeypatch):
    kids = {1: [2, 3]}
    pids = {1: 10, 2: 20, 3: 30}
    monkeypatch.setattr(w, "children", lambda h: kids.get(h, []))
    monkeypatch.setattr(w, "pid_of", lambda h: pids.get(h, 0))
    assert w.window_pids(1) == {10, 20, 30} and w.window_pids(0) == set()


# ---- M2: 되돌릴 때 클립보드가 열리지 않아도 보관한 사용자 클립보드를 버리지 않는다
def test_m2_busy_restore_retries_and_keeps_the_snapshot(clip):
    k = C.ClipKeeper()
    snap = [(13, b"user")]
    k.begin(snap)
    k.arm(clip.seq)
    clip.busy = 2  # 두 번 열리지 않다가 열린다
    assert k.restore() == {"restored": True, "why": "", "restore": "done"} and clip.puts == [snap] and not k.holding
    k.begin(snap)
    k.arm(clip.seq)
    clip.busy = 99  # 계속 안 열린다: 버리지 않고 보관한 채 시도 중으로 알린다
    clip.puts.clear()
    res = k.restore()
    assert res == {"restored": False, "why": "busy", "restore": "pending"} and k.holding and clip.puts == []
    clip.busy = 0  # 클립보드를 쓰던 프로그램이 닫았다: 시계가 다시 시도해 되돌린다
    k._tick()
    assert clip.puts == [snap] and not k.holding
    k.begin(snap)
    k.arm(clip.seq)
    clip.busy = 99
    assert k.restore()["restore"] == "pending"
    clip.seq += 1  # 기다리는 사이 사용자가 복사했다: 덮어쓰지 않고 그만둔다
    assert k.restore()["why"] == "user_copied" and not k.holding


def test_m2_gives_up_only_at_the_end_of_the_hold(clip):
    k = C.ClipKeeper(hold=0.05)
    k.begin([(13, b"user")])
    k.arm(clip.seq)
    clip.busy = 10 ** 6
    time.sleep(0.5)  # 시계가 계속 다시 시도하다 60초(여기서는 0.05초)가 지나면 끝낸다
    assert not k.holding and clip.puts == []
    k2 = C.ClipKeeper()
    k2.begin([(13, b"user")])
    k2.arm(clip.seq)
    assert k2.restore(final=True)["restore"] == "failed" and not k2.holding
    k2._reset()


def test_m2_a_new_copy_settles_the_pending_one_first(clip):
    k = C.ClipKeeper()
    k.begin([(13, b"old")])
    k.arm(clip.seq)
    clip.busy = 99
    assert k.restore()["restore"] == "pending"
    clip.busy = 0
    k.begin([(13, b"new")])  # 새 복사가 시작되면 앞의 것을 먼저 같은 규칙으로 정리한다
    assert clip.puts == [[(13, b"old")]]
    k._reset()


def test_m2_format_list_busy_is_not_taken_for_unknown_formats(clip):
    clip.snap = [(13, b"user")]
    clip.formats = None  # 클립보드를 열 수 없다
    k = C.ClipKeeper()
    res = _run(clip, lambda: setattr(clip, "seq", clip.seq + 1), k)
    assert res["error"]["code"] == "clipboard_busy" and clip.puts == [[(13, b"user")]]  # 사용자 것은 되돌렸다


def test_m2_executor_reports_pending_and_failed_restores_even_on_errors():
    for state, word in (("pending", "계속 다시 시도"), ("failed", "끝내 되돌리지 못했습니다")):
        bad = {"restored": False, "why": "busy", "restore": state}
        ex, log, *_ = make(src_kw={"restore_result": bad})
        res, out = run(ex)
        assert res["ok"] and res["clipboard_restore"] == state and word in res["warning"] and res["clipboard_restored"] is False
        def paste(a):
            return {"ok": True} if a.get("preflight") else {"ok": False, "error": {"code": "foreground_failed", "message": "창을 앞으로 가져오지 못했습니다"}}
        ex, log, *_ = make(src_kw={"restore_result": bad}, dst_kw={"paste": paste})
        res, out = run(ex)
        assert out.is_error and res["error"]["code"] == "foreground_failed" and word in res["warning"]  # S1: 실패 결과에도 되돌리기 상태가 실린다


def test_s1_failed_paste_still_tells_a_user_copy_was_kept_and_restore_call_loss():
    def paste(a):
        return {"ok": True} if a.get("preflight") else {"ok": False, "error": {"code": "clipboard_changed", "message": "클립보드가 바뀌었습니다"}}
    ex, log, *_ = make(src_kw={"restore_result": {"restored": False, "why": "user_copied", "restore": "skipped"}}, dst_kw={"paste": paste})
    res, out = run(ex)
    assert out.is_error and res["clipboard_restored"] is False and "그대로 두었습니다" in res["clipboard_note"]
    ex, log, *_ = make(src_kw={"restore_error": True}, dst_kw={"paste": paste})
    res, out = run(ex)
    assert out.is_error and "되돌리지 못했을 수" in res["warning"]
    assert "사용자 클립보드는 건드리지 않았습니다" not in json.dumps(res, ensure_ascii=False)


# ---- M3: 엑셀 원본의 현재 선택은 이 창(통합 문서)의 것
def test_m3_current_selection_is_this_windows_not_the_active_window(monkeypatch, clip):
    from fake_excel import FakeApp, FakeBook, FakeWindow

    tb, book = _fake_excel(monkeypatch, clip)
    other = FakeBook(name="다른.xlsx", sheets=("딴시트",), app=book.app)
    other.fill("딴시트", "A1", [["다른 문서", 9]])
    k = C.ClipKeeper()
    book.win_selection = book.sheets[0].Range("A1:B1")
    book.app.selection = other.sheets[0].Range("A1:B1")  # 엑셀의 '활성 창'은 다른 통합 문서다
    r = tb.clip_copy(k, "current")
    assert r["ok"] and book.app.clip[1].ws.wb is book  # 이 창의 선택을 복사했다
    k.drop()
    book.win_selection = other.sheets[0].Range("A1:B1")  # 이 창에 붙은 통합 문서가 아닌 곳의 선택이 되면 오류
    r = tb.clip_copy(k, "current")
    assert r["error"]["code"] == "wrong_book" and clip.puts == [] and not k.holding


# ---- M4: 원본에 실제 키를 보내는 길은 조작 도구와 같은 장치를 거친다
def test_m4_read_only_source_gets_no_real_keys_but_message_copy_still_works(note, clip, keys, monkeypatch):
    h, _ = note
    g, k = _src(h), C.ClipKeeper()
    r = g.clip_copy(k, "current", None, False)
    assert r["error"]["code"] == "source_read_only" and "request_window" in r["error"]["message"]
    assert keys["chords"] == [] and clip.puts == [] and not k.holding
    sends = []
    monkeypatch.setattr(g, "_key_target", lambda control: (999, False))
    monkeypatch.setattr(g, "_secret_target", lambda hh: False)
    monkeypatch.setattr(w, "IsWindow", lambda hh: True)
    monkeypatch.setattr(gen, "_kind", lambda cls, hh, _by_name=False: "edit")
    monkeypatch.setattr(w, "class_name", lambda hh: "Edit")
    monkeypatch.setattr(w, "send", lambda hh, msg, wp=0, lp=0, *a, **kw: (sends.append(msg), clip.__setattr__("seq", clip.seq + 1))[1])
    r = g.clip_copy(k, "current", None, False)  # 창 메시지 복사는 읽기라 참조 전용이어도 된다
    assert r["ok"] and sends == [0x0301] and keys["chords"] == []
    k.restore(r["seq"])


def test_m4_real_keys_need_the_setting_then_the_first_action_approval(note, clip, keys):
    h, _ = note
    g, k = _src(h, allow_real=False), C.ClipKeeper()
    g.grant_until = 0.0
    assert g.clip_copy(k, "current")["error"]["code"] == "needs_foreground"  # 설정이 꺼져 있으면 자동으로 켜지 않고 알린다
    g.allow_real = True
    r = g.clip_copy(k, "current")  # 설정이 켜져 있어도 이 창의 첫 조작 승인이 없으면 키를 보내지 않는다
    assert r["error"]["code"] == "needs_approval" and r["error"]["action"].startswith("win_session:")
    assert keys["chords"] == [] and clip.puts == [] and not k.holding
    tok = g.approvals.issue(r["error"]["action"], "")
    r = g.clip_copy(k, "current", None, True, tok)
    assert r["ok"] and keys["chords"] == [(w.VK_CONTROL, ord("C"))]
    k.restore(r["seq"])
    assert g.clip_copy(k, "current")["ok"]  # 승인한 10분 안에는 다시 묻지 않는다
    k.drop()


def test_s3_unexpected_popup_stops_the_real_key_copy(note, clip, keys, monkeypatch):
    h, _ = note
    g, k = _src(h), C.ClipKeeper()
    monkeypatch.setattr(g, "_popup_stop", lambda: gen._err("popup_open", "다른 창이 떠 있습니다"))
    assert g.clip_copy(k, "current")["error"]["code"] == "popup_open" and keys["chords"] == [] and not k.holding


def test_s4_terminal_programs_are_never_copied_from(note, clip, keys, monkeypatch):
    h, _ = note
    g, k = _src(h), C.ClipKeeper()
    monkeypatch.setattr(gen, "adapter_exe_name", lambda hwnd: "WindowsTerminal.exe")
    assert g.clip_copy(k, "current")["error"]["code"] == "copy_blocked" and keys["chords"] == [] and clip.puts == []


# ---- S6: 가상 파일(아웃룩 메일·압축 파일 속 파일)도 파일
def test_s6_virtual_files_count_as_files(clip):
    entries = [(13, ""), (49400, "FileGroupDescriptorW"), (49401, "FileContents")]
    assert C.KIND_FILES in C.format_kinds(entries)
    clip.snap, clip.formats = [(13, b"user")], entries
    k = C.ClipKeeper()
    res = _run(clip, lambda: setattr(clip, "seq", clip.seq + 1), k)
    assert res["error"]["code"] == "copy_files" and clip.puts == [[(13, b"user")]]


# ---- L2: 대상이 붙인 것을 확인할 때까지(상한 약 5초) 되돌리기를 미룬다
def _late_shots(changes_at: int):
    """붙이기 전 화면 하나, 이후 changes_at번째 찍을 때부터 바뀐 화면."""
    n = {"i": 0}

    def grab():
        n["i"] += 1
        return _shot() if n["i"] <= changes_at else _shot(spots=3000)
    return grab, n


def test_l2_waits_until_the_paste_is_seen_then_reports_how_long(note, clip, keys, monkeypatch):
    h, _ = note
    monkeypatch.setattr(gen, "PASTE_CONFIRM_MAX", 2.0)
    monkeypatch.setattr(gen, "PASTE_CONFIRM_STEP", 0.05)
    g = _dst(h)
    grab, n = _late_shots(changes_at=4)  # 붙이기 전 1번, 붙인 뒤 첫 확인 그대로, 몇 번 뒤에 바뀜
    g._grab_screen = grab
    r = g.call("win_paste_from", {**PASTE, "expect_seq": clip.seq})
    assert r["pasted"] is True and r["verified"] == "screen_changed" and r["waited"] > 0 and "확인하려고" in r["paste_wait"]
    assert "끝내" not in r["paste_wait"] and n["i"] >= 5  # 늦게 바뀌는 것을 기다려 봤다


def test_l2_gives_up_after_the_limit_and_says_it_could_not_confirm(note, clip, keys, monkeypatch):
    h, _ = note
    monkeypatch.setattr(gen, "PASTE_CONFIRM_MAX", 0.3)
    monkeypatch.setattr(gen, "PASTE_CONFIRM_STEP", 0.1)
    g = _dst(h)
    g._grab_screen = lambda: _shot()  # 끝내 안 바뀐다
    t0 = time.time()
    r = g.call("win_paste_from", {**PASTE, "expect_seq": clip.seq})
    assert time.time() - t0 < 3 and r["verified"] is False and "끝내 붙은 것을 확인하지 못했습니다" in r["paste_wait"] and "원래 클립보드" in r["paste_wait"]
    g = _dst(h)
    g._grab_screen = lambda: None  # 화면을 찍을 수 없으면 기다려도 소용없어 기다리지 않는다
    r = g.call("win_paste_from", {**PASTE, "expect_seq": clip.seq})
    assert r["verified"] is None and "waited" not in r

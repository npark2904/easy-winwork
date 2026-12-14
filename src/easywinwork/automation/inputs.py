"""칸 종류별 입력 방식과 읽기 방식.

입력 방식마다 대상 프로그램이 "내부 값"까지 반영하는지가 다르다(VB6 이벤트 특성).
어떤 방식이 어디까지 반영되는지는 scripts/run_input_matrix.py로 측정해 doc/specs/input_matrix.md에 기록한다.
도구(tools.py)는 칸 종류별 기본 방식(DEFAULT)을 쓰고, 화면 지도의 `input.method`로 바꿀 수 있다.
"""
from __future__ import annotations

import ctypes
import datetime as dt
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Callable

from . import win32 as w


@dataclass
class ForegroundPolicy:
    """실제 키보드·마우스 입력(SendInput)을 쓸지. 이 방식은 대상 창을 맨 앞으로 가져오므로 기본은 금지.

    사용자가 허용한 경우에만(allow=True) 쓴다. 썼으면 used=True가 되고, 도구 호출이 끝나면 원래 맨 앞 창을 되돌린다.
    """
    allow: bool = False
    used: bool = False


@dataclass
class Ctx:
    form: int  # 칸이 속한 폼(포커스를 옮길 곳)
    frame: int  # 최상위 창(캡처·전경)
    settle: float = 0.15  # Post 후 대상이 처리할 시간
    fg: ForegroundPolicy = field(default_factory=ForegroundPolicy)


class InputError(RuntimeError):
    pass


class ForegroundNeeded(InputError):
    """이 방식은 대상 창을 맨 앞으로 가져와야 하는데 허용되지 않음."""


# ---------------------------------------------------------------- 공통
def _settle(ctx: Ctx):
    time.sleep(ctx.settle)


def focus_away(ctx: Ctx):
    """포커스를 폼으로 옮겨 LostFocus 이벤트를 일으킨다."""
    w.focus(ctx.form)


def select_all(h):
    w.send(h, w.EM_SETSEL, 0, -1)


@contextmanager
def foreground(ctx: Ctx):
    """실제 키 입력 구간. 허용됐을 때만, 사용자가 입력을 멈춘 뒤 대상 창을 맨 앞으로 가져온다.

    구간 안의 SendInput은 대상 창이 계속 맨 앞일 때만 나간다(사용자가 다른 창을 고르면 ForegroundLost로 멈춤).
    """
    if not ctx.fg.allow:
        raise ForegroundNeeded("이 방식은 대상 창을 화면 맨 앞으로 가져와 실제 키 입력을 해야 합니다(사용자 허용 필요).")
    with w.announce_real_input():
        if not w.wait_user_idle(0.7, 5.0):
            raise InputError("사용자가 키보드·마우스를 쓰고 있어 실제 키 입력을 미뤘습니다. 잠시 뒤 다시 시도하세요.")
        ctx.fg.used = True
        if not w.force_foreground(ctx.frame):
            raise InputError("대상 창을 앞으로 가져오지 못함")
        with w.fg_guard(ctx.frame):
            yield


# ---------------------------------------------------------------- 글자 칸 (TextBox)
def text_settext(h, value, ctx):
    w.set_text(h, value)


def text_settext_focus(h, value, ctx):
    """포커스 → WM_SETTEXT → 포커스 이동(LostFocus). VB6 Change·LostFocus 모두 발생."""
    w.focus(h)
    w.set_text(h, value)
    focus_away(ctx)
    _settle(ctx)


def text_chars(h, value, ctx):
    """포커스 → 전체 선택 → WM_CHAR(메시지) → 포커스 이동. KeyPress 검사를 거친다."""
    w.focus(h)
    select_all(h)
    w.post(h, w.WM_CHAR, 8, 1)  # 선택 영역 지우기
    w.post_chars(h, value)
    _settle(ctx)
    focus_away(ctx)
    _settle(ctx)


def text_sendinput(h, value, ctx):
    """실제 키보드 입력(SendInput). 대상 창이 맨 앞에 있어야 한다(허용된 경우만)."""
    with foreground(ctx):
        w.focus(h)
        select_all(h)
        w.key(w.VK_DELETE)
        w.type_unicode(value)
    _settle(ctx)
    focus_away(ctx)
    _settle(ctx)


def text_uia(h, value, ctx):
    """UI Automation ValuePattern.SetValue."""
    uia_set_value(h, value)
    _settle(ctx)


_UIA = {}


def _uia():
    import threading

    key = threading.get_ident()
    if key not in _UIA:
        import comtypes
        import comtypes.client

        comtypes.CoInitialize()
        comtypes.client.GetModule("UIAutomationCore.dll")
        from comtypes.gen import UIAutomationClient as U

        _UIA[key] = (U, comtypes.client.CreateObject(U.CUIAutomation, interface=U.IUIAutomation))
    return _UIA[key]


def uia_set_value(h, value):
    U, auto = _uia()
    el = auto.ElementFromHandle(h)
    pat = el.GetCurrentPattern(10002)  # UIA_ValuePatternId
    if not pat:
        raise InputError("ValuePattern 없음")
    pat.QueryInterface(U.IUIAutomationValuePattern).SetValue(value)


def read_text(h, ctx=None) -> str:
    if w.is_password(h):
        return "(비밀번호 칸)"
    return w.get_text(h)


# ---------------------------------------------------------------- 콤보
def combo_find(h, option: str) -> int:
    items = w.combo_items(h)
    if option in items:
        return items.index(option)
    from .screenmap import norm

    hits = [i for i, t in enumerate(items) if norm(t) == norm(option)]
    if len(hits) == 1:
        return hits[0]
    hits = [i for i, t in enumerate(items) if norm(option) and norm(option) in norm(t)]
    if len(hits) == 1:
        return hits[0]
    raise InputError("목록에 없는 값: %r (항목: %s)" % (option, ", ".join(x for x in items if x)))


def combo_setcursel(h, value, ctx):
    w.send(h, w.CB_SETCURSEL, combo_find(h, value))


def notify_selchange(h):
    parent = w.hv(w.GetParent(h))
    cid = w.GetDlgCtrlID(h)
    w.send(parent, w.WM_COMMAND, (w.CBN_SELCHANGE << 16) | (cid & 0xFFFF), h)


def combo_setcursel_notify(h, value, ctx):
    """CB_SETCURSEL + 부모에게 CBN_SELCHANGE 통지(VB6 Click 이벤트)."""
    w.send(h, w.CB_SETCURSEL, combo_find(h, value))
    notify_selchange(h)
    _settle(ctx)


def combo_keys(h, value, ctx):
    """포커스 → Home → Down×n (메시지). 콤보가 선택 변경 이벤트를 스스로 낸다."""
    idx = combo_find(h, value)
    w.focus(h)
    w.post_key(h, w.VK_HOME)
    for _ in range(idx):
        w.post_key(h, w.VK_DOWN)
    _settle(ctx)


def combo_sendinput(h, value, ctx):
    idx = combo_find(h, value)
    with foreground(ctx):
        w.focus(h)
        w.key(w.VK_HOME)
        for _ in range(idx):
            w.key(w.VK_DOWN)
    _settle(ctx)


def read_combo(h, ctx=None) -> str:
    i = w.combo_index(h)
    if i < 0:
        return w.get_text(h)
    items = w.combo_items(h)
    return items[i] if i < len(items) else ""


# ---------------------------------------------------------------- 날짜 (DTPicker)
def parse_date(value) -> dt.date:
    if isinstance(value, dt.date):
        return value
    s = str(value).strip().replace(".", "-").replace("/", "-")
    if len(s) == 8 and s.isdigit():
        s = "%s-%s-%s" % (s[:4], s[4:6], s[6:])
    try:
        return dt.date.fromisoformat(s)
    except ValueError:
        raise InputError("날짜 형식 오류: %r (예: 2026-12-31)" % value) from None


def date_settext(h, value, ctx):
    w.set_text(h, parse_date(value).isoformat())


def date_keys(h, value, ctx):
    """포커스 → Home(연도 칸) → 숫자 8자리(WM_CHAR)."""
    d = parse_date(value)
    w.focus(h)
    w.post_key(h, w.VK_HOME)
    w.post_chars(h, d.strftime("%Y%m%d"))
    _settle(ctx)


def date_sendinput(h, value, ctx):
    d = parse_date(value)
    with foreground(ctx):
        w.focus(h)
        w.key(w.VK_HOME)
        w.type_unicode(d.strftime("%Y%m%d"))
    _settle(ctx)


def read_date(h, ctx=None) -> str:
    return w.get_text(h)


# ---------------------------------------------------------------- 체크 (AfxWnd40)
def check_state(h, ctx: Ctx) -> bool:
    """체크 상자 안쪽의 어두운 픽셀 비율로 판단(메시지로는 상태를 읽을 수 없음)."""
    fw, fh, img = w.capture(ctx.frame)
    fx, fy, _, _ = w.rect(ctx.frame)
    x, y, cw, ch = w.rect(h)
    b = min(13, ch)
    top = y - fy + (ch - b) // 2
    cw2, ch2, part = w.crop(fw, fh, img, x - fx + 3, top + 3, b - 6, b - 6)
    return w.dark_ratio(cw2, ch2, part) > 0.12


def read_check(h, ctx) -> bool:
    return check_state(h, ctx)


def check_bm_click(h, on, ctx):
    if check_state(h, ctx) != on:
        w.post(h, w.BM_CLICK)
        _settle(ctx)


def check_msg_click(h, on, ctx):
    """마우스 메시지 클릭(상태가 다를 때만)."""
    if check_state(h, ctx) != on:
        _, _, _, ch = w.rect(h)
        w.post_click(h, 5, ch // 2)
        _settle(ctx)


def check_space(h, on, ctx):
    if check_state(h, ctx) != on:
        w.focus(h)
        w.post_key(h, w.VK_SPACE)
        _settle(ctx)


def check_sendinput(h, on, ctx):
    if check_state(h, ctx) != on:
        with foreground(ctx):
            x, y, _, ch = w.rect(h)
            w.mouse_click(x + 5, y + ch // 2)
        _settle(ctx)


# ---------------------------------------------------------------- 버튼·클릭
def button_bm_click(h, _value, ctx):
    w.post(h, w.BM_CLICK)


def click_msg(h, x, y, ctx):
    w.post_click(h, x, y)


def click_sendinput(h, x, y, ctx):
    with foreground(ctx):
        sx, sy = w.client_to_screen(h, x, y)
        old = w.POINT()
        w.GetCursorPos(ctypes.byref(old))
        w.mouse_click(sx, sy)
        time.sleep(0.05)
        w.SetCursorPos(old.x, old.y)


# ---------------------------------------------------------------- 그리드 읽기 (Ctrl+C → 클립보드)
def _ctrl_c_post(h, ctx):
    w.focus(h)
    w.post(h, w.WM_KEYDOWN, ord("C"), 1)


def _ctrl_c_attach(h, ctx):
    """대상 스레드와 입력 상태를 공유한 채 Ctrl 상태를 눌림으로 바꾸고 C 키 메시지를 보낸다.

    바뀌는 키 상태는 대상 프로그램 스레드의 것뿐이다. 대상이 뒤에 있으면 사용자의 키 입력과 섞이지 않는다.
    대상이 맨 앞이면 사용자가 그 창에 치는 키와 섞일 수 있으므로, 사용자가 입력을 멈출 때까지 기다린다.
    """
    if w.pid_of(w.fg()) == w.pid_of(h) and not w.wait_user_idle(0.5, 5.0):
        raise InputError("사용자가 대상 프로그램에 입력하는 중이라 표 복사를 미뤘습니다. 잠시 뒤 다시 시도하세요.")
    with w.attached(h):
        w.SetFocus(h)
        time.sleep(0.05)  # AttachThreadInput 직후에는 키 상태가 초기화되므로 잠시 기다린다
        st = (ctypes.c_ubyte * 256)()
        w.GetKeyboardState(st)
        old = st[w.VK_CONTROL]
        st[w.VK_CONTROL] = old | 0x80
        w.SetKeyboardState(st)
        try:
            w.send(h, w.WM_KEYDOWN, ord("C"), 1)
        finally:
            st[w.VK_CONTROL] = old
            w.SetKeyboardState(st)


def _ctrl_c_sendinput(h, ctx):
    with foreground(ctx):
        w.focus(h)
        w.chord(w.VK_CONTROL, ord("C"))


GRID_COPY = {"ctrl_c_post": _ctrl_c_post, "ctrl_c_attach": _ctrl_c_attach, "ctrl_c_sendinput": _ctrl_c_sendinput}


def read_grid(h, ctx, method="ctrl_c_attach", timeout=1.0) -> list[list[str]] | None:
    """그리드 전체를 클립보드로 복사해 읽는다. 원래 클립보드 글자는 복원한다. 복사가 안 되면 None."""
    saved = w.clipboard_text()
    w.set_clipboard_text("")
    seq = w.GetClipboardSequenceNumber()
    try:
        got = None
        for _ in range(2 if method == "ctrl_c_attach" else 1):  # 첫 시도가 실패하는 경우가 있어 한 번 더
            GRID_COPY[method](h, ctx)
            if w.wait(lambda: w.GetClipboardSequenceNumber() != seq, timeout):
                got = w.clipboard_text() or ""
                break
    finally:
        w.set_clipboard_text(saved)
    if got is None:
        return None
    return [r.split("\t") for r in got.replace("\r\n", "\n").split("\n") if r != ""]


# ---------------------------------------------------------------- 방식 표
Setter = Callable[[int, object, Ctx], None]
METHODS: dict[str, dict[str, Setter]] = {
    "text": {"settext": text_settext, "settext_focus": text_settext_focus, "chars": text_chars,
             "sendinput": text_sendinput, "uia": text_uia},
    "combo": {"setcursel": combo_setcursel, "setcursel_notify": combo_setcursel_notify, "keys": combo_keys,
              "sendinput": combo_sendinput},
    "date": {"settext": date_settext, "keys": date_keys, "sendinput": date_sendinput},
    "check": {"bm_click": check_bm_click, "msg_click": check_msg_click, "space": check_space,
              "sendinput": check_sendinput},
}
METHODS["number"] = METHODS["text"]
METHODS["lookup"] = METHODS["text"]

# 기본 방식(입력 방식 매트릭스 결과로 정함) + 검증 실패 시 다음 후보
DEFAULT: dict[str, list[str]] = {
    "text": ["settext_focus", "chars"],
    "number": ["chars"],  # WM_SETTEXT는 KeyPress 숫자 필터를 건너뛰므로 쓰지 않는다
    "lookup": ["settext_focus"],
    "combo": ["setcursel_notify", "keys"],
    "date": ["keys", "sendinput"],
    "check": ["msg_click", "space"],
}

READERS = {"text": read_text, "number": read_text, "lookup": read_text, "code": read_text,
           "combo": read_combo, "date": read_date, "check": read_check}

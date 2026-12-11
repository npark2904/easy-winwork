"""대상 창이 가려짐·비활성·최소화 상태일 때도 도구가 동작하고, 사용자 화면(맨 앞 창)을 건드리지 않는지.

사용자가 쓰는 창을 흉내 낸 창을 하나 띄워 맨 앞에 두고 시험한다(시작할 때 한 번 화면 포커스를 가져감).
시험 중에 키보드·마우스를 쓰면 '사용자가 직접 창을 바꿈'으로 보고 되돌리지 않으므로 결과가 달라질 수 있다.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import threading
import time

import pytest

from conftest import MockApp
from easywinwork.automation import inputs
from easywinwork.automation import win32 as w
from easywinwork.automation.screenmap import load_app
from easywinwork.automation.tools import Toolbox

pytestmark = [pytest.mark.mockapp, pytest.mark.desktop]

APP = load_app("mockapp")
u32 = ctypes.WinDLL("user32", use_last_error=True)
u32.CreateWindowExW.restype = wt.HWND
u32.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID]
u32.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]
u32.DispatchMessageW.argtypes = [ctypes.POINTER(wt.MSG)]
u32.DestroyWindow.argtypes = [wt.HWND]


class UserWindow:
    """사용자가 지금 쓰고 있는 다른 프로그램 창 흉내(보통 창). 맨 앞으로 가져온다.

    모듈 안의 테스트가 창 하나를 같이 쓴다(user_window). 테스트마다 창을 닫으면 맨 앞 자리가 다른 프로그램
    (상주 프로그램의 숨은 대화상자 등)으로 넘어가고, 마지막 입력 뒤 200초가 안 됐으면 Windows 전경 잠금 때문에
    다음 테스트가 새 창을 맨 앞으로 가져오지 못한다.
    """

    def __init__(self, x, y, cw, ch):
        self.h = 0
        self.tid = 0
        ready = threading.Event()

        def run():
            self.tid = w.GetCurrentThreadId()
            style = 0x10000000 | 0x00C00000 | 0x00080000  # WS_VISIBLE | WS_CAPTION | WS_SYSMENU
            self.h = w.hv(u32.CreateWindowExW(0, "STATIC", "EWW-user-window", style, x, y, cw, ch,
                                              None, None, None, None))
            ready.set()
            msg = wt.MSG()
            while u32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                u32.DispatchMessageW(ctypes.byref(msg))
            u32.DestroyWindow(self.h)

        threading.Thread(target=run, daemon=True).start()
        ready.wait(3)
        assert self.h
        self.front(x, y, cw, ch)

    def front(self, x, y, cw, ch):
        u32.MoveWindow(self.h, x, y, cw, ch, True)
        if not w.give_foreground(self.h):
            w.force_foreground(self.h)  # 사용자가 PC를 쓰는 중이면 Windows가 막으므로 Alt 키 방식으로
        fg = w.fg()
        assert w.wait(lambda: w.fg() == self.h, 2.0), \
            "시험용 사용자 창을 맨 앞으로 가져오지 못함(맨 앞: %s pid=%s)" % (w.class_name(fg), w.pid_of(fg) if fg else 0)

    def close(self):
        """테스트 하나가 끝남: 창은 다음 테스트가 쓰도록 남긴다."""

    def destroy(self):
        if self.tid:
            w.PostThreadMessageW(self.tid, w.WM_QUIT, 0, 0)


u32.MoveWindow.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.BOOL]
_USER: list[UserWindow] = []


def user_window(x, y, cw, ch) -> UserWindow:
    if _USER and w.IsWindow(_USER[0].h):
        _USER[0].front(x, y, cw, ch)
    else:
        _USER[:] = [UserWindow(x, y, cw, ch)]
    return _USER[0]


@pytest.fixture(autouse=True, scope="module")
def _user_window_cleanup():
    yield
    for u in _USER:
        u.destroy()
    _USER.clear()


def setup(tmp_path, mode):
    show = {"covered": "noactivate", "background": "noactivate", "minimized": "minimized"}[mode]
    app = MockApp(tmp_path, extra=["--show", show])
    ref = None
    try:
        if mode == "covered":
            ref = w.capture(app.frame)
            x, y, cw, ch = w.rect(app.frame)
            user = user_window(x - 10, y - 10, cw + 20, ch + 20)  # 대상 창을 완전히 덮음
        else:
            user = user_window(40, 40, 320, 200)
    except BaseException:
        app.close()  # MockApp이 남지 않게
        raise
    tb = Toolbox(APP)
    tb.s.attach(app.frame)
    return app, user, tb, ref


def check_untouched(app, user, mode, step):
    assert w.fg() == user.h, "%s: 맨 앞 창이 바뀜 → %s" % (step, w.class_name(w.fg()))
    if mode == "minimized":
        assert w.IsIconic(app.frame), "%s: 최소화가 풀림" % step
    assert not w.is_ghost(app.frame) and not (w.exstyle(app.frame) & w.WS_EX_LAYERED), "%s: 투명 상태가 남음" % step


STEPS = [
    ("get_state", {}),
    ("set_field", {"field": "Style No", "value": "BG-1"}),
    ("set_field", {"field": "Order Qty", "value": "1200"}),
    ("select_option", {"field": "Sample Type", "option": "의류"}),
    ("set_date", {"field": "접수일자", "date": "2026-12-21"}),
    ("toggle", {"field": "긴급", "on": True}),
    ("set_field", {"field": "접수바이어", "value": "NORTHSTAR OUTDOOR"}),
    ("lookup", {"field": "계산바이어", "keyword": "acme", "choose": 2}),
    ("switch_tab", {"tab": "시험항목"}),
    ("set_field", {"field": "시험항목 코드", "value": "T001"}),
    ("click", {"button": "확인"}),
    ("read_grid", {"grid": "시험항목 목록"}),
    ("screenshot", {"target": "form", "max_side": 300}),
]


@pytest.mark.parametrize("mode", ["covered", "background", "minimized"])
def test_tools_work_without_touching_user_screen(tmp_path, mode):
    app, user, tb, ref = setup(tmp_path, mode)
    try:
        if ref is not None:  # 가려진 창의 캡처가 위에 덮인 창이 아니라 대상 창 그림인지
            assert w.capture(app.frame)[2] == ref[2]
        for name, args in STEPS:
            r = tb.call(name, args)
            assert r.get("ok"), (mode, name, r)
            check_untouched(app, user, mode, name)
        assert tb.call("read_grid", {"grid": "시험항목 목록"})["rows"][0][0] == "T001"
        assert tb.call("read_field", {"field": "긴급"})["value"] is True
        # 위험 동작(등록) → 확인 메시지박스 → 아니요: 메시지박스가 떠도 맨 앞 창은 그대로
        r = tb.call("click", {"button": "등록", "approval": tb.approvals.issue("click:등록", "il_general")})
        assert r["ok"] and r["dialogs"] and "등록하시겠습니까" in r["dialogs"][0]["text"], r
        check_untouched(app, user, mode, "click 등록")
        assert tb.call("answer_dialog", {"button": "아니요"})["ok"]
        check_untouched(app, user, mode, "answer_dialog")
        m = app.dump()["model"]
        assert (m["style_no"], m["order_qty"], m["sample_type"], m["receipt_date"], m["urgent"]) == \
            ("BG-1", "1200", "의류", "2026-12-21", True)
        assert (m["buyer_code"], m["bill_buyer_code"]) == ("B0003", "B0004")  # LostFocus로 채워지는 숨은 코드
    finally:
        user.close()
        app.close()


@pytest.mark.parametrize("mode", ["covered", "background", "minimized"])
def test_unmapped_popup_without_touching_user_screen(tmp_path, mode):
    """지도에 없는 팝업과 그 위의 메시지박스도 같은 조건에서 다룬다. 최소화 상태면 팝업도 투명하게 펼친다."""
    app, user, tb, _ = setup(tmp_path, mode)
    try:
        assert tb.call("click", {"button": "QR"})["ok"]
        check_untouched(app, user, mode, "click QR")
        d = tb.call("read_dialog")["dialogs"][0]
        assert d["title"] == "QR 출력 설정" and d["fields"][2]["value"] is False
        for field, value in [(1, "2"), (2, "라벨 60x40"), (3, True)]:
            r = tb.call("set_dialog_field", {"field": field, "value": value})
            assert r["ok"] and r["value"] == value, (mode, field, r)
            check_untouched(app, user, mode, "set_dialog_field %s" % field)
        tok = tb.approvals.issue("dialog:QR 출력 설정:저장")
        assert tb.call("answer_dialog", {"button": "저장", "approval": tok})["ok"]
        check_untouched(app, user, mode, "저장")
        assert tb.call("answer_dialog", {"button": "확인"})["ok"]
        check_untouched(app, user, mode, "확인")
        st = app.dump()["qr_settings"]
        assert (st["copies"], st["paper"], st["preview"], st["saves"]) == ("2", "라벨 60x40", True, 1)
        for h in w.top_windows(app.pid, visible_only=False):  # 팝업에도 투명 상태가 남지 않음
            assert not w.is_ghost(h), w.caption(h)
    finally:
        user.close()
        app.close()


def test_minimized_between_calls(tmp_path):
    """작업 중간에 사용자가 대상 창을 최소화해도 이어서 동작한다."""
    app, user, tb, _ = setup(tmp_path, "background")
    try:
        assert tb.call("set_field", {"field": "Style No", "value": "MID-1"})["ok"]
        w.ShowWindow(app.frame, w.SW_SHOWMINNOACTIVE)
        assert w.wait(lambda: w.IsIconic(app.frame), 2.0)
        assert tb.call("toggle", {"field": "시료반납", "on": True})["ok"]
        assert tb.call("set_field", {"field": "접수바이어", "value": "NORTHSTAR OUTDOOR"})["code"] == "B0003"
        check_untouched(app, user, "minimized", "after minimize")
        m = app.dump()["model"]
        assert (m["style_no"], m["buyer_code"]) == ("MID-1", "B0003")
    finally:
        user.close()
        app.close()


def test_minimized_during_call_retries(tmp_path, monkeypatch):
    """도구 호출 도중 최소화되면(체크 상태 캡처 실패) 펼친 상태로 한 번 다시 한다."""
    app, user, tb, _ = setup(tmp_path, "background")
    orig = inputs.METHODS["check"]["msg_click"]
    hit = []

    def minimize_then_click(h, on, ctx):
        if not hit:
            hit.append(1)
            w.ShowWindow(app.frame, w.SW_SHOWMINNOACTIVE)
            w.wait(lambda: w.IsIconic(app.frame), 2.0)
        return orig(h, on, ctx)

    monkeypatch.setitem(inputs.METHODS["check"], "msg_click", minimize_then_click)
    try:
        r = tb.call("toggle", {"field": "시료반납", "on": True})
        assert r["ok"] and r.get("retried") == "minimized", r
        assert app.dump()["model"]["return_sample"] is True
        check_untouched(app, user, "minimized", "retry")
    finally:
        user.close()
        app.close()


def test_sendinput_needs_permission(tmp_path, monkeypatch):
    """실제 키 입력(맨 앞으로 가져오기) 방식은 허용 전에는 쓰지 않고 needs_foreground로 알린다."""
    app, user, tb, _ = setup(tmp_path, "background")
    monkeypatch.setitem(inputs.DEFAULT, "date", ["sendinput"])
    try:
        r = tb.call("set_date", {"field": "접수일자", "date": "2026-12-25"})
        assert r["error"]["code"] == "needs_foreground", r
        check_untouched(app, user, "background", "needs_foreground")
        assert app.dump()["model"]["receipt_date"] != "2026-12-25"
        tb.allow_foreground = True  # 사용자가 허용함
        r = tb.call("set_date", {"field": "접수일자", "date": "2026-12-25"})
        if r.get("ok") is False and r["error"]["code"] == "invalid_value" and "사용자가" in r["error"]["message"]:
            pytest.skip("사용자가 PC를 쓰는 중이라 실제 키 입력 시험을 건너뜀")
        assert r["ok"], r
        assert app.dump()["model"]["receipt_date"] == "2026-12-25"
        assert w.wait(lambda: w.fg() == user.h, 2.0), "실제 키 입력 뒤 사용자 창을 되돌리지 않음"
    finally:
        user.close()
        app.close()


def test_capture_refuses_minimized_and_ghost_repair(tmp_path):
    app = MockApp(tmp_path, extra=["--show", "minimized"])
    try:
        with pytest.raises(w.CaptureError):
            w.capture(app.frame)
        with w.restored_hidden(app.frame) as opened:
            assert opened and not w.IsIconic(app.frame) and w.is_ghost(app.frame)
            cw, ch, img = w.capture(app.frame)
            assert cw > 500 and img.count(0) < len(img)
        assert w.IsIconic(app.frame) and not w.is_ghost(app.frame)
        # 워커가 투명 복원 중에 죽은 상황 → 다음 연결 때 보이게 되돌림
        ex = w.exstyle(app.frame)
        w._set_exstyle(app.frame, ex | w.WS_EX_LAYERED | w.WS_EX_TRANSPARENT)
        w.SetLayeredWindowAttributes(app.frame, 0, w.GHOST_ALPHA, w.LWA_ALPHA)
        assert w.is_ghost(app.frame)
        Toolbox(APP).s.attach(app.frame)
        assert not w.is_ghost(app.frame)
    finally:
        app.close()

"""프로그램 안에서 뜨는 여러 창: 지도에 없는 팝업, 겹친 메시지박스, 동작으로 새로 열리는 화면, 작업 화면 고정.

MockApp 시나리오(가상): 툴바 'QR' → 'QR 출력 설정' 모달 팝업(라벨은 그림, 비밀번호 칸 있음, 저장은 위험 버튼,
저장하면 이 팝업이 주인인 메시지박스), 툴바 'QR현황' → 지도에 없는 새 업무 화면.
"""
from __future__ import annotations

import pytest

from conftest import MockApp
from easywinwork.automation import win32 as w
from easywinwork.automation.driver import pair_labels
from easywinwork.automation.screenmap import load_app
from easywinwork.automation.tools import Toolbox

APP = load_app("mockapp")
IL = APP.loaded["il_general"]
QR = "QR 출력 설정"
WM_MDIACTIVATE, WM_MDIDESTROY = 0x0222, 0x0221


def toolbox(mock: MockApp) -> Toolbox:
    tb = Toolbox(APP)
    tb.s.attach(mock.frame)
    return tb


def open_qr(tb: Toolbox) -> dict:
    r = tb.call("click", {"button": "QR"})
    assert r["ok"] and r["dialogs"][0]["title"] == QR, r
    return r


# ---------------------------------------------------------------- 이름표 짝짓기(창이 있는 Static 라벨)
def test_pair_labels_left_then_above():
    fields = [(100, 10, 80, 20), (100, 40, 80, 20), (10, 90, 200, 20), (300, 10, 50, 20)]
    statics = [("거래처(&C):", 10, 13, 70, 14), ("수량", 40, 43, 40, 14), ("비고", 10, 70, 40, 14)]
    assert pair_labels(fields, statics) == ["거래처", "수량", "비고", ""]


# ---------------------------------------------------------------- 지도에 없는 팝업
@pytest.mark.mockapp
def test_unmapped_popup_read_fill_and_save_with_approval(mock: MockApp):
    tb = toolbox(mock)
    open_qr(tb)
    d = tb.call("read_dialog")["dialogs"][0]
    assert d["kind"] == "popup" and d["danger_buttons"] == ["저장"] and "note" in d  # 라벨이 그림이라 안내
    kinds = [(f["no"], f["kind"]) for f in d["fields"]]
    assert kinds == [(1, "text"), (2, "combo"), (3, "check"), (4, "text"), (5, "text")]
    pw = d["fields"][4]
    assert pw.get("password") and "value" not in pw  # 비밀번호 칸은 읽지 않는다

    # 팝업이 떠 있으면 업무 화면 입력은 막힌다
    assert tb.call("set_field", {"field": "Style No", "value": "X"})["error"]["code"] == "dialog_open"

    assert tb.call("set_dialog_field", {"field": 1, "value": "3"})["value"] == "3"
    assert tb.call("set_dialog_field", {"field": "2", "value": "라벨 40x20"})["value"] == "라벨 40x20"
    assert tb.call("set_dialog_field", {"field": "미리보기", "value": True})["value"] is True
    assert tb.call("set_dialog_field", {"field": 4, "value": "가상 머리글"})["ok"]
    assert tb.call("set_dialog_field", {"field": 5, "value": "x"})["error"]["code"] == "unsupported"
    assert tb.call("set_dialog_field", {"field": 2, "value": "없는용지"})["error"]["code"] == "invalid_value"
    assert tb.call("set_dialog_field", {"field": 9, "value": "1"})["error"]["code"] == "not_found"
    shot = tb.call("screenshot", {"target": "dialog"})
    assert shot["ok"] and shot["dialog"] == QR and shot["w"] > 300

    # 위험 버튼: 토큰 없이, 다른 동작의 토큰으로는 안 눌린다
    r = tb.call("answer_dialog", {"button": "저장"})
    assert r["error"]["code"] == "needs_approval" and r["error"]["action"] == "dialog:%s:저장" % QR
    wrong = tb.approvals.issue("click:등록")
    assert tb.call("answer_dialog", {"button": "저장", "approval": wrong})["error"]["code"] == "needs_approval"
    assert mock.dump()["qr_settings"]["saves"] == 0
    tok = tb.approvals.issue(r["error"]["action"])
    r = tb.call("answer_dialog", {"button": "저장", "approval": tok})
    assert r["ok"] and not r["closed"], r

    # 팝업 위에 메시지박스: 팝업은 막힘, 기본 대상은 메시지박스
    ds = r["dialogs"]
    assert [x["kind"] for x in ds] == ["message", "popup"] and ds[1].get("blocked")
    r = tb.call("set_dialog_field", {"field": 1, "value": "5", "dialog": QR + "x"})
    assert r["error"]["code"] == "not_found"
    r = tb.call("set_dialog_field", {"field": 1, "value": "5", "dialog": 2})
    assert r["error"]["code"] == "dialog_blocked"
    assert tb.call("answer_dialog", {"button": "확인"})["ok"]
    assert not tb.call("read_dialog")["dialogs"]

    st = mock.dump()["qr_settings"]
    assert st == {"copies": "3", "paper": "라벨 40x20", "preview": True, "header": "가상 머리글",
                  "password_set": False, "saves": 1}
    assert tb.call("set_field", {"field": "Style No", "value": "X"})["ok"]  # 다시 업무 화면 입력 가능


@pytest.mark.mockapp
def test_popup_cancel_needs_no_approval(mock: MockApp):
    tb = toolbox(mock)
    open_qr(tb)
    assert tb.call("set_dialog_field", {"field": 1, "value": "7"})["ok"]
    r = tb.call("answer_dialog", {"button": "취소"})
    assert r["ok"] and r["closed"] and not r["dialogs"]
    assert mock.dump()["qr_settings"]["saves"] == 0


@pytest.mark.mockapp
def test_new_dialog_during_call_is_reported(mock: MockApp):
    """도구 호출 중에 프로그램이 스스로 메시지박스를 띄우면 결과에 new_dialogs로 알린다."""
    tb = toolbox(mock)
    assert tb.call("switch_tab", {"tab": "시험항목"})["ok"]
    assert tb.call("set_field", {"field": "시험항목 코드", "value": "ZZZ"})["ok"]
    btn = tb.s.locate(IL.field("확인"))
    orig = tb.t_read_field

    def read_then_program_shows_message(field):
        r = orig(field)
        w.post(btn, w.BM_CLICK)  # 값 확인 후 프로그램이 경고를 띄우는 상황 흉내
        w.wait(lambda: tb.s.dialogs(), 3.0)
        return r

    tb.t_read_field = read_then_program_shows_message
    r = tb.call("read_field", {"field": "시험항목 코드"})
    assert r["ok"] and "시험항목 코드가 없습니다" in r["new_dialogs"][0]["text"], r
    assert tb.call("answer_dialog", {"button": "확인"})["ok"]


# ---------------------------------------------------------------- 업무 화면이 바뀌는 경우
@pytest.mark.mockapp
def test_action_opens_new_screen_then_back(mock: MockApp):
    tb = toolbox(mock)
    assert tb.call("set_field", {"field": "Style No", "value": "A"})["ok"]
    r = tb.call("click", {"button": "QR현황"})
    assert r["screen_changed"] == {"from": "접수_IL_GENERAL", "to": "QR현황", "mapped": False}, r
    r = tb.call("get_state")
    assert r["error"]["code"] == "unknown_screen" and r["error"]["open_screens"] == ["접수_IL_GENERAL"]
    assert tb.call("open_screen", {"screen": "il_general"})["ok"]
    assert tb.call("set_field", {"field": "Style No", "value": "B"})["ok"]
    assert mock.dump()["model"]["style_no"] == "B"


@pytest.mark.mockapp
def test_user_switching_screen_stops_input(mock: MockApp):
    tb = toolbox(mock)
    assert tb.call("open_screen", {"screen": "general"})["opened"]
    assert tb.call("set_field", {"field": "참조", "value": "R1"})["ok"]
    il = mock.form("접수_IL_GENERAL")
    w.send(tb.s.mdi_client(), WM_MDIACTIVATE, il, 0)  # 사용자가 다른 화면을 누름
    for name, args in [("set_field", {"field": "참조", "value": "R2"}), ("get_state", {}),
                       ("click", {"button": "등록", "approval": tb.approvals.issue("click:등록")})]:
        r = tb.call(name, args)
        assert r["error"]["code"] == "screen_changed", (name, r)
        assert r["error"]["working"] == "접수_일반검사" and r["error"]["active"] == "접수_IL_GENERAL"
    assert not mock.popups()  # 등록이 엉뚱한 화면에 눌리지 않음
    assert tb.call("open_screen", {"screen": "general"})["ok"]  # 원래 화면으로
    assert tb.call("set_field", {"field": "참조", "value": "R3"})["ok"]
    assert mock.dump()["model"]["ref_no"] == "R3"


@pytest.mark.mockapp
def test_working_screen_closed(mock: MockApp):
    tb = toolbox(mock)
    assert tb.call("open_screen", {"screen": "general"})["ok"]
    w.send(tb.s.mdi_client(), WM_MDIDESTROY, tb.s.bound, 0)  # 사용자가 작업 화면을 닫음
    r = tb.call("set_field", {"field": "Style No", "value": "Z"})
    assert r["error"]["code"] == "screen_changed" and r["error"]["working_open"] is False
    assert tb.call("open_screen", {"screen": "il_general"})["ok"]
    assert tb.call("set_field", {"field": "Style No", "value": "Z"})["ok"]

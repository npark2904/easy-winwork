"""P1: MockApp이 Fiti(VB6)의 접근 난이도와 이벤트 특성을 재현하는지 확인한다.

워커의 의미 단위 도구가 아니라 원시 Win32 메시지로 직접 확인한다.
"""
from __future__ import annotations

import time

import pytest

from conftest import MockApp, wait_until
from easywinwork.automation import win32 as w

pytestmark = pytest.mark.mockapp


def ctl(d, key):
    return next(c for c in d["controls"] if c["key"] == key)


def notify_selchange(combo):
    parent = w.hv(w.GetParent(combo))
    cid = w.GetDlgCtrlID(combo)
    w.send(parent, w.WM_COMMAND, (w.CBN_SELCHANGE << 16) | (cid & 0xFFFF), combo)


def set_with_lostfocus(d, key, text, other="mill"):
    h = ctl(d, key)["hwnd"]
    w.focus(h)
    w.set_text(h, text)
    w.focus(ctl(d, other)["hwnd"])
    time.sleep(0.1)


def click_tool(app, label):
    d = app.dump()
    item = next(i for i in d["bars"]["DockTop"] if i[0] == label)
    bar = next(h for h in w.children(app.frame) if w.class_name(h) == "ABSActiveBarDockWnd" and w.caption(h) == "DockTop")
    _, x, y, cw, ch, _ = item
    w.post_click(bar, x + cw // 2, y + ch // 2)


def msgbox_text(h):
    for c in w.children(h):
        if w.class_name(c) == "Static" and w.GetDlgCtrlID(c) == 0xFFFF:
            return w.get_text(c)
    return ""


def press_dialog_button(h, cid):
    for c in w.children(h):
        if w.GetDlgCtrlID(c) == cid and w.class_name(c) == "Button":
            w.post(c, w.BM_CLICK)
            return True
    return False


# ---------------------------------------------------------------- 구조
def test_structure(mock: MockApp):
    assert w.class_name(mock.frame) == "ThunderRT6MDIForm"
    classes = {w.class_name(h) for h in w.children(mock.frame)}
    for c in ("MDIClient", "ThunderRT6FormDC", "ThunderRT6TextBox", "ThunderRT6ComboBox", "ThunderRT6Frame",
              "ThunderRT6CommandButton", "SSTabCtlWndClass", "SPR32X60_SpreadSheet", "DTPicker20WndClass",
              "AfxWnd40", "ABSActiveBarDockWnd", "ABSDynaBarCls"):
        assert c in classes, c
    d = mock.dump()
    assert d["screen"] == "il_general"
    # ActiveBar/DTPicker/AfxWnd40에는 자식 창이 없다. Spread 자식은 ScrollBar뿐
    for h in w.children(mock.frame):
        cls = w.class_name(h)
        if cls in ("ABSActiveBarDockWnd", "DTPicker20WndClass", "AfxWnd40"):
            assert w.direct_children(h) == []
        if cls == "SPR32X60_SpreadSheet":
            assert {w.class_name(c) for c in w.direct_children(h)} <= {"ScrollBar"}
    # 비활성 탭(입력항목2)의 칸은 화면 밖 음수 좌표, 탭 안의 탭(시험항목 탭은 바깥) 확인
    assert w.rect(ctl(d, "color")["hwnd"])[0] < -1000
    assert w.rect(ctl(d, "test_code")["hwnd"])[0] < -1000
    assert w.rect(ctl(d, "mill")["hwnd"])[0] > 0
    # 라벨은 창이 아니다: 'Sample Type' 글자를 가진 창이 없음
    assert not any(w.caption(h) == "Sample Type" for h in w.children(mock.frame))
    # DTPicker 창 글자 = 날짜
    assert w.get_text(ctl(d, "receipt_date")["hwnd"]) == d["model"]["receipt_date"]


def test_general_screen_structure(mock_general: MockApp):
    d = mock_general.dump()
    assert d["screen"] == "general"
    counts = {}
    for h in w.children(mock_general.frame):
        c = w.class_name(h)
        counts[c] = counts.get(c, 0) + 1
    assert counts["ThunderRT6TextBox"] == 85 and counts["ThunderRT6ComboBox"] == 25 and counts["Button"] == 27
    assert sum(1 for h in w.children(mock_general.frame) if w.rect(h)[0] < -6000) == 25


# ---------------------------------------------------------------- VB6 이벤트 특성
def test_textbox_settext_fires_change(mock: MockApp):
    d = mock.dump()
    w.set_text(ctl(d, "mill")["hwnd"], "MILL-A")
    assert mock.dump()["model"]["mill"] == "MILL-A"


def test_combo_setcursel_does_not_update_model(mock: MockApp):
    d = mock.dump()
    h = ctl(d, "sample_type")["hwnd"]
    idx = w.combo_items(h).index("원단")
    w.send(h, w.CB_SETCURSEL, idx)
    d2 = mock.dump()
    assert d2["screen_values"]["sample_type"] == "원단"  # 화면에는 보임
    assert d2["model"]["sample_type"] == ""  # 내부 값은 그대로


def test_combo_setcursel_plus_notify_updates_model(mock: MockApp):
    d = mock.dump()
    h = ctl(d, "sample_type")["hwnd"]
    w.send(h, w.CB_SETCURSEL, w.combo_items(h).index("원단"))
    notify_selchange(h)
    assert mock.dump()["model"]["sample_type"] == "원단"


def test_chained_combo_needs_click_event(mock_general: MockApp):
    d = mock_general.dump()
    c1, c2 = ctl(d, "category1")["hwnd"], ctl(d, "category2")["hwnd"]
    w.send(c1, w.CB_SETCURSEL, w.combo_items(c1).index("화학분야"))
    assert "화장품" not in w.combo_items(c2)  # 이벤트 없이는 하위 목록이 그대로
    notify_selchange(c1)
    assert "화장품" in w.combo_items(c2)
    assert mock_general.dump()["model"]["category2"] == "화장품"


def test_lookup_settext_only_leaves_code_empty(mock: MockApp):
    d = mock.dump()
    w.set_text(ctl(d, "buyer_name")["hwnd"], "ACME APPAREL")
    m = mock.dump()["model"]
    assert m["buyer_name"] == "ACME APPAREL" and m["buyer_code"] == ""


def test_lookup_lostfocus_fills_code(mock: MockApp):
    d = mock.dump()
    set_with_lostfocus(d, "buyer_name", "ACME APPAREL")
    m = mock.dump()["model"]
    assert m["buyer_code"] == "B0001" and m["buyer_code_view"] == "B0001"


def test_lookup_ambiguous_name_needs_search(mock: MockApp):
    d = mock.dump()
    set_with_lostfocus(d, "buyer_name", "ACME")  # ACME APPAREL / ACME KIDS → 자동 결정 안 됨
    assert mock.dump()["model"]["buyer_code"] == ""


def test_company_code_lostfocus_fills_details(mock: MockApp):
    d = mock.dump()
    set_with_lostfocus(d, "applicant_code", "C1002")
    m = mock.dump()["model"]
    assert m["applicant_id"] == "C1002" and m["applicant_name"] == "다라텍스(주)" and m["applicant_region"] == "경기"


def test_dtpicker_settext_ignored_keys_work(mock: MockApp):
    d = mock.dump()
    h = ctl(d, "receipt_date")["hwnd"]
    before = d["model"]["receipt_date"]
    w.set_text(h, "2030-01-01")
    assert w.get_text(h) == before and mock.dump()["model"]["receipt_date"] == before
    w.focus(h)
    w.post_key(h, w.VK_HOME)  # 연도 칸으로
    w.post_chars(h, "20300115")
    assert wait_until(lambda: mock.dump()["model"]["receipt_date"] == "2030-01-15")


def test_afxcheck_ignores_bm_click_but_message_click_works(mock: MockApp):
    d = mock.dump()
    c = ctl(d, "sample_photo")
    w.send(c["hwnd"], w.BM_CLICK)
    assert mock.dump()["model"]["sample_photo"] is False
    w.post_click(c["hwnd"], 5, c["h"] // 2)
    assert wait_until(lambda: mock.dump()["model"]["sample_photo"] is True)


def test_number_field_keypress_filter_vs_settext(mock: MockApp):
    d = mock.dump()
    h = ctl(d, "order_qty")["hwnd"]
    w.focus(h)
    w.post_chars(h, "12a3")
    assert wait_until(lambda: w.get_text(h) == "123")
    w.set_text(h, "12a3")  # 메시지로 넣으면 KeyPress 검사를 거치지 않음
    assert mock.dump()["model"]["order_qty"] == "12a3"


def test_sstab_message_click_switches_tab(mock: MockApp):
    d = mock.dump()
    inner = next(h for h in w.children(mock.frame) if w.class_name(h) == "SSTabCtlWndClass"
                 and w.rect(h)[2] < 1000)
    cw, _ = w.client_size(inner)
    w.post_click(inner, cw * 3 // 2 // 3, 8)  # 두 번째 탭(입력항목2)
    assert wait_until(lambda: mock.dump()["tabs"].get("inner") == "입력항목2")
    assert w.rect(ctl(d, "color")["hwnd"])[0] > 0
    assert w.rect(ctl(d, "mill")["hwnd"])[0] < -1000


# ---------------------------------------------------------------- 등록 흐름
def fill_required(mock, d):
    set_with_lostfocus(d, "buyer_name", "NORTHSTAR OUTDOOR")
    set_with_lostfocus(d, "applicant_code", "C1001")
    set_with_lostfocus(d, "protocol", "MS 0850 섬유 기본 물성(가상)")
    h = ctl(d, "sample_type")["hwnd"]
    w.send(h, w.CB_SETCURSEL, w.combo_items(h).index("의류"))
    notify_selchange(h)


def test_register_saves_internal_values(mock: MockApp):
    d = mock.dump()
    fill_required(mock, d)
    w.set_text(ctl(d, "style_no")["hwnd"], "ST-001")
    h = ctl(d, "product_type")["hwnd"]
    w.send(h, w.CB_SETCURSEL, w.combo_items(h).index("아동"))  # 이벤트 없음 → 저장 안 됨
    click_tool(mock, "등록")
    box = mock.wait_popup("#32770")
    assert box and "등록하시겠습니까" in msgbox_text(box)
    press_dialog_button(box, 6)  # 예
    assert wait_until(lambda: not w.IsWindow(box))
    box2 = mock.wait_popup("#32770")
    assert "등록되었습니다" in msgbox_text(box2)
    press_dialog_button(box2, 2) or press_dialog_button(box2, 1)
    import sqlite3, json

    row = sqlite3.connect(mock.db).execute("SELECT data FROM receipts").fetchone()
    saved = json.loads(row[0])
    assert saved["buyer_code"] == "B0003" and saved["applicant_id"] == "C1001"
    assert saved["protocol_code"] == "MS0850" and saved["sample_type"] == "의류"
    assert saved["style_no"] == "ST-001"
    assert saved["product_type"] == ""  # 화면에는 '아동'이었지만 내부 값은 빈 값


def test_register_rejects_missing_buyer_code(mock: MockApp):
    d = mock.dump()
    w.set_text(ctl(d, "buyer_name")["hwnd"], "ACME APPAREL")  # 코드 없이 이름만
    click_tool(mock, "등록")
    box = mock.wait_popup("#32770")
    press_dialog_button(box, 6)
    assert wait_until(lambda: not w.IsWindow(box))
    box2 = mock.wait_popup("#32770")
    assert "접수바이어" in msgbox_text(box2)
    press_dialog_button(box2, 2) or press_dialog_button(box2, 1)


def test_search_popup_selects_buyer(mock: MockApp):
    d = mock.dump()
    btn = next(c for c in d["controls"] if c["search"] and c["tabs"] == [["outer", "기본내역"]]
               and abs(c["y"] - ctl(d, "buyer_name")["y"]) < 5)
    w.set_text(ctl(d, "buyer_name")["hwnd"], "north")
    w.post(btn["hwnd"], w.BM_CLICK)
    pop = mock.wait_popup("ThunderRT6FormDC")
    assert pop and w.caption(pop) == "바이어 검색"
    kw = next(h for h in w.children(pop) if w.GetDlgCtrlID(h) == 1)
    assert w.get_text(kw) == "north"
    sel = next(h for h in w.children(pop) if w.GetDlgCtrlID(h) == 3)
    w.post(sel, w.BM_CLICK)
    assert wait_until(lambda: not w.IsWindow(pop))
    m = mock.dump()["model"]
    assert m["buyer_code"] == "B0003" and m["buyer_name"] == "NORTHSTAR OUTDOOR"


def test_strict_hittest_blocks_message_click(tmp_path):
    app = MockApp(tmp_path, extra=["--strict-hittest"])
    try:
        w.SetCursorPos(5, 5)
        click_tool(app, "조회")
        time.sleep(0.5)
        assert not app.popups()  # 커서가 버튼 위에 없으므로 무시됨
        click_tool(app, "지움")  # 비교: 같은 조건에서 아무 일도 없어야 함
    finally:
        app.close()


@pytest.mark.desktop
def test_grid_ctrl_c_needs_real_keyboard(mock: MockApp):
    d = mock.dump()
    # 시험항목 탭으로 이동 후 시험항목 추가
    outer = next(h for h in w.children(mock.frame) if w.class_name(h) == "SSTabCtlWndClass" and w.rect(h)[2] > 1000)
    cw, _ = w.client_size(outer)
    w.post_click(outer, cw * 3 // 4, 8)
    assert wait_until(lambda: mock.dump()["tabs"].get("outer") == "시험항목")
    w.set_text(ctl(d, "test_code")["hwnd"], "T003")
    btn = next(c for c in d["controls"] if c["text"] == "확인")
    w.post(btn["hwnd"], w.BM_CLICK)
    assert wait_until(lambda: len(mock.dump()["model"]["tests"]) == 1)
    grid = ctl(d, "tests")["hwnd"]
    w.set_clipboard_text("before")
    w.focus(grid)
    w.post(grid, w.WM_KEYDOWN, ord("C"), 0)  # 메시지로는 Ctrl 상태가 전달되지 않음
    time.sleep(0.2)
    assert w.clipboard_text() == "before"
    assert w.force_foreground(grid)
    w.focus(grid)
    w.chord(w.VK_CONTROL, ord("C"))
    assert wait_until(lambda: "마찰견뢰도" in (w.clipboard_text() or ""))

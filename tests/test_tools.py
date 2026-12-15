"""P2: 워커의 의미 단위 도구 통합 테스트(MockApp 대상).

완료 기준: 화면 ② 필드 20개 이상 입력 → 등록 → DB 저장 값(내부 값)과 100% 일치.
"""
from __future__ import annotations

import ctypes
import json
import os
import sqlite3
import threading
import time
from pathlib import Path

import pytest

from conftest import MockApp, wait_until
from easywinwork.automation import win32 as w
from easywinwork.automation.client import VENV32_PY, launch_worker
from easywinwork.automation.safety import ActionLog, Approvals, read_action_log
from easywinwork.automation.screenmap import load_app
from easywinwork.automation.tools import Toolbox

pytestmark = pytest.mark.mockapp

APP = load_app("mockapp")
IL = APP.loaded["il_general"]

# 화면 ② 입력 시나리오(가상 데이터): 칸 이름 → 값
SCENARIO = {
    "접수바이어": "NORTHSTAR OUTDOOR", "계산바이어": "ACME KIDS", "신청업체 코드": "C1002", "계산업체 코드": "C1003",
    "Agent": "MOCK AGENCY", "담당자명": "김가상", "담당자 내선": "123", "E-MAIL": "mock.user@example.com",
    "접수구분": "일반", "발급구분": "국영문", "접수일자": "2026-12-21", "발급예정일": "2026-12-28",
    "Protocol / Standard": "MS 0850", "Sample Type": "의류", "Mill": "가상방직", "Supplier": "가상상사",
    "Country of Origin": "VIETNAM", "Style No": "NS-2026-001", "Po No": "PO-7781", "Remark": "테스트 접수",
    "Sample Description": "남성 자켓(가상)", "Product Type": "일반", "시료반납": True, "샘플사진": True,
    "Color": "NAVY", "Fiber Composition": "COTTON 100%", "Season": "FW", "Gender": "MEN", "Order Qty": "1200",
    "선적예정일": "2027-01-15", "긴급": True, "환율": "1350",
}


def toolbox(mock: MockApp, **kw) -> Toolbox:
    tb = Toolbox(APP, **kw)
    tb.s.attach(mock.frame)
    return tb


def expected_internal(name, value, result):
    """입력값 → 기대하는 내부 값(test_key 기준)."""
    f = IL.field(name)
    if f.kind == "check":
        return bool(value)
    if f.kind == "date":
        return value
    return result["value"]  # 검증된 화면 값(검색 칸은 정식 이름, 숫자는 형식 정리된 값)


def register(tb: Toolbox) -> dict:
    tok = tb.approvals.issue("click:등록", "il_general")
    r = tb.call("click", {"button": "등록", "approval": tok})
    assert r["ok"], r
    assert tb.call("wait_for", {"what": "dialog", "timeout": 3})["ok"]
    d = tb.call("read_dialog")["dialogs"][0]
    assert "등록하시겠습니까" in d["text"] and "예" in d["buttons"]
    assert tb.call("answer_dialog", {"button": "예"})["ok"]
    assert tb.call("wait_for", {"what": "dialog", "timeout": 3})["ok"]
    d2 = tb.call("read_dialog")["dialogs"][0]
    tb.call("answer_dialog", {"button": d2["buttons"][0]})
    return d2


def saved_rows(mock):
    return [json.loads(r[0]) for r in sqlite3.connect(mock.db).execute("SELECT data FROM receipts ORDER BY id")]


# ---------------------------------------------------------------- 완료 기준
def test_fill_fields_register_matches_db(mock: MockApp):
    tb = toolbox(mock)
    results = {}
    for name, value in SCENARIO.items():
        r = tb.call("set_field", {"field": name, "value": value})
        assert r["ok"] and r["verified"], (name, r)
        results[name] = r
    assert len(results) >= 20
    assert tb.call("switch_tab", {"tab": "시험항목"})["ok"]
    for code in ("T001", "T003"):
        assert tb.call("set_field", {"field": "시험항목 코드", "value": code})["ok"]
        assert tb.call("click", {"button": "확인"})["ok"]
    g = tb.call("read_grid", {"grid": "시험항목 목록"})
    assert [r[0] for r in g["rows"]] == ["T001", "T003"]

    d2 = register(tb)
    assert "등록되었습니다" in d2["text"]
    rows = saved_rows(mock)
    assert len(rows) == 1
    saved = rows[0]
    mismatch = {}
    for name, value in SCENARIO.items():
        f = IL.field(name)
        want = expected_internal(name, value, results[name])
        if saved.get(f.test_key) != want:
            mismatch[name] = (want, saved.get(f.test_key))
        if f.kind == "lookup" and f.lookup and f.lookup.code:
            code_key = IL.field(f.lookup.code).test_key
            if not saved.get(code_key) or saved[code_key] != results[name].get("code"):
                mismatch[name + " 코드"] = (results[name].get("code"), saved.get(code_key))
    assert not mismatch, mismatch  # 100% 일치
    assert [t[0] for t in saved["tests"]] == ["T001", "T003"]


def test_set_fields_batch_and_tab_order(mock: MockApp):
    tb = toolbox(mock)
    items = [{"field": "Color", "value": "RED"}, {"field": "Style No", "value": "B-1"},
             {"field": "시료명", "value": "원단 A"}, {"field": "없는칸", "value": "x"}, {"field": "Season", "value": "SS"}]
    r = tb.call("set_fields", {"items": items})
    assert r["done"] == 4 and [f["field"] for f in r["failed"]] == ["없는칸"]
    assert r["failed"][0]["error"]["code"] == "not_found"
    m = mock.dump()["model"]
    assert (m["color"], m["style_no"], m["sample_input"], m["season"]) == ("RED", "B-1", "원단 A", "SS")


# ---------------------------------------------------------------- 안전
def test_danger_click_requires_worker_issued_token(mock: MockApp):
    tb = toolbox(mock)
    r = tb.call("click", {"button": "등록"})
    assert r["error"]["code"] == "needs_approval"
    assert tb.call("click", {"button": "등록", "approval": "made-up-token"})["error"]["code"] == "needs_approval"
    other = tb.approvals.issue("click:지움", "il_general")
    assert tb.call("click", {"button": "등록", "approval": other})["error"]["code"] == "needs_approval"
    assert tb.call("click", {"button": "복사등록"})["error"]["code"] == "needs_approval"
    assert not mock.popups()  # 아무 것도 실행되지 않음
    tok = tb.approvals.issue("click:등록", "il_general")
    assert tb.call("click", {"button": "등록", "approval": tok})["ok"]
    assert tb.call("wait_for", {"what": "dialog"})["ok"]
    tb.call("answer_dialog", {"button": "아니요"})
    assert tb.call("click", {"button": "등록", "approval": tok})["error"]["code"] == "needs_approval"  # 1회용


def test_approval_expires():
    a = Approvals(ttl=0.2)
    t = a.issue("click:등록", "s")
    time.sleep(0.3)
    assert not a.consume(t, "click:등록", "s")
    t = a.issue("click:등록", "s")
    assert not a.consume(t, "click:등록", "other")  # 다른 화면
    assert a.consume(t, "click:등록", "s")


def test_stop_switch_blocks_tools(mock: MockApp):
    tb = toolbox(mock)
    tb.stop.stop("테스트")
    assert tb.call("set_field", {"field": "Style No", "value": "X"})["error"]["code"] == "stopped"
    tb.stop.resume()
    assert tb.call("set_field", {"field": "Style No", "value": "X"})["ok"]


def test_dialog_open_blocks_input(mock: MockApp):
    tb = toolbox(mock)
    tb.call("click", {"button": "등록", "approval": tb.approvals.issue("click:등록", "il_general")})
    assert tb.call("wait_for", {"what": "dialog"})["ok"]
    r = tb.call("set_field", {"field": "Style No", "value": "X"})
    assert r["error"]["code"] == "dialog_open" and r["error"]["dialogs"]
    tb.call("answer_dialog", {"button": "아니요"})
    assert tb.call("set_field", {"field": "Style No", "value": "X"})["ok"]


def test_send_timeout_on_hung_window():
    """대상이 멈춰도 워커는 멈추지 않는다(SendMessageTimeout)."""
    created = threading.Event()
    box = {}

    def hung():
        user32 = ctypes.windll.user32
        user32.CreateWindowExW.restype = ctypes.c_void_p
        user32.CreateWindowExW.argtypes = [ctypes.c_uint, ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint,
                                           ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_void_p,
                                           ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
        box["h"] = user32.CreateWindowExW(0, "STATIC", "hung", 0, 0, 0, 10, 10, None, None, None, None)
        created.set()
        time.sleep(7)  # 메시지를 처리하지 않음 → 응답 없음 상태

    threading.Thread(target=hung, daemon=True).start()
    created.wait(2)
    time.sleep(5.5)  # Windows는 5초 이상 메시지를 처리하지 않아야 '응답 없음'으로 본다
    t = time.time()
    with pytest.raises(w.TargetHung):
        w.send(box["h"], w.WM_GETTEXTLENGTH, 0, 0, 300)
    assert time.time() - t < 1.0


def test_action_log_is_sealed_and_masks_token(mock: MockApp, tmp_path):
    tb = toolbox(mock, log=ActionLog(tmp_path / "logs"))
    tb.call("set_field", {"field": "Style No", "value": "LOG-1"})
    tb.call("click", {"button": "등록", "approval": "secret-token"})
    raw = "".join(f.read_text(encoding="utf-8") for f in (tmp_path / "logs").glob("*.jsonl"))
    assert "LOG-1" not in raw and "secret-token" not in raw  # 입력값은 암호화되어 평문으로 남지 않는다
    lines = [r for f in (tmp_path / "logs").glob("*.jsonl") for r in read_action_log(f)]
    assert [x["tool"] for x in lines] == ["set_field", "click"]
    assert lines[0]["ok"] and lines[0]["args"]["value"] == "LOG-1"
    assert lines[1]["args"]["approval"] == "***" and "secret-token" not in json.dumps(lines)


# ---------------------------------------------------------------- 칸 종류별
def test_lookup_ambiguous_then_choose(mock: MockApp):
    tb = toolbox(mock)
    r = tb.call("set_field", {"field": "계산바이어", "value": "acme"})
    assert r["error"]["code"] == "ambiguous" and len(r["error"]["candidates"]) == 2
    assert not mock.popups()  # 팝업은 닫혀 있어야 함
    r = tb.call("lookup", {"field": "계산바이어", "keyword": "acme", "choose": 2})
    assert r["ok"] and r["code"] == "B0004"
    assert mock.dump()["model"]["bill_buyer_code"] == "B0004"
    r = tb.call("lookup", {"field": "계산바이어", "keyword": "acme", "choose": "ACME APPAREL"})
    assert r["code"] == "B0001"


def test_lookup_no_result(mock: MockApp):
    tb = toolbox(mock)
    r = tb.call("lookup", {"field": "접수바이어", "keyword": "존재하지않는바이어"})
    assert r["error"]["code"] == "no_result"
    assert not mock.popups()


def test_combo_invalid_value_and_options(mock: MockApp):
    tb = toolbox(mock)
    assert "의류" in tb.call("list_options", {"field": "Sample Type"})["options"]
    r = tb.call("select_option", {"field": "Sample Type", "option": "없는값"})
    assert r["error"]["code"] == "invalid_value"


def test_unknown_field_gives_candidates(mock: MockApp):
    tb = toolbox(mock)
    r = tb.call("read_field", {"field": "Stile No"})
    assert r["error"]["code"] == "not_found" and "Style No" in r["error"]["candidates"]
    assert tb.call("read_field", {"field": "style no"})["ok"]  # 대소문자·공백 무시
    assert tb.call("read_field", {"field": "바이어"})["field"] == "접수바이어"  # 별칭


def test_get_state_is_compact(mock: MockApp):
    tb = toolbox(mock)
    r = tb.call("get_state")
    assert r["screen"] == "접수_IL_GENERAL" and r["tabs"] == {"outer": "기본내역", "inner": "입력항목1"}
    assert "Color" not in r["fields"]  # 보이지 않는 탭의 칸은 기본으로 빠짐
    assert len(r["text"]) < 6000  # 토큰 절약(대략 2~3천 토큰)
    full = tb.call("get_state", {"all_tabs": True})
    assert "Color" in full["fields"]


def test_switch_tab_and_check_read(mock: MockApp):
    tb = toolbox(mock)
    assert tb.call("switch_tab", {"tab": "입력항목2"})["tabs"]["inner"] == "입력항목2"
    assert tb.call("read_field", {"field": "긴급"})["value"] is False
    assert tb.call("toggle", {"field": "긴급", "on": True})["value"] is True
    assert tb.call("toggle", {"field": "긴급", "on": True})["value"] is True  # 이미 켜짐: 그대로
    assert mock.dump()["model"]["urgent"] is True
    assert tb.call("toggle", {"field": "긴급", "on": False})["value"] is False
    assert mock.dump()["model"]["urgent"] is False


def test_screenshot_field_region(mock: MockApp):
    tb = toolbox(mock)
    r = tb.call("screenshot", {"target": "접수바이어"})
    assert r["ok"] and r["w"] < 300 and r["h"] < 60
    import base64

    assert base64.b64decode(r["png_base64"]).startswith(b"\x89PNG")
    r = tb.call("screenshot", {"target": "form", "max_side": 400})
    assert max(r["w"], r["h"]) > 400 and r["bytes"] < 200_000


def test_open_screen_via_menu(tmp_path):
    app = MockApp(tmp_path, screen="none")
    try:
        tb = toolbox(app)
        r = tb.call("get_state")
        assert r["error"]["code"] == "no_screen"
        r = tb.call("open_screen", {"screen": "접수_IL_GENERAL"})
        assert r["ok"] and r["opened"], r
        r = tb.call("open_screen", {"screen": "general"})
        assert r["ok"] and r["screen"] == "접수_일반검사"
        assert tb.call("get_state")["screen"] == "접수_일반검사"
        r = tb.call("open_screen", {"screen": "il_general"})  # 이미 열림 → 앞으로
        assert r["ok"] and not r["opened"] and tb.call("get_state")["screen"] == "접수_IL_GENERAL"
    finally:
        app.close()


def test_general_screen_chained_combo(mock_general: MockApp):
    tb = toolbox(mock_general)
    opts = tb.call("list_options", {"field": "품목분류"})["options"]
    first = next(o for o in opts if o)
    assert tb.call("select_option", {"field": "품목분류", "option": first})["ok"]
    sub = tb.call("list_options", {"field": "중분류"})["options"]
    assert [o for o in sub if o]  # 연쇄 콤보가 채워짐
    second = next(o for o in sub if o)
    assert tb.call("select_option", {"field": "중분류", "option": second})["ok"]
    m = mock_general.dump()["model"]
    assert (m["category1"], m["category2"]) == (first, second)


def test_general_screen_fields_across_tabs(mock_general: MockApp):
    tb = toolbox(mock_general)
    r = tb.call("set_fields", {"items": [
        {"field": "접수바이어", "value": "NORTHSTAR OUTDOOR"}, {"field": "신청업체 코드", "value": "C1001"},
        {"field": "봉인여부", "value": True}, {"field": "요청일", "value": "2026-12-24"},
        {"field": "검사구분", "value": next(o for o in tb.call("list_options", {"field": "검사구분"})["options"] if o)}]})
    assert r["ok"], r["failed"]
    m = mock_general.dump()["model"]
    assert m["buyer_code"] == "B0003" and m["applicant_id"] == "C1001" and m["sealed"] is True
    assert m["request_date"] == "2026-12-24"


# ---------------------------------------------------------------- 32bit·IPC
PY32 = Path(os.environ.get("LOCALAPPDATA", "")).parent / "Roaming" / "uv" / "python" / \
    "cpython-3.12-windows-x86-none" / "python.exe"


@pytest.mark.skipif(not PY32.exists(), reason="32bit Python 없음")
def test_64bit_worker_drives_32bit_target(tmp_path):
    app = MockApp(tmp_path, python=str(PY32))
    try:
        tb = toolbox(app)
        assert tb.call("set_field", {"field": "접수바이어", "value": "NORTHSTAR OUTDOOR"})["code"] == "B0003"
        assert tb.call("set_field", {"field": "Sample Type", "value": "의류"})["ok"]
        assert tb.call("set_date", {"field": "접수일자", "date": "2026-12-30"})["ok"]
        assert tb.call("toggle", {"field": "샘플사진", "on": True})["ok"]
        r = tb.call("lookup", {"field": "계산바이어", "keyword": "acme", "choose": 1})
        assert r["code"] == "B0001", r
        m = app.dump()["model"]
        assert (m["sample_type"], m["receipt_date"], m["sample_photo"]) == ("의류", "2026-12-30", True)
    finally:
        app.close()


def test_worker_ipc_end_to_end(mock: MockApp):
    c = launch_worker("normal", hotkey=False)
    try:
        assert c.request("ping")["pong"]
        st = c.request("status")
        assert st["bits"] == 64 and not st["attached"]
        c.request("attach", hwnd=mock.frame)
        assert {t["name"] for t in c.request("list_tools")} >= {"get_state", "set_field", "click", "lookup"}
        assert "issue_approval" not in {t["name"] for t in c.request("list_tools")}
        assert c.call_tool("set_field", field="Style No", value="IPC-1")["verified"]
        r = c.call_tool("click", button="등록")
        assert r["error"]["code"] == "needs_approval"
        tok = c.request("issue_approval", action=r["error"]["action"])["token"]
        assert c.call_tool("click", button="등록", approval=tok)["ok"]
        assert c.call_tool("wait_for", what="dialog")["ok"]
        c.call_tool("answer_dialog", button="아니요")
        c.request("stop")
        assert c.call_tool("get_state")["error"]["code"] == "stopped"
        c.request("resume")
        assert c.call_tool("get_state")["ok"]
    finally:
        c.close()
    assert mock.dump()["model"]["style_no"] == "IPC-1"


@pytest.mark.skipif(not VENV32_PY.exists(), reason=".venv32 없음(scripts\\setup_x86.bat)")
def test_32bit_worker_ipc(mock: MockApp):
    c = launch_worker("x86", hotkey=False)
    try:
        assert c.request("status")["bits"] == 32
        c.request("attach", hwnd=mock.frame)
        r = c.call_tool("set_field", field="접수바이어", value="NORTHSTAR OUTDOOR")
        assert r["code"] == "B0003", r
        assert c.call_tool("toggle", field="샘플사진", on=True)["ok"]
        g = c.call_tool("lookup", field="계산바이어", keyword="acme", choose=2)
        assert g["code"] == "B0004", g
    finally:
        c.close()


def test_search_filled_fields_cannot_be_typed_over(mock: MockApp):
    """업체명처럼 검색이 채워 주는 칸은 직접 못 쓴다(덮어쓰면 코드와 이름이 어긋난 채 저장된다)."""
    tb = toolbox(mock)
    picked = tb.call("lookup", {"field": "신청업체 코드", "keyword": "가나섬유"})
    assert picked["ok"], picked
    for tool, args in [("set_field", {"field": "신청업체명", "value": "별나라섬유"}),
                       ("set_field", {"field": "신청업체 지역", "value": "부산"}),
                       ("select_option", {"field": "신청업체 업종", "option": "무역"}),
                       ("set_field", {"field": "신청업체명", "value": ""})]:
        r = tb.call(tool, args)
        assert not r["ok"] and r["error"]["code"] == "auto_filled" and "신청업체 코드" in r["error"]["message"], r
    same = tb.call("set_field", {"field": "신청업체명", "value": "(주)가나섬유"})  # 이미 그 값이면 성공
    assert same["ok"] and same["method"] == "unchanged"
    batch = tb.call("set_fields", {"items": [{"field": "신청업체명", "value": "별나라섬유"}, {"field": "Mill", "value": "가상밀"}]})
    assert [f["field"] for f in batch["failed"]] == ["신청업체명"] and batch["done"] == 1
    state = tb.call("get_state", {})
    assert state["fields"]["신청업체명"] == "(주)가나섬유" and state["fields"]["신청업체 지역"] == "서울"
    assert "신청업체명(자동)=" in state["text"]


def test_lookup_watches_filled_fields_when_map_is_silent(mock: MockApp):
    """지도에 fills가 없어도 검색이 채운 칸을 기억해 직접 쓰기를 막고, 없는 검색어는 칸에 남기지 않는다."""
    d = toolbox(mock)
    f = d.field("신청업체")
    saved, f.lookup.fills = list(f.lookup.fills), []
    try:
        r = d.call("lookup", {"field": "신청업체", "keyword": "가나섬유"})
        assert r["ok"] and "신청업체명" in r["filled"], r
        w = d.call("set_field", {"field": "신청업체명", "value": "아무 이름"})
        assert not w["ok"] and w["error"]["code"] == "auto_filled"
        n = d.call("lookup", {"field": "신청업체", "keyword": "없는업체zzz"})
        assert n["error"]["code"] == "no_result" and "지웠습니다" in n["error"]["message"]
        assert d.call("read_field", {"field": "신청업체"})["value"] == ""
    finally:
        f.lookup.fills = saved


def test_worker_popup_danger_button_runs_after_approval(mock: MockApp):
    """팝업의 위험 버튼: 실행층과 같은 방법(issue_approval)으로 받은 승인이 실제로 통과해야 한다."""
    c = launch_worker("normal", hotkey=False)
    try:
        c.request("attach", hwnd=mock.frame)
        assert c.call_tool("click", button="QR")["ok"]
        r = c.call_tool("answer_dialog", button="저장")
        assert r["error"]["code"] == "needs_approval", r
        tok = c.request("issue_approval", action=r["error"]["action"])["token"]
        assert c.call_tool("answer_dialog", button="저장", approval=tok)["ok"]
        c.call_tool("answer_dialog", button="확인")
    finally:
        c.close()
    assert mock.dump()["qr_settings"]["saves"] == 1

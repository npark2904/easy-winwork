"""T1: 열린 엑셀 창의 변경 목록 방식(xl_plan·xl_undo). 이 PC에는 엑셀이 없어 가짜 COM(fake_excel)으로 시험한다."""
from __future__ import annotations

import pytest

from easywinwork.automation import excel as X
from easywinwork.automation import xlplan

from fake_excel import FakeBook, FakeWindow


def make_tb(tmp_path, **kw):
    book = FakeBook(sheets=("접수", "메모"))
    book.fill("접수", "A1", [["회사", "수량", "상태"], ["가상상사", 3, "합격"], ["예시무역", 4, "불합격"], ["샘플산업", 5, "합격"]])
    tb = X.ExcelToolbox(window=FakeWindow(book), backup_dir=str(tmp_path / "bk"), sleep=lambda s: None, **kw)
    return tb, book


def cell(book, sheet, r, c):
    ws = next(s for s in book.sheets if s.Name == sheet)
    return ws._get(r, c, "f")


def test_read_only_code_needs_no_approval_and_changes_nothing(tmp_path):
    tb, book = make_tb(tmp_path)
    code = "rows = read(sheet='접수')\nresult = sum(r[1] for r in rows[1:] if r[2] == '합격')\nprint(sheets(), used_range('접수'))"
    r = tb.call("xl_plan", {"code": code, "description": "합격 수량 합계"})
    assert r["ok"] and r["result"] == 8 and r["changes"] == 0 and "['접수', '메모'] A1:C4" in r["output"]
    assert book.app.edits == 0 and not book.copies


def test_write_into_empty_cells_applies_without_approval_and_can_undo(tmp_path):
    tb, book = make_tb(tmp_path)
    code = "write('D1:D4', [['검토'], ['완료'], ['완료'], ['대기']], sheet='접수')\nset_format('A1:D1', sheet='접수', bold=True, fill='#FFFF00')"
    r = tb.call("xl_plan", {"code": code, "description": "검토 열 추가"})
    assert r["ok"] and r["risks"] == [] and r["verified"] and r["cells"] == 4, r
    assert cell(book, "접수", 1, 4) == "검토" and cell(book, "접수", 4, 4) == "대기"
    ws = book.sheets[0]
    assert ws.fmt[(1, 1)]["bold"] is True and ws.fmt[(1, 1)]["fill"] == 0x00FFFF  # '#FFFF00' → BGR
    assert not book.copies  # 파일 전체 사본은 뜨지 않는다
    # 되돌리기: 묻지 않고 이전 값·서식으로(2026-12-15 사용자 결정)
    u = tb.call("xl_undo")
    assert u["ok"] and u["undone"] and u["description"] == "검토 열 추가" and cell(book, "접수", 1, 4) is None and ws.fmt[(1, 1)]["bold"] is False
    assert tb.call("xl_undo")["error"]["code"] == "nothing_to_undo"


def test_overwrite_applies_without_approval_with_counted_summary_and_risks(tmp_path):
    """기존 값 덮어쓰기도 묻지 않고 적용한다(2026-12-15 사용자 결정). 앱이 센 요약과 주의할 점(risks)은 결과에 남는다."""
    tb, book = make_tb(tmp_path)
    args = {"code": "write('C2:C4', [['합격'], ['합격'], ['합격']], sheet='접수')", "description": "모두 합격으로"}
    r = tb.call("xl_plan", args)
    assert r["ok"] and r["verified"] and cell(book, "접수", 3, 3) == "합격", r
    # 앱이 센 결과: 실제로 바뀌는 칸은 C3 하나(나머지는 같은 값)
    assert r["cells"] == 1 and "바뀌는 칸 1개" in "\n".join(r["summary"]) and any("기존 값 1칸" in x for x in r["risks"]), r
    assert not book.copies  # 구조 변경이 아니면 파일 사본은 뜨지 않는다(xl_undo로 되돌림)
    assert tb.call("xl_undo")["ok"] and cell(book, "접수", 3, 3) == "불합격"


@pytest.mark.parametrize("code,reason", [
    ("write_formulas('D2', '=B2*2', sheet='접수')", "수식 1개를 넣음"),
    ("write('E1:E60', [[i] for i in range(60)], sheet='접수')", "기준 50칸 초과"),
    ("delete_rows(2, 1, sheet='접수')", "행·열 삭제"),
    ("delete_sheet('메모')", "시트 삭제"),
    ("clear('A2:A2', sheet='접수')", "기존 값 1칸"),
])
def test_risky_plans_apply_and_report_risks(tmp_path, code, reason):
    """위험한 계획도 묻지 않고 적용하고, 전에 승인 이유였던 글을 결과 risks로 알린다."""
    tb, book = make_tb(tmp_path)
    r = tb.call("xl_plan", {"code": code, "description": "x"})
    assert r["ok"] and any(reason in x for x in r["risks"]), r


def test_structural_change_takes_file_copy_and_applies(tmp_path):
    tb, book = make_tb(tmp_path)
    args = {"code": "delete_rows(3, 1, sheet='접수')\nadd_sheet('요약')", "description": "예시무역 행 삭제"}
    r = tb.call("xl_plan", args)
    assert r["ok"] and r["backup"] and len(book.copies) == 1 and any("행·열 삭제" in x for x in r["risks"])
    assert cell(book, "접수", 3, 1) == "샘플산업" and [s.Name for s in book.sheets] == ["접수", "메모", "요약"]
    assert book.app.DisplayAlerts is True
    u = tb.call("xl_undo")
    assert [s.Name for s in book.sheets] == ["접수", "메모"] and u["not_undone"] and u["backup"]  # 시트 추가는 되돌리고, 행 삭제는 사본으로


def test_text_starting_with_equals_stays_text(tmp_path):
    tb, book = make_tb(tmp_path)
    r = tb.call("xl_plan", {"code": "write('D1', '=1+1', sheet='접수')", "description": "x"})
    assert r["ok"] and cell(book, "접수", 1, 4) == "=1+1" and book.sheets[0].cells[(1, 4)][1] is None  # 수식이 아니라 글자


@pytest.mark.parametrize("code", [
    "import os", "x = read.__globals__", "x = (1).__class__", "y = '{0.__class__}'.format(1)",
    "g = (i for i in [1]); f = g.gi_frame", "_x = 1", "try:\n    pass\nexcept:\n    pass",
])
def test_code_check_blocks_escapes(tmp_path, code):
    tb, book = make_tb(tmp_path)
    r = tb.call("xl_plan", {"code": code, "description": "x"})
    assert r["error"]["code"] == "blocked_code", r


def test_helpers_return_plain_values_only_and_errors_change_nothing(tmp_path):
    tb, book = make_tb(tmp_path)
    r = tb.call("xl_plan", {"code": "result = [type(read('A1')).__name__]", "description": "x"})
    assert r["error"]["code"] == "blocked_code"
    r = tb.call("xl_plan", {"code": "v = read('A1:B2')\nresult = [isinstance(v, list), isinstance(v[1][1], int), v[0][0]]", "description": "x"})
    assert r["ok"] and r["result"] == [True, True, "회사"]
    r = tb.call("xl_plan", {"code": "write('A1:B2', [[1]], sheet='접수')\nwrite('Z1', 1)", "description": "x"})
    assert r["error"]["code"] == "code_error" and "2행 2열" in r["error"]["message"] and book.app.edits == 0
    r = tb.call("xl_plan", {"code": "write('D1', 1)\nraise ValueError('중간 실패')", "description": "x"})
    assert r["error"]["code"] == "code_error" and "(2줄)" in r["error"]["message"] and cell(book, "접수", 1, 4) is None


def test_protected_and_disabled(tmp_path):
    tb, book = make_tb(tmp_path)
    book.sheets[0].protected = True
    r = tb.call("xl_plan", {"code": "write('D1', 1, sheet='접수')", "description": "x"})
    assert r["error"]["code"] == "sheet_protected"
    tb2, _ = make_tb(tmp_path, allow_code=False)
    assert tb2.call("xl_plan", {"code": "result = 1", "description": "x"})["error"]["code"] == "code_disabled"


def test_auto_cells_setting(tmp_path):
    tb, book = make_tb(tmp_path)
    tb.auto_cells = 2
    r = tb.call("xl_plan", {"code": "write('E1:E3', [[1], [2], [3]], sheet='접수')", "description": "x"})
    assert r["ok"] and any("기준 2칸 초과" in x for x in r["risks"]), r
    tb.auto_cells = 50
    r = tb.call("xl_plan", {"code": "write('F1:F3', [[1], [2], [3]], sheet='접수')", "description": "x"})
    assert r["ok"] and r["risks"] == [], r


def test_color_and_column_helpers():
    assert xlplan._hex_to_bgr("#112233") == 0x332211 and xlplan._colindex("AA") == 27
    with pytest.raises(xlplan.PlanError):
        xlplan._hex_to_bgr("red")


def test_write_into_sheet_added_in_same_plan(tmp_path):
    """재측정 준비 중 찾은 것: 같은 계획에서 만든 시트에 쓰면 '시트가 없습니다'로 실패했다."""
    tb, book = make_tb(tmp_path)
    code = "add_sheet('요약')\nwrite('A1:B2', [['업체', '합계'], ['가상상사', 3]], sheet='요약')\nprint(sheets())"
    r = tb.call("xl_plan", {"code": code, "description": "요약 시트"})
    assert r["ok"] and r["risks"] == [] and "'요약'" in r["output"], r
    ws = next(s for s in book.sheets if s.Name == "요약")
    assert ws._get(2, 1, "f") == "가상상사"
    r = tb.call("xl_plan", {"code": "add_sheet('새')\nx = read('A1', sheet='새')", "description": "x"})
    assert r["error"]["code"] == "code_error" and "아직 읽을 수 없습니다" in r["error"]["message"]

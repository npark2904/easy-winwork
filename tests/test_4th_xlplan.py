"""4차 F2: xl_plan 넓히기 — 원본 모양 읽기(layout), 테두리·열 너비·행 높이·병합·그림, 다른 문서에서 복사(copy_from), 되돌리기.

가짜 엑셀(tests/fake_excel.py)로 시험한다. 실제 엑셀의 Range.Copy가 그림까지 옮기는지 등은 USER_CHECKLIST에서 확인한다.
"""
from __future__ import annotations

import base64

from fake_excel import FakeApp, FakeBook, FakeShape, FakeWindow

from easywinwork.automation import excel as X
from easywinwork.automation.safety import Approvals

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAFklEQVR42mP4z8DAwMDAxMDAwMDAAAAdBgT9i3wumgAAAABJRU5ErkJggg==")


def books():
    app = FakeApp()
    src = FakeBook("원본.xlsx", ("점검표",), app=app)
    dst = FakeBook("보고서.xlsx", ("Sheet1",), app=app)
    other = FakeBook("비밀.xlsx", ("급여",), app=app)  # 사용자가 고르지 않은 문서
    ws = src.sheets[0]
    src.fill("점검표", "A1", [["12월 점검 결과"], ["업체", "수량"], ["가람상사", 12], ["누리무역", 5]])
    ws.Range("A1:B1").Merge()
    ws.Range("A2:B2").Font.Bold = True
    ws.Range("A2:B2").Interior.Color = 0xD9D9D9
    ws.Range("A2:B4").Borders.LineStyle = 1
    ws.widths.update({1: 18.0, 2: 9.0})
    ws.heights[1] = 24.0
    ws.shapes.append(FakeShape(ws, "로고", 2, 4))
    other.fill("급여", "A1", [["비밀"]])
    return app, src, dst


def box(book, tmp_path, books_=("원본.xlsx", "보고서.xlsx")):
    ap = Approvals()
    tb = X.ExcelToolbox(window=FakeWindow(book), approvals=ap, backup_dir=str(tmp_path / "bk"), sleep=lambda s: None)
    tb.plan_books, tb.plan_files_dir = list(books_), str(tmp_path)
    return tb, ap


def plan(tb, ap, code):
    """xl_plan은 위험해도 묻지 않고 적용한다(2026-12-15 사용자 결정). 주의할 점은 결과 risks로 온다."""
    r = tb.call("xl_plan", {"code": code, "description": "시험"})
    assert r.get("error", {}).get("code") != "needs_approval", r
    return r


def test_layout_reads_shape_of_another_open_workbook_only_if_chosen(tmp_path):
    app, src, dst = books()
    tb, ap = box(dst, tmp_path)
    r = plan(tb, ap, "result = layout(range='A1:B4', sheet='점검표', workbook='원본.xlsx')")
    lay = r["result"]
    assert lay["col_widths"] == {"A": 18.0, "B": 9.0} and lay["row_heights"] == {"1": 24.0}
    assert lay["merges"] == ["A1:B1"] and lay["pictures"][0]["cell"] == "D2"
    assert lay["borders"]["A2"] == "LTRB" and lay["formats"]["A2"]["bold"] is True and lay["formats"]["A2"]["fill"] == "#D9D9D9"
    r = plan(tb, ap, "result = read(workbook='비밀.xlsx', sheet='급여')")
    assert r["error"]["code"] == "code_error" and "사용 중인 창이 아닙니다" in r["error"]["message"]


def test_copy_from_brings_everything_in_one_plan_without_a_code_card(tmp_path):
    app, src, dst = books()
    tb, ap = box(dst, tmp_path)
    r = tb.call("xl_plan", {"code": "copy_from('원본.xlsx', '점검표', 'A1:D5', 'A1')", "description": "원본 옮기기"})
    assert r["ok"] and r["verified"] and r["risks"] == [], r  # 빈 칸에 복사: 주의할 것 없음
    d = dst.sheets[0]
    assert d._get(3, 1, "v") == "가람상사" and d.fmt[(2, 1)]["bold"] is True and "T" in d.borders[(2, 1)]
    assert (1, 1, 1, 2) in d.merges and d.widths[1] == 18.0 and d.heights[1] == 24.0 and len(d.shapes) == 1
    assert "원본.xlsx" in r["summary"][0] and "열 너비" in r["summary"][0]
    # 되돌리면 값·서식·테두리·병합·크기·그림 모두 원래대로
    u = tb.call("xl_undo", {})  # 되돌리기도 묻지 않는다
    assert u["ok"] and u["undone"], u
    assert d._get(3, 1, "v") is None and not d.merges and not d.shapes and d.widths.get(1, 8.43) == 8.43
    assert not d.borders.get((2, 1)) and not d.fmt.get((2, 1), {}).get("bold")


def test_copy_over_existing_values_applies_and_reports_risk(tmp_path):
    """기존 값을 덮어쓰는 복사도 묻지 않고 적용하되 결과 risks에 알리고, xl_undo로 되돌릴 수 있다."""
    app, src, dst = books()
    dst.fill("Sheet1", "A3", [["있던 값"]])
    tb, ap = box(dst, tmp_path)
    r = tb.call("xl_plan", {"code": "copy_from('원본', '점검표', 'A1:B4', 'A1')", "description": "덮어쓰기"})
    assert r["ok"] and any("덮어쓰거나" in x for x in r["risks"]), r
    assert dst.sheets[0]._get(3, 1, "v") == "가람상사"
    assert tb.call("xl_undo", {})["ok"] and dst.sheets[0]._get(3, 1, "v") == "있던 값"


def test_border_size_merge_picture_helpers_and_undo(tmp_path):
    app, src, dst = books()
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "logo.png").write_bytes(PNG)
    tb, ap = box(dst, tmp_path)
    code = ("write('A1:C2', [['제목', None, None], ['가', '나', '다']])\n"
            "set_border('A2:C2', edges='outline')\nset_column_width('A:B', 20)\nset_row_height(1, 30)\n"
            "merge('A1:C1')\ninsert_picture('out/logo.png', 'E1', width=50)")
    r = plan(tb, ap, code)
    assert r["ok"] and r["verified"], r
    d = dst.sheets[0]
    assert d.borders[(2, 1)] >= {"L", "T", "B"} and "R" not in d.borders[(2, 1)] and d.borders[(2, 3)] >= {"R"}
    assert d.widths[1] == d.widths[2] == 20.0 and d.heights[1] == 30.0 and (1, 1, 1, 3) in d.merges
    assert d.shapes and d.shapes[0].TopLeftCell.Address == "$E$1" and d.shapes[0].Width == 50.0
    bad = plan(tb, ap, "insert_picture('../x.png', 'A1')")
    assert bad["error"]["code"] == "code_error" and "작업 폴더" in bad["error"]["message"]
    assert tb.call("xl_undo", {})["ok"]
    assert not d.merges and not d.shapes and d.widths.get(1, 8.43) == 8.43 and d.heights.get(1, 15.0) == 15.0 and not d.borders.get((2, 1))


def test_merge_that_drops_values_applies_and_reports_risk(tmp_path):
    """값이 사라지는 병합도 묻지 않고 적용하되 결과 risks에 '병합'을 알린다."""
    app, src, dst = books()
    dst.fill("Sheet1", "A1", [["왼쪽", "오른쪽"]])
    tb, ap = box(dst, tmp_path)
    r = tb.call("xl_plan", {"code": "merge('A1:B1')", "description": "병합"})
    assert r["ok"] and any("병합" in x for x in r["risks"]) and (1, 1, 1, 2) in dst.sheets[0].merges, r


def test_copy_without_range_takes_pictures_outside_the_used_range_and_a_narrow_range_says_so(tmp_path):
    app, src, dst = books()
    src.sheets[0].shapes.append(FakeShape(src.sheets[0], "도장", 2, 6))  # 사용 범위(A1:B4) 밖 F2
    tb, ap = box(dst, tmp_path)
    r = tb.call("xl_plan", {"code": "copy_from('원본.xlsx', '점검표', 'A1:B4', 'A1')", "description": "좁게"})
    assert r["ok"] and any("도장" in n and "범위 밖" in n for n in r.get("notes", [])), r
    assert tb.call("xl_undo", {})["ok"]
    r = tb.call("xl_plan", {"code": "copy_from('원본.xlsx', '점검표')", "description": "전부"})
    assert r["ok"] and not r.get("notes"), r
    assert {s.Name for s in dst.sheets[0].shapes} == {"로고", "도장"}

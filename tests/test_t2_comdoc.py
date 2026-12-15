"""T2: 열린 워드·파워포인트 창의 변경 목록 방식(com_plan·com_undo). 오피스가 없어 가짜 COM(fake_office)으로 시험한다. 내용은 가상."""
from __future__ import annotations

from easywinwork.automation.com import ComToolbox

from fake_office import Pres, PptApp, PptWin, WordApp, WordDoc, WordWin


def word(tmp_path, paras=("주간 보고", "이번 주 접수는 42건입니다.", "다음 주 계획"), tables=(), **kw):
    doc = WordDoc(list(paras), tables)
    app = WordApp(doc)
    tb = ComToolbox(1, "word", attach_fn=lambda h, k: (app, WordWin(doc, app)), backup_dir=str(tmp_path / "bk"), **kw)
    return tb, doc


def run(tb, code, desc="x", approve=False):
    r = tb.call("com_plan", {"code": code, "description": desc})
    if approve and not r["ok"] and r["error"]["code"] == "needs_approval":
        r = tb.call("com_plan", {"code": code, "description": desc, "approval": tb.approvals.issue(r["error"]["action"], "")})
    return r


def test_word_read_needs_no_approval(tmp_path):
    tb, doc = word(tmp_path, tables=[[["업체", "건수"], ["가상상사", "3"]]])
    r = run(tb, "result = [p['text'] for p in paragraphs()][:2] + [tables()[0][1][0]]")
    assert r["ok"] and r["result"] == ["주간 보고", "이번 주 접수는 42건입니다.", "가상상사"] and r["changes"] == 0
    assert doc.texts()[0] == "주간 보고"


def test_word_insert_multiline_auto_applies_keeps_lines_and_undo(tmp_path):
    tb, doc = word(tmp_path)
    r = run(tb, "insert_after(2, '장비 점검\\n시약 주문\\n보고서 제출')\nformat_paragraph(1, bold=True)", "할 일 세 줄 넣기")
    assert r["ok"] and r["approved"] is False and r["verified"], r
    assert doc.texts() == ["주간 보고", "이번 주 접수는 42건입니다.", "장비 점검", "시약 주문", "보고서 제출", "다음 주 계획"]
    assert doc.paras[0].font.get("Bold") is True and not doc.exported  # 파일 사본 없음
    u = tb.call("com_undo")
    u = tb.call("com_undo", {"approval": tb.approvals.issue(u["error"]["action"], "")})
    assert u["ok"] and doc.texts() == ["주간 보고", "이번 주 접수는 42건입니다.", "다음 주 계획"] and doc.paras[0].font.get("Bold") is False


def test_word_overwrite_and_delete_need_approval_and_use_plan_time_numbers(tmp_path):
    tb, doc = word(tmp_path)
    code = "delete_paragraph(3)\nset_paragraph(2, '이번 주 접수는 45건입니다.')\ninsert_after(1, '요약')"
    r = run(tb, code, "숫자 고치기")
    assert r["error"]["code"] == "needs_approval"
    detail = "\n".join(r["error"]["detail"])
    assert "문단 2: 이번 주 접수는 42건입니다. → 이번 주 접수는 45건입니다." in detail and "문단 삭제" in detail
    r = run(tb, code, "숫자 고치기", approve=True)
    assert r["ok"] and doc.texts() == ["주간 보고", "요약", "이번 주 접수는 45건입니다."], doc.texts()  # 번호는 계획 때 기준
    u = tb.call("com_undo")
    u = tb.call("com_undo", {"approval": tb.approvals.issue(u["error"]["action"], "")})
    assert doc.texts() == ["주간 보고", "이번 주 접수는 42건입니다.", "다음 주 계획"] and u["not_undone"]  # 지운 문단은 글만 되살림


def test_word_table_cell_and_errors(tmp_path):
    tb, doc = word(tmp_path, tables=[[["업체", "건수"], ["가상상사", ""]]])
    r = run(tb, "set_cell(1, 2, 2, '3')")
    assert r["ok"] and r["approved"] is False and doc.tables[0].rows[1][1] == "3"  # 빈 칸 채우기는 바로
    r = run(tb, "set_cell(1, 2, 1, '예시무역')")
    assert r["error"]["code"] == "needs_approval"  # 기존 글 바꾸기
    assert run(tb, "set_paragraph(9, 'x')")["error"]["code"] == "code_error"
    assert run(tb, "x = doc")["error"]["code"] == "code_error"  # 문서 객체는 없다
    assert run(tb, "x = paragraphs.__globals__")["error"]["code"] == "blocked_code"


def test_powerpoint_set_add_delete(tmp_path):
    pres = Pres([[("제목 1", "1분기 실적"), ("내용 2", "")]])
    app = PptApp(pres)
    tb = ComToolbox(2, "powerpoint", attach_fn=lambda h, k: (app, PptWin(pres, app)), backup_dir=str(tmp_path / "bk"))
    r = run(tb, "result = slides()[0]['shapes'][0]['text']")
    assert r["result"] == "1분기 실적"
    r = run(tb, "set_text(1, '내용 2', '매출 증가\\n비용 감소')\nadd_textbox(1, '참고')")
    assert r["ok"] and r["approved"] is False and pres.slides[0].shapes[1].text == "매출 증가\r비용 감소" and len(pres.slides[0].shapes) == 3
    r = run(tb, "delete_shape(1, '제목 1')", approve=True)
    assert r["ok"] and r["approved"] and r["backup"] and pres.copies  # 도형 삭제는 파일 사본
    r = run(tb, "set_text(1, '내용 2', '다른 글')")
    assert r["error"]["code"] == "needs_approval"


def test_onenote_and_disabled(tmp_path):
    tb = ComToolbox(3, "onenote", attach_fn=lambda h, k: (object(), None))
    assert tb.call("com_plan", {"code": "result = 1", "description": "x"})["error"]["code"] == "unsupported"
    tb2, _ = word(tmp_path, allow_code=False)
    assert tb2.call("com_plan", {"code": "result = 1", "description": "x"})["error"]["code"] == "code_disabled"

"""일괄 승인(propose_batch): 한 번 승인으로 여러 건을 등록하되, 승인된 행과 정확히 같은 건만 묻지 않고 등록한다."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_agent import j, make  # noqa: E402

from easywinwork.agent import attach_store as S  # noqa: E402
from easywinwork.agent.pyrun import PythonRunner  # noqa: E402

ROWS = [{"접수바이어": "가나다전자", "수량": 10, "품목": "필터"},
        {"접수바이어": "라마바화학", "수량": 20, "품목": "센서"},
        {"접수바이어": "사아자기계", "수량": 5, "품목": ""}]  # 셋째 행은 품목이 빈 값


def setup(tmp_path, rows=ROWS):
    ex, io, (w,) = make()
    store = S.AttachmentStore(tmp_path / "work")
    ex.store, ex.runner = store, PythonRunner(store.root)
    (store.root / "out" / "rows.json").write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    return ex, io, w, store


def approve_batch(ex, **kw):
    return ex.run("propose_batch", {"summary": "접수 입력(출처: 첨부1)", "file": "out/rows.json", "final_action": "등록", **kw})


def enter(ex, i, fields=("접수바이어", "수량", "품목"), file="out/rows.json"):
    """행 i의 값을 ref로 입력(빈 값 칸은 건너뜀)."""
    items = [{"field": f, "ref": {"file": file, "path": [i, f]}} for f in fields if ROWS[i].get(f) not in (None, "")]
    out = ex.run("set_fields", {"items": items})
    assert not out.is_error, out.text


def register(ex):
    return j(ex.run("click", {"button": "등록"}))


def n_cards(io):
    return len(io.approvals)


def test_card_summarizes_rows_and_flags_problems(tmp_path):
    rows = ROWS + [dict(ROWS[0])]  # 첫 행과 완전히 같은 행
    ex, io, w, store = setup(tmp_path, rows)
    out = approve_batch(ex)
    d = j(out)
    assert d["ok"] and d["approved"] and d["count"] == 4 and d["fields"] == ["접수바이어", "수량", "품목"]
    title, lines = io.approvals[-1]
    text = "\n".join(lines)
    assert "총 4건" in text and "빈 값: 품목 1건" in text and "내용이 완전히 같은 행이 1건" in text
    assert "수치 칸 수량: 최소 5 · 최대 20 · 합계 45" in text and "#1  접수바이어=가나다전자" in text and "#4" in text


def test_card_elides_the_middle_of_long_batches(tmp_path):
    rows = [{"접수바이어": "업체%d" % i, "수량": i} for i in range(40)]
    ex, io, w, store = setup(tmp_path, rows)
    approve_batch(ex)
    text = "\n".join(io.approvals[-1][1])
    assert "#8 " in text and "#9 " not in text and "(30건 생략)" in text and "#40 " in text and "#39 " in text


def test_each_approved_row_registers_without_asking_again(tmp_path):
    ex, io, w, store = setup(tmp_path)
    approve_batch(ex)
    assert n_cards(io) == 1
    for i in range(3):
        enter(ex, i)
        assert register(ex)["ok"]
    assert n_cards(io) == 1  # 일괄 승인 카드 한 장뿐
    notices = [e.data["text"] for e in io.events if e.kind == "notice" and "일괄 승인된" in e.data["text"]]
    assert len(notices) == 3 and "3건 중 3번째" in notices[-1]


def test_row_cannot_be_registered_twice(tmp_path):
    ex, io, w, store = setup(tmp_path)
    approve_batch(ex)
    enter(ex, 0)
    register(ex)
    enter(ex, 0)
    register(ex)
    # 진행 장부(작업 폴더)가 이미 넣은 건으로 알아본다. 장부가 없어도 일괄 승인이 '이미 등록'으로 막는다(아래)
    assert n_cards(io) == 2 and "이미 넣은 것으로" in "\n".join(io.approvals[-1][1])
    ex._batch["ledger"] = ""
    for n in list(ex._ledgers().books):
        ex._ledgers().remove(n)
    enter(ex, 0)
    register(ex)
    assert n_cards(io) == 3 and "이미 등록" in "\n".join(io.approvals[-1][1])


def test_hand_typed_field_falls_back_to_a_card(tmp_path):
    ex, io, w, store = setup(tmp_path)
    approve_batch(ex)
    enter(ex, 0, fields=("접수바이어", "수량"))
    ex.run("set_field", {"field": "품목", "value": "AI가 지어낸 값"})
    register(ex)
    assert n_cards(io) == 2 and "ref" in "\n".join(io.approvals[-1][1])


def test_value_not_in_approved_rows_falls_back(tmp_path):
    ex, io, w, store = setup(tmp_path)
    approve_batch(ex)
    # 승인 뒤 AI가 파일의 값을 바꿔도(run_python) 승인 당시 사본과 다르면 묻는다
    rows = [dict(r) for r in ROWS]
    rows[0]["수량"] = 9999
    (store.root / "out" / "rows.json").write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    enter(ex, 0)
    register(ex)
    assert n_cards(io) == 2 and "승인된 값과 다릅니다" in "\n".join(io.approvals[-1][1])


def test_ref_to_another_file_falls_back(tmp_path):
    ex, io, w, store = setup(tmp_path)
    approve_batch(ex)
    (store.root / "out" / "other.json").write_text(json.dumps(ROWS, ensure_ascii=False), encoding="utf-8")
    enter(ex, 0, file="out/other.json")
    register(ex)
    assert n_cards(io) == 2


def test_mixed_rows_fall_back(tmp_path):
    ex, io, w, store = setup(tmp_path)
    approve_batch(ex)
    ex.run("set_field", {"field": "접수바이어", "ref": {"file": "out/rows.json", "path": [0, "접수바이어"]}})
    ex.run("set_field", {"field": "수량", "ref": {"file": "out/rows.json", "path": [1, "수량"]}})
    register(ex)
    assert n_cards(io) == 2 and "다른 행" in "\n".join(io.approvals[-1][1])


def test_missing_field_of_the_row_falls_back(tmp_path):
    ex, io, w, store = setup(tmp_path)
    approve_batch(ex)
    enter(ex, 0, fields=("접수바이어", "수량"))  # 품목 빠짐
    register(ex)
    assert n_cards(io) == 2 and "칸" in "\n".join(io.approvals[-1][1])


def test_screen_value_changed_by_app_falls_back(tmp_path):
    ex, io, w, store = setup(tmp_path)
    approve_batch(ex)
    enter(ex, 0)
    w.values["수량"] = "11"  # VB6가 내부에서 값을 바꿈
    register(ex)
    assert n_cards(io) == 2 and "화면 값" in "\n".join(io.approvals[-1][1])


def test_empty_optional_field_row_registers(tmp_path):
    ex, io, w, store = setup(tmp_path)
    approve_batch(ex)
    enter(ex, 2)  # 품목이 빈 값인 행은 품목을 입력하지 않는다
    assert register(ex)["ok"] and n_cards(io) == 1


def test_other_button_or_dialog_buttons_still_ask(tmp_path):
    ex, io, w, store = setup(tmp_path)
    approve_batch(ex)
    enter(ex, 0)
    ex.run("click", {"button": "삭제"})  # FakeWorker는 삭제를 승인 요구로 만들지 않지만, 등록이 아니면 일괄 승인 대상이 아니다
    ex2, io2, w2, _ = setup(tmp_path / "b")
    approve_batch(ex2, final_action="저장")
    enter(ex2, 0)
    register(ex2)  # 등록 버튼인데 일괄 승인은 '저장'용 → 묻는다
    assert n_cards(io2) == 2


def test_batch_declined_gives_no_approval(tmp_path):
    ex, io, w, store = setup(tmp_path)
    io._approve = False
    d = j(approve_batch(ex))
    assert d["approved"] is False and ex._batch is None
    enter(ex, 0)
    io._approve = True
    register(ex)
    assert n_cards(io) == 2


def test_stop_cancels_batch(tmp_path):
    ex, io, w, store = setup(tmp_path)
    approve_batch(ex)
    ex.reset_approvals()
    enter(ex, 0)
    register(ex)
    assert n_cards(io) == 2


def test_batch_expires_after_idle(tmp_path):
    ex, io, w, store = setup(tmp_path)
    approve_batch(ex)
    ex._batch["until"] = time.time() - 1
    enter(ex, 0)
    register(ex)
    assert n_cards(io) == 2 and "만료" in "\n".join(io.approvals[-1][1])


def _fail_register(ex, w, code):
    real = w.call_tool

    def failing(name, **a):
        if name == "click" and a.get("approval"):
            w.calls.append((name, a))
            return {"ok": False, "error": {"code": code, "message": "실패"}}
        return real(name, **a)

    w.call_tool = failing
    register(ex)
    w.call_tool = real


def test_failure_before_pressing_frees_the_row(tmp_path):
    ex, io, w, store = setup(tmp_path)
    approve_batch(ex)
    enter(ex, 0)
    _fail_register(ex, w, "dialog_open")  # 누르기 전 검사에서 막힘(대화상자가 떠 있음)
    assert 0 not in ex._batch["consumed"]
    enter(ex, 0)
    assert register(ex)["ok"] and n_cards(io) == 1


def test_unclear_failure_keeps_the_row_and_asks_again(tmp_path):
    """누른 뒤에 났을 수 있는 실패(내부 오류·응답 없음)는 등록됐을 수 있다: 그 행을 묻지 않고 다시 넣지 않는다."""
    ex, io, w, store = setup(tmp_path)
    approve_batch(ex)
    enter(ex, 0)
    _fail_register(ex, w, "internal")
    assert 0 in ex._batch["consumed"] and 0 in ex._batch["unsure"]
    enter(ex, 0)
    register(ex)
    assert n_cards(io) == 2 and "넣어졌는지 모르는" in "\n".join(io.approvals[-1][1])


def test_bad_batch_files_are_refused(tmp_path):
    ex, io, w, store = setup(tmp_path)
    (store.root / "out" / "obj.json").write_text('{"a": 1}', encoding="utf-8")
    (store.root / "out" / "nested.json").write_text('[{"a": [1, 2]}]', encoding="utf-8")
    (store.root / "out" / "big.json").write_text(json.dumps([{"a": i} for i in range(501)]), encoding="utf-8")
    for f, code in (("out/obj.json", "bad_args"), ("out/nested.json", "bad_args"), ("out/big.json", "too_many"),
                    ("out/none.json", "bad_args"), ("../x.json", "bad_args")):
        out = approve_batch(ex, file=f)
        assert out.is_error and j(out)["error"]["code"] == code, f
    assert n_cards(io) == 0 and ex._batch is None
    out = ex.run("propose_batch", {"summary": "x", "file": "out/rows.json", "final_action": ""})
    assert out.is_error


def test_batch_tool_is_listed_with_program_arg_rules():
    ex, _, _ = make(n=2)
    by = {s.name: s for s in ex.specs()}
    assert "propose_batch" in by and "program" in by["propose_batch"].input_schema["properties"]


def test_field_changed_by_another_write_tool_falls_back_to_a_card(tmp_path):
    """승인된 행에 없는 칸을 목록 선택·체크·날짜·검색 도구로 바꾸면 묻지 않고 등록되면 안 된다."""
    ex, io, w, store = setup(tmp_path)
    approve_batch(ex)
    enter(ex, 0)
    ex.run("select_option", {"field": "결제방법", "option": "승인 안 된 값"})
    register(ex)
    assert n_cards(io) == 2 and "결제방법" in "\n".join(io.approvals[-1][1])


def test_other_write_tool_with_a_different_value_falls_back(tmp_path):
    ex, io, w, store = setup(tmp_path)
    approve_batch(ex)
    enter(ex, 0, fields=("접수바이어", "수량"))
    ex.run("select_option", {"field": "품목", "option": "다른 품목"})
    register(ex)
    assert n_cards(io) == 2

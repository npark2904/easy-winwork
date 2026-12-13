"""값 참조(ref)·승인 카드 원문 대조·파일 내보내기: 가짜 워커로 시험."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_agent import FakeIO, FakeWorker, j, make  # noqa: E402

from easywinwork.agent import attach_store as S  # noqa: E402
from easywinwork.agent.pyrun import PythonRunner  # noqa: E402
from easywinwork.agent.refs import RefError, resolve_ref  # noqa: E402

ROWS = [{"바이어": "가나다전자", "수량": 12, "비고": "긴급\n재시험"}, {"바이어": "라마바화학", "수량": 7.5, "비고": ""}]


def with_files(tmp_path):
    ex, io, (w,) = make()
    store = S.AttachmentStore(tmp_path / "work")
    ex.store, ex.runner = store, PythonRunner(store.root)
    (store.root / "out" / "rows.json").write_text(json.dumps(ROWS, ensure_ascii=False), encoding="utf-8")
    (store.root / "out" / "memo.txt").write_bytes("첫 줄\n둘째 줄\n".encode("utf-8"))
    return ex, io, w, store


# ---------------------------------------------------------------- resolve_ref
def test_resolve_json_and_txt(tmp_path):
    ex, io, w, store = with_files(tmp_path)
    r = store.root
    assert resolve_ref(r, {"file": "out/rows.json", "path": [0, "바이어"]}) == ("가나다전자", "out/rows.json[0].바이어")
    assert resolve_ref(r, {"file": "out/rows.json", "path": [1, "수량"]})[0] == 7.5
    assert resolve_ref(r, {"file": "out/rows.json", "path": [-1, "바이어"]})[0] == "라마바화학"
    assert resolve_ref(r, {"file": "out/memo.txt", "path": [1]})[0] == "둘째 줄"
    assert resolve_ref(r, {"file": "out/memo.txt"})[0] == "첫 줄\n둘째 줄\n"
    assert resolve_ref(r, {"file": "out/rows.json", "path": [0, "비고"]})[0] == "긴급\n재시험"  # 줄바꿈 그대로


@pytest.mark.parametrize("ref,part", [
    ({"file": "out/rows.json", "path": [5, "수량"]}, "찾을 수 없습니다"),
    ({"file": "out/rows.json", "path": [0, "없는키"]}, "없는 키".replace("없는 키", "없습니다")),
    ({"file": "out/rows.json", "path": [0]}, "객체"),
    ({"file": "out/rows.json", "path": [1, "비고"]}, "비어 있습니다"),
    ({"file": "out/rows.json", "path": [0, "수량", 1]}, "끝났습니다"),
    ({"file": "out/none.json"}, "없습니다"),
    ({"file": "../x.json"}, "밖"),
    ({"file": "C:/Windows/win.ini"}, "밖"),
    ({"file": "out/rows.csv"}, ".json 또는 .txt"),
    ({"file": "out/memo.txt", "path": [9]}, "범위 밖"),
    ({"path": [1]}, "형식"),
    ("out/rows.json", "형식"),
])
def test_resolve_errors_are_specific(tmp_path, ref, part):
    ex, io, w, store = with_files(tmp_path)
    with pytest.raises(RefError) as e:
        resolve_ref(store.root, ref)
    assert part in str(e.value)


def test_resolve_rejects_files_outside_even_via_symlink_like_paths(tmp_path):
    ex, io, w, store = with_files(tmp_path)
    (tmp_path / "secret.json").write_text('"x"', encoding="utf-8")
    for f in ("../secret.json", "out/../../secret.json", "/../secret.json"):
        with pytest.raises(RefError):
            resolve_ref(store.root, {"file": f})


# ---------------------------------------------------------------- 도구 실행
def test_specs_offer_ref_and_do_not_require_value():
    ex, _, _ = make()
    by = {s.name: s for s in ex.specs()}
    assert "ref" in by["set_field"].input_schema["properties"] and "value" not in by["set_field"].input_schema["required"]
    it = by["set_fields"].input_schema["properties"]["items"]["items"]
    assert "ref" in it["properties"] and it["required"] == ["field"]
    it = by["propose_plan"].input_schema["properties"]["items"]["items"]
    assert "ref" in it["properties"] and "value" not in it["required"]
    assert "ref" in by["set_dialog_field"].input_schema["properties"]
    assert "ref" not in by["read_field"].input_schema.get("properties", {})


def test_set_field_with_ref_sends_resolved_value(tmp_path):
    ex, io, w, store = with_files(tmp_path)
    out = ex.run("set_field", {"field": "접수바이어", "ref": {"file": "out/rows.json", "path": [0, "바이어"]}})
    assert j(out)["ok"] and w.calls[-1] == ("set_field", {"field": "접수바이어", "value": "가나다전자"})


def test_set_fields_mixed_ref_and_value(tmp_path):
    ex, io, w, store = with_files(tmp_path)
    items = [{"field": "수량", "ref": {"file": "out/rows.json", "path": [0, "수량"]}}, {"field": "비고", "value": "직접"}]
    out = ex.run("set_fields", {"items": items})
    assert not out.is_error
    sent = w.calls[-1][1]["items"]
    assert sent == [{"field": "수량", "value": 12}, {"field": "비고", "value": "직접"}]


def test_ref_errors_do_not_reach_the_worker(tmp_path):
    ex, io, w, store = with_files(tmp_path)
    n = len(w.calls)
    out = ex.run("set_field", {"field": "수량", "ref": {"file": "out/rows.json", "path": [9, "수량"]}})
    assert out.is_error and j(out)["error"]["code"] == "ref_failed" and "수량" in j(out)["error"]["message"]
    out = ex.run("set_field", {"field": "수량"})  # value도 ref도 없음
    assert out.is_error and j(out)["error"]["code"] == "ref_failed"
    out = ex.run("set_field", {"field": "수량", "value": 1, "ref": {"file": "out/rows.json", "path": [0, "수량"]}})
    assert out.is_error and "함께" in j(out)["error"]["message"]
    assert len(w.calls) == n


def test_ref_without_store_is_refused():
    ex, io, (w,) = make()
    out = ex.run("set_field", {"field": "수량", "ref": {"file": "out/rows.json", "path": [0]}})
    assert out.is_error and "첨부 작업 폴더" in j(out)["error"]["message"]


def test_plan_card_shows_source_and_screen_value(tmp_path):
    ex, io, w, store = with_files(tmp_path)
    w.values["접수바이어"] = "다른회사"
    ex.run("propose_plan", {"summary": "접수 입력(출처: 첨부1)", "items": [
        {"field": "접수바이어", "ref": {"file": "out/rows.json", "path": [0, "바이어"]}}]})
    title, lines = io.approvals[-1]
    assert "접수바이어: 가나다전자" in lines[0] and "화면 값이 다름" in lines[0] and "〔원문: out/rows.json[0].바이어〕" in lines[0]


def test_danger_card_compares_screen_with_source_and_flags_mismatch(tmp_path):
    ex, io, w, store = with_files(tmp_path)
    ex.run("set_field", {"field": "접수바이어", "ref": {"file": "out/rows.json", "path": [0, "바이어"]}})
    ex.run("click", {"button": "등록"})
    lines = io.approvals[-1][1]
    assert any("첨부 원문 대조(1칸): 모두 일치" in l for l in lines)
    assert any("접수바이어: 원문 가나다전자  /  화면 가나다전자  ✓" in l and "out/rows.json[0].바이어" in l for l in lines)
    # 등록이 끝나면 기록이 비워져 다음 건 카드에는 안 나온다
    ex.run("set_field", {"field": "접수바이어", "value": "직접입력"})
    ex.run("click", {"button": "등록"})
    assert not any("첨부 원문 대조" in l for l in io.approvals[-1][1])


def test_danger_card_flags_when_screen_changed_after_input(tmp_path):
    ex, io, w, store = with_files(tmp_path)
    ex.run("set_field", {"field": "접수바이어", "ref": {"file": "out/rows.json", "path": [1, "바이어"]}})
    w.values["접수바이어"] = "라마바"  # VB6가 내부에서 값을 바꿨다고 가정
    ex.run("click", {"button": "등록"})
    lines = io.approvals[-1][1]
    assert any("1칸이 다릅니다" in l for l in lines) and any("← 다름" in l for l in lines)


def test_overwriting_with_plain_value_clears_the_source_record(tmp_path):
    ex, io, w, store = with_files(tmp_path)
    ex.run("set_field", {"field": "접수바이어", "ref": {"file": "out/rows.json", "path": [0, "바이어"]}})
    ex.run("set_field", {"field": "접수바이어", "value": "손으로 바꿈"})
    ex.run("click", {"button": "등록"})
    assert not any("첨부 원문 대조" in l for l in io.approvals[-1][1])


def test_declined_registration_keeps_the_record(tmp_path):
    ex, io, w, store = with_files(tmp_path)
    io._approve = False
    ex.run("set_field", {"field": "접수바이어", "ref": {"file": "out/rows.json", "path": [0, "바이어"]}})
    ex.run("click", {"button": "등록"})
    assert ex._src["t0"]["접수바이어"][1] == "out/rows.json[0].바이어"


# ---------------------------------------------------------------- 내보내기
class SaveIO(FakeIO):
    def __init__(self, dest):
        super().__init__()
        self.dest, self.asked = dest, []

    def save_file(self, src, name):
        self.asked.append((Path(src).name, name))
        if self.dest is None:
            return None
        Path(self.dest).write_bytes(Path(src).read_bytes())
        return str(self.dest)


def test_export_file_saves_after_user_picks(tmp_path):
    ex, _, w, store = with_files(tmp_path)
    ex.io = SaveIO(tmp_path / "받은결과.json")
    out = ex.run("export_file", {"file": "out/rows.json", "name": "결과표"})
    d = j(out)
    assert d["ok"] and d["saved"] and Path(d["path"]).read_text(encoding="utf-8").startswith("[")
    assert ex.io.asked == [("rows.json", "결과표.json")]  # 확장자 보정


def test_export_file_user_cancel(tmp_path):
    ex, _, w, store = with_files(tmp_path)
    ex.io = SaveIO(None)
    d = j(ex.run("export_file", {"file": "out/rows.json"}))
    assert d["ok"] and d["saved"] is False


def test_export_file_only_from_out_folder(tmp_path):
    ex, _, w, store = with_files(tmp_path)
    ex.io = SaveIO(tmp_path / "x")
    (store.root / "att1.xlsx").write_bytes(b"x")
    for f in ("att1.xlsx", "../secret", "out/없음.csv", "out", ""):
        out = ex.run("export_file", {"file": f})
        assert out.is_error and j(out)["error"]["code"] == "bad_args", f
    assert ex.io.asked == []


def test_export_file_unsupported_io(tmp_path):
    ex, _, w, store = with_files(tmp_path)
    out = ex.run("export_file", {"file": "out/rows.json"})  # FakeIO에는 save_file이 없다
    assert out.is_error and j(out)["error"]["code"] == "unsupported"

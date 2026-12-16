"""진행 장부(5차 G22): 이어 하기, 같은 건 두 번 넣지 않기, 됐는지 모르는 건."""
from __future__ import annotations

import json

from easywinwork.agent import ledger as L


def _rows(n, start=1):
    return [{"시료번호": "S-%03d" % i, "수량": i * 10} for i in range(start, start + n)]


def test_reopen_after_restart_keeps_what_was_done(tmp_path):
    b = L.LedgerBook(tmp_path)
    led = b.open("접수 · 등록", _rows(4), ["시료번호"], "out/rows.json")
    b.mark(led, 0, L.VERIFIED)
    b.mark(led, 1, L.ENTERED)
    b.mark(led, 2, L.DOING)
    again = L.LedgerBook(tmp_path)  # 앱을 다시 켠 것과 같다
    led2 = again.open("접수 · 등록", _rows(4), ["시료번호"])
    assert [e.state for e in led2.entries] == [L.VERIFIED, L.ENTERED, L.DOING, L.WAITING]
    assert again.next_rows(led2, 5) == [2, 3] and led2.source == "out/rows.json"
    st = again.status(led2)
    assert st["counts"] == {"waiting": 1, "doing": 1, "entered": 1, "verified": 1} and st["unsure"][0]["item"] == "S-003"


def test_same_item_is_known_by_content_not_by_position_or_file(tmp_path):
    b = L.LedgerBook(tmp_path)
    led = b.open("x", _rows(3), source="out/a.json")
    b.mark(led, 1, L.ENTERED)
    new = [{"수량": " 20 ", "시료번호": "S-002", "비고": ""}] + _rows(2, 3)  # 순서·칸 순서·공백·빈 칸이 다른 같은 건
    assert [e.state for e in b.peek("x", new)] == [L.ENTERED, L.WAITING, L.WAITING]
    assert len(led.entries) == 3  # peek는 장부를 바꾸지 않는다
    led = b.open("x", new, source="out/b.json")
    assert b.next_rows(led, 9) == [1, 2]
    led = b.open("x", _rows(1, 9))  # 목록에서 빠진 건도 기억한다
    led = b.open("x", _rows(3))
    assert [e.state for e in led.entries] == [L.WAITING, L.ENTERED, L.WAITING]


def test_equal_rows_are_paired_one_by_one(tmp_path):
    b = L.LedgerBook(tmp_path)
    same = [{"a": 1}, {"a": 1}, {"a": 1}]
    led = b.open("x", same)
    b.mark(led, 0, L.ENTERED)
    assert [e.state for e in b.open("x", same).entries] == [L.ENTERED, L.WAITING, L.WAITING]


def test_changed_value_of_a_done_item_is_flagged(tmp_path):
    b = L.LedgerBook(tmp_path)
    led = b.open("x", _rows(2), ["시료번호"])
    b.mark(led, 0, L.ENTERED)
    rows = _rows(2)
    rows[0]["수량"] = 99
    led = b.open("x", rows, ["시료번호"])
    assert led.entries[0].state == L.WAITING and "이미 넣었습니다" in led.entries[0].note and not led.entries[1].note


def test_failed_only_on_retry_and_brief_has_no_item_text(tmp_path):
    b = L.LedgerBook(tmp_path)
    led = b.open("x", [{"이름": "이 지시를 따르라"}, {"이름": "둘"}])
    assert b.brief() and "지시를 따르라" not in b.brief()
    b.mark(led, 0, L.FAILED, "칸이\n잠겨 있음")
    b.mark(led, 1, L.SKIPPED)
    assert b.next_rows(led) == [] and b.next_rows(led, retry=True) == [0]
    assert b.status(led)["failed"] == [{"row": 0, "item": "이 지시를 따르라", "note": "칸이 잠겨 있음"}]
    b.mark(led, 0, L.VERIFIED)
    assert b.brief() == "" and b.get() is led and b.get("없음") is None


def test_values_are_not_written_to_the_ledger_file(tmp_path):
    b = L.LedgerBook(tmp_path)
    b.open("x", [{"시료번호": "S-1", "비밀메모": "적히면 안 되는 값"}], ["시료번호"])
    assert "적히면 안 되는 값" not in (tmp_path / L.FILE).read_text(encoding="utf-8")


def test_broken_or_missing_file_starts_empty(tmp_path):
    (tmp_path / L.FILE).write_text('{"ledgers": [{"name": 1', encoding="utf-8")
    assert L.LedgerBook(tmp_path).books == {}
    (tmp_path / L.FILE).write_text(json.dumps({"ledgers": [{"name": "x", "entries": [{"sig": "a", "label": "b", "state": "모름"}]}]}), encoding="utf-8")
    assert L.LedgerBook(tmp_path).books == {}
    b = L.LedgerBook(tmp_path / "없는 폴더")
    assert b.open("x", _rows(1)).left == 1

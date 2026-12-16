"""진행 장부(5차 G22): 이어 하기, 같은 건 두 번 넣지 않기, 됐는지 모르는 건, 읽지 못한 장부는 덮어쓰지 않기."""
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
    # 다시 열어도 자리는 그대로(지문으로 합침), 새 건(S-004)만 뒤에 붙는다. 다음 건은 지금 목록 순서로
    assert [e.state for e in led.entries] == [L.WAITING, L.ENTERED, L.WAITING, L.WAITING] and led.entries[3].label.startswith("S-004")
    assert [e.src for e in led.entries] == [-1, 0, 1, 2] and b.next_rows(led, 9) == [2, 3] and led.total == 3
    led = b.open("x", _rows(1, 9))  # 목록에서 빠진 건도 기억한다
    led = b.open("x", _rows(3))
    assert [e.state for e in led.entries[:3]] == [L.WAITING, L.ENTERED, L.WAITING] and len(led.entries) == 5


def test_number_spelling_is_the_same_item_but_codes_and_dates_are_not(tmp_path):
    b = L.LedgerBook(tmp_path)
    led = b.open("x", [{"번호": "007", "수량": 1000, "단가": 10, "날짜": "2026-12-16"}])
    b.mark(led, 0, L.ENTERED)
    same = [{"번호": "007", "수량": "1,000", "단가": "10.0", "날짜": "2026-12-16"}]
    assert [e.state for e in b.peek("x", same)] == [L.ENTERED]
    for other in ({"번호": "7"}, {"날짜": "2026/12/16"}, {"단가": "10.5"}):
        assert [e.state for e in b.peek("x", [{**same[0], **other}])] == [L.WAITING], other


def test_done_items_cannot_be_put_back_and_names_are_needed_with_many_ledgers(tmp_path):
    b = L.LedgerBook(tmp_path)
    led = b.open("x", _rows(2))
    b.mark(led, 0, L.ENTERED)
    b.mark(led, 1, L.DOING)
    for st in (L.WAITING, L.FAILED, L.SKIPPED):
        assert "clear" in b.can_mark(led.entries[0], st)
    for st in (L.VERIFIED, L.DOING, L.ENTERED):
        assert b.can_mark(led.entries[0], st) == ""
    for st in (L.ENTERED, L.FAILED, L.WAITING):  # 조회로 확인한 뒤 적는 길
        assert b.can_mark(led.entries[1], st) == ""
    assert b.get() is led
    b.open("y", _rows(1))
    assert b.get() is None and b.get("x") is led  # 장부가 여럿이면 이름이 있어야 한다
    assert b.remove("x") and b.get("x") is None and not b.remove("x")
    assert "x" not in json.loads((tmp_path / L.FILE).read_text(encoding="utf-8"))["ledgers"][0]["name"]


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
    new = led.entries[2]  # 값이 바뀐 건은 새 건으로 뒤에 붙고, 이미 넣은 건이 있다는 메모가 달린다
    assert new.state == L.WAITING and new.src == 0 and "이미 넣었습니다" in new.note and not led.entries[1].note
    assert led.entries[0].state == L.ENTERED and led.entries[0].src == -1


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
    st = b.status(led)
    assert st["counts"] == {"verified": 1, "skipped": 1}  # 넣음과 건너뜀은 따로 센다


def test_values_are_not_written_to_the_ledger_file(tmp_path):
    b = L.LedgerBook(tmp_path)
    b.open("x", [{"시료번호": "S-1", "비밀메모": "적히면 안 되는 값"}], ["시료번호"])
    assert "적히면 안 되는 값" not in (tmp_path / L.FILE).read_text(encoding="utf-8")


def test_broken_file_is_kept_aside_and_not_overwritten(tmp_path):
    broken = '{"ledgers": [{"name": 1'
    (tmp_path / L.FILE).write_text(broken, encoding="utf-8")
    b = L.LedgerBook(tmp_path)
    assert "깨져" in b.error and b.books == {}
    kept = list(tmp_path.glob("ledgers.broken-*.json"))
    assert len(kept) == 1 and kept[0].read_text(encoding="utf-8") == broken  # 옆에 이름을 바꿔 남긴다
    for call in (lambda: b.open("x", _rows(1)), lambda: b.get("x"), lambda: b.peek("x", _rows(1))):
        try:
            call()
            raise AssertionError("읽지 못한 장부를 썼다")
        except L.LedgerUnreadable:
            pass
    assert not (tmp_path / L.FILE).exists() and "알 수 없으니" in b.brief()
    # 상태 하나가 이상한 장부도 조용히 빼고 덮어쓰지 않는다
    bad = json.dumps({"ledgers": [{"name": "x", "entries": [{"sig": "a", "label": "b", "state": "모름"}]},
                                  {"name": "y", "entries": [{"sig": "c", "label": "d", "state": "entered"}]}]})
    (tmp_path / "b").mkdir()
    (tmp_path / "b" / L.FILE).write_text(bad, encoding="utf-8")
    assert L.LedgerBook(tmp_path / "b").error and len(list((tmp_path / "b").glob("ledgers.broken-*"))) == 1
    b = L.LedgerBook(tmp_path / "없는 폴더")  # 파일이 없으면 빈 장부로 시작한다
    assert not b.error and b.open("x", _rows(1)).left == 1


def test_locked_file_is_read_again_later_and_never_overwritten(tmp_path, monkeypatch):
    b = L.LedgerBook(tmp_path)
    led = b.open("x", _rows(2))
    b.mark(led, 0, L.ENTERED)
    before = (tmp_path / L.FILE).read_text(encoding="utf-8")
    real = type(tmp_path).read_text
    calls = []

    def locked(self, *a, **k):
        if self.name == L.FILE:
            calls.append(1)
            raise PermissionError("다른 프로그램이 쓰는 중")
        return real(self, *a, **k)

    monkeypatch.setattr(type(tmp_path), "read_text", locked)
    monkeypatch.setattr(L.time, "sleep", lambda s: None)
    c = L.LedgerBook(tmp_path)
    assert c.error and c.locked and len(calls) == L.LOAD_TRIES
    c._save()
    assert real(tmp_path / L.FILE, encoding="utf-8") == before  # 덮어쓰지 않았다
    monkeypatch.setattr(type(tmp_path), "read_text", real)
    c.reload_if_locked()
    assert not c.error and c.get("x").entries[0].state == L.ENTERED


def test_save_failure_is_reported(tmp_path, monkeypatch):
    b = L.LedgerBook(tmp_path)
    real = type(tmp_path).replace

    def fail(self, target):
        raise PermissionError("잠김")

    monkeypatch.setattr(type(tmp_path), "replace", fail)
    led = b.open("x", _rows(1))
    assert "쓰지 못했습니다" in b.save_error and b.status(led)["ledger_warning"] == b.save_error
    monkeypatch.setattr(type(tmp_path), "replace", real)
    b.mark(led, 0, L.ENTERED)
    assert b.save_error == "" and "ledger_warning" not in b.status(led)


def test_window_stamp_ignores_numbers_and_memory_is_kept_short(tmp_path):
    a = L.window_stamp([{"title": "알림", "text": "저장되었습니다.\n접수번호 2026-0001"}])
    b = L.window_stamp([{"title": "알림 ", "text": "저장되었습니다. 접수번호 2026-0458"}])
    c = L.window_stamp([{"title": "오류", "text": "저장되었습니다. 접수번호 2026-0001"}])
    assert a == b and a[0] != c[0] and a[1] == "알림" and L.window_stamp([]) == ("", "")
    book = L.LedgerBook(tmp_path)
    led = book.open("x", _rows(8))
    for i in range(7):
        book.mark(led, i, L.DOING, stamp="s%d" % i)
        book.mark(led, i, L.ENTERED, learn=True)
    assert led.ok_windows == ["s2", "s3", "s4", "s5", "s6"] and book.known_window(led, "s6") == "ok" and book.known_window(led, "s0") == ""
    book.mark(led, 7, L.DOING, stamp="s6")
    book.mark(led, 7, L.FAILED, learn=True)  # 같은 창을 실패로 다시 확인하면 실패 창으로 옮긴다
    assert book.known_window(led, "s6") == "fail" and "s6" not in led.ok_windows and led.entries[7].stamp == ""
    again = L.LedgerBook(tmp_path).get("x")
    assert again.fail_windows == ["s6"] and len(again.ok_windows) == 4

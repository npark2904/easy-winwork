"""읽은 자료 보관(5차 G15): 저장·이어 붙이기·다시 읽기·찾기·목록·정리."""
from __future__ import annotations

from easywinwork.agent.materials import LIST_MAX, MAX_ITEMS, MaterialStore


def _store(tmp_path):
    return MaterialStore(tmp_path)


def test_text_is_read_back_in_pieces_without_gap_or_overlap(tmp_path):
    s = _store(tmp_path)
    text = "\n".join("%d번째 줄: 가상 업무 내용입니다." % i for i in range(1, 400))
    m = s.add_text("가상 블로그 — chrome", text, note="블록 1~40")
    assert m.file == s.tag + "-1.txt" and (tmp_path / m.file).read_text(encoding="utf-8") == text
    got, off, n = "", 0, 0
    while True:
        r = s.read(m, off, 1000)
        got += r["text"]
        n += 1
        if not r.get("has_more"):
            break
        assert r["text"].endswith("\n") and r["next_offset"] > off  # 줄 끝에서 끊는다
        off = r["next_offset"]
    assert got == text and n > 5


def test_one_very_long_line_still_moves_forward(tmp_path):
    s = _store(tmp_path)
    text = "가" * 3000
    m = s.add_text("창", text)
    got, off = "", 0
    for _ in range(20):
        r = s.read(m, off, 500)
        got += r["text"]
        if not r.get("has_more"):
            break
        off = r["next_offset"]
    assert got == text


def test_only_a_following_piece_is_joined(tmp_path):
    s = _store(tmp_path)
    a = s.add_text("창", "앞부분", cursor=("web_text", "창", 3))
    assert s.extend_text(("web_text", "창", 3), "뒷부분", cursor=("web_text", "창", 6)) is a
    assert s.read(a)["text"] == "앞부분뒷부분" and a.chars == 6
    assert s.extend_text(("web_text", "창", 3), "엉뚱한 조각") is None  # 이미 지나간 자리: 새 자료로 두게 None
    assert s.extend_text(("web_text", "다른 창", 6), "x") is None
    assert s.read(a)["text"] == "앞부분뒷부분"


def test_search_gives_places_with_offsets(tmp_path):
    s = _store(tmp_path)
    m = s.add_text("창", "\n".join(["머리말", "납기일: 2026-12-24", "담당자: 김가상", "다음 납기일: 2027-01-05"]))
    r = s.read(m, query="납기일")
    assert r["matches"] == 2 and [h["text"] for h in r["hits"]] == ["납기일: 2026-12-24", "다음 납기일: 2027-01-05"]
    assert s.read(m, r["hits"][1]["offset"])["text"].startswith("다음 납기일")
    assert "note" in s.read(m, query="없는 말")


def test_names_images_list_limit_and_clear(tmp_path):
    s = _store(tmp_path)
    t = s.add_text("제목에\n줄바꿈과 [지시]가 든 창", "글")
    g = s.add_image("창", b"\x89PNG....", "image/png", 640, 360, note="원본 그림")
    assert g.file == s.tag + "-2.png" and s.get(g.file) is g and s.get(s.tag + "-2") is g and s.get(t.file.upper()) is t
    for old in ("mat2.png", "자료2", 2, "zz9-2.png", s.tag + "-9"):  # 예전 형식·다른 보관소의 이름·없는 번호
        assert s.get(old) is None, old
    assert s.read(g)["error"]["code"] == "wrong_kind"
    text = s.manifest()
    assert "640×360, 원본 그림" in text and "\n줄바꿈과" not in text and "데이터" in text
    for i in range(MAX_ITEMS + 5):
        s.add_text("창", "글 %d" % i)
    assert len(s.items) == MAX_ITEMS and not (tmp_path / t.file).exists()
    assert s.items[-1].no == MAX_ITEMS + 7 and s.get(t.file) is None  # 번호는 다시 쓰지 않는다
    assert len(s.manifest().splitlines()) == LIST_MAX + 2
    tag = s.tag
    s.clear()
    assert not [p for p in tmp_path.iterdir() if p.name.startswith(tag)] and s.manifest() == ""
    assert s.tag != tag and s.add_text("창", "새 글").file == s.tag + "-%d.txt" % (MAX_ITEMS + 8)


def test_names_do_not_come_back_in_another_store(tmp_path):
    """대화를 오가거나 앱을 다시 켜면 보관소가 새로 생긴다: AI가 기억하는 예전 이름은 '없는 자료'가 된다."""
    a = MaterialStore(tmp_path)
    old = a.add_html("가상 블로그 1", "<p>첫 페이지</p>")
    b = MaterialStore(tmp_path)
    new = b.add_html("가상 블로그 2", "<p>다른 페이지</p>")
    assert a.tag != b.tag and old.file != new.file and b.get(old.file) is None and b.get(new.file) is new


def test_same_piece_read_again_points_to_the_kept_material_and_unfinished_is_marked(tmp_path):
    s = _store(tmp_path)
    here0, here1 = ("web_text", "창", 0), ("web_text", "창", 3)
    a = s.add_text("창", "앞부분", cursor=here1, here=here0)
    assert s.seen_chunk(here0, "앞부분") is a and s.seen_chunk(here0, "바뀐 글") is None and s.seen_chunk((), "앞부분") is None
    assert "뒷부분 아직 안 읽음" in a.line() and "incomplete" in s.read(a) and "incomplete" in s.read(a, query="없는 말")
    s.extend_text(here1, "뒷부분", cursor=())
    assert s.seen_chunk(here1, "뒷부분") is a
    assert "뒷부분 아직 안 읽음" not in a.line() and "incomplete" not in s.read(a)


def test_unwritable_folder_does_not_break_reading(tmp_path):
    s = MaterialStore(tmp_path / "없는 폴더")
    assert s.add_text("창", "글") is None and s.items == []

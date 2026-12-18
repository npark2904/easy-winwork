"""화면 글자 찾기(win_find_text)와 찾은 글자로 누르기(win_click found=N).

- 맞추기·정규화·상자 합치기·낱말 일부 비율·비슷한 것(near)·줄 다시 묶기·조각 나누기: 가짜 인식 결과로(부품이 없어도 돈다).
- 진짜 Windows 글자 인식: Qt로 그린 한국어·영어 글자 그림. 인식 부품이 없으면 건너뛴다.
- 누르기: 가상 메모장 창(실제 창, 창 메시지) + 캡처만 가짜 그림으로 바꿔 끼운다. 사용자 마우스·키보드·클립보드는 건드리지 않는다.
"""
from __future__ import annotations

import ctypes
import time

import pytest

from easywinwork.automation import ocr
from easywinwork.automation import win32 as w
from easywinwork.automation.generic import GenericToolbox
from test_r7_generic import _box, note  # noqa: F401  (가상 메모장 장치를 같이 쓴다)

OCR_OK = ocr.available()[0]
needs_ocr = pytest.mark.skipif(not OCR_OK, reason="Windows 글자 인식을 쓸 수 없는 PC")


# ------------------------------------------------------------------ 가짜 인식 결과
def line(*words, x=0, y=10, h=12, gap=5):
    """낱말 목록 → 줄(글자 하나당 너비 10). 낱말 사이는 gap."""
    out, cx = [], x
    for t in words:
        out.append(ocr.Word(t, cx, y, len(t) * 10, h))
        cx += len(t) * 10 + gap
    return ocr.Line(" ".join(words), out)


# ------------------------------------------------------------------ 순수 함수
def test_norm_nfkc_case_and_spaces():
    assert ocr.norm(" 삭 제 ") == "삭제"
    assert ocr.norm("ＳＡＶＥ Ｏrder") == "saveorder"  # 전각·대소문자·공백
    assert ocr.norm("") == ocr.norm(None) == ""


def test_exact_match_across_words_merges_boxes():
    lines = [line("거래처", "코드", "조회"), line("Save", "Order", y=40)]
    [h] = ocr.find_exact(lines, "거래처 코드")
    assert h.match == "거래처 코드" and h.line == "거래처 코드 조회" and h.partial is False
    assert h.box == (0, 10, 55, 12)  # 두 낱말 상자의 합(0~30, 35~55)
    [s] = ocr.find_exact(lines, "ＳAVEorder")  # 정규화: 전각·대소문자·공백이 달라도 맞는다
    assert s.match == "Save Order" and s.box[1] == 40
    assert ocr.find_exact(lines, "") == [] and ocr.find_exact(lines, "없는 글자") == []


def test_exact_match_in_two_lines_and_non_overlapping():
    lines = [line("확인", y=10), line("확인", "취소", y=40), line("aaaa", y=70)]
    hits = ocr.find_exact(lines, "확인")
    assert [h.box[1] for h in hits] == [10, 40]
    assert len(ocr.find_exact(lines, "aa")) == 2  # 겹치지 않게 앞에서부터(aaaa → aa, aa)


def test_partial_word_cuts_box_by_character_ratio():
    lines = [line("삭제하기", "닫기")]  # 낱말 4글자 = 너비 40
    [h] = ocr.find_exact(lines, "삭제")
    assert h.partial is True and h.match == "삭제하기"
    assert h.box == (0, 10, 20, 12)  # 앞 2글자 = 절반
    [h2] = ocr.find_exact(lines, "하기닫")  # 낱말 가운데서 시작해 다음 낱말까지
    assert h2.partial is True and h2.box[0] == 20 and h2.box[0] + h2.box[2] == 55  # 둘째 낱말(45~65)은 첫 글자까지만(45~55)


def test_near_matches_hangul_by_jamo_and_threshold():
    lines = [line("삭재"), line("전혀", "다른", y=40), line("Delete", y=70)]
    near = ocr.find_near(lines, "삭제")
    assert near and near[0].match == "삭재" and near[0].ratio >= 0.6 and near[0].box[1] == 10
    assert all(h.ratio >= 0.6 for h in near)
    assert ocr.find_near(lines, "zzzzzz") == []
    many = [line("조회%d" % i, y=10 + i * 20) for i in range(9)]
    assert len(ocr.find_near(many, "조외1")) <= 5  # 최대 5개


def test_regroup_joins_split_line_and_keeps_columns_apart():
    # 엔진이 한 줄을 둘로 쪼갠 경우: 같은 높이·가까운 낱말은 한 줄로
    a = ocr.Line("거래처", [ocr.Word("거래처", 0, 10, 30, 12)])
    b = ocr.Line("10 조회", [ocr.Word("10", 35, 10, 20, 12), ocr.Word("조회", 60, 11, 20, 12)])
    far = ocr.Line("종료", [ocr.Word("종료", 400, 10, 20, 12)])  # 멀리 떨어진 칸은 다른 줄
    below = ocr.Line("저장", [ocr.Word("저장", 0, 40, 20, 12)])
    got = ocr.regroup([a, b, far, below])
    assert [ln.text for ln in got] == ["거래처 10 조회", "종료", "저장"]


def test_tiles_cover_the_image_within_limits():
    for W, H, k in [(1920, 1080, 2), (2560, 1440, 4), (3000, 3000, 2), (12000, 300, 1), (300, 12000, 2)]:
        tiles = ocr._tiles(W, H, k, 9984)
        assert min(t[0] for t in tiles) == 0 and min(t[1] for t in tiles) == 0
        assert max(t[0] + t[2] for t in tiles) == W and max(t[1] + t[3] for t in tiles) == H
        assert all(t[2] * k <= 9984 and t[3] * k <= 9984 and t[2] * t[3] * k * k <= ocr.CAP + 4 * ocr.OVERLAP * 12000 for t in tiles)
    assert len(ocr._tiles(1920, 1080, 2, 9984)) == 1


def test_upscale_doubles_size_and_smooths():
    W, H = 4, 2
    row = bytes([0, 0, 0, 255]) * 2 + bytes([200, 200, 200, 255]) * 2  # 왼쪽 검정 · 오른쪽 밝음
    w2, h2, big = ocr._upscale(W, H, row * H, 2)
    assert (w2, h2, len(big)) == (8, 4, 8 * 4 * 4)
    assert big[0:4] == bytes([0, 0, 0, 255])  # 첫 점은 그대로
    mid = big[(3 * 4):(3 * 4) + 4]  # 검정과 밝음 사이: 평균
    assert 90 <= mid[0] <= 110 and ocr._upscale(W, H, row * H, 1)[2] == row * H


# ------------------------------------------------------------------ Qt로 그린 글자 그림
def render(W, H, items, px=14, family="Malgun Gothic"):
    """items = [(글자, x, y)] → (BGRA 바이트, [진짜 글자 상자])."""
    QtGui = pytest.importorskip("PySide6.QtGui")
    app = QtGui.QGuiApplication.instance() or QtGui.QGuiApplication([])  # noqa: F841
    img = QtGui.QImage(W, H, QtGui.QImage.Format_ARGB32)
    img.fill(QtGui.QColor("#f0f0f0"))
    p = QtGui.QPainter(img)
    f = QtGui.QFont(family)
    f.setPixelSize(px)
    p.setFont(f)
    p.setPen(QtGui.QColor("#000000"))
    fm = QtGui.QFontMetrics(f)
    truth = []
    for t, x, y in items:
        p.drawText(x, y + fm.ascent(), t)
        truth.append((x, y, fm.horizontalAdvance(t), fm.height()))
    p.end()
    return bytes(img.constBits()), truth


def inside(box, truth, tol=6):
    """찾은 상자의 가운데가 진짜 글자 상자 안(여유 tol)인가."""
    cx, cy = box[0] + box[2] / 2, box[1] + box[3] / 2
    return truth[0] - tol <= cx <= truth[0] + truth[2] + tol and truth[1] - tol <= cy <= truth[1] + truth[3] + tol


@needs_ocr
def test_real_ocr_finds_korean_and_english_at_known_places():
    items = [("삭제", 30, 20), ("조회", 200, 20), ("접수번호", 30, 90), ("Save Order", 300, 90), ("시험 의뢰서 작성", 30, 160)]
    data, truth = render(600, 220, items, px=16)
    lines = ocr.recognize(600, 220, data)
    assert lines
    for (t, *_), box in zip(items, truth):
        hits = ocr.find_exact(lines, t)
        assert hits, (t, [ln.text for ln in lines])
        assert any(inside(h.box, box) for h in hits), (t, [h.box for h in hits], box)


@needs_ocr
def test_real_ocr_small_text_is_read_better_with_upscale():
    """보통 UI 글자(13px 안팎): 2배 확대가 원래 크기보다 낫거나 같다(작은 글자를 위해 확대를 켜 둔 이유)."""
    texts = ["거래처 코드", "조회 저장 등록", "접수번호 20261218", "수출 승인 상태", "입고일자", "바이어명 입력", "시험 의뢰서"]
    items = [(t, 20, 14 + i * 36) for i, t in enumerate(texts)]
    data, _ = render(420, 14 + 36 * len(texts), items, px=13)
    h1 = sum(bool(ocr.find_exact(ocr.recognize(420, 14 + 36 * len(texts), data, scale=1), t)) for t in texts)
    h2 = sum(bool(ocr.find_exact(ocr.recognize(420, 14 + 36 * len(texts), data, scale=2), t)) for t in texts)
    assert h2 >= h1 and h2 >= len(texts) - 2, (h1, h2)


# ------------------------------------------------------------------ 가상 메모장 + 가짜 캡처로 win_find_text·누르기
class Screen:
    """창 크기의 가짜 캡처. set()으로 그림 내용을 바꾼다."""

    def __init__(self, W, H):
        self.W, self.H, self.img, self.truth = W, H, b"", []

    def set(self, items, px=16):
        self.img, self.truth = render(self.W, self.H, items, px=px)
        return self.truth

    def capture(self, h):
        return self.W, self.H, self.img


@pytest.fixture
def scr(note, monkeypatch):
    h, _ = note
    g, _ = _box(h)
    _, _, W, H = w.rect(h)
    s = Screen(W, H)
    monkeypatch.setattr(w, "capture", s.capture)
    return g, h, s


ITEMS = [("삭제", 40, 40), ("조회", 160, 40), ("접수번호", 40, 120), ("조회", 160, 200)]


@needs_ocr
def test_find_text_lists_found_with_boxes_in_screenshot_space(scr):
    g, h, s = scr
    s.set(ITEMS)
    g.call("win_screenshot", {"max_side": 200})  # 그림이 줄어 있어도 box는 그 그림 좌표
    r = g.call("win_find_text", {"text": "조회"})
    assert r["ok"] and r["box_space"] == "screenshot" and r["lang"] and [d["n"] for d in r["found"]] == [1, 2]
    k = g.shot["shown_w"] / g.shot["src_w"]
    for d, t in zip(r["found"], (s.truth[1], s.truth[3])):
        bx = [v / k for v in d["box"]]
        assert inside(bx, t, tol=12) and d["match"] == "조회" and d["line"]
    assert g.found["items"][1]["cx"] > 0 and set(g.found["items"][1]) >= {"box", "cx", "cy", "text", "ctx", "query", "rect", "crop", "approx", "clickable"}


@needs_ocr
def test_find_text_without_screenshot_uses_window_pixels_and_lists_lines(scr):
    g, h, s = scr
    s.set(ITEMS)
    r = g.call("win_find_text", {})
    assert r["ok"] and r["box_space"] == "window" and "note" in r
    texts = " ".join(d["text"] for d in r["lines"])
    assert "삭제" in texts and "접수번호" in texts
    assert [d["n"] for d in r["lines"]] == list(range(1, len(r["lines"]) + 1)) and "found" not in r
    assert "누를 수 없" in r["note_lines"] and g.found["lines"] and g.found["items"] == {}  # 줄 목록은 읽기용(M4)
    c = g.call("win_click", {"found": 1, "label": "줄"})  # 줄 전체의 가운데를 누르게 되므로 거절
    assert c["error"]["code"] == "need_find" and "win_find_text(text" in c["error"]["message"], c


@needs_ocr
def test_find_text_near_and_not_found_hints(scr):
    g, h, s = scr
    s.set(ITEMS)
    r = g.call("win_find_text", {"text": "접수번오"})  # 한 글자 틀림 → 비슷한 것
    assert r["ok"] and r["found"] == [] and r["near"] and r["near"][0]["approx"] is True and r["near"][0]["match"].startswith("접수")
    assert r["near"][0]["n"] in g.found["items"] and "hint" in r
    r = g.call("win_find_text", {"text": "존재하지않는글자xyz"})
    assert r["ok"] and r["found"] == [] and "near" not in r and "hint" in r


@needs_ocr
def test_find_text_region_uses_screenshot_region_rule(scr):
    g, h, s = scr
    s.set(ITEMS)
    assert g.call("win_find_text", {"text": "조회", "region": [0, 0, 10, 10]})["error"]["code"] == "need_screenshot"
    g.call("win_screenshot")
    shown = g.shot["shown_w"], g.shot["shown_h"]
    r = g.call("win_find_text", {"text": "조회", "region": [0, 150, shown[0], 120]})  # 아래쪽 조회 하나만 들어오는 영역
    assert r["ok"] and len(r["found"]) == 1 and inside(r["found"][0]["box"], s.truth[3], tol=12)


# ------------------------------------------------------------------ found=N 누르기
def expect_point(g, h, truth):
    wx, wy, _, _ = w.rect(h)
    return wx + truth[0] + truth[2] / 2, wy + truth[1] + truth[3] / 2


@needs_ocr
def test_click_found_goes_to_the_screen_point_like_a_coordinate_click(scr):
    g, h, s = scr
    s.set(ITEMS)
    g.call("win_screenshot")
    r = g.call("win_find_text", {"text": "접수번호"})
    n = r["found"][0]["n"]
    c = g.call("win_click", {"found": n})  # label을 비우면 찾은 글자가 이름
    assert c["ok"] and c["clicked"] == "접수번호" and c["found"] == {"n": n, "text": "접수번호"} and "hit" in c
    ex, ey = expect_point(g, h, s.truth[2])
    assert abs(g.last_point[0] - ex) <= 8 and abs(g.last_point[1] - ey) <= 8, (g.last_point, (ex, ey))
    # 같은 화면 좌표를 그림 좌표 x, y로 눌렀을 때와 같은 자리(한곳에서 푼다)
    it = g.found["items"][n]
    k = g.shot["shown_w"] / g.shot["src_w"]
    c2 = g.call("win_click", {"label": "같은 자리", "x": it["cx"] * k, "y": it["cy"] * k})
    assert c2["ok"] and abs(g.last_point[0] - (w.rect(h)[0] + it["cx"])) <= 1 and abs(g.last_point[1] - (w.rect(h)[1] + it["cy"])) <= 1


@needs_ocr
def test_click_found_dangerous_recognized_text_needs_approval(scr):
    g, h, s = scr
    s.set(ITEMS)
    r = g.call("win_find_text", {"text": "삭제"})
    n = r["found"][0]["n"]
    c = g.call("win_click", {"found": n, "label": "확인 단추"})  # AI는 '확인'이라 해도 인식한 글자가 '삭제'
    assert c["ok"] is False and c["error"]["code"] == "needs_approval" and "삭제" in c["error"]["action"], c
    bad = g.approvals.issue("win_click:다른 것", "")
    assert g.call("win_click", {"found": n, "label": "확인 단추", "approval": bad})["error"]["code"] == "needs_approval"
    tok = g.approvals.issue(c["error"]["action"], "")
    assert g.call("win_click", {"found": n, "label": "확인 단추", "approval": tok})["ok"]
    # 위험하지 않은 글자는 묻지 않는다
    r = g.call("win_find_text", {"text": "접수번호"})
    assert g.call("win_click", {"found": r["found"][0]["n"]})["ok"]


@needs_ocr
def test_click_found_still_needs_session_approval(scr):
    g, h, s = scr
    s.set(ITEMS)
    g.grant_until = 0.0  # 조작 시작 승인이 없으면 좌표 누르기와 똑같이 먼저 묻는다
    r = g.call("win_find_text", {"text": "접수번호"})
    c = g.call("win_click", {"found": r["found"][0]["n"]})
    assert c["error"]["code"] == "needs_approval" and "win_session" in c["error"]["action"]
    assert g.call("win_click", {"found": r["found"][0]["n"], "approval": g.approvals.issue(c["error"]["action"], "")})["ok"]


@needs_ocr
def test_click_found_refuses_when_window_moved(scr):
    g, h, s = scr
    s.set(ITEMS)
    n = g.call("win_find_text", {"text": "접수번호"})["found"][0]["n"]
    x, y, W, H = w.rect(h)
    ctypes.windll.user32.MoveWindow(h, x + 12, y + 7, W, H, True)
    time.sleep(0.2)
    c = g.call("win_click", {"found": n})
    assert c["error"]["code"] == "window_moved" and "win_find_text" in c["error"]["message"], c


@needs_ocr
def test_click_found_refuses_when_screen_changed(scr):
    g, h, s = scr
    s.set(ITEMS)
    n = g.call("win_find_text", {"text": "접수번호"})["found"][0]["n"]
    s.set([("저장하기", 40, 40), ("닫기", 160, 40), ("완전히 다른 화면", 40, 120), ("조회", 160, 200)])  # 그 자리의 글자가 바뀜(스크롤·다른 화면)
    c = g.call("win_click", {"found": n})
    assert c["error"]["code"] == "screen_changed" and "win_find_text" in c["error"]["message"], c
    # 다시 찾으면 새 번호로 누를 수 있다
    n2 = g.call("win_find_text", {"text": "저장하기"})["found"][0]["n"]
    assert g.call("win_click", {"found": n2, "label": "저장하기 글자"})["error"]["code"] == "needs_approval"  # '저장'은 위험 글자


@needs_ocr
def test_click_found_unchanged_screen_ignores_small_noise(scr):
    g, h, s = scr
    s.set(ITEMS)
    n = g.call("win_find_text", {"text": "접수번호"})["found"][0]["n"]
    img = bytearray(s.img)
    for i in range(0, 40, 4):  # 먼 곳의 몇 점이 달라져도(커서 깜박임 정도) 같은 화면
        img[i:i + 3] = b"\x00\x00\x00"
    s.img = bytes(img)
    assert g.call("win_click", {"found": n})["ok"]


@needs_ocr
def test_found_is_cleared_when_window_changes_and_errors(scr):
    g, h, s = scr
    s.set(ITEMS)
    assert g.call("win_click", {"found": 1})["error"]["code"] == "need_find"  # 찾은 적 없음
    n = g.call("win_find_text", {"text": "접수번호"})["found"][0]["n"]
    assert g.call("win_click", {"found": 99})["error"]["code"] == "need_find"  # 없는 번호
    assert g.call("win_click", {"found": n, "control": 1})["error"]["code"] == "bad_args"  # 다른 대상과 같이 쓰지 않는다
    assert g.call("win_click", {"found": n, "x": 1, "y": 1, "label": "x"})["error"]["code"] == "bad_args"
    assert g.call("win_click", {"found": "abc"})["error"]["code"] == "bad_args"
    from easywinwork.automation import generic_find as F

    g.found["t"] = time.time() - F.FOUND_TTL - 1
    assert g.call("win_click", {"found": n})["error"]["code"] == "need_find"
    n = g.call("win_find_text", {"text": "접수번호"})["found"][0]["n"]
    g.call("win_windows")
    g.call("win_use_window", {"n": 1})  # 창을 고르면 비운다
    assert g.found is None and g.call("win_click", {"found": n})["error"]["code"] == "need_find"
    g.call("win_find_text", {"text": "접수번호"})
    assert g.found
    g.attach(h)  # 다시 붙어도 비운다
    assert g.found is None
    g.call("win_find_text", {"text": "접수번호"})
    g.uia.scroll = lambda *a, **k: {"scrolled": "down", "by": "uia"}  # 가상 메모장은 스크롤이 없으니 접근성 스크롤이 된 것으로
    assert g.call("win_scroll", {"direction": "down"})["ok"]  # 스크롤하면 자리가 달라진다
    assert g.found is None


@needs_ocr
def test_win_do_list_refuses_found_clicks(scr):
    g, h, s = scr
    s.set(ITEMS)
    n = g.call("win_find_text", {"text": "접수번호"})["found"][0]["n"]
    r = g.call("win_do", {"steps": [{"do": "click", "found": n, "label": "접수번호"}]})
    assert r["ok"] is False and "found" in r["error"]["message"] and "따로" in r["error"]["message"], r


def test_unavailable_gives_reason_and_coordinate_hint(scr, monkeypatch):
    g, h, s = scr
    monkeypatch.setattr(ocr, "available", lambda: (False, "한국어 인식 언어가 없습니다."))
    r = g.call("win_find_text", {"text": "조회"})
    assert r["ok"] is False and r["error"]["code"] == "unavailable" and "한국어 인식 언어" in r["error"]["message"] and "x, y" in r["error"]["message"]


def test_ocr_error_is_reported_not_raised(scr, monkeypatch):
    g, h, s = scr
    s.set([("조회", 40, 40)]) if OCR_OK else None
    monkeypatch.setattr(ocr, "available", lambda: (True, ""))

    def boom(*a, **k):
        raise ocr.OcrError("글자 인식이 10초 안에 끝나지 않았습니다.")

    monkeypatch.setattr(ocr, "recognize", boom)
    r = g.call("win_find_text", {"text": "조회"})
    assert r["ok"] is False and r["error"]["code"] == "failed" and "10초" in r["error"]["message"]


# ------------------------------------------------------------------ 실행층: 읽기 도구, 보기만 권한
class _Client:
    def __init__(self):
        self.calls = []

    def call_tool(self, name, /, **a):
        self.calls.append((name, a))
        return {"ok": True, "found": []}

    def request(self, method, **p):
        return {}


class _IO:
    def __init__(self):
        self.events = []

    def event(self, ev):
        self.events.append(ev)

    def ask(self, q, options):
        return options[0] if options else ""

    def approve(self, title, lines, reject="action"):
        return True, ""


def test_executor_find_text_is_read_only_and_click_found_is_refused_for_view_only_windows():
    from easywinwork.agent import toolexec
    from easywinwork.agent.session import AgentSession
    from easywinwork.agent.toolexec import Target, ToolExecutor

    assert "win_find_text" in toolexec.READ_ONLY
    c = _Client()
    ro = Target("참조 — note", c, "창", generic=True, access="read", hwnd=77)
    ex = ToolExecutor([ro], _IO(), catalogs=AgentSession.catalogs())
    assert {"win_find_text", "win_click"} <= ex.target_tools["참조 — note"]
    out = ex.run("win_find_text", {"program": "참조 — note", "text": "조회"})
    assert not out.is_error and c.calls[-1][0] == "win_find_text"  # 찾기는 보기만 권한에서도 된다
    out = ex.run("win_click", {"program": "참조 — note", "found": 1, "label": "조회"})
    assert out.is_error and "참조 전용" in out.text and len(c.calls) == 1  # 누르기는 기존 규칙대로 거절, 워커까지 가지 않는다


def test_both_ai_connections_get_the_same_tool_and_guide():
    from easywinwork.agent.backends import antigravity_cli as A
    from easywinwork.agent.prompt import GENERIC
    from easywinwork.agent.session import AgentSession
    from easywinwork.agent.toolexec import ToolExecutor

    ex = ToolExecutor([], _IO(), catalogs=AgentSession.catalogs())
    names = {s.name for s in ex.specs()}
    assert "win_find_text" in names  # Claude·Antigravity 모두 ToolExecutor의 같은 목록을 쓴다
    spec = next(s for s in ex.specs() if s.name == "win_click")
    assert "found" in spec.input_schema["properties"]
    assert "win_find_text" in GENERIC and "found" in GENERIC
    assert "win_find_text" in A._guides(ex, ex.specs(), {"generic"}, False)


# ------------------------------------------------------------------ 독립 검토 반영(14r)
def _sparse_image(W, H, seed, px, words=("삭제", "조회", "저장", "등록", "접수번호", "거래처", "확인", "취소")):
    import random

    rnd = random.Random(seed)
    items = [(rnd.choice(words), rnd.randint(40, W - 200), rnd.randint(40, H - 60)) for _ in range(5)]
    data, truth = render(W, H, items, px=px)
    return data, [(t, b) for (t, _, _), b in zip(items, truth)]


@needs_ocr
def test_m1_tilted_reads_are_rotated_back_to_real_places():
    """글자가 드문 화면에서 엔진은 기울기를 잘못 잡고 상자를 회전된 좌표로 준다(실측: 50~70px 어긋남). 되돌린 뒤 중심 오차는 3px 이내."""
    import math

    worst, tilted, total = 0.0, 0, 0
    for W, H, px in ((1920, 1080, 13), (1920, 1080, 16), (1280, 800, 14)):
        for seed in range(4):
            data, truth = _sparse_image(W, H, seed, px)
            for k in (1, 2, 4):
                lines = ocr.recognize(W, H, data, scale=k)
                for t in {x[0] for x in truth}:
                    for h in ocr.find_exact(lines, t):
                        cx, cy = h.box[0] + h.box[2] / 2, h.box[1] + h.box[3] / 2
                        err = min(math.hypot(cx - (b[0] + b[2] / 2), cy - (b[1] + b[3] / 2)) for tt, b in truth if tt == t)
                        worst, total, tilted = max(worst, err), total + 1, tilted + (h.tilt > 0.01)
    assert total >= 40 and tilted >= 5, (total, tilted)  # 기울기가 잡힌 읽기가 실제로 여럿 들어 있어야 시험이 된다
    assert worst <= 3.0, worst


def test_m1_rotation_math_and_untrusted_tilt(scr, monkeypatch):
    # 그림 가운데 기준 +각도 회전(좌표는 이미지 가운데에서의 거리): 100x100 그림 가운데(50,50), 가운데에서 25 오른쪽 낱말이 90도면 가운데 아래 25로
    class _R:
        x, y, width, height = 70.0, 45.0, 10.0, 10.0

    class _W:
        text, bounding_rect = "가", _R()

    class _L:
        text, words = "가", [_W()]

    class _Res:
        text_angle, lines = 90.0, [_L()]

    monkeypatch.setattr(ocr, "_run_async", lambda *a, **k: _Res())
    monkeypatch.setattr(ocr, "_softbitmap", lambda *a: None)
    [ln] = ocr._read(None, 100, 100, b"", 1)
    v = ln.words[0]
    assert abs((v.x + v.w / 2) - 50) < 0.01 and abs((v.y + v.h / 2) - 75) < 0.01 and v.tilt == 90.0
    # 기울기가 TILT_MAX를 넘은 읽기의 상자는 눌러 볼 수 없다
    g, h, s = scr
    hit = ocr.Hit("삭제", "삭제", (40, 40, 30, 16), False, 1.0, tilt=30.0)
    monkeypatch.setattr(ocr, "available", lambda: (True, ""))
    monkeypatch.setattr(ocr, "recognize", lambda *a, **k: [ocr.Line("삭제", [ocr.Word("삭제", 40, 40, 30, 16, 30.0)])])
    s.img = bytes([240, 240, 240, 255]) * (s.W * s.H)
    r = g.call("win_find_text", {"text": "삭제"})
    assert r["found"][0]["clickable"] is False and "tilt_note" in r and "x, y" in r["tilt_note"] and "region" in r["tilt_note"]
    c = g.call("win_click", {"found": 1, "label": "삭제"})
    assert c["error"]["code"] == "unclickable" and "region" in c["error"]["message"], c


@needs_ocr
def test_m2_near_click_needs_label_and_the_wanted_text_is_judged(scr):
    g, h, s = scr
    s.set([("식제", 40, 40), ("접수번호", 40, 120)])  # 화면의 '삭제'가 '식제'로 읽힌 것과 같은 상황
    r = g.call("win_find_text", {"text": "삭제"})
    assert r["found"] == [] and r["near"] and r["near"][0]["approx"] is True and g.found["query"] == "삭제"
    c = g.call("win_click", {"found": 1})  # label 없이는 누르지 않는다
    assert c["error"]["code"] == "bad_args" and "label" in c["error"]["message"], c
    c = g.call("win_click", {"found": 1, "label": "확인 단추"})  # label이 무해해도 찾으려던 말 '삭제'가 위험 판단에 들어간다
    assert c["error"]["code"] == "needs_approval" and "삭제" in c["error"]["action"], c
    c = g.call("win_click", {"found": 1, "label": "삭제 단추", "approval": g.approvals.issue(c["error"]["action"], "")})
    assert c["ok"] is True or c.get("error", {}).get("code") != "bad_args"


@needs_ocr
def test_m3_small_text_change_in_place_is_refused_but_hover_is_not(scr):
    g, h, s = scr
    s.set([("접수번호1", 40, 40), ("홍길동", 40, 120), ("2026-12-18", 40, 200)])
    n = g.call("win_find_text", {"text": "홍길동"})["found"][0]["n"]
    s.set([("접수번호1", 40, 40), ("홍길순", 40, 120), ("2026-12-18", 40, 200)])  # 한 글자만 바뀜
    c = g.call("win_click", {"found": n})
    assert c["error"]["code"] == "screen_changed", c
    n = g.call("win_find_text", {"text": "2026-12-18"})["found"][0]["n"]
    s.set([("접수번호1", 40, 40), ("홍길순", 40, 120), ("2026-12-19", 40, 200)])
    assert g.call("win_click", {"found": n})["error"]["code"] == "screen_changed"
    # 같은 글자가 같은 자리에 있고 바탕색만 바뀐 것(마우스를 올린 단추)은 통과
    s.set([("접수번호1", 40, 40), ("홍길순", 40, 120), ("2026-12-19", 40, 200)])
    n = g.call("win_find_text", {"text": "홍길순"})["found"][0]["n"]
    x, y, bw, bh = g.found["items"][n]["box"]
    img = bytearray(s.img)
    for yy in range(y - 4, y + bh + 4):
        for xx in range(x - 4, x + bw + 4):
            i = (yy * s.W + xx) * 4
            if img[i] > 200:  # 밝은 바탕만 연한 파랑으로
                img[i:i + 3] = b"\xff\xe0\xc0"
    s.img = bytes(img)
    c = g.call("win_click", {"found": n})
    assert c["ok"] is True, c


def test_m3_diff_px_threshold():
    from easywinwork.automation import generic_find as F

    a = bytes([10, 10, 10, 255]) * 100
    assert F._diff_px(a, a) == 0 and F._diff_px(a, a[:-4]) == 100
    b = bytearray(a)
    b[0:3] = b"\xff\xff\xff"
    assert F._diff_px(a, bytes(b)) == 1


def test_s2_context_is_short_and_logs_keep_only_counts():
    from easywinwork.automation import generic_find as F

    long_line = "가" * 100 + "삭제" + "나" * 100
    c = F._ctx(long_line, "삭제")
    assert "삭제" in c and len(c) == 2 * F.CTX_CHARS + 2
    res = {"ok": True, "found": [{"n": 1, "match": "홍길동", "line": "홍길동 010-0000-0000"}], "lines": [{"text": "비밀"}], "lang": "ko"}
    logged = F.log_view(res)
    assert logged == {"ok": True, "found": 1, "lines": 1, "lang": "ko"} and "홍길동" not in str(logged)
    assert F.log_view({"ok": False, "error": {}}) == {"ok": False, "error": {}}


def test_s2_s3_the_action_log_gets_counts_not_screen_text(scr, tmp_path, monkeypatch):
    from easywinwork.automation.safety import ActionLog

    g, h, s = scr
    g.log = ActionLog(tmp_path)
    monkeypatch.setattr(ocr, "available", lambda: (True, ""))
    monkeypatch.setattr(ocr, "recognize", lambda *a, **k: [ocr.Line("비밀문장 홍길동", [ocr.Word("비밀문장", 40, 40, 40, 16), ocr.Word("홍길동", 90, 40, 30, 16)])])
    s.img = bytes([240, 240, 240, 255]) * (s.W * s.H)
    assert g.call("win_find_text", {"text": "홍길동"})["found"]
    body = "".join(p.read_text(encoding="utf-8") for p in tmp_path.glob("actions-*.jsonl"))
    assert "win_find_text" in body and "비밀문장" not in body  # 기록은 암호화되지만 평문 필드에도 화면 글자가 없다


def test_s4_deadline_stop_and_errors_are_ocr_errors(scr, monkeypatch):
    g, h, s = scr
    px = bytes([240, 240, 240, 255]) * (60 * 40)
    if OCR_OK:
        with pytest.raises(ocr.OcrError):
            ocr.recognize(60, 40, px, deadline=time.time() - 1)  # 이미 지난 기한
        with pytest.raises(ocr.OcrStopped):
            ocr.recognize(60, 40, px, stop=lambda: True)
    monkeypatch.setattr(ocr, "available", lambda: (True, ""))
    monkeypatch.setattr(ocr, "_engine", lambda lang=None: (type("E", (), {})(), "ko"))

    def boom(*a, **k):
        raise RuntimeError("winrt 예외")

    monkeypatch.setattr(ocr, "_read", boom)
    with pytest.raises(ocr.OcrError) as e:  # OcrError가 아닌 예외도 한국어 OcrError로(S5)
        ocr.recognize(60, 40, px)
    assert "RuntimeError" in str(e.value)
    s.img = bytes([240, 240, 240, 255]) * (s.W * s.H)
    r = g.call("win_find_text", {"text": "조회"})
    assert r["error"]["code"] == "failed" and "x, y" in r["error"]["message"]
    g.stop.stop("시험")  # 비상정지: 도구가 stopped
    assert g.call("win_find_text", {"text": "조회"})["error"]["code"] == "stopped"
    g.stop.resume()


def test_s1_tiles_drop_words_cut_at_inner_edges(monkeypatch):
    """조각 안쪽 경계에 닿은 낱말은 버리고, 경계에서 떨어진 조각의 온전한 낱말을 남긴다."""
    monkeypatch.setattr(ocr, "available", lambda: (True, ""))
    monkeypatch.setattr(ocr, "_engine", lambda lang=None: (type("E", (), {"max_image_dimension": 10000})(), "ko"))
    monkeypatch.setattr(ocr, "CAP", 1000 * 100 * 1)  # 가로로 둘로 나뉘게
    tiles = ocr._tiles(1500, 100, 1, 9984)
    assert len(tiles) >= 2
    (x0, _, w0, _), (x1, _, w1, _) = tiles[0], tiles[1]
    assert x1 < x0 + w0  # 겹침
    seen = []

    def fake_read(eng, w, h, bgra, timeout):
        tx = seen.append(1) or (x0 if len(seen) == 1 else x1)
        # 모든 조각에서 '온전한' 낱말(가운데)과 '오른쪽·왼쪽 끝에 닿은' 낱말을 하나씩 준다
        full = ocr.Word("온전", 100, 20, 30, 12)
        cut_r = ocr.Word("잘림오른", w - 10, 20, 10, 12)
        cut_l = ocr.Word("잘림왼", 0, 40, 10, 12)
        return [ocr.Line("", [full, cut_r, cut_l])]

    monkeypatch.setattr(ocr, "_read", fake_read)
    lines = ocr.recognize(1500, 100, bytes([200, 200, 200, 255]) * (1500 * 100), scale=1)
    texts = [v.text for ln in lines for v in ln.words]
    assert texts.count("온전") == 2 and "잘림오른" in texts and "잘림왼" in texts  # 바깥 끝(그림 가장자리)에 닿은 것은 남는다
    assert texts.count("잘림오른") == 1 and texts.count("잘림왼") == 1  # 안쪽 경계의 것은 버려 하나만


def test_misc_available_retry_masks_cap_and_screenshot_setting(monkeypatch):
    from easywinwork.agent.session import AgentSession
    from easywinwork.agent.toolexec import SCREENSHOT_TOOLS, Target, ToolExecutor, focus_hint

    # available(): 못 쓴다는 결과는 RETRY_AFTER 뒤 다시 확인, 쓸 수 있다는 결과는 계속
    monkeypatch.setattr(ocr, "_avail", (False, "일시 실패"))
    monkeypatch.setattr(ocr, "_avail_at", time.time())
    assert ocr.available() == (False, "일시 실패")
    monkeypatch.setattr(ocr, "_avail_at", time.time() - ocr.RETRY_AFTER - 1)
    monkeypatch.setattr(ocr, "_engine", lambda lang=None: (object(), "ko"))
    assert ocr.available() == (True, "")
    monkeypatch.setattr(ocr, "_avail_at", 0.0)
    assert ocr.available() == (True, "")
    # _masks 캐시 상한
    for n in range(1, 40):
        ocr._avg(bytes(n), bytes(n))
    assert len(ocr._masks) <= 16
    # 화면 캡처 전송을 끈 사용자는 화면 속 글자도 보내지 않는다
    assert "win_find_text" in SCREENSHOT_TOOLS
    c = _Client()
    ex = ToolExecutor([Target("창 — x", c, "창", generic=True, access="write", hwnd=5)], _IO(), catalogs=AgentSession.catalogs())
    ex.allow_screenshots = False
    out = ex.run("win_find_text", {"program": "창 — x", "text": "조회"})
    assert out.is_error and "화면 속 글자" in out.text and not c.calls
    # 화면 위 '지금 조작 중' 표시: found 누르기도 힌트를 준다
    assert focus_hint("win_click", {"found": 2, "label": "조회"})["found"] == 2


@needs_ocr
def test_n1_same_text_in_place_but_different_line_is_refused(scr):
    """'행 3 삭제'에서 '삭제'를 찾은 뒤 같은 자리가 '행 4 삭제'로 바뀌면(카드는 옛 줄을 보여 줄 것이다) 누르지 않는다."""
    g, h, s = scr
    s.set([("행 3 삭제", 40, 60), ("접수번호", 40, 160)])
    r = g.call("win_find_text", {"text": "삭제"})
    n = r["found"][0]["n"]
    assert "행 3" in g.found["items"][n]["line_text"]
    # 줄 전체가 지켜진다: 저장한 영역은 맞은 글자(삭제)만이 아니라 줄 전체 + 여유
    lx, ly, lw, lh = g.found["items"][n]["rect"]
    assert lw > g.found["items"][n]["box"][2] + 10
    s.set([("행 4 삭제", 40, 60), ("접수번호", 40, 160)])
    c = g.call("win_click", {"found": n, "label": "삭제"})
    assert c["error"]["code"] == "screen_changed", c
    # 같은 줄 그대로면 통과(위험 글자라 승인 카드에는 저장한 줄 '행 3 삭제'의 둘레가 보인다)
    s.set([("행 3 삭제", 40, 60), ("접수번호", 40, 160)])
    n = g.call("win_find_text", {"text": "삭제"})["found"][0]["n"]
    c = g.call("win_click", {"found": n, "label": "삭제"})
    assert c["error"]["code"] == "needs_approval" and "행 3" in c["error"]["action"], c
    # 다른 줄(옆 행)만 바뀐 것은 이 검사가 잡지 않는다(남는 한계). 줄 안의 바탕색만 바뀐 것은 통과
    s.set([("행 3 삭제", 40, 60), ("접수번호0", 40, 160)])
    assert g.call("win_click", {"found": n, "label": "삭제", "approval": g.approvals.issue(c["error"]["action"], "")})["ok"] is True
    x, y, bw, bh = g.found["items"][n]["rect"]
    img = bytearray(s.img)
    for yy in range(y, y + bh):
        for xx in range(x, x + bw):
            i = (yy * s.W + xx) * 4
            if img[i] > 200:
                img[i:i + 3] = b"\xff\xe0\xc0"
    s.img = bytes(img)
    c = g.call("win_click", {"found": n, "label": "삭제"})
    assert c["error"]["code"] == "needs_approval", c  # 다시 읽어도 같은 줄: screen_changed가 아니라 승인 단계로 간다
    # 줄의 다른 부분('행 3')만 바뀌어도 줄이 다르다
    s.set([("행 9 삭제", 40, 60), ("접수번호0", 40, 160)])
    assert g.call("win_click", {"found": n, "label": "삭제"})["error"]["code"] == "screen_changed"

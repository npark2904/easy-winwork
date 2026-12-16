"""크롬 엔진으로 만든 앱 창(5차 G11), 서식 붙여넣기(G12), 예상하지 못한 창에서 멈춤과 이전 값 기록(G23).

앱 창은 이 PC의 Edge·Chrome을 임시 프로필의 '앱 창'으로 띄운 가상 화면(tests/web/appwin)이다. 페이지 연결(CDP·확장)은 쓰지 않는다:
일렉트론·웹뷰 앱처럼 접근성으로만 다룬다. 판정은 페이지가 창 제목에 적어 두는 상태(값, 눌린 횟수, 입력을 알아챈 횟수)로 한다.
창은 이 시험이 띄운 것만 pid로 정리한다. 실제 키보드를 쓰는 시험은 desktop 표시가 있다.
"""
from __future__ import annotations

import ctypes
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))

import mock_form as M  # noqa: E402

from easywinwork.automation import richclip as R  # noqa: E402
from easywinwork.automation import win32 as w  # noqa: E402
from easywinwork.automation.generic import GenericToolbox  # noqa: E402
from easywinwork.web.browser import find_browser  # noqa: E402

u32 = ctypes.windll.user32
PAGE = ROOT / "tests" / "web" / "appwin" / "index.html"
TITLE = "EWW앱창"


def _find_window(prefix: str) -> int:
    found = []

    def cb(h, _):
        if u32.IsWindowVisible(h) and w.caption(h).startswith(prefix):
            found.append(h)
        return True

    u32.EnumWindows(ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)(cb), 0)
    return int(found[0]) if found else 0


def page_state(h: int, cond=lambda s: True, seconds: float = 5.0) -> dict:
    end, st = time.time() + seconds, {}
    while time.time() < end:
        t = w.caption(h)
        try:
            st = json.loads(t[t.index("{"):])
        except ValueError:
            st = {}
        if st and cond(st):
            return st
        time.sleep(0.1)
    return st


@pytest.fixture(scope="module")
def browser():
    b = find_browser()
    if not b:
        pytest.skip("Edge·Chrome이 없다")
    return b[1]


@pytest.fixture
def app(browser):
    """앱 창 하나와 그 창에 붙인 도구 상자. 가려진 채 떠도 본문이 읽히게 가림 판정을 끄는 시작 옵션을 준다(시험이 띄운 창에만)."""
    prof = Path(tempfile.mkdtemp(prefix="eww_g11_"))
    p = subprocess.Popen([browser, "--app=" + PAGE.as_uri(), "--user-data-dir=" + str(prof), "--no-first-run",
                          "--no-default-browser-check", "--disable-sync", "--disable-features=CalculateNativeWinOcclusion",
                          "--window-size=720,900", "--window-position=40,20"])
    try:
        h = 0
        for _ in range(150):
            h = _find_window(TITLE + " {")
            if h:
                break
            time.sleep(0.2)
        assert h, "앱 창이 뜨지 않았다"
        time.sleep(1.0)
        g = GenericToolbox()
        g.defer_when_user_active = False
        g.attach(h)
        g.grant_until = time.time() + 600
        yield g, h
    finally:
        subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
        time.sleep(0.5)
        shutil.rmtree(prof, ignore_errors=True)


def ok(res):
    assert res.get("ok"), res
    return res


def refused(res, code):
    assert res.get("ok") is False and res["error"]["code"] == code, res
    return res["error"]


# ------------------------------------------------------------------ G11: 접근성으로 찾고 넣고 누르고 고르기
def test_app_window_is_handled_by_name_and_html_id_without_taking_the_front(app):
    g, h = app
    fg = u32.GetForegroundWindow()
    found = ok(g.call("win_find", {"query": "거래처"}))["items"]
    assert found[0]["kind"] == "edit" and found[0]["label"] == "거래처" and found[0]["value"] == "가상상사", found
    assert ok(g.call("win_find", {"query": "cust"}))["items"][0]["n"] == found[0]["n"]  # 페이지 요소의 id로도 찾힌다
    r = ok(g.call("win_type", {"target": "거래처", "text": "다람상회"}))
    assert r["verified"] is True and r["previous"] == "가상상사" and r["via"] == "uia", r
    st = page_state(h, lambda s: s["cust"] == "다람상회")
    assert st["cust"] == "다람상회" and st["inputs"] >= 1, st  # 페이지가 입력을 알아챘다
    r = ok(g.call("win_type", {"target": "메모", "text": "첫 줄\n둘째 줄"}))
    assert r["verified"] is True and page_state(h, lambda s: s["memo"])["memo"] == "첫 줄\n둘째 줄", r
    refused(g.call("win_type", {"target": "암호", "text": "x"}), "secret")
    r = ok(g.call("win_select", {"target": "등급", "item": "우수"}))
    assert r["verified"] is True and not r.get("new_windows"), r  # 펼쳤다 사라진 목록을 새 창이라고 하지 않는다
    ok(g.call("win_select", {"target": "긴급", "checked": True}))
    ok(g.call("win_click", {"target": "조회"}))
    assert refused(g.call("win_click", {"target": "저장"}), "needs_approval")["action"].startswith("win_click:")
    ok(g.call("win_click", {"target": "맨 아래 단추"}))  # 화면 밖(스크롤해야 보이는 곳)의 단추
    st = page_state(h, lambda s: s["far"] == 1)
    assert (st["grade"], st["urgent"], st["query"], st["save"], st["far"], st["pw"]) == ("우수", True, 1, 0, 1, 0), st
    assert u32.GetForegroundWindow() == fg  # 사용자의 맨 앞 창은 그대로
    log = ok(g.call("win_changes", {}))["changes"]
    assert [(c["tool"], c.get("label") or c.get("name"), c.get("before")) for c in log] == [
        ("win_type", "거래처", "가상상사"), ("win_type", "메모", None), ("win_select", "등급", "일반"), ("win_select", "긴급", False)], log


def test_rich_editor_is_never_overwritten_through_the_value_channel(app):
    """서식 편집 영역에 값 쓰기를 하면 서식이 사라지고 페이지는 바뀐 줄 모른다: 실제 입력이 꺼져 있으면 하지 않고 알린다."""
    g, h = app
    before = page_state(h)
    e = refused(g.call("win_type", {"target": "본문 편집기", "text": "셋째 문단"}), "needs_foreground")
    assert e["retry_real"] is True
    # 비어 있어 여러 줄 입력칸과 구별되지 않는 편집 영역: 넣어 본 뒤 알아채고 지운다(글이 남지 않는다)
    e = refused(g.call("win_type", {"target": "비고 편집기", "text": "비고 글"}), "needs_foreground")
    assert e["retry_real"] is True
    time.sleep(0.5)
    after = page_state(h)
    assert (after["ed"], after["p"], after["ed2"].strip(), after["inputs"]) == (before["ed"], 2, "", before["inputs"]), after
    assert ok(g.call("win_read", {"target": "비고 편집기"})).get("text", "") == ""
    # 한 줄짜리 서식 칸(aria-multiline=false)도 안쪽 요소로 알아본다: 값 쓰기로 굵게를 지우지 않는다
    refused(g.call("win_type", {"target": "한 줄 서식 칸", "text": "바꾼 글", "replace": True}), "needs_foreground")
    assert (page_state(h)["one"], page_state(h)["oneb"]) == ("제목 굵은 글", 1)
    # 번호로 직접 값 쓰기(win_uia_do set)도 같은 규칙: 서식 편집 영역에는 쓰지 않고, 빈 편집 영역에 넣은 글은 지운다
    tree = ok(g.call("win_uia_tree", {}))

    def num(name):
        same = [e for e in tree["elements"] if e.get("name") == name]
        return next((e["n"] for e in same if e.get("kind") == "edit"), same[0]["n"])  # 같은 이름의 라벨 글자가 아니라 칸

    refused(g.call("win_uia_do", {"element": num("본문 편집기"), "action": "set", "text": "덮어쓰기", "label": "본문"}), "rich_editor")
    refused(g.call("win_uia_do", {"element": num("비고 편집기"), "action": "set", "text": "몰래 넣기", "label": "비고"}), "rich_editor")
    time.sleep(0.4)
    after = page_state(h)
    assert (after["p"], after["ed2"].strip(), after["inputs"]) == (2, "", before["inputs"]), after
    done = ok(g.call("win_uia_do", {"element": num("거래처"), "action": "set", "text": "직접 넣은 값", "label": "거래처"}))
    assert "_before" not in done
    last = ok(g.call("win_changes", {}))["changes"][-1]
    assert last["tool"] == "win_uia_do" and last["after"] == "직접 넣은 값", last


def test_never_shown_window_is_reported_instead_of_guessed(app, monkeypatch):
    """본문이 접근성에 없는 크롬 엔진 창(한 번도 화면에 보인 적 없음): 못 찾았다고만 하지 않고 까닭과 할 일을 알린다."""
    g, h = app
    real = g.uia.scan
    monkeypatch.setattr(g.uia, "scan", lambda *a, **k: ([d for d in real(*a, **k)[0] if d.get("fw") != "Chrome" or d["kind"] == "window"][:3], True))
    monkeypatch.setattr(time, "sleep", lambda s: None)
    g._reset_items()
    e = refused(g.call("win_find", {"query": "거래처"}), "not_shown")
    assert "앞으로 가져와" in e["message"]
    refused(g.call("win_click", {"target": "조회"}), "not_shown")
    assert page_state(h, seconds=0.3)["query"] == 0


@pytest.mark.desktop
def test_rich_editor_takes_real_typing_at_the_end_and_the_page_notices(app):
    g, h = app
    g.allow_real = g.allow_paste = True
    fg = u32.GetForegroundWindow()
    r = ok(g.call("win_type", {"target": "본문 편집기", "text": "셋째 문단"}))
    assert r["via"] == "real" and r["verified"] is True, r
    st = page_state(h, lambda s: "셋째" in s["ed"])
    assert st["ed"].endswith("둘째 문단입니다.셋째 문단") and st["p"] == 2 and st["inputs"] >= 1, st  # 끝에 이어 넣었고 문단은 그대로
    r = ok(g.call("win_type", {"target": "비고 편집기", "text": "비고 글"}))  # 비어 있던 편집 영역도 실제 입력으로
    assert r["via"] == "real", r
    st = page_state(h, lambda s: "비고 글" in s["ed2"])
    assert st["ed2"].strip() == "비고 글", st
    assert w.root_of(u32.GetForegroundWindow()) != w.root_of(h) or fg == h  # 맨 앞 창을 돌려놓았다


@pytest.mark.desktop
def test_rich_paste_keeps_structure_and_restores_the_clipboard(app):
    g, h = app
    g.allow_real = g.allow_paste = True
    assert w.clipboard_put_text("사용자가 복사해 둔 글")
    html = ("<h2>새 제목</h2><p>문단 <b>굵게</b> <a href='https://example.com/x'>링크</a></p><ul><li>하나</li><li>둘</li></ul>"
            "<table><tr><td>가</td><td>나</td></tr></table><script>document.title='x'</script><img src='http://example.com/a.png'>")
    r = ok(g.call("win_paste_rich", {"target": "본문 편집기", "html": html}))
    assert r["verified"] is True and r["structure"] == {"items": 2, "tables": 1, "links": 1, "headings": 1}, r
    assert r["dropped"] == {"images": 1, "tags": 1} and "win_paste_image" in r["note"], r
    st = page_state(h, lambda s: s["li"] == 2)
    assert (st["b"], st["li"], st["h"], st["td"], st["pastes"]) == (1, 2, 1, 2, 1), st
    assert st["ed"].startswith("첫 문단입니다.") and "새 제목" in st["ed"], st  # 원래 글 뒤에 붙었다
    assert w.clipboard_text() == "사용자가 복사해 둔 글"
    r = ok(g.call("win_paste_rich", {"target": "본문 편집기", "html": "<p>통째로 <b>바꿈</b></p>", "mode": "replace"}))
    assert r["verified"] is True and r["previous"].startswith("첫 문단입니다."), r
    assert page_state(h, lambda s: s["ed"].strip() == "통째로 바꿈")["ed"].strip() == "통째로 바꿈"
    assert w.clipboard_text() == "사용자가 복사해 둔 글"
    assert [c["tool"] for c in ok(g.call("win_changes", {}))["changes"]] == ["win_paste_rich", "win_paste_rich"]


def test_rich_paste_asks_for_real_input_and_a_place_first(app):
    g, h = app
    refused(g.call("win_paste_rich", {"html": "<p>글</p>"}), "no_target")
    refused(g.call("win_paste_rich", {"html": "<script>x</script>", "target": "본문 편집기"}), "bad_args")
    refused(g.call("win_paste_rich", {"html": "<p>글</p>", "target": "암호"}), "secret")
    refused(g.call("win_paste_rich", {"html": "<p>글</p>", "target": "조회"}), "wrong_kind")
    assert refused(g.call("win_paste_rich", {"html": "<p>글</p>", "target": "본문 편집기"}), "needs_foreground")["retry_real"] is True
    # 실행층은 실제 입력을 켠 뒤 real=True를 붙여 같은 동작을 다시 부른다: 그 인자를 받아야 한다(인자 오류가 아니다)
    refused(g.call("win_paste_rich", {"html": "<p>글</p>", "target": "본문 편집기", "real": True}), "needs_foreground")
    g.allow_paste = False
    refused(g.call("win_paste_rich", {"html": "<p>글</p>", "target": "본문 편집기"}), "paste_off")
    assert page_state(h)["pastes"] == 0


def test_changes_keep_the_whole_previous_value_and_follow_repeated_picks(app):
    g, h = app
    long = "가" * 300
    ok(g.call("win_type", {"target": "메모", "text": long, "replace": True}))
    res = ok(g.call("win_type", {"target": "메모", "text": "짧게", "replace": True}))
    assert len(res["previous"]) == 200 and "previous_more" in res and "_before" not in res
    row = ok(g.call("win_changes", {}))["changes"][-1]
    assert row["before"] == long and "before_cut" not in row  # 결과에는 앞부분만, 기록에는 끝까지
    ok(g.call("win_type", {"target": "메모", "text": "나" * 2500, "replace": True}))
    ok(g.call("win_type", {"target": "메모", "text": "끝", "replace": True}))
    row = ok(g.call("win_changes", {}))["changes"][-1]
    assert len(row["before"]) == 2000 and row["before_cut"] is True
    # 같은 목록을 번호로 이어서 고르면 이전 값은 바로 앞에 고른 값이다
    n = ok(g.call("win_find", {"query": "등급"}))["items"][0]["n"]
    first = ok(g.call("win_select", {"control": n, "item": "우수"}))
    ok(g.call("win_select", {"control": n, "item": "특별"}))
    rows = [r for r in ok(g.call("win_changes", {}))["changes"] if r["tool"] == "win_select"][-2:]
    assert rows[1]["before"] == rows[0]["after"], (rows, first)


# ------------------------------------------------------------------ G12: 클립보드 형식(창 없이)
def test_clean_html_keeps_only_safe_structure():
    src = ("<h2 onclick='x()'>제목</h2><div>첫 <b>굵은</b> 글 <a href='https://example.com/a'>링크</a><a href='javascript:x()'>나쁜</a>"
           "<script>alert(1)</script><style>p{}</style></div><ol><li>하나</li><li>둘<ul><li>안쪽</li></ul></li></ol>"
           "<table><tr><th colspan='2' style='x'>가</th></tr><tr><td>1</td><td>2</td></tr></table>"
           "<img src='http://example.com/y.png' alt='바깥'><img src='data:image/png;base64,AAAA'><iframe src='x'>틀</iframe><p>끝 😀")
    clean, count, dropped = R.clean_html(src)
    assert "script" not in clean and "onclick" not in clean and "style" not in clean and "javascript" not in clean and "iframe" not in clean
    assert "alert" not in clean and "틀" not in clean and "나쁜" in clean  # 버린 태그는 글도 버리고, 막힌 링크는 글만 남긴다
    assert '<a href="https://example.com/a">링크</a>' in clean and '<th colspan="2">가</th>' in clean
    assert "http://example.com/y.png" not in clean and "[그림: 바깥]" in clean and 'src="data:image/png;base64,AAAA"' in clean
    assert clean.endswith("<p>끝 😀</p>")  # 닫지 않은 태그를 닫는다
    assert count == {"headings": 1, "items": 3, "tables": 1, "cells": 3, "links": 1, "images": 1, "bold": 1, "paragraphs": 2}
    assert dropped == {"images": 1, "links": 1, "tags": 3}
    assert R.to_text(clean).split("\n") == ["제목", "첫 굵은 글 링크나쁜", "1. 하나", "2. 둘", "  • 안쪽", "가", "1\t2", "[그림: 바깥][그림]", "끝 😀"]


def test_clipboard_formats_point_at_the_fragment_and_survive_non_ascii():
    clean, _, _ = R.clean_html("<p>한글 <b>굵게</b> 😀 {중괄호} \\역슬래시</p><pre>a  b\n c</pre>")
    raw = R.cf_html(clean)
    head = raw.split(b"<html>")[0].decode("ascii")
    pos = {k: int(v) for k, v in (ln.split(":") for ln in head.strip().split("\r\n")[1:])}
    assert raw[pos["StartFragment"]:pos["EndFragment"]].decode("utf-8") == clean  # 위치는 글자 수가 아니라 바이트 수다
    assert raw[pos["StartHTML"]:pos["EndHTML"]].decode("utf-8").startswith("<html><body>") and raw.endswith(b"</html>\0")
    rtf = R.to_rtf(clean)
    rtf.decode("ascii")  # 아스키 밖 글자는 모두 \\uN? 꼴
    assert rtf.startswith(b"{\\rtf1") and b"{\\b " in rtf and b"\\{" in rtf and b"\\\\" in rtf and b"{\\f1 a  b\\line  c}" in rtf
    assert rtf.count(b"{") - rtf.count(b"\\{") == rtf.count(b"}") - rtf.count(b"\\}")  # 묶음이 짝이 맞는다
    assert R.squash("• 하나\n 둘 - 셋") == R.squash("하나둘셋")


# ------------------------------------------------------------------ G23: 예상하지 못한 창에서 멈춤
@pytest.fixture
def trap(tmp_path):
    procs = []

    def start(kind="wpf", tag="multi"):
        path = tmp_path / ("%s%s.json" % (kind, tag))
        p = subprocess.Popen(M.trap_command(kind, path))
        procs.append(p)
        hwnd = 0
        for _ in range(200):
            hwnd = u32.FindWindowW(None, M.TRAP_TITLES[kind])
            if hwnd and path.exists():
                break
            time.sleep(0.1)
        assert hwnd and path.exists()
        time.sleep(0.4)
        g = GenericToolbox()
        g.defer_when_user_active = False
        g.attach(hwnd)
        g.grant_until = time.time() + 600
        return g, path

    yield start
    for p in procs:
        if p.poll() is None:
            subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)


def test_unexpected_box_is_told_with_its_text_and_blocks_the_window_behind(trap):
    g, path = trap()
    r = ok(g.call("win_click", {"target": "물음 띄우기"}))
    pop = r.get("popup")
    assert pop and pop["buttons"] and pop["text"] and "n" in pop, r  # 제목만이 아니라 글과 단추까지
    assert "뜻밖의" in r["hint"]
    time.sleep(0.5)
    before = M.read_state(path)["values"]["메모"]
    e = refused(g.call("win_type", {"target": "메모", "text": " 몰래"}), "popup_open")  # 물음 창 뒤의 창에는 넣지 않는다
    assert e["popup"]["title"] == pop["title"] and "아무것도 하지 않았습니다" in e["message"]
    refused(g.call("win_click", {"target": "물음 띄우기"}), "popup_open")
    time.sleep(0.4)
    st = M.read_state(path)
    assert st["values"]["메모"] == before and st["clicks"] == {"물음 띄우기": 1}, st
    assert ok(g.call("win_find", {"query": "메모"}))["found"] >= 1  # 읽기는 막지 않는다
    ok(g.call("win_use_window", {"n": pop["n"]}))
    ok(g.call("win_click", {"target": pop["buttons"][-1]}))
    time.sleep(0.6)
    back = [x for x in ok(g.call("win_windows", {}))["windows"] if "함정" in x["title"]]
    ok(g.call("win_use_window", {"n": back[0]["n"]}))
    ok(g.call("win_type", {"target": "메모", "text": " 이어서"}))  # 물음 창이 닫히면 다시 된다
    for _ in range(20):  # 모의 폼이 상태 파일을 쓰는 데 조금 걸린다
        if "이어서" in M.read_state(path)["values"]["메모"]:
            break
        time.sleep(0.1)
    assert "이어서" in M.read_state(path)["values"]["메모"]


def test_box_that_came_up_late_stops_the_next_action_once(trap, monkeypatch):
    """동작이 끝난 뒤 늦게 뜬 창: 다음 동작을 하기 전에 한 번 멈춰 내용을 알린다."""
    g, path = trap()
    monkeypatch.setattr(g, "_tell_popup", lambda before, res: None)  # 동작 결과에 싣지 못한 경우(늦게 뜸)를 흉내 낸다
    ok(g.call("win_click", {"target": "물음 띄우기"}))
    time.sleep(0.6)
    e = refused(g.call("win_click", {"target": "물음 띄우기"}), "popup_open")
    assert e["popup"]["buttons"], e
    assert M.read_state(path)["clicks"] == {"물음 띄우기": 1}


@pytest.mark.desktop
def test_rich_paste_reaches_a_standard_rich_text_box_as_rtf(trap):
    """리치 에디트 컨트롤(워드패드류)은 HTML이 아니라 RTF를 받는다: 굵게가 남고, 글자는 다시 읽어 확인한다."""
    g, path = trap("winforms", "")
    g.allow_real = g.allow_paste = True
    assert w.clipboard_put_text("사용자 글")
    r = ok(g.call("win_paste_rich", {"target": "서식글", "html": "<p>둘째 <b>굵은</b> 줄</p><ul><li>항목 하나</li></ul>"}))
    assert r["verified"] is True and r["mode"] == "append", r
    st = M.read_state(path)
    for _ in range(30):
        if "굵은" in st["values"]["서식글"]:
            break
        time.sleep(0.1)
        st = M.read_state(path)
    assert st["values"]["서식글"].startswith("첫 줄") and "둘째 굵은 줄" in st["values"]["서식글"] and "항목 하나" in st["values"]["서식글"], st
    assert st["values"]["서식글 굵게"] == "있음", st
    assert w.clipboard_text() == "사용자 글"
    r = ok(g.call("win_paste_rich", {"target": "서식글", "html": "<p>바꾼 글</p>", "mode": "replace"}))
    assert r["verified"] is True and r["previous"].startswith("첫 줄"), r
    assert M.read_state(path)["values"]["서식글"].strip() == "바꾼 글"


def test_cleaner_survives_unclosed_and_odd_html_and_checks_line_by_line():
    """검토에서 나온 것: 닫는 태그 없는 embed·form 뒤의 글, 닫는 태그를 생략한 표, 숫자처럼 보이는 글자, 확인용 글."""
    clean, count, dropped = R.clean_html('<p>앞</p><embed src="x"><form action="/x">묶음 안 글<input name="a"></form><p>뒤</p>')
    assert "앞" in clean and "묶음 안 글" in clean and "뒤" in clean and "<form" not in clean and "<embed" not in clean
    clean, count, _ = R.clean_html("<table><tr><td>가<td>나<tr><td>다<td>라</table><ul><li>하나<li>둘</ul>")
    assert count["cells"] == 4 and count["items"] == 2
    assert R.to_text(clean).split("\n") == ["가\t나", "다\t라", "• 하나", "• 둘"]
    assert "colspan" not in R.clean_html('<table><tr><td colspan="²">가</td></tr></table>')[0]
    assert 'colspan="3"' in R.clean_html('<table><tr><td colspan="3">가</td></tr></table>')[0]
    # 확인은 줄·칸마다 차례대로: 목록 번호·구분선·그림 자리는 편집기마다 달리 보여 견주지 않는다
    clean, _, _ = R.clean_html("<p>머리</p><hr><ol><li>첫째</li><li>둘째</li></ol><table><tr><td>가</td><td>나</td></tr></table>")
    parts = R.chunks(clean)
    assert parts == ["머리", "첫째", "둘째", "가", "나"]
    assert R.in_order(R.squash("머리\n첫째\n둘째\n가 나"), parts)             # 서식으로 받은 편집기(번호는 글이 아니다)
    assert R.in_order(R.squash("머리\n――――\n1. 첫째\n2. 둘째\n가\t나"), parts)  # 일반 글로 받은 칸
    assert not R.in_order(R.squash("머리 둘째 첫째 가 나"), parts) and not R.in_order(R.squash("머리 첫째"), parts)

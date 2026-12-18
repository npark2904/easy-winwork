"""웹 확장의 페이지 부품(webext/page_agent.js)을 실제 브라우저 DOM에서 시험한다.

설치된 Chrome(없으면 Edge)을 **별도 임시 프로필**로 헤드리스 실행한다(사용자가 쓰는 브라우저·프로필은 건드리지 않음).
확장 설치·Native Messaging 등록 없이 페이지 부품만 확인한다. 브라우저가 없으면 건너뛴다.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CANDIDATES = [r"C:\Program Files\Google\Chrome\Application\chrome.exe",
              r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
              r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"]


def find_browser():
    return next((c for c in CANDIDATES if Path(c).is_file()), None)


def all_browsers():
    return [c for c in CANDIDATES if Path(c).is_file()]


def test_js_files_have_valid_syntax():
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음")
    for f in ("webext/page_agent.js", "webext/background.js", "tests/web/selftest.js"):
        r = subprocess.run([node, "--check", str(ROOT / f)], capture_output=True, text=True)
        assert r.returncode == 0, f + ": " + r.stderr


@pytest.mark.skipif(find_browser() is None, reason="Chrome/Edge 없음")
@pytest.mark.parametrize("browser", all_browsers() or ["none"], ids=lambda b: Path(b).stem)
def test_page_agent_in_real_dom(tmp_path, browser):
    page = (ROOT / "webext" / "testpage" / "index.html").read_text(encoding="utf-8")
    agent = (ROOT / "webext" / "page_agent.js").read_text(encoding="utf-8")
    test = (ROOT / "tests" / "web" / "selftest.js").read_text(encoding="utf-8")
    html = page.replace("</body>", "<script>%s</script><script>%s</script></body>" % (agent, test))
    f = tmp_path / "selftest.html"
    f.write_text(html, encoding="utf-8")
    prof = Path(tempfile.mkdtemp(prefix="eww-chrome-"))
    try:
        r = subprocess.run([browser, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
                            "--user-data-dir=" + str(prof), "--virtual-time-budget=4000", "--dump-dom", f.as_uri()],
                           capture_output=True, timeout=90, stdin=subprocess.DEVNULL)
    finally:
        shutil.rmtree(prof, ignore_errors=True)
    dom = r.stdout.decode("utf-8", errors="replace")
    if not dom.strip() and "msedge" in browser.lower():
        pytest.skip("이 PC의 Edge는 헤드리스 실행이 바로 종료되어(출력 없음) 자동 시험 불가 — 같은 Chromium 엔진인 Chrome 시험으로 갈음")
    m = re.search(r'<pre id="eww-result">(.*?)</pre>', dom, re.S)
    assert m, "결과가 없다: " + dom[-600:] + r.stderr.decode("utf-8", errors="replace")[-600:]
    import html as H
    res = json.loads(H.unescape(m.group(1)))
    assert not res["failed"], res["failed"]
    assert len(res["checks"]) >= 25


def _run_page(tmp_path, browser, body: str, script: str, prefix: str = "") -> dict:
    agent = (ROOT / "webext" / "page_agent.js").read_text(encoding="utf-8")
    html = ("<!doctype html><meta charset=utf-8><body>%s<script>%s</script><script>%s</script><script>%s</script>"
            "<pre id=eww-result></pre><script>document.getElementById('eww-result').textContent = JSON.stringify(window.__out)</script></body>"
            % (body, prefix, agent, script))
    f = tmp_path / "t.html"
    f.write_text(html, encoding="utf-8")
    prof = Path(tempfile.mkdtemp(prefix="eww-chrome-"))
    try:
        r = subprocess.run([browser, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check", "--user-data-dir=" + str(prof),
                            "--virtual-time-budget=3000", "--dump-dom", f.as_uri()], capture_output=True, timeout=90, stdin=subprocess.DEVNULL)
    finally:
        shutil.rmtree(prof, ignore_errors=True)
    dom = r.stdout.decode("utf-8", errors="replace")
    if not dom.strip():
        pytest.skip("이 PC의 브라우저는 헤드리스 실행이 바로 종료되어 자동 시험 불가")
    import html as H
    m = re.search(r'<pre id="eww-result">(.*?)</pre>', dom, re.S)
    assert m, dom[-600:]
    return json.loads(H.unescape(m.group(1)))


@pytest.mark.skipif(find_browser() is None, reason="Chrome/Edge 없음")
def test_only_strong_card_signals_make_a_box_secret_and_ordinary_business_boxes_stay_normal(tmp_path):
    # 강한 신호: autocomplete cc-*, 카드번호·CVC/CVV·보안코드를 뜻하는 이름·안내 글. 카드 유효기간은 같은 문서에 위 칸이 있을 때만
    strong = ("<input name='cardNumber'><input placeholder='CVC'><input autocomplete='cc-name' aria-label='소유자'><input name='cc-num'>"
              "<input aria-label='카드 비밀번호'><input aria-label='보안 코드'><input aria-label='유효기간(월/년)'>")
    weak = ("<input aria-label='Cc'><input aria-label='검색어'><input type='checkbox' aria-label='카드 동의'><input type='tel' maxlength='3' aria-label='휴대전화'>"
            "<input type='tel' maxlength='4' aria-label='휴대전화 끝'><input inputmode='numeric' maxlength='4' aria-label='생년'><input aria-label='결제 금액'>"
            "<input aria-label='법인카드 사용 메모'><input type='tel' maxlength='16' aria-label='번호'>")
    script = "window.__out = __eww.snapshot({}).elements.map(e => [e.label || e.name, !!e.secret]);"
    out = {k: v for k, v in _run_page(tmp_path, find_browser(), strong + weak, script)}
    for k in ("cardNumber", "CVC", "소유자", "cc-num", "카드 비밀번호", "보안 코드", "유효기간(월/년)"):
        assert out[k] is True, (k, out)
    for k in ("Cc", "검색어", "카드 동의", "휴대전화", "휴대전화 끝", "생년", "결제 금액", "법인카드 사용 메모", "번호"):
        assert out[k] is False, (k, out)  # 칸 길이·inputmode·'결제'·'카드' 낱말만으로는 막지 않는다
    # 카드 칸이 없는 문서에서는 유효기간·만료일도 일반 칸
    out2 = {k: v for k, v in _run_page(tmp_path, find_browser(), "<input aria-label='유효기간'><input name='expire_date' aria-label='계약 만료일'>", script)}
    assert out2["유효기간"] is False and out2["계약 만료일"] is False, out2


@pytest.mark.skipif(find_browser() is None, reason="Chrome/Edge 없음")
def test_numbers_stop_at_the_frame_span_instead_of_overflowing_into_the_next_frame(tmp_path):
    body = "".join("<button>단추%d</button>" % i for i in range(1, 7))
    out = _run_page(tmp_path, find_browser(), body, "const s = __eww.snapshot({}); window.__out = {refs: s.elements.map(e => e.ref), note: s.note};",
                    prefix="globalThis.__EWW_REF_BASE = 2000000; globalThis.__EWW_REF_SPAN = 4;")
    assert out["refs"] == [2000001, 2000002, 2000003], out  # 몫(base+SPAN-1, 곧 다음 프레임의 시작 앞)을 넘는 번호는 매기지 않는다
    assert "번호가 다 찼" in out["note"]


@pytest.mark.skipif(find_browser() is None, reason="Chrome/Edge 없음")
def test_extra_card_signals_table_header_camel_case_data_attribute_and_card_shaped_placeholder(tmp_path):
    body = ("<table><tr><th>카드번호</th><td><input name='c1' aria-label='칸A'></td></tr>"
            "<tr><th>전화번호</th><td><input name='t1' aria-label='칸전화'></td></tr><tr><th>주문번호</th><td><input name='o1' aria-label='칸주문'></td></tr></table>"
            "<input name='billingCcNumber' aria-label='칸B'><input data-elements-stable-field-name='cardNumber' aria-label='칸C'>"
            "<input placeholder='1234 5678 9012 3456' aria-label='칸D'>"
            # 오탐 시험: 이런 것만으로는 카드 칸이 아니다
            "<input name='number' aria-label='칸번호'><input name='pan' aria-label='칸pan'><input name='z1' maxlength='4' aria-label='나눔1'><input name='z2' maxlength='4' aria-label='나눔2'>"
            "<input name='z3' maxlength='4' aria-label='나눔3'><input name='z4' maxlength='4' aria-label='나눔4'><input placeholder='010-1234-5678' aria-label='칸전화2'>"
            "<input placeholder='123-45-67890' aria-label='칸사업자'><input name='mailCc' aria-label='칸Cc'><input name='serviceCount' aria-label='칸수'>")
    out = {k: v for k, v in _run_page(tmp_path, find_browser(), body, "window.__out = __eww.snapshot({}).elements.map(e => [e.label || e.name, !!e.secret]);")}
    for k in ("칸A", "칸B", "칸C", "칸D"):
        assert out[k] is True, (k, out)
    for k in ("칸전화", "칸주문", "칸번호", "칸pan", "나눔1", "나눔2", "나눔3", "나눔4", "칸전화2", "칸사업자", "칸Cc", "칸수"):
        assert out[k] is False, (k, out)

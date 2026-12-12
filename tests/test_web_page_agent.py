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

"""웹 서식 편집기 글쓰기(N4) 시험: web_insert_rich와 iframe 지원.

저장소 안의 자체 시험 페이지(tests/web/editor/: contenteditable·자체 붙여넣기 처리 편집기·같은 출처 iframe·디자인 모드 iframe·다른 출처 iframe)를
임시 프로필의 헤드리스 브라우저로 연다. 외부 편집기 라이브러리나 실제 Jira·네이버는 쓰지 않는다. 브라우저가 없으면 건너뛴다.
"""
from __future__ import annotations

import functools
import http.server
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import pytest

from easywinwork.automation.safety import Approvals, StopSwitch
from easywinwork.web import browser as B
from easywinwork.web.cdp import CdpBridge
from easywinwork.web.tools import READ_ONLY, TOOL_NAMES, WebToolbox

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "tests" / "web" / "editor"
BROWSERS = [(k, p) for k, p in B.CANDIDATES if Path(p).is_file()]

RICH = ("<h1>시험 제목</h1><p>첫 문단 <strong>굵게</strong>와 <a href='https://example.test/a'>링크</a>입니다.</p>"
        "<ul><li>항목 하나</li><li>항목 둘</li></ul>"
        "<table><tr><th>이름</th><th>수량</th></tr><tr><td>가상상사</td><td>3</td></tr><tr><td>예시무역</td><td>5</td></tr></table>"
        "<pre>print('코드')</pre>")
EXPECT = {"headings": 1, "list_items": 2, "tables": 1, "rows": 3, "links": 1, "code_blocks": 1, "quotes": 0, "images": 0, "drawings": 0}


def serve():
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

    h = functools.partial(Quiet, directory=str(SITE))
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def kill_profile(prof: Path):
    ps = ("Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*%s*' } | ForEach-Object { $_.ProcessId }" % prof.name)
    for pid in subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True).stdout.split():
        subprocess.run(["taskkill", "/PID", pid, "/F"], capture_output=True)


@pytest.fixture(params=BROWSERS or [("none", "")], ids=lambda p: p[0])
def tb(request):
    kind, exe = request.param
    if not exe:
        pytest.skip("Edge/Chrome 없음")
    main, other = serve(), serve()  # 포트가 다르면 출처도 다르다 → 다른 출처 iframe 시험
    url = "http://127.0.0.1:%d/main.html?other=%s" % (main.server_address[1], "http://127.0.0.1:%d/" % other.server_address[1])
    prof = Path(tempfile.mkdtemp(prefix="eww-edit-"))
    info = B.launch(url, profile=prof, headless=True, exe=exe, prefer=kind)
    bridge = CdpBridge(info["port"])
    ap = Approvals()
    t = WebToolbox(bridge, approvals=ap, stop=StopSwitch())
    t.ap = ap
    try:
        for _ in range(60):
            st = t.call("web_state")
            if st.get("ok") and "편집기 시험 페이지" in st["tabs"][0]["title"]:
                break
            time.sleep(0.25)
        time.sleep(1.0)  # iframe까지 불러오기
        yield t
    finally:
        bridge.close()
        main.shutdown()
        other.shutdown()
        kill_profile(prof)
        shutil.rmtree(prof, ignore_errors=True)


def grant(t):
    t.call("web_state")
    return t.ap.issue("web_session:'%s' 탭에서 클릭·입력을 시작(10분간)" % t._title())


def snap(t):
    sn = t.call("web_snapshot", limit=200)
    assert sn["ok"], sn
    return sn, {e["label"]: e for e in sn["elements"]}


def test_tool_is_registered_and_not_read_only():
    assert "web_insert_rich" in TOOL_NAMES and "web_insert_rich" not in READ_ONLY
    from easywinwork.agent.session import AgentSession
    from easywinwork.agent.toolexec import READ_ONLY as EXEC_READ_ONLY

    assert "web_insert_rich" in {d["name"] for d in AgentSession.catalogs()["web"]} and "web_insert_rich" not in EXEC_READ_ONLY


def test_snapshot_sees_same_origin_frames_and_counts_blocked(tb):
    sn, by = snap(tb)
    frames = {e.get("frame") for e in sn["elements"] if e.get("frame") and not e["frame"].startswith("x")}
    assert frames == {"1", "2"}, frames  # 같은 출처 iframe 2개(frame.html, design.html)
    inner = next(e for e in sn["elements"] if e["label"] == "프레임 편집기")
    assert inner["frame"] == "1" and inner["rich"] is True and inner["kind"] == "edit"
    assert any(e.get("frame") == "2" and e.get("rich") for e in sn["elements"])  # 디자인 모드 본문도 편집 영역으로 보인다
    # 다른 출처 iframe도 이제 CDP 연결에서는 읽는다(6차 18번): 막힌 프레임으로 세지 않고 frame=x1·origin 표시가 붙는다
    assert "blocked_frames" not in sn and "다른 출처 프레임 안의 요소" in sn["note"], sn.get("note")
    assert any(e.get("frame") == "x1" and e.get("origin") for e in sn["elements"])
    assert by["일반 편집기"]["rich"] is True and "rich" not in by["제목 입력칸"]
    text = tb.call("web_text")["text"]
    assert "[프레임 1]" in text and "게시" in text


def test_insert_into_plain_contenteditable_uses_insert_html_and_verifies(tb):
    sn, by = snap(tb)
    ed = by["일반 편집기"]["ref"]
    assert tb.call("web_insert_rich", ref=ed, html=RICH)["error"]["code"] == "needs_approval"  # 처음 조작은 승인
    r = tb.call("web_insert_rich", ref=ed, html=RICH, approval=grant(tb))
    assert r["ok"] and r["verified"] and r["method"] == "insertHTML", r
    assert r["structure"]["expected"] == EXPECT and r["structure"]["actual"] == EXPECT and r["structure"]["mismatch"] == []
    txt = tb.call("web_text", ref=ed)["text"]
    assert "시험 제목" in txt and "가상상사" in txt and "항목 둘" in txt and "print('코드')" in txt
    # 덧붙이기(기본)는 앞 내용을 지우지 않고, 두 번째 구조는 첫 번째와 따로 센다
    r2 = tb.call("web_insert_rich", ref=ed, html="<h2>둘째 제목</h2><ol><li>하나</li></ol>")
    assert r2["ok"] and r2["verified"] and r2["structure"]["actual"]["headings"] == 1 and r2["structure"]["actual"]["list_items"] == 1, r2
    txt = tb.call("web_text", ref=ed)["text"]
    assert "시험 제목" in txt and "둘째 제목" in txt
    # replace는 영역 전체를 바꾼다
    r3 = tb.call("web_insert_rich", ref=ed, html="<p>새 글</p>", mode="replace")
    assert r3["ok"] and r3["verified"]
    txt = tb.call("web_text", ref=ed)["text"]
    assert "새 글" in txt and "시험 제목" not in txt


def test_insert_uses_editors_own_paste_handler(tb):
    sn, by = snap(tb)
    r = tb.call("web_insert_rich", ref=by["모델 편집기"]["ref"], html=RICH, approval=grant(tb))
    assert r["ok"] and r["verified"] and r["method"] == "paste", r
    assert r["structure"]["actual"] == EXPECT


def test_structure_mismatch_is_reported_and_can_be_relaxed(tb):
    sn, by = snap(tb)
    ref = by["평평한 편집기"]["ref"]
    r = tb.call("web_insert_rich", ref=ref, html="<h1>제목</h1><p>본문</p>", approval=grant(tb))
    assert r["error"]["code"] == "verify_failed" and r["error"]["structure"]["mismatch"] == ["headings"], r
    assert r["error"]["structure"]["expected"]["headings"] == 1 and r["error"]["structure"]["actual"]["headings"] == 0
    r = tb.call("web_insert_rich", ref=ref, html="<p>둘째 본문</p>", check_structure=False)
    assert r["ok"] and r["verified"]  # 글자는 들어갔고 구조 검사는 껐다
    assert "둘째 본문" in tb.call("web_text", ref=ref)["text"]


def test_html_is_sanitized_before_it_reaches_the_editor(tb):
    sn, by = snap(tb)
    bad = ("<p onclick='window.__x=1'>본문</p><script>window.__x=2</script><style>p{color:red}</style><img src='x' onerror='window.__x=3'>"
           "<a href='javascript:window.__x=4'>위험 링크</a><iframe src='http://127.0.0.1:1/'></iframe><b>굵게</b>")
    r = tb.call("web_insert_rich", ref=by["모델 편집기"]["ref"], html=bad, approval=grant(tb))
    assert r["ok"] and r["verified"], r
    log = tb.call("web_text")["text"]  # 모델 편집기가 받은 HTML을 글자로 기록해 둔 곳
    received = log[log.index("PASTE:"):]
    for banned in ("<script", "onclick", "onerror", "javascript:", "<style", "<img", "<iframe"):
        assert banned not in received, (banned, received[:300])
    assert "위험 링크" in received and "<b>굵게</b>" in received


def test_insert_into_iframes(tb):
    sn, by = snap(tb)
    fed = next(e["ref"] for e in sn["elements"] if e["label"] == "프레임 편집기" and e.get("frame") == "1")  # 다른 출처 프레임에도 같은 이름이 있다
    r = tb.call("web_insert_rich", ref=fed, html="<h1>프레임 제목</h1><ul><li>가</li><li>나</li></ul>", approval=grant(tb))
    assert r["ok"] and r["verified"] and r["structure"]["actual"]["list_items"] == 2, r
    assert "프레임 제목" in tb.call("web_text", ref=fed)["text"]
    body = next(e for e in sn["elements"] if e.get("frame") == "2" and e.get("rich"))
    r = tb.call("web_insert_rich", ref=body["ref"], html="<h2>디자인 모드 제목</h2><p>본문</p>")
    assert r["ok"] and r["verified"], r
    assert "디자인 모드 제목" in tb.call("web_text", ref=body["ref"])["text"]


def test_publish_buttons_still_need_approval_in_frames_and_main(tb):
    sn, by = snap(tb)
    allpubs = [e for e in sn["elements"] if e["label"] == "게시"]
    assert {e.get("frame") for e in allpubs} == {None, "1", "x1"}  # 바깥·같은 출처 프레임·다른 출처 프레임(6차 18번)
    pubs = [e for e in allpubs if e.get("frame") != "x1"]
    assert len(pubs) == 2
    assert all(e["danger"] for e in pubs)  # 게시 단추는 위험 단추로 표시된다(화면 지도용 목록에 없는 글자도 웹에서는 위험)
    assert tb.call("web_fill", ref=by["제목 입력칸"]["ref"], text="가상 제목", approval=grant(tb))["ok"]  # 조작 시작 승인(세션)
    for e in pubs:  # 세션 승인이 있어도 게시는 그때마다 승인
        r = tb.call("web_click", ref=e["ref"], label="게시")
        assert r["error"]["code"] == "needs_approval" and r["error"]["action"] == "web_click:게시", r
    xpub = next(e for e in allpubs if e.get("frame") == "x1")
    assert xpub["danger"] and tb.call("web_click", ref=xpub["ref"], label="게시")["error"]["code"] == "needs_approval"  # 다른 출처 프레임 안도 매번 승인
    assert "published=0" in tb.call("web_text")["text"]  # 어느 쪽도 눌리지 않았다
    fpub = next(e for e in pubs if e.get("frame") == "1")
    assert tb.call("web_click", ref=fpub["ref"], label="게시", approval=tb.ap.issue("web_click:게시"))["ok"]  # 승인하면 프레임 안 단추도 눌린다
    time.sleep(0.4)
    assert "published=1" in tb.call("web_text")["text"]  # 같은 출처라 맨 위 페이지가 센다


def test_wrong_targets_are_refused(tb):
    sn, by = snap(tb)
    r = tb.call("web_insert_rich", ref=by["제목 입력칸"]["ref"], html="<p>x</p>", approval=grant(tb))
    assert r["error"]["code"] == "not_rich"
    ed = by["일반 편집기"]["ref"]
    assert tb.call("web_insert_rich", ref=ed, html="<p>x</p>", approval=grant(tb))["ok"]  # 조작 시작 승인(세션)을 먼저 연다
    assert tb.call("web_insert_rich", ref=ed, html="<script>1</script>")["error"]["code"] == "empty"
    assert tb.call("web_insert_rich", ref=ed, html="x" * 41000)["error"]["code"] == "too_long"
    assert tb.call("web_insert_rich", ref=ed, html="<p>x</p>", mode="바꿔")["error"]["code"] == "bad_args"
    assert tb.call("web_insert_rich", ref=9999, html="<p>x</p>")["error"]["code"] == "unknown_ref"


@pytest.mark.skipif(not hasattr(__import__("ctypes"), "windll"), reason="Windows 전용")
def test_user_clipboard_is_untouched(tb):
    import ctypes

    seq = ctypes.windll.user32.GetClipboardSequenceNumber
    sn, by = snap(tb)
    before = seq()
    r = tb.call("web_insert_rich", ref=by["모델 편집기"]["ref"], html=RICH, approval=grant(tb))
    assert r["ok"]
    r = tb.call("web_insert_rich", ref=by["일반 편집기"]["ref"], html=RICH)
    assert r["ok"]
    assert seq() == before, "서식 넣기가 사용자의 클립보드를 바꿨다"

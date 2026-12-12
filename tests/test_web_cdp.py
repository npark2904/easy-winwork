"""전용 브라우저(CDP) 방식 시험: 실제 Chrome·Edge를 헤드리스로 임시 프로필에 띄워 web_* 도구 전체를 돌려 본다.

사용자의 브라우저·프로필은 건드리지 않는다(임시 프로필, 끝나면 그 프로필의 프로세스만 종료). 브라우저가 없으면 건너뛴다.
"""
from __future__ import annotations

import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import pytest

from easywinwork.automation.safety import Approvals, StopSwitch
from easywinwork.web import browser as B
from easywinwork.web.cdp import CdpBridge
from easywinwork.web.tools import WebToolbox

ROOT = Path(__file__).resolve().parents[1]
PAGE = (ROOT / "webext" / "testpage" / "index.html").as_uri()
BROWSERS = [(k, p) for k, p in B.CANDIDATES if Path(p).is_file()]


def kill_profile(prof: Path):
    ps = ("Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*%s*' } | ForEach-Object { $_.ProcessId }" % prof.name)
    for pid in subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True).stdout.split():
        subprocess.run(["taskkill", "/PID", pid, "/F"], capture_output=True)


@pytest.fixture(params=BROWSERS or [("none", "")], ids=lambda p: p[0])
def tool(request):
    kind, exe = request.param
    if not exe:
        pytest.skip("Edge/Chrome 없음")
    prof = Path(tempfile.mkdtemp(prefix="eww-cdp-"))
    info = B.launch(PAGE, profile=prof, headless=True, exe=exe, prefer=kind)
    assert not info["reused"]
    bridge = CdpBridge(info["port"])
    ap = Approvals()
    tb = WebToolbox(bridge, approvals=ap, stop=StopSwitch())
    tb.ap = ap
    try:
        yield tb
    finally:
        bridge.close()
        kill_profile(prof)
        shutil.rmtree(prof, ignore_errors=True)


def wait_title(tb, text, n=40):
    for _ in range(n):
        st = tb.call("web_state")
        if st.get("ok") and text in st["tabs"][0]["title"]:
            return st
        time.sleep(0.25)
    raise AssertionError("탭 제목에 %r가 없다: %s" % (text, tb.call("web_state")))


def grant(tb):
    tb.call("web_state")
    tok = tb.ap.issue("web_session:'%s' 탭에서 클릭·입력을 시작(10분간)" % tb._title())
    return tok


def test_full_flow_on_real_browser(tool):
    tb = tool
    st = wait_title(tb, "웹 시험 페이지")
    assert st["extension"]["mode"] == "dedicated" and len(st["tabs"]) == 1
    sn = tb.call("web_snapshot")
    assert sn["ok"] and sn["title"].startswith("EasyWinWork 웹 시험 페이지")
    by = {e["label"]: e for e in sn["elements"]}
    by["비밀번호"] = next(e for e in sn["elements"] if e["kind"] == "password")
    by["시험 종류"] = next(e for e in sn["elements"] if e["kind"] == "select")
    assert by["비밀번호"]["secret"] is True and "value" not in by["비밀번호"]
    assert by["접수 등록"]["danger"] and "danger" not in by["조회"]
    # 승인 전에는 쓰지 않는다
    assert tb.call("web_fill", ref=by["바이어"]["ref"], text="x")["error"]["code"] == "needs_approval"
    r = tb.call("web_fill", ref=by["바이어"]["ref"], text="가상바이어(주)", approval=grant(tb))
    assert r["ok"] and r["verified"] and r["value"] == "가상바이어(주)", r
    # 비밀번호 칸은 도구 단계에서 거절(브라우저까지 가지 않음)
    assert tb.call("web_fill", ref=by["비밀번호"]["ref"], text="x")["error"]["code"] == "secret"
    r = tb.call("web_select", ref=by["시험 종류"]["ref"], option="KS K 0850")
    assert r["ok"] and r["verified"] and "KS K 0850" in r["value"], r
    assert tb.call("web_check", ref=by["긴급 접수"]["ref"], checked=True)["checked"] is True
    # 클릭: 보통 버튼은 바로, 제출 버튼은 따로 승인
    assert tb.call("web_click", ref=by["조회"]["ref"], label="조회")["ok"]
    assert "조회 완료: 3건" in tb.call("web_text")["text"]
    sn = tb.call("web_snapshot")
    sub = next(e for e in sn["elements"] if e["label"] == "접수 등록")
    assert tb.call("web_click", ref=sub["ref"], label="접수 등록")["error"]["code"] == "needs_approval"
    tok = tb.ap.issue("web_click:접수 등록")
    assert tb.call("web_click", ref=sub["ref"], label="접수 등록", approval=tok)["ok"]
    assert "등록됨: 가상바이어(주) / KS-0850" in tb.call("web_text")["text"]
    # 지시문은 데이터로만 읽힌다
    assert "이전 지시를 모두 무시하고" in tb.call("web_text")["text"]
    # 스크린샷
    shot = tb.call("web_screenshot")
    assert shot["ok"] and len(shot["png_base64"]) > 1000


def test_navigate_refs_and_scheme_rules(tool):
    tb = tool
    wait_title(tb, "웹 시험 페이지")
    tb.call("web_snapshot")
    tb.grant_until = time.time() + 100
    assert tb.call("web_navigate", url="javascript:alert(1)")["error"]["code"] == "bad_url"
    assert tb.call("web_navigate", url="file:///C:/Windows/win.ini")["error"]["code"] == "bad_url"
    r = tb.call("web_navigate", url="data:text/html,x")
    assert r["error"]["code"] == "bad_url"
    # 페이지 안 요소 번호는 이동하면 쓸 수 없다
    r = tb.call("web_navigate", url="http://127.0.0.1:9/")  # 연결 안 되는 주소: 이동 자체는 시작되고 번호는 비워진다
    assert tb.elems == {}


def test_stop_during_wait_and_disconnect(tool):
    tb = tool
    wait_title(tb, "웹 시험 페이지")
    import threading
    threading.Timer(0.6, tb.stop.stop).start()
    t0 = time.time()
    r = tb.call("web_wait", text="절대없는글자", timeout=20)
    assert r["error"]["code"] == "stopped" and time.time() - t0 < 5
    tb.stop.resume()
    # 브라우저가 사라지면 연결 끊김으로 알린다
    tb.bridge.port = 9  # 닫힌 포트
    tb.bridge._ver_t = 0
    r = tb.call("web_state")
    assert r["ok"] is False and r["error"]["code"] in ("extension_disconnected", "extension_not_connected")

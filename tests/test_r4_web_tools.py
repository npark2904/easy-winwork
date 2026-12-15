"""R4~R6 실제 브라우저 시험: 진짜 키 입력(슬래시 명령·조합키), 그림(svg·img) 넣기, 블록 지정·지우기, 그림 붙이기, canvas 좌표 클릭, web_run.

저장소 안의 가짜 페이지(tests/web/editor/blocks.html·canvas.html)를 임시 프로필의 헤드리스 브라우저로 연다(실제 서비스·사용자 브라우저는 쓰지 않음).
"""
from __future__ import annotations

import base64
import json
import shutil
import tempfile
import time
from pathlib import Path

import pytest

from easywinwork.automation.safety import Approvals, StopSwitch
from easywinwork.web import browser as B
from easywinwork.web.cdp import CdpBridge
from easywinwork.web.tools import WebToolbox
from test_web_editor import BROWSERS, kill_profile, serve

# 2x2 빨간 점 PNG
PNG = base64.b64encode(bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000002000000020802000000fdd49a73000000164944415478da63f8cfc0f09f818181e13f030303"
    "00001d0604fd8b7c2e9a0000000049454e44ae426082")).decode()


@pytest.fixture(scope="module")
def site():
    if not BROWSERS:
        pytest.skip("Edge/Chrome 없음")
    srv = serve()
    yield "http://127.0.0.1:%d/" % srv.server_address[1]
    srv.shutdown()


def open_page(url):
    kind, exe = BROWSERS[0]
    prof = Path(tempfile.mkdtemp(prefix="eww-r4-"))
    info = B.launch(url, profile=prof, headless=True, exe=exe, prefer=kind)
    bridge = CdpBridge(info["port"])
    ap = Approvals()
    t = WebToolbox(bridge, approvals=ap, stop=StopSwitch())
    t.grant_until = time.time() + 600
    for _ in range(60):
        st = t.call("web_state")
        if st.get("ok") and st["tabs"] and st["tabs"][0]["url"].startswith("http"):
            break
        time.sleep(0.25)
    time.sleep(0.8)

    def close():
        bridge.close()
        kill_profile(prof)
        shutil.rmtree(prof, ignore_errors=True)
    return t, ap, bridge, close


def state(bridge, fn):
    return bridge.evaluate_main("JSON.stringify(window.%s())" % fn)["value"]


def editor_ref(t):
    snap = t.call("web_snapshot")
    return next(e["ref"] for e in snap["elements"] if e.get("rich"))


def test_slash_command_ctrl_keys_and_svg(site):
    t, ap, bridge, close = open_page(site + "blocks.html?nosrc=1")
    try:
        ed = editor_ref(t)
        r = t.call("web_type", text="첫 줄\n둘째 줄", ref=ed)  # 편집기 안의 줄바꿈은 승인 없이 진짜 Enter로
        assert r["ok"], r
        st = json.loads(state(bridge, "__blocksState"))
        assert [b["text"] for b in st["blocks"] if b["type"] == "p"][-2:] == ["첫 줄", "둘째 줄"], st
        r = t.call("web_press", key="Enter")
        assert r["ok"]
        r = t.call("web_type", text="/html")
        assert r["ok"] and any(e.get("label", "").startswith("HTML") for e in r.get("changed", {}).get("added", [])), r  # 메뉴 항목이 새 번호로
        r = t.call("web_press", key="Enter")  # 메뉴 고르기(편집기 안)
        assert r["ok"], r
        st = json.loads(state(bridge, "__blocksState"))
        assert any(b["type"].startswith("macro") for b in st["blocks"]), st
        # 조합키: 진짜 Ctrl+A가 편집기 전체를 고른다(흉내가 아님)
        t.call("web_press", key="Ctrl+A", ref=ed)
        sel = bridge.evaluate_main("String(getSelection())")["value"]
        assert "첫 줄" in sel and "둘째 줄" in sel
        t.call("web_press", key="ArrowRight")
        # 이 편집기(컨플루언스류)는 붙여넣을 때 svg를 버린다 → 도구가 '그림이 빠졌다'고 정직하게 알려야 한다(그래서 AI가 매크로를 쓰게)
        svg = ("<p>흐름도</p><svg xmlns='http://www.w3.org/2000/svg' width='300' height='60' onload='alert(1)'><rect x='5' y='5' width='80' height='40'/>"
               "<rect x='110' y='5' width='80' height='40'/><script>alert(1)</script><foreignObject><p>x</p></foreignObject></svg>")
        r = t.call("web_insert_rich", ref=ed, html=svg)
        assert r["error"]["code"] == "verify_failed" and r["error"]["structure"]["mismatch"] == ["drawings"], r
    finally:
        close()


def test_svg_into_plain_editor_is_cleaned(site):
    t, ap, bridge, close = open_page(site + "main.html")
    try:
        ed = editor_ref(t)
        svg = ("<p>흐름도</p><svg xmlns='http://www.w3.org/2000/svg' width='300' height='60' onload='alert(1)'><rect x='5' y='5' width='80' height='40'/>"
               "<rect x='110' y='5' width='80' height='40' fill='url(https://evil.test/x)'/><script>alert(1)</script>"
               "<foreignObject><p>x</p></foreignObject></svg><img src='javascript:alert(1)'><img src='data:image/png;base64,%s'>" % PNG)
        r = t.call("web_insert_rich", ref=ed, html=svg)
        assert r["ok"] and r["structure"]["actual"]["drawings"] == 1 and r["structure"]["actual"]["images"] == 1, r
        html = bridge.evaluate_main("Array.from(document.querySelectorAll('[contenteditable] svg, [contenteditable] img')).map(e => e.outerHTML).join('')")["value"]
        assert html.count("<rect") == 2 and "script" not in html and "foreignObject" not in html and "onload" not in html
        assert "evil.test" not in html and "javascript:" not in html
    finally:
        close()


def test_blocks_delete_one_and_insert_after_and_paste_image(site):
    t, ap, bridge, close = open_page(site + "blocks.html?seed=redo&nosrc=1")
    try:
        ed = editor_ref(t)
        bl = t.call("web_blocks", ref=ed)["blocks"]
        kinds = [b["type"] for b in bl]
        assert kinds[:2] == ["heading", "paragraph"] and kinds[2].startswith("macro") and kinds[3].startswith("macro"), bl
        before = json.loads(state(bridge, "__blocksState"))["blocks"]
        r = t.call("web_delete_block", ref=ed, block=3)  # 잘못 넣은 그림 매크로만
        assert r["ok"] and r["verified"], r
        after = json.loads(state(bridge, "__blocksState"))["blocks"]
        assert [b["id"] or b["text"] for b in after] == [b["id"] or b["text"] for b in before if b.get("id") != "m1"]
        r = t.call("web_insert_rich", ref=ed, html="<p>새로 넣은 문단</p>", mode="after", block=2)
        assert r["ok"], r
        after2 = json.loads(state(bridge, "__blocksState"))["blocks"]
        assert after2[2]["text"] == "새로 넣은 문단" and after2[3].get("id") == "m2", after2  # 코드 매크로는 그대로
        r = t.call("web_paste_image", ref=ed, png_base64=PNG, block=1)
        assert r["ok"] and r["verified"], r
        assert sum(b.get("imgs", 0) for b in json.loads(state(bridge, "__blocksState"))["blocks"]) >= 1
        # web_run: 편집기 자체 함수는 승인 없이 실행(2026-12-15 사용자 결정)
        code = "return window.blockEditor.blocks().length"
        r = t.call("web_run", code=code, description="블록 수")
        assert r["ok"] and isinstance(r["result"], int) and r["result"] >= 5, r
        # 서버 전송(fetch)이 보이는 코드는 승인을 받아야 실행한다(함수로 만들기만 하고 부르지 않음)
        code = "const send = () => fetch('/x'); return 7"
        r = t.call("web_run", code=code, description="전송 함수")
        assert r["error"]["code"] == "needs_approval" and any("서버 전송" in x for x in r["error"]["detail"]), r
        r = t.call("web_run", code=code, description="전송 함수", approval=ap.issue(r["error"]["action"]))
        assert r["ok"] and r["result"] == 7, r
    finally:
        close()


def test_canvas_click_by_coordinates(site):
    t, ap, bridge, close = open_page(site + "canvas.html")
    try:
        assert not [e for e in t.call("web_snapshot")["elements"] if "보류" in e.get("label", "")]  # 요소 번호가 없다
        shot = t.call("web_screenshot")
        assert shot["ok"] and shot["w"] > 0
        v = bridge.evaluate_main("JSON.stringify({w: innerWidth, r: document.querySelector('canvas').getBoundingClientRect()})")["value"]
        v = json.loads(v)
        k = shot["w"] / v["w"]  # 화면 좌표 → 그림 픽셀
        x, y = (v["r"]["x"] + 230 + 70) * k, (v["r"]["y"] + 70) * k  # '보류' 단추 가운데
        r = t.call("web_mouse", action="click", x=round(x), y=round(y), label="보류")
        assert r["ok"], r
        st = json.loads(state(bridge, "__canvasState"))
        assert st["clicks"] and st["clicks"][-1] == "보류", st
        r = t.call("web_mouse", action="click", x=round(x), y=round(y), label="보류")  # 누른 뒤에는 다시 찍어야 한다
        assert r["error"]["code"] == "need_screenshot"
    finally:
        close()

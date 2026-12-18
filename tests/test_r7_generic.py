"""R7·R8 일반 모드: 조합키, 그림 붙여넣기, 표준이 아닌 칸의 줄바꿈 규칙, 창 추가 때 입력 점검, '이번 요청 동안 실제 입력 허용' 카드.

가상 메모장(tests/mock_note.py)은 원노트처럼 창 메시지 Enter를 받지 않는다. 실제 원노트는 쓰지 않는다(사용자 계정).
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

from easywinwork.automation import win32 as w
from easywinwork.automation.generic import COMBO_NEEDS_APPROVAL, GenericToolbox

ROOT = Path(__file__).resolve().parents[1]


# ------------------------------------------------------------------ 순수 함수
def test_parse_key_combos():
    p = GenericToolbox._parse_key
    assert p("enter")[:3] == ("enter", [], "enter")
    combo, mods, base, vk, ch = p("Ctrl+Shift+Left")
    assert combo == "ctrl+shift+left" and mods == [0x11, 0x10] and vk == 0x25
    assert p("ctrl+a")[3:] == (ord("A"), ord("a"))
    assert p("alt+f4")[0] == "alt+f4" and p("alt+f4")[3] == 0x73
    assert p("control+z")[0] == "ctrl+z"
    assert p("ctrl+") is None and p("ctrl+shift") is None and p("ctrl+a+b") is None and p("super+x") is None
    assert "alt+f4" in COMBO_NEEDS_APPROVAL and "ctrl+enter" in COMBO_NEEDS_APPROVAL and "ctrl+a" not in COMBO_NEEDS_APPROVAL


def test_png_to_dib_roundtrip():
    W, H = 5, 3
    bgra = bytearray()
    for y in range(H):
        for x in range(W):
            bgra += bytes([x * 40, y * 80, 200, 255])  # B, G, R, A
    dib = w.png_to_dib(w.png_bytes(W, H, bytes(bgra)))
    assert dib is not None
    hdr = dib[:40]
    assert int.from_bytes(hdr[4:8], "little") == W and int.from_bytes(hdr[8:12], "little") == H
    stride = (W * 3 + 3) // 4 * 4
    body = dib[40:]
    assert len(body) == stride * H
    # DIB는 아래 줄부터: 첫 줄 = 그림의 마지막 줄(y=2)
    assert body[0:3] == bytes([0, 160, 200]) and body[3:6] == bytes([40, 160, 200])
    assert w.png_to_dib(b"not a png") is None


# ------------------------------------------------------------------ 가상 메모장
@pytest.fixture
def note():
    st = Path(tempfile.mkdtemp(prefix="r7note-", dir=ROOT / ".tmp")) / "s.json"
    p = subprocess.Popen([sys.executable, str(ROOT / "tests" / "mock_note.py"), str(st), "회의 메모"])
    u = ctypes.windll.user32
    h = 0
    for _ in range(100):
        h = u.FindWindowW("EwwMockNote", "가상 메모장 - 노트")
        if h:
            break
        time.sleep(0.1)
    if not h:
        p.kill()
        pytest.skip("가상 메모장을 띄우지 못했습니다")
    time.sleep(0.3)
    try:
        yield h, (lambda: json.loads(st.read_text(encoding="utf-8")))
    finally:
        subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
        time.sleep(0.2)
        shutil.rmtree(st.parent, ignore_errors=True)


def _box(h):
    g = GenericToolbox()
    res = g.attach(h)
    g.grant_until = time.time() + 200
    g.allow_real = False
    x, y, _, _ = w.rect(h)
    g.last_point = (x + 150, y + 120)  # 편집 영역 안을 누른 것으로(AI가 win_click으로 칸을 누른 뒤와 같음)
    return g, res


def test_attach_reports_input_check_for_nonstandard_canvas(note):
    h, _ = note
    g, res = _box(h)
    assert "표준 입력칸이 아님" in res["input_check"] and "실제 입력" in res["input_check"]


def test_multiline_into_canvas_asks_for_real_input_before_typing(note):
    h, state = note
    g, _ = _box(h)
    r = g.call("win_type", {"text": "첫 줄\n둘째 줄"})
    assert r["ok"] is False and r["error"]["code"] == "needs_foreground" and r["error"]["retry_real"] is True
    s = state()
    assert s["text"] == "회의 메모" and s["enter_ignored"] == 0  # 글자를 하나도 넣지 않고 먼저 알린다(줄바꿈 빠진 글을 만들지 않음)
    r = g.call("win_type", {"text": "한 줄"})  # 줄바꿈이 없으면 창 메시지로 그대로
    assert r.get("ok", True) and state()["text"] == "회의 메모한 줄"


def test_combo_keys_by_message_and_approval(note, monkeypatch):
    h, state = note
    g, _ = _box(h)
    before = state()["text"]
    r = g.call("win_key", {"key": "ctrl+a"})  # Ctrl+글자는 창 메시지로 보내지 않는다(Ctrl 없는 글자가 들어감): 글자 없이 거절(6차 17번)
    assert r["error"]["code"] == "needs_foreground" and r["error"]["nothing_typed"] is True and r["error"]["retry_real"] is True, r
    assert state()["text"] == before
    assert g.call("win_key", {"key": "alt+f4"})["error"]["code"] == "needs_foreground"  # 실제 입력 설정이 꺼져 있으면 승인 전에 거절(6차 17번 재확인)
    from conftest import fake_real_input
    chords = fake_real_input(g, monkeypatch)
    r = g.call("win_key", {"key": "alt+f4"})
    assert r["error"]["code"] == "needs_approval" and not chords
    monkeypatch.setattr(g, "allow_real", False)
    r = g.call("win_key", {"key": "ctrl+shift+left"})  # 조합키는 모두 실제 입력이 필요(표준 입력칸의 ctrl+a·c·x·v·z만 편집 메시지)
    assert r["error"]["code"] == "needs_foreground" and r["error"]["retry_real"] is True
    assert g.call("win_key", {"key": "ctrl+nope"})["error"]["code"] == "bad_args"


def test_enter_into_canvas_and_explicit_real_offer_the_grant_card(note):
    """재측정에서 찾은 것: 편집 영역에 창 메시지 Enter를 보내면 무시되는데 성공처럼 돌아왔고, AI가 real=true를 직접 주면 허용 카드가 안 떴다."""
    h, state = note
    g, _ = _box(h)
    r = g.call("win_key", {"key": "enter", "approval": None})
    if r["error"]["code"] == "needs_approval":
        r = g.call("win_key", {"key": "enter", "approval": g.approvals.issue(r["error"]["action"], "")})
    assert r["error"]["code"] == "needs_foreground" and r["error"]["retry_real"] is True, r
    assert state()["enter_ignored"] == 0  # 보내지 않았다
    r = g.call("win_key", {"key": "ctrl+end", "real": True})
    assert r["error"]["code"] == "needs_foreground" and r["error"]["retry_real"] is True


def test_paste_image_needs_real_input_and_keeps_clipboard(note):
    h, _ = note
    g, _ = _box(h)
    r = g.call("win_paste_image", {"png_base64": "iVBORw0KGgo=", "mime": "image/png"})
    assert r["error"]["code"] == "needs_foreground" and r["error"]["retry_real"] is True


def test_multiline_into_canvas_with_real_input(note):
    """실제 키보드로 줄바꿈까지 들어가는지(사용자 PC의 맨 앞 창 조건에 따라 건너뛸 수 있음)."""
    h, state = note
    g, _ = _box(h)
    g.allow_real = True
    g.allow_paste = False  # 타자로(클립보드를 쓰지 않음)
    g.user_wait = 0.5
    r = g.call("win_type", {"text": "가\n나", "approval": None})
    if r.get("ok") is False and r["error"]["code"] in ("foreground_failed", "user_busy", "user_interrupted"):
        pytest.skip("이 PC에서 시험 창을 맨 앞으로 가져오지 못함: %s" % r["error"]["code"])
    if r.get("ok") is False and r["error"]["code"] == "needs_approval":  # 여러 줄 실제 입력 승인
        tok = g.approvals.issue(r["error"]["action"], None) if hasattr(g, "approvals") else None
        if tok is None:
            pytest.skip("승인 토큰 경로는 실행층 시험에서 본다")
        r = g.call("win_type", {"text": "가\n나", "approval": tok})
        if r.get("ok") is False and r["error"]["code"] in ("foreground_failed", "user_busy", "user_interrupted"):
            pytest.skip("이 PC에서 시험 창을 맨 앞으로 가져오지 못함")
    assert state()["text"] == "회의 메모가\n나", (r, state())


# ------------------------------------------------------------------ 실행층: 이번 요청 동안만 허용
class RealWorker:
    def __init__(self):
        self.allowed, self.calls = False, []

    def request(self, method, **p):
        if method == "set_allow_foreground":
            self.allowed = bool(p["allow"])
        return {"token": "t"}

    def call_tool(self, name, **a):
        self.calls.append(dict(a))
        if not a.get("real") and not self.allowed:
            return {"ok": False, "error": {"code": "needs_foreground", "message": "실제 키보드 입력이 필요합니다.", "retry_real": True}}
        return {"ok": True, "typed": len(a.get("text", ""))}


SPEC = [{"name": "win_type", "description": "d", "input_schema": {"type": "object", "properties": {}}}]


def _exec(answer):
    from test_escalate import IO
    from easywinwork.agent.toolexec import Target, ToolExecutor

    io = IO(answer)
    wk = RealWorker()
    ex = ToolExecutor([Target("메모", wk, "d", generic=True)], io, worker_specs=SPEC)
    return ex, io, wk


def test_executor_grants_real_input_for_this_request_only():
    """실제 키보드 입력은 묻지 않고(2026-12-15 사용자 결정) 알림만 띄우고 그 요청 동안만 켠다."""
    ex, io, wk = _exec(0)
    ex.begin_request(False)
    out = ex.run("win_type", {"text": "가\n나"})
    assert not out.is_error, out.text
    assert not io.asked  # 묻지 않는다
    assert any(e.kind == "notice" and "실제 키보드 입력" in e.data.get("text", "") for e in io.events)
    assert wk.allowed is True and wk.calls[-1]["real"] is True
    ex.end_request()
    assert wk.allowed is False  # 요청이 끝나면 되돌린다
    ex.begin_request(False)
    ex.run("win_type", {"text": "다\n라"})
    assert not io.asked and wk.calls[-1]["real"] is True


def test_executor_keeps_setting_when_user_enabled_it():
    ex, io, wk = _exec(0)
    ex.real_input_setting = True
    ex.begin_request(False)
    ex.run("win_type", {"text": "가\n나"})
    ex.end_request()
    assert wk.allowed is True  # 설정에서 켠 사용자의 값은 건드리지 않는다


def test_png_crop_and_web_region_is_cut_by_executor():
    """다른 웹 창의 그림을 region으로 붙일 때 페이지 전체가 아니라 그 영역만 간다(재측정에서 찾은 버그)."""
    import base64

    from test_escalate import IO
    from easywinwork.agent.session import AgentSession
    from easywinwork.agent.toolexec import Target, ToolExecutor
    from easywinwork.imgutil import png_crop, png_decode

    W, H = 40, 30
    bgra = bytearray()
    for y in range(H):
        for x in range(W):
            bgra += bytes([0, 0, 255, 255]) if 10 <= x < 20 and 5 <= y < 15 else bytes([255, 255, 255, 255])
    page = w.png_bytes(W, H, bytes(bgra))
    cut = png_crop(page, 10, 5, 10, 10)
    cw, ch, bpp, rows = png_decode(cut)
    assert (cw, ch) == (10, 10) and all(r[0:3] == bytes([255, 0, 0]) for r in rows)  # 빨강만 남음
    assert png_crop(page, 100, 100, 5, 5) is None

    class Web:
        def request(self, m, **p):
            return {"token": "t"}

        def call_tool(self, name, **a):
            if name == "web_screenshot":
                return {"ok": True, "png_base64": base64.b64encode(page).decode(), "w": W, "h": H}
            self.got = a
            return {"ok": True, "pasted": True}

    src, dst = Web(), Web()
    ex = ToolExecutor([], IO(), catalogs=AgentSession.catalogs())
    ex.add_target(Target("원본", src, "d", generic=True, web=True))
    ex.add_target(Target("편집기", dst, "d", generic=True, web=True))
    out = ex.run("web_paste_image", {"program": "편집기", "ref": 3, "window": "원본", "region": [10, 5, 10, 10]})
    assert not out.is_error and out.images and not hasattr(dst, "got"), out.text  # 먼저 잘라낸 그림을 보여 준다(F4)
    out = ex.run("web_paste_image", {"program": "편집기", "ref": 3, "window": "원본", "region": [10, 5, 10, 10], "checked": True})
    assert not out.is_error, out.text
    sent = base64.b64decode(dst.got["png_base64"])
    assert png_decode(sent)[:2] == (10, 10)
    out = ex.run("web_paste_image", {"program": "편집기", "ref": 3, "window": "원본", "region": [500, 500, 10, 10]})
    assert out.is_error and "그림 밖" in out.text

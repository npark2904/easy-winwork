"""웹 도구(WebToolbox)의 안전 규칙 시험. 확장 대신 '가짜 페이지'가 답한다. 워커 연동(attach_web)과 자동 전환도 확인한다."""
from __future__ import annotations

import threading
import time

import pytest

from easywinwork.automation.safety import Approvals, StopSwitch
from easywinwork.web.bridge import BridgeError, WebBridge
from easywinwork.web.tools import TOOL_NAMES, TOOL_SPECS, WebToolbox


class FakePage:
    """확장이 주는 모양의 답을 만드는 가짜 탭 하나."""

    def __init__(self):
        self.connected = True
        self.stop_event = None
        self.url = "https://example.test/form"
        self.values = {1: "", 3: "", 6: ""}
        self.checked = False
        self.options = ["선택", "KS K 0850", "MS 0900"]
        self.sel = "선택"
        self.log: list[tuple] = []
        self.cover = False

    def info(self):
        return {"version": 1, "browser": "chrome", "ext_version": "0.1.0"}

    def elements(self):
        return [
            {"ref": 1, "kind": "edit", "tag": "input", "label": "바이어", "value": self.values[1]},
            {"ref": 2, "kind": "password", "tag": "input", "label": "비밀번호", "secret": True},
            {"ref": 3, "kind": "edit", "tag": "textarea", "label": "메모", "value": self.values[3]},
            {"ref": 4, "kind": "select", "tag": "select", "label": "시험 종류", "value": self.sel,
             "options": [{"value": o, "label": o, "selected": o == self.sel} for o in self.options]},
            {"ref": 5, "kind": "checkbox", "tag": "input", "label": "긴급", "checked": self.checked},
            {"ref": 6, "kind": "button", "tag": "button", "label": "조회", "submit": False},
            {"ref": 7, "kind": "button", "tag": "button", "label": "접수 등록", "submit": True},
            {"ref": 8, "kind": "button", "tag": "button", "label": "검색", "submit": True},
            {"ref": 9, "kind": "button", "tag": "button", "label": "삭제", "submit": False},
            {"ref": 10, "kind": "link", "tag": "a", "label": "도움말", "href": "https://example.test/help"},
            {"ref": 11, "kind": "edit", "tag": "input", "label": "비활성", "disabled": True},
        ] + ([{"ref": 12, "kind": "button", "tag": "button", "label": "결과 닫기"}] if getattr(self, "extra", False) else [])

    def request(self, cmd, args=None, timeout=20.0):
        args = args or {}
        self.log.append((cmd, dict(args)))
        if cmd == "tabs":
            return {"tabs": [{"id": 5, "title": "시험: 페이지", "url": self.url, "active": True},
                             {"id": 6, "title": "다른 탭", "url": "https://other.test/", "active": False}]}
        if cmd == "activate":
            return {}
        if cmd == "snapshot":
            q = args.get("query", "")
            els = [e for e in self.elements() if q in e["label"]]
            return {"ok": True, "url": self.url, "title": "시험", "elements": els, "total": len(els), "truncated": False}
        if cmd == "text":
            return {"ok": True, "text": "접수 시험 양식 " + self.values[1], "url": self.url}
        if cmd == "fill":
            if args["ref"] == 2:  # 확장이 막아야 하지만 뚫렸다고 가정해도 워커가 먼저 막는다(호출되면 안 됨)
                raise AssertionError("비밀번호 칸 호출")
            self.values[args["ref"]] = args["text"]
            return {"ok": True, "value": args["text"], "verified": args["text"] != "깨짐"}
        if cmd == "select":
            if args["option"] not in self.options:
                return {"ok": False, "error": {"code": "no_option", "message": "그런 항목이 없습니다"}}
            self.sel = args["option"]
            return {"ok": True, "value": self.sel, "verified": True}
        if cmd == "check":
            self.checked = args["checked"]
            return {"ok": True, "checked": self.checked, "verified": True}
        if cmd == "click":
            if self.cover:
                return {"ok": False, "error": {"code": "covered", "message": "가림막"}}
            return {"ok": True, "clicked": True, "url_before": self.url}
        if cmd == "press":
            return {"ok": True, "pressed": args["key"], "submitted": args["key"] == "Enter"}
        if cmd == "focus_info":  # ref 3(메모)는 여러 줄 칸, 나머지는 한 줄 칸·단추
            ref = args.get("ref", getattr(self, "focused", 1))
            self.focused = ref
            if ref == 2:
                return {"ok": True, "tag": "input", "secret": True}
            return {"ok": True, "tag": "textarea" if ref == 3 else "input", "multiline": ref == 3, "search": ref == 8, "secret": False}
        if cmd == "type_sim":
            return {"ok": True, "typed": len(args["text"]), "simulated": True}
        if cmd == "view_info":
            return {"ok": True, "url": self.url, "sx": 0, "sy": getattr(self, "scroll", 0), "w": 800, "h": 600, "dpr": 1,
                    "at": {"tag": "button", "label": getattr(self, "at_label", "그림판")}}
        if cmd == "mouse_sim":
            return {"ok": True, "simulated": True}
        if cmd == "navigate":
            self.url = args["url"]
            return {"ok": True, "url": args["url"]}
        if cmd == "screenshot":
            return {"png_base64": "iVBORw0KGgo=", "w": 10, "h": 10}
        raise AssertionError(cmd)


def make():
    page = FakePage()
    ap = Approvals()
    tb = WebToolbox(page, approvals=ap, stop=StopSwitch())
    return page, ap, tb


def session_token(ap, tb):
    title = tb._title()
    return ap.issue("web_session:'%s' 탭에서 클릭·입력을 시작(10분간)" % title)


def test_specs_are_consistent():
    names = [t[0] for t in TOOL_SPECS]
    assert names == TOOL_NAMES and len(set(names)) == len(names)
    assert all(n.startswith("web_") for n in names)


def test_state_and_snapshot_flags_danger_secret_submit():
    page, ap, tb = make()
    st = tb.call("web_state")
    assert st["ok"] and st["tab"] == 5 and len(st["tabs"]) == 2 and st["extension"]["browser"] == "chrome"
    sn = tb.call("web_snapshot")
    by = {e["label"]: e for e in sn["elements"]}
    assert by["비밀번호"]["secret"] is True and "value" not in by["비밀번호"]
    assert by["접수 등록"]["danger"] and by["삭제"]["danger"] and by["검색"]["danger"]  # submit이거나 위험 글자
    assert "danger" not in by["조회"] and "danger" not in by["바이어"]


def test_write_needs_session_approval_then_works_and_verifies():
    page, ap, tb = make()
    tb.call("web_snapshot")
    r = tb.call("web_fill", ref=1, text="가상바이어(주)")
    assert r["ok"] is False and r["error"]["code"] == "needs_approval" and r["error"]["action"].startswith("web_session:")
    assert page.values[1] == ""  # 승인 전에는 아무 것도 안 씀
    r = tb.call("web_fill", ref=1, text="가상바이어(주)", approval=session_token(ap, tb))
    assert r["ok"] and r["verified"] and page.values[1] == "가상바이어(주)"
    # 10분 동안은 다시 묻지 않는다
    assert tb.call("web_fill", ref=3, text="메모\n둘째 줄")["ok"]  # textarea는 줄바꿈 허용
    assert tb.call("web_select", ref=4, option="KS K 0850")["ok"] and page.sel == "KS K 0850"
    assert tb.call("web_check", ref=5, checked=True)["checked"] is True


def test_fill_rules_secret_newline_kind_disabled_unknown_ref_verify():
    page, ap, tb = make()
    tb.call("web_snapshot")
    tb.grant_until = time.time() + 100
    assert tb.call("web_fill", ref=2, text="pw")["error"]["code"] == "secret"
    assert tb.call("web_text", ref=2)["error"]["code"] == "secret"
    assert tb.call("web_fill", ref=1, text="a\nb")["error"]["code"] == "newline"
    assert tb.call("web_fill", ref=4, text="x")["error"]["code"] == "wrong_kind"
    assert tb.call("web_fill", ref=11, text="x")["error"]["code"] == "disabled"
    assert tb.call("web_fill", ref=99, text="x")["error"]["code"] == "unknown_ref"
    assert tb.call("web_fill", ref=1, text="깨짐")["error"]["code"] == "verify_failed"
    assert not any(c == "fill" and a["ref"] == 2 for c, a in page.log)  # 비밀번호 칸은 확장까지 가지도 않음


def test_click_rules_danger_submit_and_approval_is_one_shot():
    page, ap, tb = make()
    tb.call("web_snapshot")
    tb.grant_until = time.time() + 100
    assert tb.call("web_click", ref=6, label="조회")["ok"]  # 보통 버튼은 바로
    tb.call("web_snapshot")
    r = tb.call("web_click", ref=7, label="접수 등록")  # 제출 + 위험 글자
    assert r["error"]["code"] == "needs_approval" and r["error"]["action"] == "web_click:접수 등록"
    tok = ap.issue("web_click:접수 등록")
    assert tb.call("web_click", ref=7, label="접수 등록", approval=tok)["ok"]
    tb.call("web_snapshot")
    assert tb.call("web_click", ref=7, label="접수 등록", approval=tok)["error"]["code"] == "needs_approval"  # 1회용
    tb.call("web_snapshot")
    # 이름만 순해도 제출 버튼이면 승인 필요, label을 속여도 요소 자체의 이름·종류로 판단
    assert tb.call("web_click", ref=8, label="확인")["error"]["code"] == "needs_approval"
    tb.call("web_snapshot")
    assert tb.call("web_click", ref=9, label="그냥 버튼")["error"]["code"] == "needs_approval"  # 요소 이름이 '삭제'
    tb.call("web_snapshot")
    page.cover = True
    assert tb.call("web_click", ref=6, label="조회")["error"]["code"] == "covered"


def test_click_invalidates_refs():
    page, ap, tb = make()
    tb.call("web_snapshot")
    tb.grant_until = time.time() + 100
    page.extra = True  # 누른 뒤 새 요소가 생긴다
    r = tb.call("web_click", ref=6, label="조회")
    assert r["ok"] and [e["ref"] for e in r["changed"]["added"]] == [12] and r["changed"]["added"][0]["label"] == "결과 닫기"
    assert tb.call("web_click", ref=12, label="결과 닫기")["ok"]  # 다시 web_snapshot을 부르지 않고 새 번호를 바로 쓴다
    assert tb.call("web_fill", ref=1, text="x")["ok"]  # 같은 요소는 번호가 그대로


def test_press_navigate_wait_screenshot_and_tabs():
    page, ap, tb = make()
    tb.call("web_snapshot")
    tb.grant_until = time.time() + 100
    # 낱개 Enter·Delete는 묻지 않는다(2026-12-15 사용자 결정)
    assert tb.call("web_press", key="Enter", ref=1)["submitted"] is True
    assert tb.call("web_press", key="Delete")["ok"]
    # 전송 조합키는 그대로 매번 승인
    r = tb.call("web_press", key="Ctrl+Enter", ref=1)
    assert r["error"]["code"] == "needs_approval" and r["error"]["action"] == "web_press:Ctrl+Enter 키", r
    assert tb.call("web_press", key="Ctrl+Enter", ref=1, approval=ap.issue("web_press:Ctrl+Enter 키"))["ok"]
    assert tb.call("web_press", key="Tab")["ok"]  # Tab은 승인 불필요
    assert tb.call("web_navigate", url="javascript:alert(1)")["error"]["code"] == "bad_url"
    assert tb.call("web_navigate", url="file:///C:/x")["error"]["code"] == "bad_url"
    assert tb.call("web_navigate", url="https://example.test/next")["url"] == "https://example.test/next"
    assert tb.call("web_wait", text="접수 시험 양식")["found"]
    assert tb.call("web_wait", text="없는글자", timeout=1)["error"]["code"] == "timeout"
    assert tb.call("web_screenshot")["png_base64"]
    tb.allow_screenshots = False
    assert tb.call("web_screenshot")["error"]["code"] == "blocked"
    assert tb.call("web_use_tab", tab=99)["error"]["code"] == "no_tab"
    assert tb.call("web_use_tab", tab=6)["tab"] == 6 and tb.tab == 6


def test_stopped_blocks_everything_and_extension_errors_suggest_fallback():
    page, ap, tb = make()
    tb.stop.stop("시험")
    assert tb.call("web_state")["error"]["code"] == "stopped"
    tb.stop.resume()

    class Dead:
        connected = False
        stop_event = None

        def request(self, *a, **k):
            raise BridgeError("extension_not_connected", "연결 없음")

        def info(self):
            return {}

    tb2 = WebToolbox(Dead())
    r = tb2.call("web_state")
    assert r["error"]["code"] == "extension_not_connected" and r["error"]["fallback"] == "generic"


# ---------------------------------------------------------------- 워커 연동
def _fake_ext(bridge: WebBridge, handler, stop):
    """브리지 파이프에 직접 붙어 확장 역할을 한다(호스트 없이)."""
    from multiprocessing.connection import Client

    c = Client(bridge.pipe, family="AF_PIPE", authkey=bridge.authkey)
    c.send({"type": "hello", "version": 1, "browser": "chrome", "ext_version": "0.1.0"})

    def loop():
        while not stop.is_set():
            try:
                if not c.poll(0.1):
                    continue
                m = c.recv()
            except (EOFError, OSError):
                return
            if m.get("type") == "request":
                c.send({"type": "response", "id": m["id"], "ok": True, "result": handler(m["cmd"], m["args"])})

    t = threading.Thread(target=loop, daemon=True)
    t.start()
    return c


def test_worker_attach_web_fallback_then_connected(tmp_path, monkeypatch):
    monkeypatch.setenv("EWW_WEB_DIR", str(tmp_path / "web"))
    from easywinwork.automation.worker import Worker

    wk = Worker(app="generic", log_dir=None, hotkey=False)
    page = FakePage()
    stop = threading.Event()
    try:
        r = wk.handle({"id": 1, "method": "attach_web", "params": {"wait": 0.2}})["result"]
        assert r["connected"] is False and wk.mode == "mapped"  # 확장이 없으면 모드를 바꾸지 않는다(→ 일반 모드로 자동 전환)
        conn = _fake_ext(wk.web_bridge, lambda cmd, args: page.request(cmd, args), stop)
        r = wk.handle({"id": 2, "method": "attach_web", "params": {"wait": 5}})["result"]
        assert r["connected"] and r["web"] and wk.mode == "web" and "정확도 높음" in r["adapter"]
        names = [t["name"] for t in wk.handle({"id": 3, "method": "list_tools"})["result"]]
        assert names == TOOL_NAMES
        st = wk.handle({"id": 4, "method": "call_tool", "params": {"name": "web_state", "args": {}}})["result"]
        assert st["ok"] and st["tab"] == 5
        assert wk.handle({"id": 5, "method": "status"})["result"]["mode"] == "web"
        # 승인 토큰은 워커가 발급·검사한다
        r = wk.handle({"id": 6, "method": "call_tool", "params": {"name": "web_fill", "args": {"ref": 1, "text": "x"}}})["result"]
        assert r["error"]["code"] in ("needs_approval", "unknown_ref")
        wk.handle({"id": 7, "method": "call_tool", "params": {"name": "web_snapshot", "args": {}}})
        r = wk.handle({"id": 8, "method": "call_tool", "params": {"name": "web_fill", "args": {"ref": 1, "text": "x"}}})["result"]
        assert r["error"]["code"] == "needs_approval"
        tok = wk.handle({"id": 9, "method": "issue_approval", "params": {"action": r["error"]["action"]}})["result"]["token"]
        r = wk.handle({"id": 10, "method": "call_tool", "params": {"name": "web_fill", "args": {"ref": 1, "text": "가상", "approval": tok}}})["result"]
        assert r["ok"] and page.values[1] == "가상"
        conn.close()
    finally:
        stop.set()
        wk.handle({"id": 99, "method": "shutdown"})
        wk.stop.close()


def test_press_enter_on_a_fresh_tab_finishes_within_the_approval_retries():
    """조작 시작 승인이 없는 탭에서 Enter: 실행층처럼 needs_approval마다 승인해 주면 재시도 3번 안에 눌려야 한다."""
    page, ap, tb = make()
    tb.call("web_snapshot")
    tok = None
    for _ in range(4):
        r = tb.call("web_press", key="Enter", ref=1, approval=tok)
        if r.get("ok", True):
            break
        assert r["error"]["code"] == "needs_approval"
        tok = ap.issue(r["error"]["action"])
    assert r.get("submitted") is True, r


def test_danger_click_card_shows_the_real_element_name():
    page, ap, tb = make()
    tb.call("web_snapshot")
    tb.grant_until = time.time() + 100
    r = tb.call("web_click", ref=9, label="다음")
    assert r["error"]["code"] == "needs_approval" and "삭제" in r["error"]["action"] and "다음" in r["error"]["action"], r


# ------------------------------------------------------------------ R4·R6: 키·글자·좌표·코드 실행
def test_enter_delete_free_everywhere_but_combos_asked():
    """Enter·Delete는 여러 줄 칸이든 한 줄 칸이든 묻지 않는다(2026-12-15 사용자 결정). 전송·저장 조합키는 어디서든 승인."""
    page, ap, tb = make()
    tb.call("web_snapshot")
    tb.grant_until = time.time() + 100
    assert tb.call("web_press", key="Enter", ref=3)["ok"]  # 여러 줄 칸(textarea·편집기) 안
    assert tb.call("web_press", key="Delete", ref=3)["ok"]
    assert tb.call("web_press", key="Enter", ref=1)["ok"]  # 한 줄 칸도
    assert tb.call("web_press", key="Delete", ref=1)["ok"]
    assert tb.call("web_press", key="Ctrl+Enter", ref=3)["error"]["code"] == "needs_approval"  # 전송 조합은 어디서든
    assert tb.call("web_press", key="Ctrl+S", ref=3)["error"]["code"] == "needs_approval"
    r = tb.call("web_press", key="Ctrl+A", ref=3)
    assert r["ok"] and "흉내" in r["note"]  # 확장 방식은 흉내 키 이벤트라고 알린다
    assert tb.call("web_press", key="Shift+ArrowLeft", ref=1)["ok"]
    assert tb.call("web_press", key="a", ref=2)["error"]["code"] == "secret"


def test_type_respects_single_line_and_secret():
    page, ap, tb = make()
    tb.call("web_snapshot")
    tb.grant_until = time.time() + 100
    assert tb.call("web_type", text="첫 줄\n둘째 줄", ref=1)["error"]["code"] == "newline"
    r = tb.call("web_type", text="첫 줄\n둘째 줄", ref=3)
    assert r["ok"] and r["typed"] == 8
    assert tb.call("web_type", text="/html", ref=3)["ok"]
    assert tb.call("web_type", text="x", ref=2)["error"]["code"] == "secret"


def test_mouse_needs_fresh_screenshot_and_asks_for_danger():
    page, ap, tb = make()
    tb.grant_until = time.time() + 100
    assert tb.call("web_mouse", action="click", x=10, y=10, label="접수")["error"]["code"] == "need_screenshot"
    assert tb.call("web_screenshot")["ok"]
    assert tb.call("web_mouse", action="click", x=10, y=10, label="접수")["ok"]
    assert tb.call("web_screenshot")["ok"]
    page.scroll = 300  # 찍은 뒤 화면이 움직였다
    assert tb.call("web_mouse", action="click", x=10, y=10, label="접수")["error"]["code"] == "screen_changed"
    page.scroll = 0
    assert tb.call("web_screenshot")["ok"]
    page.at_label = "삭제"
    assert tb.call("web_mouse", action="click", x=10, y=10, label="빈 곳")["error"]["code"] == "needs_approval"  # 실제 요소 이름도 본다
    assert tb.call("web_mouse", action="drag", x=1, y=1, label="끌기")["error"]["code"] == "bad_args"


def test_web_run_asks_only_for_sending_code_and_can_be_disabled():
    """web_run은 묻지 않고 실행한다(2026-12-15 사용자 결정). 폼 제출·서버 전송·위험 글자와 함께 쓴 click()이 코드에 보이면 그때마다 승인."""
    page, ap, tb = make()
    assert tb.call("web_run", code="1+1", description="계산")["error"]["code"] == "unsupported"  # 확장 방식은 코드 실행 없음
    seen = []
    page.evaluate_main = lambda expr, tab=None, timeout=30.0: seen.append(expr) or {"value": {"blocks": 3}}
    # 페이지 안에서 읽기만 하는 코드는 바로 실행
    out = tb.call("web_run", code="return window.blockEditor.blocks().length", description="블록 수 세기")
    assert out["ok"] and out["result"] == {"blocks": 3} and len(seen) == 1
    # 위험 글자 없는 click()도 바로
    assert tb.call("web_run", code="document.querySelector('#more').click()", description="더 보기")["ok"] and len(seen) == 2
    # 서버 전송(fetch)이 보이면 승인: 코드 전체와 이유를 보여 주고, 승인 전에는 실행하지 않는다
    code = "return fetch('/api/x', {method: 'POST'}).then(r => r.status)"
    r = tb.call("web_run", code=code, description="보내기")
    assert r["error"]["code"] == "needs_approval" and any("fetch('/api/x'" in ln for ln in r["error"]["detail"]), r
    assert any("모든 내용에 닿을 수 있습니다" in ln for ln in r["error"]["detail"]) and any("서버 전송" in ln for ln in r["error"]["detail"])
    assert len(seen) == 2
    tok = ap.issue(r["error"]["action"])
    out = tb.call("web_run", code=code, description="보내기", approval=tok)
    assert out["ok"] and len(seen) == 3
    again = tb.call("web_run", code=code, description="보내기", approval=tok)
    assert again["error"]["code"] == "needs_approval" and len(seen) == 3  # 토큰은 한 번만, 같은 코드도 매번 승인
    # 폼 제출, 게시·저장 같은 글자와 함께 쓴 click()도 승인
    r = tb.call("web_run", code="document.forms[0].requestSubmit()", description="제출")
    assert r["error"]["code"] == "needs_approval" and any("폼 제출" in ln for ln in r["error"]["detail"]), r
    r = tb.call("web_run", code="[...document.querySelectorAll('button')].find(b => b.textContent === '게시').click()", description="게시")
    assert r["error"]["code"] == "needs_approval" and any("단추 누르기" in ln for ln in r["error"]["detail"]), r
    assert len(seen) == 3
    tb.allow_code = False
    assert tb.call("web_run", code="1", description="x")["error"]["code"] == "code_disabled"

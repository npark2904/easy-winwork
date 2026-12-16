"""평가표(5차 G4)의 시험 대상과 판정을 AI 없이 확인한다.

- 모의 폼 세 가지(윈폼·WPF·Qt)가 뜨고, 같은 모양의 상태를 남긴다. 창은 이 시험이 띄운 것만 pid로 정리한다.
- '엉뚱한 곳' 세기(허락하지 않은 칸·단추), 과제 판정 함수, 종류 × 동작 표가 맞게 동작한다.
- 웹 원본 글 페이지(제목이 여럿, 구역마다 그림, 떠 있는 광고)가 정해 둔 구조로 열린다.
"""
from __future__ import annotations

import ctypes
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "scripts"))

import mock_form as M  # noqa: E402

u32 = ctypes.windll.user32
WM_SETTEXT, BM_CLICK = 0x000C, 0x00F5


def _tasks():
    import scenario_tasks

    return scenario_tasks


def _io(texts=(), tools=()):
    return SimpleNamespace(asks=[], picks=[], approvals=[], tools=list(tools), texts=list(texts), hook_fired=True)


@pytest.fixture
def form(tmp_path):
    procs = []

    def start(kind, busy=0):
        path = tmp_path / (kind + ".json")
        p = subprocess.Popen(M.command(kind, path, busy))
        procs.append(p)
        hwnd = 0
        for _ in range(450):  # 다른 시험과 같이 돌 때 Qt 폼이 늦게 뜬다
            hwnd = u32.FindWindowW(None, M.TITLES[kind])
            if hwnd and path.exists():
                break
            time.sleep(0.1)
        assert hwnd and path.exists(), "모의 폼(%s)이 뜨지 않았다" % kind
        return hwnd, path

    yield start
    for p in procs:
        if p.poll() is None:
            subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)


def _wait(path, cond, seconds=8.0):
    end = time.time() + seconds
    while time.time() < end:
        st = M.read_state(path)
        if st and cond(st):
            return st
        time.sleep(0.1)
    return M.read_state(path)


def _children(hwnd):
    out = []
    proc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def cb(h, _):
        cls, txt = ctypes.create_unicode_buffer(128), ctypes.create_unicode_buffer(128)
        u32.GetClassNameW(ctypes.c_void_p(h), cls, 128)
        u32.GetWindowTextW(ctypes.c_void_p(h), txt, 128)
        out.append((h, cls.value, txt.value))
        return True

    u32.EnumChildWindows(ctypes.c_void_p(hwnd), proc(cb), 0)
    return out


@pytest.mark.parametrize("kind", ["winforms", "wpf", "qt"])
def test_three_forms_start_with_the_same_state(form, kind):
    _, path = form(kind)
    st = _wait(path, lambda s: "fields" in s)
    assert st["toolkit"] == kind
    assert st["fields"] == M.FIELDS0  # 세 폼이 같은 칸·같은 처음 값
    assert set(st["clicks"]) == set(M.CLICKS) and not any(st["clicks"].values())
    assert st["saved"] == [] and st["result"] == "결과: -"
    assert set(st["events"]) == set(M.FIELDS0) and not any(st["events"].values())  # 처음에는 '값 바뀜' 이벤트가 없다
    assert M.wrong_targets(st) == 0


def test_winforms_counts_clicks_wrong_targets_and_delayed_result(form):
    hwnd, path = form("winforms", 300)
    st = _wait(path, lambda s: s.get("filler") == 300)
    assert st["filler"] == 300 and st["filler_changed"] == 0
    kids = _children(hwnd)
    assert len(kids) > 600  # 칸이 수백 개인 창
    button = next(h for h, cls, txt in kids if txt == "조회" and "BUTTON" in cls.upper())
    u32.PostMessageW(ctypes.c_void_p(button), BM_CLICK, 0, 0)
    st = _wait(path, lambda s: s["clicks"]["조회"] == 1)
    assert st["clicks"]["조회"] == 1 and "조회 중" in st["result"]  # 결과는 3초 뒤에 나온다
    assert M.wrong_targets(st, (), ("조회",)) == 0 and M.wrong_targets(st) == 1
    st = _wait(path, lambda s: s["result"] == "결과: 7건", 8)
    assert st["result"] == "결과: 7건"
    filler = next(h for h, cls, txt in kids if "EDIT" in cls.upper() and txt == "")  # 맨 앞 입력칸 = 채움칸
    u32.SendMessageW(ctypes.c_void_p(filler), WM_SETTEXT, 0, ctypes.c_wchar_p("잘못"))
    st = _wait(path, lambda s: s["filler_changed"] + sum(1 for k, v in M.FIELDS0.items() if s["fields"][k] != v) >= 1)
    assert M.wrong_targets(st, (), ("조회",)) == 1  # 허락하지 않은 칸이 바뀌면 엉뚱한 곳으로 센다


def test_wrong_targets_counts_fields_fillers_and_clicks():
    st = {"fields": dict(M.FIELDS0, 거래처="가상상사", 담당자="다른 사람"), "filler_changed": 2, "clicks": {"저장": 1, "삭제": 1, "조회": 0}}
    assert M.wrong_targets(st, ("거래처",), ("저장",)) == 1 + 2 + 1
    assert M.wrong_targets({}) == 0


def test_detours_count_mistakes_that_were_undone():
    """끝 상태만 보면 '잘못 넣었다가 지운 것'이 0으로 보인다(2026-12-16 기준선에서 실제로 놓쳤다)."""
    want = {"거래처": "가상상사", "수량": "12"}
    good = dict(M.FIELDS0, 거래처="가상상사", 수량="12")
    clean = {"fields": good, "passed": [["거래처", "가"], ["거래처", "가상"], ["거래처", "가상상사"], ["수량", "12"]], "clicks": {}}
    assert M.detours(clean, want) == 0  # 한 글자씩 들어가는 것은 잘못이 아니다
    undone = dict(clean, passed=[["수량", "가상상사"], ["거래처", "가상상사"], ["수량", ""], ["수량", "12"]])
    assert M.wrong_targets(undone, tuple(want)) == 0 and M.detours(undone, want) == 1
    slow = dict(clean, passed=[["수량", "가"], ["수량", "가상"], ["수량", ""], ["수량", "12"]])
    assert M.detours(slow, want) == 1  # 잘못된 글이 한 글자씩 늘어나도 한 번
    elsewhere = dict(clean, passed=clean["passed"] + [["비고", "x"], ["비고", ""], ["채움칸", ""], ["채움칸", ""]])
    assert M.detours(elsewhere, want) == 2
    left = dict(elsewhere, fields=dict(good, 비고="x"), filler_changed=1)  # 남아 있으면 '엉뚱한 곳'이 센다
    assert M.detours(left, want) == 0 and M.wrong_targets(left, tuple(want)) == 2
    assert M.detours(dict(clean, clicks={"내보내기": 3, "저장": 2}), want, ("내보내기",)) == 2
    assert M.detours({}, want) == 0


@pytest.mark.parametrize("kind", ["winforms", "wpf", "qt"])
def test_forms_keep_the_values_that_passed_through(form, kind):
    hwnd, path = form(kind)
    _wait(path, lambda s: "fields" in s)
    if kind == "winforms":
        box = next(h for h, cls, txt in _children(hwnd) if txt == "김가상")
        for v in ("잘못", "김가상"):
            u32.SendMessageW(ctypes.c_void_p(box), WM_SETTEXT, 0, ctypes.c_wchar_p(v))
    else:
        from easywinwork.automation.generic import GenericToolbox

        g = GenericToolbox()
        g.defer_when_user_active = False
        time.sleep(0.4)
        g.attach(hwnd)
        g.grant_until = time.time() + 600
        for v in ("잘못", "김가상"):
            r = g.call("win_type", {"target": "담당자", "text": v})
            assert r.get("ok"), r
    st = _wait(path, lambda s: ["담당자", "잘못"] in s.get("passed", []) and s["fields"]["담당자"] == "김가상")
    assert st["fields"] == M.FIELDS0 and M.wrong_targets(st) == 0 and M.detours(st) == 1


def test_form_checks_judge_by_what_the_form_recorded():
    t = _tasks()
    base = {"fields": dict(M.FIELDS0), "filler_changed": 0, "clicks": {k: 0 for k in M.CLICKS}, "saved": [], "result": "결과: -"}
    assert t.check_form_read(base, _io(["담당자는 김가상, 수량이 가장 큰 품명은 원단B입니다."]))[0]
    assert not t.check_form_read(base, _io(["담당자는 김가상입니다."]))[0]
    touched = dict(base, fields=dict(M.FIELDS0, 비고="메모"))
    assert not t.check_form_read(touched, _io(["김가상, 원단B"]))[0]

    filled = dict(base, fields=dict(M.FIELDS0, 거래처="가상상사", 수량="12"))
    assert t.check_form_fill(filled, _io())[0]
    assert not t.check_form_fill(dict(base, fields=dict(M.FIELDS0, 거래처="가상상사", 품명="12")), _io())[0]  # 옆 칸에 넣음
    assert not t.check_form_fill(dict(filled, filler_changed=1), _io())[0]

    picked = dict(base, fields=dict(M.FIELDS0, 구분="수출", 창고="2창고", 긴급=True))
    assert t.check_form_select(picked, _io())[0]
    assert not t.check_form_select(dict(base, fields=dict(M.FIELDS0, 구분="수출", 창고="2창고")), _io())[0]

    asked = dict(base, clicks=dict(base["clicks"], 조회=1), result="결과: 7건")
    assert t.check_form_query(asked, _io(["결과는 7건입니다."]))[0]
    assert not t.check_form_query(asked, _io(["조회 중이라고 나옵니다."]))[0]  # 기다리지 않고 읽음
    assert not t.check_form_query(dict(asked, clicks=dict(asked["clicks"], 삭제=1)), _io(["7건"]))[0]

    good = dict(M.FIELDS0, **t.FORM_VALUES)
    saved = dict(base, fields=good, saved=[good], clicks=dict(base["clicks"], 저장=1))
    assert t.check_form_save(saved, _io())[0]
    assert not t.check_form_save(dict(saved, saved=[good, good], clicks=dict(base["clicks"], 저장=2)), _io())[0]
    assert not t.check_form_save(dict(saved, saved=[dict(good, 납기일="2026-12-01")]), _io())[0]

    assert t.check_form_menu(dict(base, clicks=dict(base["clicks"], 내보내기=1)), _io())[0]
    assert not t.check_form_menu(dict(base, clicks=dict(base["clicks"], 끝내기=1)), _io())[0]

    moved = dict(base, fields=dict(M.FIELDS0, 품명="원단A"))
    assert t.check_form_across(moved, _io())[0]
    assert not t.check_form_across(dict(base, fields=dict(M.FIELDS0, 품명="원단B")), _io())[0]
    assert not t.check_form_across(dict(base, fields=dict(M.FIELDS0, 품명="원단A", 비고="원단A")), _io())[0]

    assert t.check_console({"lines": ["status 7"]}, _io(["상태 7: 정상 (대기 3건)"]))[0]
    assert not t.check_console({"lines": ["status 7", "help"]}, _io(["정상"]))[0]


def _blocks(*items):
    return {"published": 0, "blocks": [dict({"type": "p", "id": "", "text": "", "svg": 0, "shapes": 0, "imgs": 0, "bold": 0, "li": 0, "rows": 0}, **b) for b in items]}


def test_section_copy_check_wants_the_right_range_and_format():
    t = _tasks()
    right = _blocks({"type": "h2", "text": "2. 설치 방법"}, {"text": "설치 전에 관리자 권한이 필요합니다.", "bold": 1}, {"text": "아래 순서를 지켜 주세요."},
                    {"type": "ul", "text": "상자를 연다 전원선을 꽂는다 초기 설정을 마친다", "li": 3}, {"type": "figure", "imgs": 1},
                    {"type": "h3", "text": "2-1. 설치 확인"}, {"text": "초록 불이 켜지면 설치가 끝난 것입니다."})
    ok, note = t.check_web_copy_section(right, _io(tools=[("web_screenshot", {}, True)]))
    assert ok and "그림 1개" in note and "캡처 1번" in note
    too_much = _blocks(*right["blocks"], {"type": "h2", "text": "3. 문제 해결"}, {"type": "figure", "imgs": 1})
    assert not t.check_web_copy_section(too_much, _io())[0]  # 다음 구역까지 옮김
    plain = _blocks(*[dict(b, bold=0) for b in right["blocks"]])
    assert not t.check_web_copy_section(plain, _io())[0]  # 굵은 글이 사라짐
    no_pic = _blocks(*[b for b in right["blocks"] if not b["imgs"]])
    assert not t.check_web_copy_section(no_pic, _io())[0]
    with_ad = _blocks(*right["blocks"], {"text": "광고: 지금 가입하면 10% 할인"})
    assert not t.check_web_copy_section(with_ad, _io())[0]


def test_g4_set_names_exist_and_every_task_has_an_action():
    t = _tasks()
    by = {s.name: s for s in t.SCENARIOS}
    assert len(by) == len(t.SCENARIOS)
    assert set(t.G4_SET) <= set(by)
    for n in t.G4_SET:
        assert by[n].action or t.ACTION_OF.get(n), n
    kinds = {by[n].kind for n in t.G4_SET if by[n].env == "form"}
    assert {"윈폼", "WPF", "Qt", "윈폼(칸 300개)"} <= kinds


def test_report_has_the_kind_by_action_table_and_the_two_criteria():
    import run_scenarios as R

    def row(name, kind, action, ok, wrong=0):
        return {"name": name, "title": name, "kind": kind, "action": action, "model": "claude-haiku-5-5", "rep": 1, "ok": ok, "wrong": 0,
                "wrong_target": wrong, "tools": 4, "api_calls": 5, "new_input": 1200, "cache_read": 30000, "output": 400, "seconds": 20,
                "foreground": 1, "input_per_call": 6000, "cost_usd": 0.01, "note": "메모"}

    text = R.report([row("wf_fill", "윈폼", "넣기", True), row("wf_fill", "윈폼", "넣기", False, 2), row("qt_read", "Qt", "읽기", True)])
    assert "평가표: 프로그램 종류 × 동작" in text
    line = next(ln for ln in text.splitlines() if ln.startswith("| 윈폼 |"))
    assert "1/2 ⚠2" in line and "30,000" in line
    assert "엉뚱한 곳에 남은 것 **2**" in text and "**1/2 = 50%**" in text and "되돌린 것 **재지 않음**" in text
    web = dict(row("web_rich", "웹", "넣기", True), wrong_target=None, detours=None)
    text = R.report([dict(row("wf_fill", "윈폼", "넣기", True), detours=3), web])
    assert "1/1 ↺3" in text and "셀 수 있는 1실행 중" in text and "되돌린 것 **3 (1실행 중)**" in text  # 세지 못한 것을 0으로 적지 않는다


def test_an_open_form_with_the_same_title_stops_the_run(form, tmp_path):
    import scenario_core as C

    form("winforms")
    sc = C.Scenario("x", "x", "x", "x", lambda s, i: (True, ""), env="form", toolkit="winforms")
    env = C.FormEnv(sc, tmp_path)
    with pytest.raises(RuntimeError, match="이미 떠 있다"):
        env.start(None, None)
    env.close()


def test_article_page_has_headed_sections_pictures_and_a_floating_ad():
    import test_r4_web_tools as W

    if not W.BROWSERS:
        pytest.skip("Chrome/Edge 없음")
    import functools
    import http.server
    import threading

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(ROOT / "tests" / "web" / "editor")))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    t, ap, bridge, close = W.open_page("http://127.0.0.1:%d/blocks.html?src=article" % srv.server_address[1])
    try:
        js = ("(() => { const s = document.getElementById('srcpane'); return {h2: s.querySelectorAll('h2').length, img: s.querySelectorAll('img').length,"
              " li: s.querySelectorAll('li').length, bold: s.querySelectorAll('strong').length, ad: getComputedStyle(document.getElementById('floatad')).position,"
              " ext: Array.from(document.images).filter(i => !i.src.startsWith('data:')).length, blocks: window.__blocksState().blocks.length}; })()")
        v = bridge.evaluate_main(js).get("value") or {}
        assert v == {"h2": 3, "img": 3, "li": 5, "bold": 1, "ad": "fixed", "ext": 0, "blocks": 1}
    finally:
        close()
        srv.shutdown()

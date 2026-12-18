"""동작 목록 win_do(5차 G9): 여러 동작을 한 번에 하되, 위험 동작의 승인은 목록이 우회하지 못한다.

앞부분은 모의 폼(tests/mock_forms)을 띄워 실제 창에서 본다: 넣기·고르기·읽기, 멈춤, expect, 모양 오류, 목록 승인과 지문,
앞 단계가 바꾼 단추(카드에 없던 위험 동작), 물음 창, 비밀번호 칸. 판정은 프로그램이 남긴 상태 파일로 한다.
뒷부분은 창 없이 실행기(steps.run)와 실행층(ToolExecutor)을 가짜로 본다: 실제 입력으로 이어 하기, 진행 장부로 막기, 자동 모드.
독립 검토 반영(04b)은 단축키 모의 폼(단축 글자·표준 메뉴 단축키, tests/mock_forms/EwwMockKeyForm.cs)과 실제 장부 파일로 본다.
창은 이 시험이 띄운 것만 pid로 정리한다. 실제 키보드·마우스는 쓰지 않는다(실제 입력이 필요한 키는 needs_foreground에서 멈춘다).
"""
from __future__ import annotations

import ctypes
import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))

import mock_form as M  # noqa: E402

from easywinwork.automation import steps as ST  # noqa: E402
from easywinwork.automation.generic import GenericToolbox  # noqa: E402
from easywinwork.automation.safety import Approvals, StopSwitch  # noqa: E402

u32 = ctypes.windll.user32


@pytest.fixture
def form(tmp_path):
    procs = []

    def start(kind="winforms", trap=False):
        path = tmp_path / ("%s%s.json" % (kind, "multi" if trap else ""))  # multi: WPF 함정 폼에 메모 칸이 있는 모양
        p = subprocess.Popen(M.trap_command(kind, path) if trap else M.command(kind, path))
        procs.append(p)
        hwnd = 0
        for _ in range(200):
            hwnd = u32.FindWindowW(None, (M.TRAP_TITLES if trap else M.TITLES)[kind])
            if hwnd and path.exists():
                break
            time.sleep(0.1)
        assert hwnd and path.exists(), "모의 폼(%s)이 뜨지 않았다" % kind
        time.sleep(0.4)
        g = GenericToolbox()
        g.defer_when_user_active = False
        g.attach(hwnd)
        g.grant_until = time.time() + 600  # 클릭·입력 시작 승인은 받은 것으로
        return g, path

    yield start
    for p in procs:
        if p.poll() is None:
            subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)


KEY_TITLE = "단축키 폼 (가상)"


@pytest.fixture
def keys(tmp_path):
    """단축키 모의 폼: '삭제(&D)'·'조회(&R)'·'전송(F7)'·'저장' 둘·'제목 바꾸기' 단추, 메뉴 파일 > 조회(F5)·저장(F9)·행 삭제(Ctrl+E), 끝내기(&X)."""
    path = tmp_path / "keys.json"
    p = subprocess.Popen(M.keys_command(path))
    try:
        hwnd = 0
        for _ in range(200):
            hwnd = u32.FindWindowW(None, KEY_TITLE)
            if hwnd and path.exists():
                break
            time.sleep(0.1)
        assert hwnd and path.exists(), "단축키 모의 폼이 뜨지 않았다"
        time.sleep(0.4)
        g = GenericToolbox()
        g.defer_when_user_active = False
        g.attach(hwnd)
        g.grant_until = time.time() + 600
        yield g, path
    finally:
        if p.poll() is None:
            subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)


def clicks(path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))["clicks"]


def state(path, cond=lambda st: True, seconds=6.0):
    end, st = time.time() + seconds, None
    while time.time() < end:
        st = M.read_state(path)
        if st and cond(st):
            return st
        time.sleep(0.1)
    return st


def ok(res):
    assert res.get("ok"), res
    return res


def refused(res, code):
    assert res.get("ok") is False and res["error"]["code"] == code, res
    return res


# ------------------------------------------------------------------ 실제 창: 넣기·고르기·읽기
def test_three_types_a_select_and_a_read_in_one_call(form):
    g, path = form()
    r = ok(g.call("win_do", {"steps": [
        {"do": "type", "target": "거래처", "text": "한빛상사"},
        {"do": "type", "target": "품명", "text": "볼트"},
        {"do": "type", "target": "수량", "text": "12", "approval": "지어낸 토큰", "real": True},  # 항목 안의 승인·실제 입력은 버린다
        {"do": "select", "target": "구분", "item": "수출"},
        {"do": "read", "target": "담당자"}]}))
    assert r["done"] == r["total"] == 5 and [x["i"] for x in r["steps"]] == [1, 2, 3, 4, 5]
    assert all(x["ok"] and x.get("verified") is not False for x in r["steps"][:4]), r
    assert r["steps"][4]["value"] == "김가상"
    st = state(path, lambda s: s["fields"]["구분"] == "수출")
    assert {k: st["fields"][k] for k in ("거래처", "품명", "수량", "구분")} == {"거래처": "한빛상사", "품명": "볼트", "수량": "12", "구분": "수출"}
    assert M.wrong_targets(st, ("거래처", "품명", "수량", "구분")) == 0
    rows = ok(g.call("win_changes", {}))["changes"]
    assert [(x["tool"], x.get("label"), x.get("after")) for x in rows] == [
        ("win_type", "거래처", "한빛상사"), ("win_type", "품명", "볼트"), ("win_type", "수량", "12"), ("win_select", "구분", "수출")], rows


def test_stops_at_a_missing_target_and_does_not_run_the_rest(form):
    g, path = form()
    r = refused(g.call("win_do", {"steps": [
        {"do": "type", "target": "거래처", "text": "가상무역"},
        {"do": "type", "target": "없는 칸", "text": "x"},
        {"do": "type", "target": "품명", "text": "너트"}]}), "not_found")
    assert r["done"] == 1 and r["error"]["step"] == 2 and r["remaining_from"] == 2
    assert "3개 중 1개를 하고 2번째에서 멈췄습니다" in r["error"]["message"] and r["state"]["window"]
    assert [x["ok"] for x in r["steps"]] == [True, False]
    st = state(path, lambda s: s["fields"]["거래처"] == "가상무역")
    assert st["fields"]["거래처"] == "가상무역" and st["fields"]["품명"] == ""


def test_expect_checks_text_and_values_and_stops_on_mismatch(form):
    g, path = form()
    r = ok(g.call("win_do", {"steps": [
        {"do": "type", "target": "거래처", "text": "예시상사", "expect": {"target": "거래처", "value": "예시상사"}},
        {"do": "click", "target": "조회", "expect": {"text": "결과: 7건"}}]}))  # 3초 뒤에 나오는 글을 5초까지 기다린다
    assert r["steps"][0]["expect"]["got"] == "예시상사" and r["steps"][1]["expect"]["met"] is True
    r = refused(g.call("win_do", {"steps": [
        {"do": "type", "target": "품명", "text": "와셔", "expect": {"target": "품명", "contains": "볼트"}},
        {"do": "type", "target": "수량", "text": "3"}]}), "expect_failed")
    assert r["done"] == 1 and r["steps"][0]["ran"] is True and r["remaining_from"] == 2  # 넣기는 했다(다시 넣지 않게)
    st = state(path, lambda s: s["fields"]["품명"] == "와셔")
    assert st["fields"]["품명"] == "와셔" and st["fields"]["수량"] == ""


def test_shape_errors_do_nothing(form):
    g, path = form()
    before = M.read_state(path)
    cases = [
        ([{"do": "type", "target": "거래처", "text": "a"}, {"do": "paste_rich", "html": "<b>x</b>"}], "따로 부르세요"),
        ([{"do": "type", "target": "거래처", "text": "a"}, {"do": "file_dialog", "action": "cancel"}], "따로 부르세요"),
        ([{"do": "type", "target": "거래처", "text": "a"}, {"do": "click", "x": 10, "y": 10, "label": "저장"}], "따로 부르세요"),
        ([{"do": "type", "target": "거래처", "text": str(i)} for i in range(21)], "1~20"),
        ([], "1~20"),
        ([{"do": "type", "target": "거래처", "text": "a"}, {"do": "type", "target": "품명"}], "text"),
        ([{"do": "type", "target": "거래처", "text": "a"}, {"do": "click"}], "target 또는 control"),
        ([{"do": "type", "target": "거래처", "text": "a", "expect": {"target": "거래처"}}], "expect"),
        ([{"do": "type", "target": "거래처", "text": "a", "expect": {"text": "a", "value": "b"}}], "expect"),
        ([{"do": "type", "target": "거래처", "text": "a", "nope": 1}], "없는 인자"),
        ([{"do": "fly", "target": "거래처"}], "모르는 동작"),
    ]
    for steps, why in cases:
        r = refused(g.call("win_do", {"steps": steps}), "bad_args")
        assert why in r["error"]["message"] and "아무것도 하지 않았습니다" in r["error"]["message"], (steps, r)
    time.sleep(0.5)
    assert M.read_state(path)["fields"] == before["fields"]


# ------------------------------------------------------------------ 실제 창: 승인
def test_list_with_a_danger_button_needs_one_approval_bound_to_the_exact_list(form):
    g, path = form()
    steps = [{"do": "type", "target": "거래처", "text": "한빛상사"}, {"do": "type", "target": "수량", "text": "5"},
             {"do": "click", "target": "저장"}]
    r = refused(g.call("win_do", {"steps": steps}), "needs_approval")
    e = r["error"]
    assert e["action"].startswith("win_do:동작 3개 실행(위험 1개 — '저장' 누르기)#") and len(e["action"].split("#")[-1]) == 8
    assert e["detail"] == ["1. 넣기: '거래처' ← \"한빛상사\"", "2. 넣기: '수량' ← \"5\"", "3. 누르기: '저장' ⚠"], e
    assert e["actions"] == ["win_click:'저장' 클릭"] and e["danger_steps"] == [3] and e["total"] == 3
    time.sleep(0.4)
    assert M.read_state(path)["fields"]["거래처"] == "" and M.read_state(path)["clicks"]["저장"] == 0  # 아무것도 하지 않았다
    tok = g.approvals.issue(e["action"])
    changed = [dict(steps[0], text="다른상사")] + steps[1:]
    again = refused(g.call("win_do", {"steps": changed, "approval": tok}), "needs_approval")  # 값을 바꾼 목록엔 듣지 않는다
    assert again["error"]["action"] != e["action"]
    r = ok(g.call("win_do", {"steps": steps, "approval": tok}))
    assert r["done"] == 3
    st = state(path, lambda s: s["clicks"]["저장"] == 1)
    assert st["saved"] and st["saved"][0]["거래처"] == "한빛상사" and st["saved"][0]["수량"] == "5"
    refused(g.call("win_do", {"steps": steps, "approval": tok}), "needs_approval")  # 토큰은 한 번만


def test_single_click_approval_is_unchanged_and_no_danger_list_needs_none(form):
    g, path = form()
    r = refused(g.call("win_click", {"target": "저장"}), "needs_approval")
    assert r["error"]["action"] == "win_click:'저장' 클릭"
    ok(g.call("win_do", {"steps": [{"do": "type", "target": "거래처", "text": "가"}, {"do": "click", "target": "조회"}]}))
    assert state(path, lambda s: s["clicks"]["조회"] == 1)["clicks"]["저장"] == 0


def test_session_approval_comes_first_then_the_list(form):
    g, path = form()
    g.grant_until = 0
    steps = [{"do": "type", "target": "거래처", "text": "가"}, {"do": "click", "target": "삭제"}]
    r = refused(g.call("win_do", {"steps": steps}), "needs_approval")
    assert r["error"]["action"].startswith("win_session:")
    r = refused(g.call("win_do", {"steps": steps, "approval": g.approvals.issue(r["error"]["action"])}), "needs_approval")
    assert r["error"]["action"].startswith("win_do:") and "'삭제' 누르기" in r["error"]["action"]
    ok(g.call("win_do", {"steps": steps, "approval": g.approvals.issue(r["error"]["action"])}))
    assert state(path, lambda s: s["clicks"]["삭제"] == 1)["clicks"]["삭제"] == 1


def test_a_button_renamed_by_an_earlier_step_is_not_pressed_with_the_list_approval(form):
    """미리 볼 때 '저장'은 띄어 쓴 '저 장' 단추였다. 앞 단계('바꾸기')가 '편집'을 '저장'으로 바꾸면 실행 때의 '저장'은 다른 단추다:
    카드에 보인 대상이 아니므로 내부 토큰을 만들지 않고 그 단계에서 멈춘다."""
    g, path = form("winforms", trap=True)
    steps = [{"do": "click", "target": "바꾸기"}, {"do": "click", "target": "저장"}]
    r = refused(g.call("win_do", {"steps": steps}), "needs_approval")
    assert r["error"]["detail"][1].endswith("⚠") and "저 장" in r["error"]["detail"][1]
    r = refused(g.call("win_do", {"steps": steps, "approval": g.approvals.issue(r["error"]["action"])}), "step_needs_approval")
    assert r["done"] == 1 and r["error"]["step"] == 2 and r["remaining_from"] == 2 and "낱개 도구" in r["error"]["message"]
    assert r["error"]["step_action"] == "win_click:'저장' 클릭"
    time.sleep(0.6)
    assert M.read_state(path)["clicks"] == {"바꾸기": 1}  # 바뀐 단추도, 띄어 쓴 '저 장'도 눌리지 않았다
    # 이름은 안전한데 실제 단추가 위험한 것(번호로 정함)은 카드에 실제 이름과 함께 ⚠로 보인다
    n = next(x["n"] for x in ok(g.call("win_find", {"query": "저 장"}))["items"] if x.get("name") == "저 장")
    r = refused(g.call("win_do", {"steps": [{"do": "click", "control": n, "label": "확인"}]}), "needs_approval")
    assert r["error"]["detail"] == ["1. 누르기: '확인(실제 단추: 저 장)' ⚠"], r


def test_popup_raised_by_a_step_stops_the_next_one(form):
    g, path = form("wpf", trap=True)
    before = M.read_state(path)["values"]["메모"]
    r = refused(g.call("win_do", {"steps": [{"do": "click", "target": "물음 띄우기"}, {"do": "type", "target": "메모", "text": " 몰래"},
                                            {"do": "click", "target": "물음 띄우기"}]}), "popup_open")
    assert r["done"] == 1 and r["error"]["step"] == 2 and r["error"]["popup"]["buttons"], r
    time.sleep(0.5)
    st = M.read_state(path)
    assert st["values"]["메모"] == before and st["clicks"] == {"물음 띄우기": 1}


def test_password_step_is_refused_before_anything_and_its_text_never_reaches_the_card(form):
    """검토 7: 비밀번호 칸에 넣는 단계는 미리 볼 때 거절한다. 목록에 ⚠가 있어도 카드(승인 글)를 만들지 않으니 그 글이 보이지 않는다."""
    g, path = form("winforms", trap=True)
    before = M.read_state(path)["values"]
    for tail in ([], [{"do": "click", "target": "저 장"}]):
        r = refused(g.call("win_do", {"steps": [{"do": "type", "target": "거래처코드", "text": "B200"},
                                                {"do": "type", "target": "암호", "text": "비밀1234"},
                                                {"do": "type", "target": "메모", "text": "끝"}] + tail}), "secret")
        assert r["error"]["step"] == 2 and not r.get("done") and "비밀1234" not in json.dumps(r, ensure_ascii=False), r
    time.sleep(0.5)
    st = M.read_state(path)
    assert st["values"] == before and st["values"]["암호 길이"] == "0" and st["clicks"] == {}  # 아무것도 하지 않았다


# ------------------------------------------------------------------ 독립 검토 반영(04b): 실제 창
def test_card_lines_show_double_right_append_newline_and_hidden_characters(form):
    """검토 8: 결과를 바꾸는 인자와 보이지 않는 글자가 카드 줄에 보인다(값은 잘라도 전체 글자 수를 붙임)."""
    g, path = form()
    long = "가" * 70
    r = refused(g.call("win_do", {"steps": [
        {"do": "type", "target": "거래처", "text": "10\u202e0", "replace": False},
        {"do": "type", "target": "품명", "text": long},
        {"do": "click", "target": "조회", "button": "right"},
        {"do": "click", "target": "저장", "double": True}]}), "needs_approval")
    d = r["error"]["detail"]
    assert d[0] == "1. 넣기: '거래처' ← \"10⟨U+202E⟩0\" (뒤에 이어 넣기)", d
    assert d[1].endswith("… (모두 70자)\"") and d[2] == "3. 누르기: '조회' (오른쪽 단추)" and d[3] == "4. 누르기: '저장' (두 번 누르기) ⚠", d


def _fake_real(g, monkeypatch):
    """실제 입력이 켜진 것처럼 두되 실제 키는 보내지 않는다(보낸 조합은 목록에 쌓는다)."""
    import contextlib

    from easywinwork.automation import win32 as _w
    chords = []
    g.allow_real = True
    monkeypatch.setattr(g, "_real_input", lambda: contextlib.nullcontext())
    monkeypatch.setattr(g, "_refuse_secret_focus", lambda: None)
    monkeypatch.setattr(_w, "chord", lambda *keys: chords.append(keys))
    monkeypatch.setattr(_w, "hands_down", lambda: None)
    return chords


def test_alt_letter_asks_only_when_its_button_is_dangerous(keys, monkeypatch):
    """검토 13: Alt+글자는 그 단축 글자의 단추가 위험한 이름일 때만 묻는다. 승인하면 실제 입력 단계로 넘어간다(이 시험은 실제 입력을 끔)."""
    g, path = keys
    # 실제 입력이 필요한 조합키는 설정이 꺼져 있으면 승인을 묻기 전에 거절한다(6차 17번 재확인: 실행층이 먼저 실제 입력을 켠 뒤 카드 한 장)
    refused(g.call("win_key", {"key": "alt+d"}), "needs_foreground")
    refused(g.call("win_key", {"key": "alt+r"}), "needs_foreground")
    chords = _fake_real(g, monkeypatch)  # 실제 키는 보내지 않는다
    r = refused(g.call("win_key", {"key": "alt+d"}), "needs_approval")
    assert r["error"]["action"] == "win_key:ALT+D '삭제(D)' 누르기", r
    r = ok(g.call("win_key", {"key": "alt+d", "approval": g.approvals.issue(r["error"]["action"])}))
    assert r["real"] is True and len(chords) == 1  # 승인하면 실제 입력 단계로 넘어간다
    ok(g.call("win_key", {"key": "alt+r"}))  # '조회(&R)': 묻지 않음
    assert len(chords) == 2
    # 글 칸이 아닌 곳에 보낸 글자·Ctrl+글자도 단추를 누를 수 있다
    assert refused(g.call("win_key", {"key": "ctrl+d"}), "needs_approval")["error"]["action"] == "win_key:CTRL+D '삭제(D)' 누르기"
    assert refused(g.call("win_key", {"key": "d"}), "needs_approval")["error"]["action"] == "win_key:D '삭제(D)' 누르기"
    ok(g.call("win_key", {"key": "q"}))
    time.sleep(0.4)
    assert "삭제" not in clicks(path)


def test_alt_letter_list_step_is_marked_by_the_same_rule(keys):
    g, path = keys
    r = refused(g.call("win_do", {"steps": [{"do": "key", "key": "alt+r"}, {"do": "key", "key": "alt+d"}]}), "needs_approval")
    assert r["error"]["detail"] == ["1. 키: alt+r", "2. 키: alt+d ('삭제(D)' 누르기) ⚠"], r
    assert r["error"]["actions"] == ["win_key:ALT+D '삭제(D)' 누르기"]


def test_function_key_and_combo_named_in_the_menu_ask_with_the_menu_name(keys, monkeypatch):
    """표준 메뉴의 단축키 글(저장\tF9, 행 삭제\tCtrl+E)이나 단추 글('전송(F7)')에 묶인 키는 그 이름으로 묻는다. 승인하면 누른다."""
    g, path = keys
    refused(g.call("win_key", {"key": "ctrl+e"}), "needs_foreground")  # 조합키는 실제 입력이 꺼져 있으면 승인을 묻기 전에 거절(실행층이 켠 뒤 묻는다)
    chords = _fake_real(g, monkeypatch)  # 실제 키는 보내지 않는다
    for key, action in (("f9", "win_key:F9 '저장(S)' 메뉴"), ("ctrl+e", "win_key:CTRL+E '행 삭제' 메뉴"), ("f7", "win_key:F7 '전송(F7)' 누르기")):
        assert refused(g.call("win_key", {"key": key}), "needs_approval")["error"]["action"] == action, key
    assert not chords
    time.sleep(0.4)
    assert clicks(path) == {}
    ok(g.call("win_key", {"key": "f9", "approval": g.approvals.issue("win_key:F9 '저장(S)' 메뉴")}))
    assert state(path, lambda s: s["clicks"].get("메뉴 저장") == 1)["clicks"]["메뉴 저장"] == 1
    r = refused(g.call("win_do", {"steps": [{"do": "key", "key": "f9"}]}), "needs_approval")
    assert r["error"]["detail"] == ["1. 키: f9 ('저장(S)' 메뉴) ⚠"]


def test_keys_with_nothing_dangerous_on_screen_are_not_asked(keys):
    g, path = keys
    for key in ("f5", "f2", "f12"):  # F5는 '조회' 메뉴(위험 아님), 나머지는 화면에 묶인 것이 없다
        ok(g.call("win_key", {"key": key}))
    r = g.call("win_key", {"key": "ctrl+b"})  # 묶인 위험 동작이 없어 승인은 묻지 않는다. 창 메시지로는 보내지 않아(6차 17번) 실제 입력이 필요하다고 거절
    assert r["error"]["code"] == "needs_foreground", r
    assert state(path, lambda s: s["clicks"].get("메뉴 조회") == 1)["clicks"] == {"메뉴 조회": 1}
    ok(g.call("win_do", {"steps": [{"do": "key", "key": "f5"}, {"do": "key", "key": "f2"}]}))


def test_targetless_key_step_needs_the_same_window_as_the_preview(keys):
    """검토 1: 대상 없는 ⚠ 단계(F9)는 미리 볼 때와 같은 창(제목)일 때만 목록 승인으로 누른다. 앞 단계가 창을 바꾸면 그 단계에서 멈춘다."""
    g, path = keys
    steps = [{"do": "click", "target": "제목 바꾸기"}, {"do": "key", "key": "f9"}]
    r = refused(g.call("win_do", {"steps": steps}), "needs_approval")
    r = refused(g.call("win_do", {"steps": steps, "approval": g.approvals.issue(r["error"]["action"])}), "step_needs_approval")
    assert r["done"] == 1 and r["error"]["step"] == 2 and r["error"]["step_action"] == "win_key:F9 '저장(S)' 메뉴", r
    time.sleep(0.4)
    assert clicks(path) == {"제목 바꾸기": 1}
    # 창이 그대로면 그 단계를 내부 토큰으로 누른다
    steps = [{"do": "click", "target": "조회(R)"}, {"do": "key", "key": "f9"}]
    r = refused(g.call("win_do", {"steps": steps}), "needs_approval")
    ok(g.call("win_do", {"steps": steps, "approval": g.approvals.issue(r["error"]["action"])}))
    assert state(path, lambda s: s["clicks"].get("메뉴 저장") == 1)["clicks"]["메뉴 저장"] == 1


def test_space_presses_only_the_button_seen_in_the_preview(keys):
    """검토 11: 글이 같은 '저장' 단추 둘. 미리 볼 때 Space가 누를 단추(직전에 누른 저장1)와 실행 때의 단추(앞 단계가 누른 저장2)가 다르면
    승인 글이 같아도 누르지 않는다."""
    g, path = keys
    found = [x for x in ok(g.call("win_find", {"query": "저장"}))["items"] if x.get("name") == "저장" and x.get("kind") == "button"]
    assert len(found) == 2, found
    n1, n2 = (x["n"] for x in sorted(found, key=lambda x: x["pos"][0]))
    ok(g.call("win_click", {"control": n1, "approval": g.approvals.issue("win_click:'저장' 클릭")}))
    steps = [{"do": "click", "control": n2}, {"do": "key", "key": "space"}]
    r = refused(g.call("win_do", {"steps": steps}), "needs_approval")
    assert r["error"]["detail"][1] == "2. 키: space ('저장' 누르기) ⚠", r
    r = refused(g.call("win_do", {"steps": steps, "approval": g.approvals.issue(r["error"]["action"])}), "step_needs_approval")
    assert r["error"]["step"] == 2 and r["done"] == 1
    time.sleep(0.4)
    assert clicks(path) == {"저장1": 1, "저장2": 1}  # Space로 저장2를 또 누르지 않았다


# ------------------------------------------------------------------ 실행기만: 가짜 도구 상자
class FakeTB:
    """steps.run이 부르는 훅만 흉내 낸다. 'key'는 real 없이 부르면 실제 입력이 필요하다고 답한다. '저장'·'삭제'는 승인 검사를 한다."""
    STEP_PREFIX = "win_do"
    STEP_TABLE = {"type": "win_type", "click": "win_click", "key": "win_key"}
    STEP_NEED = {"type": [("text",)], "click": [("target",)], "key": [("key",)]}
    STEP_FORBID: dict = {}
    STEP_ALONE: set = set()
    STEP_KNOWN = {"win_type", "win_click", "win_key"}
    STEP_LOCATORS = ("target",)
    STEP_REAL = {"win_type", "win_click", "win_key"}

    def __init__(self):
        self.approvals, self.stop = Approvals(), StopSwitch()
        self._steps = self._steps_resume = None
        self.calls, self.window, self.renamed = [], 1, {}
        self.suffix, self.extra = "", {}  # 미리 보기 줄 끝(화면이 바뀐 것처럼), 결과에 붙일 것(단계 이름 → dict)

    def _step_allowed(self, tool):
        return {"text", "target", "key"}

    def _step_preview(self, p, before=()):
        t = str(p.args.get("target") or "")
        p.asked, p.need_item, p.key = t, bool(t), t or None
        if p.do == "click" and t in ("저장", "삭제"):
            p.actions, p.short = ["win_click:'%s' 클릭" % t], "'%s' 누르기" % t
        p.line = "%s %s%s" % (p.do, t or p.args.get("text") or p.args.get("key"), self.suffix)

    def _step_session(self, approval):
        return None

    def _step_card_head(self):
        return []

    def _step_check(self, p, later, prev):
        return None

    def _step_call(self, tool, args):
        self.calls.append((tool, dict(args)))
        if tool == "win_key" and not args.get("real"):
            return {"ok": False, "error": {"code": "needs_foreground", "message": "실제 입력이 필요합니다.", "retry_real": True}}
        if tool == "win_click":
            real = self.renamed.get(args["target"], args["target"])
            if real in ("저장", "삭제"):
                act = "win_click:'%s' 클릭" % real
                if not (self._steps is not None and self._steps.grant(self, act)):
                    return {"ok": False, "error": {"code": "needs_approval", "message": "승인 필요", "action": act}}
        return {"ok": True, "verified": True, **self.extra.get(args.get("target") or args.get("text") or "", {})}

    def _step_done(self, p, res):
        pass

    def _step_same(self, p):
        return True

    def _step_state(self):
        return {"window": "가짜"}

    def _step_window(self):
        return self.window


def test_real_input_resume_continues_from_the_stop_without_typing_again():
    tb = FakeTB()
    steps = [{"do": "type", "text": "가"}, {"do": "key", "key": "ctrl+shift+left"}, {"do": "type", "text": "나"}]
    r = ST.run(tb, steps)
    assert r["error"]["code"] == "needs_foreground" and r["error"]["retry_real"] and r["error"]["step"] == 2 and r["done"] == 1
    assert [c[0] for c in tb.calls] == ["win_type", "win_key"]
    r = ST.run(tb, steps, real=True)  # 실행층이 같은 인자 + real=true로 다시 부른다
    assert r["ok"] and r["done"] == 3 and [x["i"] for x in r["steps"]] == [1, 2, 3]
    # 1번은 다시 하지 않고, 실제 입력은 멈춘 단계에만(뒤 단계는 평소 통로로)
    assert [(c[0], c[1].get("real")) for c in tb.calls[2:]] == [("win_key", True), ("win_type", None)]
    assert tb._steps_resume is None


def test_no_resume_after_60_seconds_or_for_another_list(monkeypatch):
    tb = FakeTB()
    steps = [{"do": "type", "text": "가"}, {"do": "key", "key": "ctrl+shift+left"}]
    ST.run(tb, steps)
    tb._steps_resume["until"] = time.time() - 1  # 60초가 지났다
    ST.run(tb, steps, real=True)
    assert [c[0] for c in tb.calls] == ["win_type", "win_key", "win_type", "win_key"]  # 처음부터 새로
    tb.calls.clear()
    ST.run(tb, steps)
    ST.run(tb, [{"do": "type", "text": "다"}, {"do": "key", "key": "ctrl+shift+left"}], real=True)  # 다른 목록
    assert [c[1].get("text") for c in tb.calls if c[0] == "win_type"] == ["가", "다"]
    tb.calls.clear()
    ST.run(tb, steps)
    tb.window = 2  # 다른 창
    ST.run(tb, steps, real=True)
    assert [c[0] for c in tb.calls].count("win_type") == 2


def test_resume_of_an_approved_list_keeps_the_card_rules():
    tb = FakeTB()
    steps = [{"do": "key", "key": "ctrl+shift+left"}, {"do": "click", "target": "저장"}, {"do": "click", "target": "삭제"}]
    r = ST.run(tb, steps)
    tok = tb.approvals.issue(r["error"]["action"])
    r = ST.run(tb, steps, approval=tok)
    assert r["error"]["code"] == "needs_foreground"
    tb.renamed = {"삭제": "삭제"}
    r = ST.run(tb, steps, real=True)  # 목록 승인을 다시 묻지 않고 ⚠ 단계는 내부 토큰으로
    assert r["ok"] and r["done"] == 3, r


def test_held_step_from_the_ledger_and_an_unlisted_danger_step_stop_there():
    tb = FakeTB()
    steps = [{"do": "type", "text": "가"}, {"do": "click", "target": "저장"}, {"do": "click", "target": "다음"}]
    r = ST.run(tb, steps)
    tok = tb.approvals.issue(r["error"]["action"])
    r = ST.run(tb, steps, approval=tok, hold=[2])  # 장부에 이미 넣은 건: 목록 승인으로 누르지 않는다
    assert r["error"]["code"] == "step_needs_approval" and r["error"]["step"] == 2 and "장부" in r["error"]["message"]
    assert r["done"] == 1 and r["remaining_from"] == 2
    r = ST.run(tb, steps)
    tb.renamed = {"다음": "삭제"}  # 카드에 없던 위험 동작이 실행 때 나왔다
    r = ST.run(tb, steps, approval=tb.approvals.issue(r["error"]["action"]))
    assert r["error"]["code"] == "step_needs_approval" and r["error"]["step"] == 3 and r["done"] == 2
    tb.renamed = {}
    r = ST.run(tb, [{"do": "click", "target": "다음"}])
    tb.renamed = {"다음": "저장"}
    r2 = ST.run(tb, [{"do": "click", "target": "다음"}])  # 위험 단계가 없는 목록은 내부 토큰을 만들 일이 없다
    assert r["ok"] and r2["error"]["code"] == "step_needs_approval"


def test_list_time_limit_and_stop_switch(monkeypatch):
    tb = FakeTB()
    monkeypatch.setattr(ST, "LIST_LIMIT", -1)
    r = ST.run(tb, [{"do": "type", "text": "가"}])
    assert r["error"]["code"] == "list_timeout" and not tb.calls
    monkeypatch.setattr(ST, "LIST_LIMIT", 120)
    tb.stop.event.set()
    r = ST.run(tb, [{"do": "type", "text": "가"}])
    assert r["error"]["code"] == "stopped" and not tb.calls


def test_step_that_may_not_have_happened_stops_the_list():
    """검토 3: 눌렸는지·끝났는지 모르는 단계(uncertain·busy) 뒤에는 가지 않는다. 그 단계는 '했을 수 있음'(ran), 남은 것은 다음부터."""
    for flag in ("uncertain", "busy"):
        tb = FakeTB()
        tb.extra = {"조회": {flag: True}}
        r = ST.run(tb, [{"do": "type", "text": "가"}, {"do": "click", "target": "조회"}, {"do": "click", "target": "다음"}])
        assert r["error"]["code"] == "uncertain" and r["error"]["step"] == 2 and r["done"] == 2 and r["remaining_from"] == 3, r
        assert r["steps"][1]["ran"] is True and "다시 보내지 말고" in r["error"]["message"]
        assert [c[1].get("target") for c in tb.calls] == [None, "조회"]


def test_list_approval_is_bound_to_the_preview_too():
    """검토 6: 승인 글의 지문에 미리 보기 결과(단계 줄·위험 동작 글 전부)가 들어간다. 카드가 떠 있는 동안 미리 보기가 달라지면 다시 묻는다.
    위험 동작이 다섯을 넘어도 카드 줄에는 모두 보인다."""
    tb = FakeTB()
    steps = [{"do": "type", "text": "가"}, {"do": "click", "target": "저장"}]
    r = ST.run(tb, steps)
    tok = tb.approvals.issue(r["error"]["action"])
    tb.suffix = " (바뀜)"
    r2 = ST.run(tb, steps, approval=tok)
    assert r2["error"]["code"] == "needs_approval" and r2["error"]["action"] != r["error"]["action"] and not tb.calls
    many = [{"do": "click", "target": "저장" if i % 2 else "삭제"} for i in range(7)]
    r = ST.run(tb, many)
    assert "외 2개" in r["error"]["action"] and sum(ln.endswith("⚠") for ln in r["error"]["detail"]) == 7


def test_fingerprint_is_for_the_whole_normalized_list():
    a = [{"do": "type", "target": "거래처", "text": "가"}]
    assert ST.fingerprint(a) == ST.fingerprint([{"text": "가", "target": "거래처", "do": "type"}])
    assert ST.fingerprint(a) != ST.fingerprint([{"do": "type", "target": "거래처", "text": "나"}])


# ------------------------------------------------------------------ 실행층: 카드·자동 모드·장부·실제 입력
class _ListClient:
    """win_do를 흉내 낸다: 토큰이 없으면 목록 승인을 요구하고, 있으면 실행한 척한다."""

    def __init__(self, actions, after=None):
        self.actions, self.after, self.calls, self.requests = actions, after, [], []

    def call_tool(self, name, **a):
        self.calls.append((name, a))
        if a.get("real"):
            return {"ok": True, "done": 3, "total": 3, "steps": [{"i": i, "ok": True} for i in (1, 2, 3)]}
        if a.get("approval"):
            return self.after or {"ok": True, "done": 3, "total": 3, "steps": [{"i": i, "ok": True} for i in (1, 2, 3)]}
        act = "win_do:동작 3개 실행(위험 %d개 — %s)#abcd1234" % (len(self.actions), ", ".join("'%s' 누르기" % x for x in self.actions[:5]))
        return {"ok": False, "error": {"code": "needs_approval", "message": "목록 승인", "action": act, "total": 3,
                                       "detail": ["1. 넣기: '거래처' ← \"가\"", "2. 누르기: '%s' ⚠" % self.actions[0]],
                                       "actions": ["win_click:'%s' 클릭" % x for x in self.actions],
                                       "danger_steps": list(range(2, 2 + len(self.actions)))}}

    def request(self, method, **p):
        self.requests.append((method, p))
        return {"token": "tok"} if method == "issue_approval" else {}


class _IO:
    def __init__(self):
        self.cards, self.events = [], []

    def event(self, ev):
        self.events.append(ev)

    def ask(self, q, options):
        return options[0] if options else ""

    def approve(self, title, lines, reject="action", changes=None):
        self.cards.append({"title": title, "lines": lines})
        return True, ""


def _exec(client, level="normal", quick=None, tmp_path=None):
    from easywinwork.agent import toolexec as TE
    from easywinwork.agent.session import AgentSession

    if tmp_path is not None:
        TE.QUICK_LOG = tmp_path / "quick.jsonl"
    t = TE.Target("거래 입력 — mock", client, "일반 모드 창", generic=True, access="write", program="mock")
    io = _IO()
    ex = TE.ToolExecutor([t], io, catalogs=AgentSession.catalogs())
    ex.approval_level, ex.quick = level, quick
    ex.augment_request("거래처를 넣고 저장해 줘")
    return ex, io


STEPS = {"program": "거래 입력 — mock", "steps": [{"do": "type", "target": "거래처", "text": "가"}, {"do": "click", "target": "저장"}],
         "hold": [1, 2]}


def test_executor_card_shows_every_step_and_ai_cannot_set_hold():
    c = _ListClient(["저장"])
    ex, io = _exec(c)
    out = ex.run("win_do", dict(STEPS))
    assert not out.is_error, out.text
    card = io.cards[0]
    assert card["title"] == "동작 3개를 한 번에 실행할까요?"
    assert "1. 넣기: '거래처' ← \"가\"" in card["lines"] and "2. 누르기: '저장' ⚠" in card["lines"]
    assert all("hold" not in a for _, a in c.calls) and c.calls[-1][1]["approval"] == "tok"  # AI가 준 hold는 버린다


def test_auto_mode_asks_when_any_danger_step_must_always_be_asked(tmp_path):
    asked = []

    def quick(system, prompt, timeout):
        asked.append(prompt)
        return json.dumps({"severity": "low", "requested": True, "reason": "요청한 저장"}, ensure_ascii=False)

    six = ["저장", "확정", "승인", "수정", "삭제", "전송"]  # 여섯째('전송')는 목록 승인 글(앞 다섯)에 없다
    ex, io = _exec(_ListClient(six), level="auto", quick=quick, tmp_path=tmp_path)
    ex.external_seen = True  # 바깥 내용을 읽은 뒤의 전송은 자동 모드에서도 늘 묻는다
    ex.run("win_do", dict(STEPS))
    assert len(io.cards) == 1 and not asked and any("외부 내용" in ln for ln in io.cards[0]["lines"]), io.cards
    ex2, io2 = _exec(_ListClient(["저장", "확정"]), level="auto", quick=quick, tmp_path=tmp_path)
    out = ex2.run("win_do", dict(STEPS))
    assert not out.is_error and not io2.cards and len(asked) == 1  # 예외가 없으면 판단 AI가 본다
    assert "win_click:'저장' 클릭" in asked[0] and "win_click:'확정' 클릭" in asked[0] and "위험 동작 2개" in asked[0]


LEDGER = "거래 입력 — mock · 저장"  # 일괄 승인과 같은 장부 이름: "창 이름 · 버튼"


def _ledger_exec(tmp_path, client, rows, keys=("거래처",), mark=()):
    """실제 작업 폴더·행 목록 파일·장부(work_ledger open)를 갖춘 실행층. mark: [(장부 순번, 상태)]."""
    from easywinwork.agent import attach_store as S

    ex, io = _exec(client)
    ex.store = S.AttachmentStore(tmp_path / "work")
    (ex.store.root / "out").mkdir(parents=True, exist_ok=True)
    (ex.store.root / "out" / "rows.json").write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    opened = json.loads(ex.run("work_ledger", {"action": "open", "file": "out/rows.json", "name": LEDGER, "keys": list(keys)}).text)
    assert opened["ok"], opened
    for row, st in mark:
        assert json.loads(ex.run("work_ledger", {"action": "mark", "name": LEDGER, "row": row, "state": st}).text)["ok"]
    return ex, io


def _states(ex) -> list[str]:
    return [e.state for e in ex._ledgers().get(LEDGER).entries]


ROWS = [{"거래처": "가", "수량": 3}, {"거래처": "나", "수량": 5}]


def test_ledger_entered_entry_stops_the_list_at_that_step(tmp_path):
    """검토 2: 목록에서 '저장' 앞에 넣은 값(거래처 '가')으로 장부 건을 알아본다. 이미 넣은 건이면 그 단계는 목록 승인으로 누르지 않는다."""
    c = _ListClient(["저장"], after={"ok": False, "error": {"code": "step_needs_approval", "message": "멈춤", "step": 2},
                                    "done": 1, "total": 2, "steps": [{"i": 1, "ok": True}, {"i": 2, "ok": False, "code": "step_needs_approval"}]})
    ex, io = _ledger_exec(tmp_path, c, ROWS, mark=[(0, "entered")])
    out = ex.run("win_do", dict(STEPS))
    assert out.is_error and "step_needs_approval" in out.text
    assert c.calls[-1][1]["hold"] == [2] and any("2번째: 장부에 이미 넣은" in ln and "«가»" in ln for ln in io.cards[0]["lines"])
    assert _states(ex) == ["entered", "waiting"]  # 막은 건은 그대로


def test_ledger_entry_is_found_by_its_key_even_without_the_row_file(tmp_path):
    """행 목록 파일이 지워졌거나 바뀌어도, 열쇠 칸 지문을 넣은 값의 짝으로 맞춰 건을 알아본다."""
    c = _ListClient(["저장"])
    ex, io = _ledger_exec(tmp_path, c, ROWS, mark=[(0, "entered")])
    (ex.store.root / "out" / "rows.json").unlink()
    ex.run("win_do", dict(STEPS))
    assert c.calls[-1][1]["hold"] == [2]


def test_ledger_new_entry_is_marked_doing_then_entered(tmp_path):
    seen = []

    class C(_ListClient):
        def call_tool(self, name, **a):
            if a.get("approval"):
                seen.append(_states(ex))  # 워커를 부르는 순간: '넣는 중'
            return super().call_tool(name, **a)

    c = C(["저장"])
    ex, io = _ledger_exec(tmp_path, c, ROWS)
    out = ex.run("win_do", dict(STEPS, steps=[{"do": "type", "target": "거래처", "text": " 가 "}, {"do": "click", "target": "저장"}]))  # 공백은 지문 규칙으로
    assert not out.is_error, out.text
    assert "hold" not in c.calls[-1][1] and seen == [["doing", "waiting"]]
    assert _states(ex) == ["entered", "waiting"]


def test_ledger_values_matching_two_entries_hold_nothing(tmp_path):
    """열쇠 칸(거래처)이 같은 건이 둘이면 어느 건인지 모르므로 장부로 막지도 적지도 않는다(정확히 한 건일 때만)."""
    rows = [{"거래처": "가", "수량": 3}, {"거래처": "가", "수량": 5}]
    c = _ListClient(["저장"])
    ex, io = _ledger_exec(tmp_path, c, rows, mark=[(0, "entered")])
    out = ex.run("win_do", dict(STEPS))
    assert not out.is_error, out.text
    assert "hold" not in c.calls[-1][1] and not any("장부" in ln for ln in io.cards[0]["lines"])
    assert _states(ex) == ["entered", "waiting"]


def test_ledger_is_written_with_the_result_of_the_real_input_resume(tmp_path):
    """검토 5: 승인받은 목록이 실제 입력 때문에 멈추면, 실행층이 이어 한 결과로 장부를 적는다(멈춘 결과로 '모름'이 되지 않게)."""
    after = {"ok": False, "error": {"code": "needs_foreground", "message": "실제 입력", "retry_real": True, "step": 2}, "done": 1, "total": 3,
             "steps": [{"i": 1, "ok": True}, {"i": 2, "ok": False, "code": "needs_foreground"}]}
    c = _ListClient(["저장"], after=after)
    ex, io = _ledger_exec(tmp_path, c, ROWS)
    out = ex.run("win_do", dict(STEPS))
    assert not out.is_error, out.text
    assert [("real" in a) for _, a in c.calls] == [False, False, True]
    assert _states(ex) == ["entered", "waiting"]


def test_approved_list_that_needs_real_input_is_resumed_by_the_executor():
    after = {"ok": False, "error": {"code": "needs_foreground", "message": "실제 입력", "retry_real": True, "step": 2}, "done": 1, "total": 3}
    c = _ListClient(["저장"], after=after)
    ex, io = _exec(c)
    out = ex.run("win_do", dict(STEPS))
    assert not out.is_error, out.text
    assert [("real" in a, "approval" in a) for _, a in c.calls] == [(False, False), (False, True), (True, False)]
    assert ("set_allow_foreground", {"allow": True, "once": True}) in c.requests  # 사용자 설정과 구별되는 한 번 허용


def test_howto_hint_points_at_the_right_generic_rule():
    from easywinwork.agent import prompt as P
    from easywinwork.agent import toolexec as TE

    src = Path(TE.__file__).read_text(encoding="utf-8")
    n = src.split("일반 모드 지시 ")[1].split("번")[0]
    rule = next(ln for ln in P.GENERIC.splitlines() if ln.startswith(n + ". "))
    assert "작업 메모" in rule and "save_rule" in P.GENERIC.split(n + ". ")[1].split("\n" + str(int(n) + 1) + ". ")[0]


def test_step_tools_are_wired_as_acting_tools():
    from easywinwork.agent import escalate as E
    from easywinwork.agent import toolexec as TE
    from easywinwork.app.controller import TOOL_LABEL
    from easywinwork.automation import generic as G
    from easywinwork.web import tools as W

    assert "win_do" in G.TOOL_NAMES and "win_do" in G.ACT_TOOLS and "win_do" not in G.READ_ONLY and "win_do" not in TE.READ_ONLY
    assert "web_do" in W.TOOL_NAMES and "web_do" not in W.READ_ONLY and "web_do" in TE.WEB_EDIT_TOOLS
    assert TOOL_LABEL["win_do"] == TOOL_LABEL["web_do"] == "여러 동작 실행" and "step_needs_approval" in E.NOT_FAILURES
    spec = next(d for n, d, _ in G.TOOL_SPECS if n == "win_key")
    assert "enter·delete" not in spec  # 낱개 Enter·Delete는 묻지 않는다(COMBO_NEEDS_APPROVAL)

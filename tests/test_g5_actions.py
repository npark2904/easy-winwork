"""창 조작 정확도(5차 G5~G7): 이름으로 찾아 넣기·누르기, 고르기, 표 읽기, 메뉴, 기다리기.

같은 "거래 입력" 폼을 세 가지 방식(윈폼·WPF·Qt)으로 띄워 같은 동작을 시킨다. 판정은 **프로그램이 남긴 상태**로 한다:
값이 맞게 들어갔는지, 프로그램이 '값 바뀜'을 알아챘는지(events), 허락하지 않은 칸·단추가 바뀌지 않았는지.
창은 이 시험이 띄운 것만 pid로 정리한다. 실제 키보드·마우스는 쓰지 않는다(맨 앞 창이 바뀌지 않는다).
"""
from __future__ import annotations

import ctypes
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))

import mock_form as M  # noqa: E402

from easywinwork.automation import finder as F  # noqa: E402
from easywinwork.automation.generic import GenericToolbox  # noqa: E402

u32 = ctypes.windll.user32
KINDS = ["winforms", "wpf", "qt"]


@pytest.fixture
def form(tmp_path):
    procs = []

    def start(kind, busy=0, trap=None):
        """trap을 주면 함정 폼(상태 파일 이름의 꼬리표)을 띄운다."""
        path = tmp_path / ("%s%s.json" % (kind, trap or ""))
        p = subprocess.Popen(M.command(kind, path, busy) if trap is None else M.trap_command(kind, path))
        procs.append(p)
        hwnd = 0
        for _ in range(200):
            hwnd = u32.FindWindowW(None, (M.TITLES if trap is None else M.TRAP_TITLES)[kind])
            if hwnd and path.exists():
                break
            time.sleep(0.1)
        assert hwnd and path.exists(), "모의 폼(%s)이 뜨지 않았다" % kind
        time.sleep(0.4)
        g = GenericToolbox()
        g.defer_when_user_active = False
        g.attach(hwnd)
        g.grant_until = time.time() + 600  # 클릭·입력 시작 승인은 받은 것으로(이 시험의 관심사가 아니다)
        return g, path

    yield start
    for p in procs:
        if p.poll() is None:
            subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)


def state(path, cond=lambda st: True, seconds=6.0):
    end = time.time() + seconds
    st = None
    while time.time() < end:
        st = M.read_state(path)
        if st and cond(st):
            return st
        time.sleep(0.1)
    return st


def ok(res):
    assert res.get("ok"), res
    return res


# ------------------------------------------------------------------ 찾기·넣기
@pytest.mark.parametrize("kind", KINDS)
def test_find_pairs_each_field_with_its_label_and_types_into_the_named_one(form, kind):
    g, path = form(kind)
    fg = u32.GetForegroundWindow()
    found = ok(g.call("win_find", {"query": "거래처"}))
    first = found["items"][0]
    assert first["kind"] == "edit" and first.get("label", first.get("name")) == "거래처", found
    r = ok(g.call("win_type", {"target": "거래처", "text": "가상상사", "replace": True}))
    assert r["verified"] is True and r["value"] == "가상상사" and r["via"] in ("message", "uia"), r
    r2 = ok(g.call("win_type", {"control": first["n"], "text": " 2호점", "replace": False}))  # 번호로도 같은 칸, 이어 붙이기
    assert r2["verified"] is True and "이어" in r2["note"], r2
    r0 = ok(g.call("win_type", {"target": "담당자", "text": "이가상"}))  # 정해 준 한 줄 칸은 기본이 '바꾸기'이고 이전 값을 알려 준다
    assert r0["value"] == "이가상" and r0["previous"] == "김가상", r0
    ok(g.call("win_type", {"target": "담당자", "text": "김가상"}))
    r3 = ok(g.call("win_type", {"target": "수량 칸", "text": "25", "replace": True}))  # 군말('칸')이 붙어도 찾는다
    assert r3["verified"] is True
    st = state(path, lambda s: s["fields"]["거래처"] == "가상상사 2호점" and s["fields"]["수량"] == "25")
    assert st["fields"]["거래처"] == "가상상사 2호점" and st["fields"]["수량"] == "25", st["fields"]
    assert st["events"]["거래처"] >= 1 and st["events"]["수량"] >= 1, st["events"]  # 프로그램이 값이 바뀐 것을 알았다
    assert M.wrong_targets(st, fields=("거래처", "수량")) == 0, st
    assert ok(g.call("win_read", {"target": "거래처"}))["text"] == "가상상사 2호점"
    assert u32.GetForegroundWindow() == fg  # 창을 앞으로 가져오지 않았다


@pytest.mark.parametrize("kind", KINDS)
def test_typing_with_no_target_and_no_known_place_is_refused(form, kind):
    g, path = form(kind)
    r = g.call("win_type", {"text": "어디로 갈지 모르는 글"})
    if r.get("ok"):  # 그 창에서 지금 글을 받는 칸이 있는 경우: 어디에 넣었는지(라벨까지) 알려 준다
        assert r["into"]["by"] == "focus" and r["into"].get("label"), r
        assert state(path, lambda s: s["fields"][r["into"]["label"]] != M.FIELDS0[r["into"]["label"]])["fields"][r["into"]["label"]]
    else:
        assert r["error"]["code"] == "no_target", r
        st = state(path)
        assert M.wrong_targets(st) == 0 and st["filler_changed"] == 0, st
    r = g.call("win_type", {"target": "없는 칸 이름", "text": "x"})
    assert r["ok"] is False and r["error"]["code"] == "not_found", r
    before = M.read_state(path)["fields"]
    r = g.call("win_type", {"target": "조회", "text": "x"})  # 단추에는 글을 넣지 않는다
    assert r["ok"] is False and r["error"]["code"] == "wrong_kind" and r["error"]["candidates"], r
    time.sleep(0.5)
    assert M.read_state(path)["fields"] == before and M.read_state(path)["clicks"]["조회"] == 0


# ------------------------------------------------------------------ 고르기
@pytest.mark.parametrize("kind", KINDS)
def test_select_combo_list_checkbox_and_program_notices(form, kind):
    g, path = form(kind)
    r = ok(g.call("win_select", {"target": "구분", "item": "수출"}))
    assert r["verified"] is True and r["selected"] == "수출", r
    r = ok(g.call("win_select", {"target": "창고", "item": "2창고"}))
    assert r["verified"] is True, r
    r = ok(g.call("win_select", {"target": "긴급", "checked": True}))
    assert r["checked"] is True and r["verified"] is True, r
    st = state(path, lambda s: s["fields"]["구분"] == "수출" and s["fields"]["창고"] == "2창고" and s["fields"]["긴급"] is True)
    assert (st["fields"]["구분"], st["fields"]["창고"], st["fields"]["긴급"]) == ("수출", "2창고", True), st["fields"]
    assert all(st["events"][k] >= 1 for k in ("구분", "창고", "긴급")), st["events"]
    assert M.wrong_targets(st, fields=("구분", "창고", "긴급")) == 0, st
    r = ok(g.call("win_select", {"target": "긴급", "checked": True}))  # 이미 켜져 있으면 다시 누르지 않는다
    assert r["checked"] is True
    assert state(path)["fields"]["긴급"] is True
    bad = g.call("win_select", {"target": "구분", "item": "없는 항목"})
    assert bad["ok"] is False and bad["error"]["code"] == "not_found" and "수출" in bad["error"]["items"], bad
    assert ok(g.call("win_read", {"target": "구분"}))["text"] == "수출"


@pytest.mark.parametrize("kind", KINDS)
def test_select_date(form, kind):
    g, path = form(kind)
    r = g.call("win_select", {"target": "납기일", "date": "2026-12-31"})
    if not r.get("ok"):  # 이 통로로는 못 넣는 날짜 칸: 틀린 값을 넣지 않고 못 한다고 알린다
        assert r["error"]["code"] in ("unsupported", "failed"), r
        assert state(path)["fields"]["납기일"] == M.FIELDS0["납기일"]
        pytest.skip("이 방식(%s)의 날짜 칸은 창 메시지·접근성으로 값을 넣지 못한다: %s" % (kind, r["error"]["message"][:60]))
    st = state(path, lambda s: s["fields"]["납기일"] == "2026-12-31")
    assert r["verified"] is True and st["fields"]["납기일"] == "2026-12-31", (r, st["fields"])
    assert st["events"]["납기일"] >= 1 and M.wrong_targets(st, fields=("납기일",)) == 0


# ------------------------------------------------------------------ 표·메뉴·기다리기
@pytest.mark.parametrize("kind", KINDS)
def test_table_is_read_as_rows_and_columns(form, kind):
    g, path = form(kind)
    r = ok(g.call("win_table", {}))
    assert r["rows"] == [["원단A", "12", "3500"], ["원단B", "40", "2100"], ["단추", "7", "150"]], r
    assert r["columns"] == ["품명", "수량", "단가"] and r["total_rows"] == 3 and r["has_more"] is False, r
    part = ok(g.call("win_table", {"offset": 1, "max_rows": 1}))
    assert part["rows"] == [["원단B", "40", "2100"]] and part["has_more"] is True, part
    assert M.wrong_targets(state(path)) == 0


@pytest.mark.parametrize("kind", KINDS)
def test_menu_runs_once_by_name(form, kind):
    g, path = form(kind)
    top = ok(g.call("win_menu", {"list": True}))
    assert any("파일" in n for n in top["items"]), top
    sub = ok(g.call("win_menu", {"path": "파일", "list": True}))
    assert [n for n in sub["items"] if "내보내기" in n] and [n for n in sub["items"] if "끝내기" in n], sub
    assert state(path)["clicks"]["내보내기"] == 0  # 보기만 했다
    r = ok(g.call("win_menu", {"path": "파일 > 내보내기"}))
    assert "내보내기" in r["invoked"], r
    st = state(path, lambda s: s["clicks"]["내보내기"] >= 1)
    time.sleep(0.6)
    st = state(path)
    assert st["clicks"]["내보내기"] == 1 and M.wrong_targets(st, clicks=("내보내기",)) == 0, st["clicks"]
    bad = g.call("win_menu", {"path": "파일 > 없는 메뉴"})
    assert bad["ok"] is False and bad["error"]["code"] == "not_found" and bad["error"]["items"], bad


@pytest.mark.parametrize("kind", KINDS)
def test_click_by_name_then_wait_for_the_result_instead_of_clicking_again(form, kind):
    g, path = form(kind)
    r = ok(g.call("win_click", {"target": "조회"}))
    assert r["via"] in ("message", "uia") and r["target"]["kind"] == "button", r
    busy = ok(g.call("win_wait", {"text": "조회 중", "timeout": 3}))
    assert busy["met"] is True, busy
    t0 = time.time()
    done = ok(g.call("win_wait", {"text": "7건", "gone": "조회 중", "timeout": 10}))
    assert done["met"] is True and "7건" in done["text"] and time.time() - t0 > 1.0, done
    late = ok(g.call("win_wait", {"text": "절대 나오지 않는 글", "timeout": 1}))
    assert late["met"] is False and "hint" in late and "hung" not in late, late
    st = state(path)
    assert st["clicks"]["조회"] == 1 and M.wrong_targets(st, clicks=("조회",)) == 0, st["clicks"]


@pytest.mark.parametrize("kind", KINDS)
def test_danger_button_needs_approval_by_its_real_name_even_when_clicked_by_coordinates(form, kind):
    g, path = form(kind)
    r = g.call("win_click", {"target": "삭제"})
    assert r["ok"] is False and r["error"]["code"] == "needs_approval" and "삭제" in r["error"]["action"], r
    btn = ok(g.call("win_find", {"query": "삭제", "kind": "button"}))["items"][0]
    shot = ok(g.call("win_screenshot", {}))
    k = shot["width"] / shot["orig_width"] if shot.get("orig_width") else 1.0
    x, y, cw, ch = btn["pos"]
    r = g.call("win_click", {"label": "아무 단추", "x": (x + cw / 2) * k, "y": (y + ch / 2) * k})  # 이름을 속여도 실제 단추 글로 본다
    assert r["ok"] is False and r["error"]["code"] == "needs_approval" and "삭제" in r["error"]["action"], r
    tok = g.approvals.issue(r["error"]["action"], "")
    hit = ok(g.call("win_click", {"label": "아무 단추", "x": (x + cw / 2) * k, "y": (y + ch / 2) * k, "approval": tok}))
    st = state(path, lambda s: s["clicks"]["삭제"] >= 1)
    assert st["clicks"]["삭제"] == 1 and M.wrong_targets(st, clicks=("삭제",)) == 0, (hit, st["clicks"])
    safe = ok(g.call("win_click", {"label": "닫기 단추", "x": 5, "y": 5}))  # 좌표로 누르면 그 자리에 있는 것을 알려 준다
    assert "clicked" in safe


def test_hundreds_of_controls_are_found_by_name_without_listing_them_all(form):
    g, path = form("winforms", busy=300)
    listed = ok(g.call("win_controls", {}))
    assert listed["truncated"] is True and listed["total"] > 300 and listed["counts"]["edit"] > 300, {k: listed[k] for k in ("total", "counts")}
    assert "win_find" in listed["hint"] and len(listed["controls"]) == 80
    t0 = time.time()
    found = ok(g.call("win_find", {"query": "거래처"}))
    assert found["items"][0]["kind"] == "edit" and found["items"][0]["label"] == "거래처" and time.time() - t0 < 5, found
    n1 = found["items"][0]["n"]
    assert ok(g.call("win_find", {"query": "거래처"}))["items"][0]["n"] == n1  # 다시 찾아도 같은 번호
    everything = ok(g.call("win_find", {"kind": "input"}))
    assert everything["found"] > 300 and len(everything["items"]) == 20 and everything["has_more"] and everything["next_page"] == 2
    ok(g.call("win_type", {"target": "담당자", "text": "가상 담당", "replace": True}))
    st = state(path, lambda s: s["fields"]["담당자"] == "가상 담당")
    assert st["fields"]["담당자"] == "가상 담당" and st["filler_changed"] == 0 and M.wrong_targets(st, fields=("담당자",)) == 0


# ------------------------------------------------------------------ 엉뚱한 것을 누르거나 넣기 쉬운 화면(함정 폼)
def needs(res, word):
    assert res["ok"] is False and res["error"]["code"] == "needs_approval" and word in res["error"]["action"], res
    return res["error"]["action"]


def refused(res, *codes):
    assert res["ok"] is False and res["error"]["code"] in codes, res
    return res["error"]


def test_a_button_whose_text_changed_is_not_clicked_by_its_old_number(form):
    g, path = form("winforms", trap="")
    n = ok(g.call("win_find", {"query": "편집", "kind": "button"}))["items"][0]["n"]
    ok(g.call("win_click", {"target": "바꾸기"}))
    state(path, lambda s: s["clicks"].get("바꾸기") == 1)
    e = refused(g.call("win_click", {"control": n, "label": "편집 단추"}), "changed")
    assert "저장" in e["message"], e
    needs(g.call("win_click", {"control": n, "label": "편집 단추"}), "저장")  # 다시 해도 지금 글로 위험을 본다
    needs(g.call("win_click", {"target": "저 장"}), "저 장")  # 띄어 쓴 '저 장'도 저장이다
    time.sleep(0.5)
    assert set(state(path)["clicks"]) == {"바꾸기"}


def test_only_the_same_name_is_acted_on(form):
    g, path = form("winforms", trap="")
    # 값에 들어 있는 글(메모 안의 '품명')이나 비슷한 이름('거래처코드')을 그 칸으로 보지 않는다
    refused(g.call("win_type", {"target": "품명", "text": "가상 원단"}), "not_found", "ambiguous")
    e = refused(g.call("win_type", {"target": "거래처", "text": "가상상사"}), "ambiguous")
    assert "비슷한 것만" in e["message"] and e["candidates"][0]["label"] == "거래처코드", e
    refused(g.call("win_click", {"target": "발주목록"}), "not_found", "ambiguous")  # '발주' 단추가 아니다
    assert ok(g.call("win_read", {"target": "거래처"}))["text"] == "A100"  # 읽기는 비슷한 것 하나도 받는다
    ok(g.call("win_click", {"target": "7"}))  # 숫자 단추: 번호 7이 아니라 이름이 7인 것
    st = state(path, lambda s: s["clicks"].get("숫자 7") == 1)
    assert st["clicks"] == {"숫자 7": 1} and st["values"]["메모"] == "품명은 나중에 정한다" and st["values"]["거래처코드"] == "A100", st


def test_a_covered_button_is_pressed_itself_not_what_covers_it(form):
    g, path = form("winforms", trap="")
    ok(g.call("win_click", {"target": "새로고침"}))
    st = state(path, lambda s: s["clicks"].get("새로고침") == 1)
    assert st["clicks"] == {"새로고침": 1}, st


def test_append_is_verified_by_what_was_added(form):
    g, path = form("winforms", trap="")
    r = ok(g.call("win_type", {"target": "읽기값", "text": "1", "replace": False}))  # 읽기 전용 '100'에 이미 '1'이 들어 있다
    st = state(path)
    assert r["verified"] is (st["values"]["읽기값"] == "1001") and (r["verified"] or r.get("warning") or r.get("hint")), (r, st)
    r = ok(g.call("win_type", {"target": "메모", "text": " 추가"}))  # 여러 줄 칸은 기본이 이어 넣기
    st = state(path, lambda s: "추가" in s["values"]["메모"])
    assert st["values"]["메모"].count("품명은 나중에 정한다") == 1 and "추가" in st["values"]["메모"] and r["verified"] is True, (r, st)


@pytest.mark.parametrize("kind", ["winforms", "wpf"])
def test_password_fields_are_never_written(form, kind):
    g, path = form(kind, trap="")
    for args in ({"target": "암호"}, {}):
        r = g.call("win_type", {"text": "가상암호", **args})
        assert r["ok"] is False or r.get("into", {}).get("label") not in (None, "암호"), r
    box = [i for i in ok(g.call("win_find", {}))["items"] if i.get("secret")]
    assert len(box) == 1 and "value" not in box[0], box
    x, y, cw, ch = box[0]["pos"]
    shot = ok(g.call("win_screenshot", {}))
    k = shot["width"] / shot["orig_width"] if shot.get("orig_width") else 1.0
    g.call("win_click", {"label": "첫 칸", "x": (x + cw / 2) * k, "y": (y + ch / 2) * k})
    for name, args in (("win_type", {"text": "가상암호"}), ("win_type", {"text": "가상암호", "replace": True}), ("win_key", {"key": "a"}),
                       ("win_key", {"key": "ctrl+v"})):
        refused(g.call(name, args), "secret")
    refused(g.call("win_read", {"control": box[0]["n"]}), "secret")
    time.sleep(0.5)
    assert state(path)["values"]["암호 길이"] == "0"


def test_multi_select_list_keeps_other_rows_and_finds_rows_far_below(form):
    g, path = form("winforms", trap="")
    assert ok(g.call("win_select", {"target": "품목", "item": "품목 002"}))["verified"] is True
    r = ok(g.call("win_select", {"target": "품목", "item": "품목 390"}))
    assert r["verified"] is True and r["selection"] == ["품목 002", "품목 390"], r
    r = ok(g.call("win_select", {"target": "품목", "item": "품목 002", "checked": False}))
    assert r["verified"] is True and r["unselected"] == "품목 002", r
    assert state(path, lambda s: s["values"]["품목"] == "품목 390")["values"]["품목"] == "품목 390"


@pytest.mark.parametrize("kind", ["winforms", "wpf"])
def test_choosing_a_command_like_row_needs_approval(form, kind):
    g, path = form(kind, trap="")
    act = needs(g.call("win_select", {"target": "작업", "item": "삭제"}), "삭제")
    time.sleep(0.4)
    assert "작업 삭제" not in state(path)["clicks"]
    ok(g.call("win_select", {"target": "작업", "item": "삭제", "approval": g.approvals.issue(act, "")}))
    assert state(path, lambda s: s["clicks"].get("작업 삭제"))["clicks"]["작업 삭제"] == 1


def test_options_are_matched_by_the_same_text_only(form):
    g, path = form("winforms", trap="")
    ok(g.call("win_select", {"target": "작업", "item": "버전 1.0"}))  # '버전 10'과 다른 것이다
    assert state(path, lambda s: s["clicks"].get("작업 버전 1.0"))["clicks"] == {"작업 버전 1.0": 1}
    e = refused(g.call("win_select", {"target": "상태", "item": "완료"}), "ambiguous")  # '미완료'뿐이다
    assert e["candidates"] == ["002 미완료"], e
    assert ok(g.call("win_select", {"target": "상태", "item": "대기"}))["selected"] == "001 대기"  # 앞의 코드는 떼고 본다


def test_a_program_that_works_after_choosing_is_not_reported_as_failure(form):
    g, path = form("winforms", trap="")
    r = ok(g.call("win_select", {"target": "기준", "item": "월별"}))
    assert r["selected"] == "월별" and (r.get("verified") is True or r.get("busy")), r
    st = state(path, lambda s: s["values"]["기준"] == "월별", 8)
    assert st["clicks"] == {"기준 바뀜": 1}, st


def test_a_wpf_menu_bar_command_is_not_run_by_listing_or_without_approval(form):
    g, path = form("wpf", trap="")
    top = ok(g.call("win_menu", {"list": True}))
    assert "저장" in top["items"], top
    for path_ in ("저장", "새로 고침"):
        seen = ok(g.call("win_menu", {"path": path_, "list": True}))
        assert seen["leaf"] is True and seen["items"] == [], seen
    refused(g.call("win_menu", {"path": "새로 고침 > 무엇"}), "not_found")
    needs(g.call("win_menu", {"path": "저장"}), "저장")
    time.sleep(0.4)
    assert state(path)["clicks"] == {}
    ok(g.call("win_menu", {"path": "새로 고침"}))
    assert state(path, lambda s: s["clicks"].get("메뉴 새로 고침"))["clicks"] == {"메뉴 새로 고침": 1}


def test_a_winforms_menu_bar_command_with_a_danger_name_is_not_pressed_to_look_inside(form):
    g, path = form("winforms", trap="")
    needs(g.call("win_menu", {"path": "저장", "list": True}), "저장")  # 윈폼은 하위 메뉴가 있는지 알려 주지 않는다
    time.sleep(0.4)
    assert state(path)["clicks"] == {}


def test_a_button_that_opens_a_question_is_pressed_once(form):
    g, path = form("wpf", trap="multi")
    refused(g.call("win_click", {"target": "꺼진 단추"}), "disabled")
    r = ok(g.call("win_click", {"target": "물음 띄우기"}))  # 물음 창이 떠 있는 동안 프로그램은 누르기에 답하지 않을 수 있다
    time.sleep(0.8)
    assert state(path)["clicks"] == {"물음 띄우기": 1}, r
    assert r.get("new_windows"), r
    ok(g.call("win_use_window", {"n": r["new_windows"][0]["n"]}))
    ok(g.call("win_click", {"target": "취소"}))
    time.sleep(0.5)
    back = [x for x in ok(g.call("win_windows", {}))["windows"] if "함정" in x["title"]]
    ok(g.call("win_use_window", {"n": back[0]["n"]}))
    r = ok(g.call("win_type", {"target": "메모", "text": " 이어서"}))  # 높이가 여러 줄인 칸은 기본이 이어 넣기
    assert state(path, lambda s: "이어서" in s["values"]["메모"])["values"]["메모"] == "첫 줄 이어서", r
    assert state(path)["clicks"] == {"물음 띄우기": 1}


def test_gone_is_not_met_while_the_program_does_not_answer(form, monkeypatch):
    g, path = form("winforms", trap="")
    from easywinwork.automation import win32 as w

    def hung(h, timeout_ms=2000):
        raise w.TargetHung("가상")

    with monkeypatch.context() as m:
        m.setattr(w, "get_text", hung)
        r = ok(g.call("win_wait", {"gone": "조회 중", "timeout": 1}))
        assert r["met"] is False, r
    assert ok(g.call("win_wait", {"gone": "조회 중", "timeout": 3}))["met"] is True


def test_coordinates_follow_the_display_scale(monkeypatch):
    """배율 150%: 접근성은 물리 픽셀, 워커는 논리 좌표로 말한다. 서로 바꿔도 같은 자리여야 한다(창 없이 계산만)."""
    from contextlib import contextmanager

    from easywinwork.automation import win32 as w

    aware = {"on": False}

    @contextmanager
    def dpi():
        aware["on"] = True
        try:
            yield
        finally:
            aware["on"] = False

    monkeypatch.setattr(w, "dpi_aware", dpi)
    monkeypatch.setattr(w, "rect", lambda h: (150, 75, 900, 600) if aware["on"] else (100, 50, 600, 400))
    g = GenericToolbox()
    assert g._to_physical(400, 250) == (600, 375) and g._logical((600, 375, 150, 45)) == (400, 250, 100, 30)
    aware["on"] = False
    monkeypatch.setattr(w, "rect", lambda h: (100, 50, 600, 400))
    assert g._to_physical(400, 250) == (400, 250) and g._logical((400, 250, 100, 30)) == (400, 250, 100, 30)


# ------------------------------------------------------------------ 고르는 규칙(창 없이)
def _it(kind, name="", rect=(0, 0, 0, 0), **kw):
    return F.Item("win", kind, name=name, rect=rect, **kw)


def test_labels_pair_with_the_field_on_the_same_row_then_the_one_above():
    items = [_it("label", "거래처", (10, 10, 60, 20)), _it("edit", rect=(80, 8, 200, 24)),
             _it("label", "담당자", (300, 10, 60, 20)), _it("edit", rect=(370, 8, 200, 24)),
             _it("label", "비고", (10, 60, 60, 20)), _it("edit", rect=(10, 84, 400, 80)),
             _it("label", "멀리 있는 글", (10, 300, 80, 20)), _it("edit", rect=(700, 500, 100, 24))]
    F.pair_labels(items)
    assert [it.label for it in items if it.kind == "edit"] == ["거래처", "담당자", "비고", ""]


def test_pick_returns_one_only_when_it_is_the_single_best_match():
    a, b = _it("edit", rect=(0, 0, 10, 10), label="수량"), _it("edit", rect=(0, 40, 10, 10), label="수량")
    one, cands = F.pick([a, b], "수량")
    assert one is None and cands == [a, b]  # 같은 이름이 둘이면 추측하지 않는다
    c = _it("edit", rect=(0, 80, 10, 10), label="수량 합계")
    one, cands = F.pick([a, c], "수량")
    assert one is a and cands == []  # 정확히 같은 이름이 더 낫다
    btn, lab = _it("button", "조회(&Q)"), _it("label", "조회 결과")
    assert F.pick([btn, lab], "조회 단추")[0] is btn  # 군말·단축키 표시는 떼고 맞춘다
    assert F.pick([btn, lab], "없는 것") == (None, [])
    assert F.pick([lab, _it("edit", label="조회 결과")], "조회 결과")[0].kind == "edit"  # 라벨 자체보다 짝이 된 칸
    assert F.pick([btn, a], "조회", kinds=F.TYPE_KINDS) == (None, [])  # 종류를 좁히면 단추는 대상이 아니다


def test_renamed_standard_control_is_recognised_by_asking_it():
    """표준 입력칸을 이름만 바꿔 만든 컨트롤(델파이 TEdit 식)은 클래스 이름으로는 모르지만 바탕 클래스로 입력칸임을 안다(G6)."""
    import ctypes
    from ctypes import wintypes as wt

    from easywinwork.automation import generic as G
    from easywinwork.automation import win32 as w

    u32 = ctypes.WinDLL("user32", use_last_error=True)
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class WNDCLASSEXW(ctypes.Structure):
        _fields_ = [("cbSize", wt.UINT), ("style", wt.UINT), ("lpfnWndProc", ctypes.c_void_p), ("cbClsExtra", ctypes.c_int),
                    ("cbWndExtra", ctypes.c_int), ("hInstance", wt.HANDLE), ("hIcon", wt.HANDLE), ("hCursor", wt.HANDLE),
                    ("hbrBackground", wt.HANDLE), ("lpszMenuName", wt.LPCWSTR), ("lpszClassName", wt.LPCWSTR), ("hIconSm", wt.HANDLE)]

    u32.GetClassInfoExW.argtypes = [wt.HANDLE, wt.LPCWSTR, ctypes.POINTER(WNDCLASSEXW)]
    u32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
    u32.CreateWindowExW.restype = wt.HWND
    u32.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                    wt.HWND, wt.HANDLE, wt.HANDLE, ctypes.c_void_p]
    k32.GetModuleHandleW.restype = wt.HANDLE
    k32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
    made = []
    try:
        cases = (("Edit", "TEwwEdit", 0, "edit"), ("Button", "TEwwButton", 0, "button"), ("Button", "TEwwCheck", 3, "checkbox"),
                 ("Static", "TEwwText", 0, "label"), ("ComboBox", "TEwwPick", 3, "combo"), ("ListBox", "TEwwRows", 0, "list"))
        for base, name, style, want in cases:
            wc = WNDCLASSEXW()
            wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
            assert u32.GetClassInfoExW(None, base, ctypes.byref(wc))
            wc.cbSize, wc.lpszClassName, wc.hInstance = ctypes.sizeof(WNDCLASSEXW), name, k32.GetModuleHandleW(None)
            u32.RegisterClassExW(ctypes.byref(wc))  # 같은 프로세스에서 두 번째로 돌면 이미 있다(실패해도 된다)
            h = u32.CreateWindowExW(0, name, "가상", style, 0, 0, 80, 20, None, None, wc.hInstance, None)
            assert h, ctypes.get_last_error()
            made.append(h)
            assert w.class_name(h) == name
            assert G._kind(name, h) == want, (name, w.real_class(h))
            assert (int(h), name) in G._asked  # 한 번 물은 답은 기억해 훑을 때마다 다시 묻지 않는다
        assert G._kind("TEwwUnknown", 0) == "custom"  # 창이 없으면 묻지 않는다
        # 대답만 '선택 범위를 받는다'이고 입력칸 물음에는 답하지 않는 창(자체 편집기 식)은 입력칸으로 보지 않는다
        plain = u32.CreateWindowExW(0, "Static", "", 0, 0, 0, 10, 10, None, None, None, None)
        made.append(plain)
        old, old_real = w.send, w.real_class
        try:
            w.send, w.real_class = (lambda h, msg, *a, **k: 0x89 if msg == 0x0087 else 0), (lambda h: "")
            assert G._ask_kind(plain, "EwwOwnEditor") == ""
        finally:
            w.send, w.real_class = old, old_real
    finally:
        for h in made:
            u32.DestroyWindow(wt.HWND(h))

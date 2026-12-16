"""동작 목록 web_do(5차 G9): 웹 페이지에서 여러 동작을 한 번에 하되, 위험 동작의 승인은 목록이 우회하지 못한다.

저장소의 자체 시험 페이지(tests/web/steps/: 가상 거래 입력 화면)를 임시 프로필의 헤드리스 브라우저로 연다.
판정은 페이지가 탭 제목에 남긴 상태(JSON)로 한다. 실제 사이트·사용자 브라우저는 쓰지 않고, 시험이 띄운 브라우저만 닫는다.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_g24_web_outline import open_page, site  # noqa: E402,F401  (site는 pytest 준비물)


@pytest.fixture()
def page(site):  # noqa: F811
    t, bridge, close = open_page(site + "steps/index.html")
    t.grant_until = time.time() + 600  # 이 탭의 클릭·입력은 이미 허락받은 것으로
    yield t, bridge
    close()


def state(bridge) -> dict:
    title = bridge.evaluate_main("document.title")["value"]
    return json.loads(title.split(" ", 1)[1]) if title.startswith("EWW목록 {") else {"title": title}


def refs(t) -> dict:
    sn = t.call("web_snapshot", limit=200)
    assert sn["ok"] is not False, sn
    return {e["label"]: e["ref"] for e in sn["elements"]}


def ok(res):
    assert res.get("ok"), res
    return res


def refused(res, code):
    assert res.get("ok") is False and res["error"]["code"] == code, res
    return res


def test_fill_select_check_click_wait_and_read_in_one_call(page):
    t, bridge = page
    r = refs(t)
    res = ok(t.call("web_do", steps=[
        {"do": "fill", "ref": r["거래처"], "text": "한빛상사"},
        {"do": "fill", "ref": r["수량"], "text": "7", "expect": {"ref": r["수량"], "value": "7"}},
        {"do": "select", "ref": r["등급"], "option": "우수"},
        {"do": "check", "ref": r["긴급"]},
        {"do": "click", "ref": r["조회"], "label": "조회", "expect": {"text": "조회 결과 3건"}},  # 0.6초 뒤에 나오는 글
        {"do": "read", "ref": r["거래처"]},
        {"do": "web_read", "ref": r["긴급"]}]))  # 'web_' 앞머리를 붙여도 같은 동작
    assert res["done"] == res["total"] == 7 and [x["i"] for x in res["steps"]] == list(range(1, 8))
    assert res["steps"][1]["expect"]["got"] == "7" and res["steps"][4]["expect"]["met"] is True
    assert res["steps"][5]["value"] == "한빛상사" and res["steps"][6]["checked"] is True
    st = state(bridge)
    assert {k: st[k] for k in ("cust", "qty", "grade", "urgent", "query", "save")} == {
        "cust": "한빛상사", "qty": "7", "grade": "우수", "urgent": True, "query": 1, "save": 0}, st


def test_expect_mismatch_stops_before_the_next_step(page):
    t, bridge = page
    r = refs(t)
    res = refused(t.call("web_do", steps=[
        {"do": "fill", "ref": r["거래처"], "text": "예시무역", "expect": {"ref": r["거래처"], "contains": "가상"}},
        {"do": "fill", "ref": r["수량"], "text": "9"}]), "expect_failed")
    assert res["done"] == 1 and res["remaining_from"] == 2 and res["steps"][0]["ran"] is True
    assert res["state"]["url"].endswith("steps/index.html")
    st = state(bridge)
    assert st["cust"] == "예시무역" and st["qty"] == "1"


def test_save_button_needs_one_list_approval_bound_to_the_exact_list(page):
    t, bridge = page
    r = refs(t)
    steps = [{"do": "fill", "ref": r["거래처"], "text": "가상상사"}, {"do": "click", "ref": r["저장"], "label": "저장"}]
    res = refused(t.call("web_do", steps=steps), "needs_approval")
    e = res["error"]
    assert e["action"].startswith("web_do:동작 2개 실행(위험 1개 — '저장' 누르기)#"), e
    assert e["detail"][0].startswith("페이지: EWW목록") and e["detail"][1:] == ["1. 넣기: '거래처' ← \"가상상사\"", "2. 누르기: '저장' ⚠"]
    assert e["actions"] == ["web_click:저장"]
    assert state(bridge)["cust"] == "" and state(bridge)["save"] == 0  # 아무것도 하지 않았다
    tok = t.approvals.issue(e["action"])
    refused(t.call("web_do", steps=[dict(steps[0], text="다른상사"), steps[1]], approval=tok), "needs_approval")
    ok(t.call("web_do", steps=steps, approval=tok))
    st = state(bridge)
    assert st["cust"] == "가상상사" and st["save"] == 1
    refused(t.call("web_do", steps=steps, approval=tok), "needs_approval")  # 토큰은 한 번만
    one = refused(t.call("web_click", ref=r["저장"], label="저장"), "needs_approval")  # 낱개 도구의 승인은 그대로
    assert one["error"]["action"] == "web_click:저장"


def test_a_button_renamed_by_an_earlier_step_is_not_pressed(page):
    """미리 볼 때 '편집'이던 단추를 앞 단계('바꾸기')가 '저장'으로 바꿨다: 카드에 없던 위험 동작이라 그 단계에서 멈춘다."""
    t, bridge = page
    r = refs(t)
    res = refused(t.call("web_do", steps=[{"do": "click", "ref": r["바꾸기"], "label": "바꾸기"},
                                          {"do": "click", "ref": r["편집"], "label": "편집"}]), "stale_ref")
    assert res["done"] == 1 and res["error"]["step"] == 2 and res["remaining_from"] == 2
    assert "'편집' → '저장'" in res["error"]["message"]
    assert state(bridge)["turning"] == 0
    # 글을 바꾸지 않고 같은 단추가 그대로면 이어서 누른다(같은 번호·같은 요소)
    r = refs(t)
    ok(t.call("web_do", steps=[{"do": "click", "ref": r["바꾸기"], "label": "바꾸기"}, {"do": "click", "ref": r["조회"], "label": "조회"}]))


def test_page_change_makes_later_numbers_stale(page):
    t, bridge = page
    r = refs(t)
    res = refused(t.call("web_do", steps=[{"do": "click", "ref": r["다음 화면"], "label": "다음 화면"},
                                          {"do": "fill", "ref": r["거래처"], "text": "엉뚱한 칸"}]), "stale_ref")
    assert res["done"] == 1 and res["error"]["step"] == 2 and "페이지가 바뀌었" in res["error"]["message"]
    time.sleep(0.3)
    assert "다음" in bridge.evaluate_main("document.title")["value"]
    assert bridge.evaluate_main("document.getElementById('memo').value")["value"] == ""  # 새 페이지의 같은 번호에 넣지 않았다


def test_numberless_danger_step_runs_only_on_the_document_where_the_list_started(page):
    """검토 1: 번호 없는 ⚠ 단계(Ctrl+Enter)도 목록을 시작한 문서에서만 목록 승인으로 한다. 앞 단계가 다른 페이지로 옮기면 그 단계에서 멈춘다."""
    t, bridge = page
    r = refs(t)
    steps = [{"do": "click", "ref": r["다음 화면"], "label": "다음 화면"}, {"do": "press", "key": "Ctrl+Enter"}]
    res = refused(t.call("web_do", steps=steps), "needs_approval")
    assert res["error"]["actions"] == ["web_press:Ctrl+Enter 키"] and res["error"]["danger_steps"] == [2]
    res = refused(t.call("web_do", steps=steps, approval=t.approvals.issue(res["error"]["action"])), "stale_ref")
    assert res["done"] == 1 and res["error"]["step"] == 2 and res["remaining_from"] == 2, res
    # 같은 문서에서는 그대로 한다
    t.call("web_navigate", url=t.last_url.replace("next.html", "index.html"))
    r = refs(t)
    steps = [{"do": "fill", "ref": r["거래처"], "text": "가"}, {"do": "press", "key": "Ctrl+Enter", "ref": r["거래처"]}]
    res = refused(t.call("web_do", steps=steps), "needs_approval")
    ok(t.call("web_do", steps=steps, approval=t.approvals.issue(res["error"]["action"])))


def test_single_click_reports_a_new_page_and_old_numbers_stop_working(page):
    """_changed의 page_changed가 실제로 켜진다(훑기 응답이 주소를 먼저 바꿔 꺼져 있던 결함). 새 문서면 옛 번호를 받지 않는다."""
    t, bridge = page
    r = refs(t)
    res = ok(t.call("web_click", ref=r["다음 화면"], label="다음 화면"))
    assert res["changed"]["page_changed"] is True and res["changed"]["url"].endswith("next.html"), res
    assert t.elems == {}
    refused(t.call("web_fill", ref=r["거래처"], text="엉뚱한 칸"), "unknown_ref")  # 새 페이지의 같은 번호(메모 칸)에 넣지 않는다
    time.sleep(0.2)
    assert bridge.evaluate_main("document.getElementById('memo').value")["value"] == ""
    r2 = refs(t)  # 다시 훑으면 새 번호로 쓴다
    ok(t.call("web_fill", ref=r2["메모"], text="새 페이지"))
    # 같은 문서 안의 변화는 page_changed가 아니다
    t.call("web_navigate", url=t.last_url.replace("next.html", "index.html"))
    r = refs(t)
    res = ok(t.call("web_click", ref=r["바꾸기"], label="바꾸기"))
    assert not (res.get("changed") or {}).get("page_changed") and t.elems


def test_web_do_log_hides_step_text_like_single_tools(page):
    """검토 12: 동작 기록에 web_do 단계의 넣을 글은 낱개 도구처럼 글자 수만 남는다."""
    t, bridge = page
    r = refs(t)
    seen = []
    t.log.write = lambda name, args, res, elapsed: seen.append((name, args))
    ok(t.call("web_do", steps=[{"do": "fill", "ref": r["거래처"], "text": "비밀스러운 거래처"}, {"do": "select", "ref": r["등급"], "option": "우수"}]))
    outer = next(a for n, a in seen if n == "web_do")
    assert outer["steps"][0]["text"] == "(9자)" and outer["steps"][1]["option"] == "우수"
    assert "비밀스러운" not in json.dumps(seen, ensure_ascii=False)


def test_password_step_is_refused_and_nothing_goes_in(page):
    t, bridge = page
    r = refs(t)
    res = refused(t.call("web_do", steps=[{"do": "fill", "ref": r["거래처"], "text": "가"},
                                          {"do": "fill", "ref": r["암호"], "text": "비밀1234"},
                                          {"do": "fill", "ref": r["수량"], "text": "3"}]), "secret")
    assert res["done"] == 1 and res["error"]["step"] == 2
    st = state(bridge)
    assert st["pw"] == 0 and st["qty"] == "1" and st["cust"] == "가"
    refused(t.call("web_do", steps=[{"do": "read", "ref": r["암호"]}]), "secret")  # 읽지도 않는다


def test_shape_errors_unknown_numbers_and_session_approval_come_first(page):
    t, bridge = page
    r = refs(t)
    for steps, code, why in [
        ([{"do": "fill", "ref": r["거래처"], "text": "a"}, {"do": "navigate", "url": "http://127.0.0.1/"}], "bad_args", "따로 부르세요"),
        ([{"do": "fill", "ref": r["거래처"], "text": "a"}, {"do": "dialog", "accept": True}], "bad_args", "따로 부르세요"),
        ([{"do": "fill", "ref": r["거래처"], "text": "a"}, {"do": "upload", "ref": 1}], "bad_args", "따로 부르세요"),
        ([{"do": "click", "ref": r["조회"]}], "bad_args", "label"),
        ([{"do": "fill", "ref": r["거래처"], "text": "a"}, {"do": "fill", "ref": 9999, "text": "b"}], "unknown_ref", "번호 9999"),
    ]:
        res = refused(t.call("web_do", steps=steps), code)
        assert why in res["error"]["message"], res
    assert state(bridge)["cust"] == ""
    t.grant_until = 0
    res = refused(t.call("web_do", steps=[{"do": "fill", "ref": r["거래처"], "text": "a"}, {"do": "click", "ref": r["저장"], "label": "저장"}]),
                  "needs_approval")
    assert res["error"]["action"].startswith("web_session:")


def test_web_do_backs_up_the_editor_after_the_list_approval(site, tmp_path):  # noqa: F811
    """편집 전 백업(4차 F9): web_do도 탭을 처음 바꾸는 도구다. 승인이 필요한 목록은 승인 뒤 실행 직전에 백업한다."""
    from easywinwork.agent import attach_store as S
    from easywinwork.agent.toolexec import Target, ToolExecutor
    from test_f9_edit_backup import Client, inner_text
    from test_multi_window import CAT

    class IO:
        def __init__(self):
            self.events, self.cards = [], []

        def event(self, e):
            self.events.append(e)

        def ask(self, q, options):
            return options[0] if options else ""

        def approve(self, title, lines, reject="action"):
            self.cards.append(title)
            return True, ""

    t, bridge, close = open_page(site + "editor/backup.html")
    try:
        io = IO()
        ex = ToolExecutor([Target("본문", Client(t), "웹 모드 창 '편집 전 백업 시험 페이지'", generic=True, web=True)], io, catalogs=CAT)
        ex.store = S.AttachmentStore(tmp_path / "work")
        ex.begin_request()
        rf = {e["label"]: e["ref"] for e in json.loads(ex.run("web_snapshot", {"limit": 100}).text)["elements"]}
        out = json.loads(ex.run("web_do", {"steps": [{"do": "fill", "ref": rf["제목 입력칸"], "text": "제목"},
                                                      {"do": "click", "ref": rf["마지막 문단 삭제"], "label": "삭제"}]}).text)
        assert out["ok"] and isinstance(out["backup"], str), out
        assert "동작 2개를 한 번에 실행할까요?" in io.cards
        assert "가운데 정보 문단" in ex.edit_backup_record(out["backup"])["text"] and "가운데 정보 문단" not in inner_text(bridge, "ed")
        ex.end_request()
        # 검토 9: 먼저 바꾸는 것이 단추(본문 편집기를 바꿈)이고 키를 보내는 칸은 다른 편집기여도, 바뀌는 영역마다 백업한다
        ex.begin_request()
        rf = {e["label"]: e["ref"] for e in json.loads(ex.run("web_snapshot", {"limit": 100, "full": True}).text)["elements"]}  # 같은 페이지를 다시 읽으면 바뀐 것만 오므로 전체(5차 G17)
        out = json.loads(ex.run("web_do", {"steps": [{"do": "click", "ref": rf["표시 단추"], "label": "표시"},
                                                      {"do": "press", "ref": rf["빈 편집기"], "key": "End"}]}).text)
        assert out["ok"] and isinstance(out["backup"], str), out
        assert "가운데 정보 문단" not in ex.edit_backup_record(out["backup"])["text"]  # 앞 목록이 지운 뒤의 본문
        assert "둘째 할 일" in ex.edit_backup_record(out["backup"])["text"] and "단추가 바꿈" in inner_text(bridge, "ed")
        assert len(out.get("backups") or [out["backup"]]) >= 1
        ex.end_request()
    finally:
        close()

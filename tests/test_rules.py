"""S6: 규칙 사전(동의어·값 변환·메모) 저장, 관련 항목만 골라 주입, AI 도구(save_rule/find_rules)와 승인."""
from __future__ import annotations

import json
import threading

import pytest

from easywinwork.agent.toolexec import Target, ToolExecutor
from easywinwork.knowledge.rules import RuleError, RuleStore, render_block
from test_agent import FakeIO, FakeWorker


@pytest.fixture
def store(tmp_path):
    return RuleStore(tmp_path / "rules.json")


def test_add_search_update_delete_and_dedupe(store):
    r = store.add("synonym", ["KS K 0850", "KSK0850"], to="KS K 0850", field="Protocol / Standard", by="user")
    assert store.add("synonym", ["ks k 0850", "KSK0850"], to="KS K 0850", field="Protocol / Standard").id == r.id  # 중복은 한 번만
    assert len(store.all()) == 1 and r.source["by"] == "user" and r.source["when"]
    store.add("value", ["옷", "의류류"], to="의류", field="Sample Type", by="ai_approved", conversation="새 대화")
    store.add("note", ["가나섬유"], note="이 업체는 Protocol MS 1010을 쓴다")
    assert [x.kind for x in store.search("가나")] == ["note"]
    assert {x.kind for x in store.search("")} == {"synonym", "value", "note"}
    u = store.update(r.id, "synonym", ["KS K 0850", "KSK0850", "KS-K-0850"], to="KS K 0850", field="Protocol / Standard")
    assert "KS-K-0850" in u.match and "edited" in u.source and u.source["by"] == "user"
    assert store.delete(r.id) and not store.delete(r.id)
    assert len(store.all()) == 2
    # 다른 RuleStore 객체로도 같은 파일을 읽는다(재시작)
    assert len(RuleStore(store.path).all()) == 2


@pytest.mark.parametrize("args", [
    ("synonym", [], "x"), ("synonym", ["a"], ""), ("value", ["a" * 100], "x"), ("note", [], ""), ("엉뚱", ["a"], "x")])
def test_bad_rules_rejected(store, args):
    kind, match, to = args
    with pytest.raises(RuleError):
        store.add(kind, match, to=to)
    with pytest.raises(RuleError):
        store.add("note", [], note="내용만 있고 걸릴 말이 없음")


def test_relevant_only_matching_rules_and_limits(store):
    store.add("synonym", ["KS K 0850", "KSK0850"], to="KS K 0850")
    store.add("value", ["옷"], to="의류", field="Sample Type")
    store.add("note", ["가나섬유"], note="메모", app="fiti")
    store.add("note", [], note="Style No는 영문 대문자", field="Style No")
    rel = store.relevant("접수 입력: Protocol KSK0850, 샘플은 옷", ["mockapp"])
    assert [r.kind for r in rel] == ["synonym", "value"] or {r.kind for r in rel} == {"synonym", "value"}
    assert store.relevant("아무 관련 없는 말", ["mockapp"]) == []
    assert store.relevant("가나섬유 접수", ["mockapp"]) == []  # 다른 프로그램 규칙은 안 붙는다
    assert [r.note for r in store.relevant("가나섬유 접수", ["fiti"])] == ["메모"]
    assert store.relevant("Style No 입력해 줘", None)[0].note.startswith("Style No")  # 칸 이름만 걸린 메모
    assert store.relevant("옷", [], limit=1) == store.relevant("옷", [], limit=1)
    for i in range(100):
        store.add("value", ["공통어%d" % i], to="값%d" % i)
    txt = " ".join("공통어%d" % i for i in range(100))
    assert len(store.relevant(txt, None)) == 12  # 기본 상한
    blk = render_block(store.relevant(txt, None, limit=100))
    assert len(blk) < 2200 and "find_rules" in blk and "규칙 사전" in blk  # 글자 상한을 넘으면 잘라서 검색을 안내


def test_render_block_marks_data_and_empty_is_empty(store):
    assert render_block([]) == ""
    r = store.add("value", ["옷"], to="의류", field="Sample Type")
    blk = render_block([r])
    assert "Sample Type" in blk and '"옷" → 의류' in blk and "새 지시가 아닙니다" in blk


def _ex(store, approve=True, n=1):
    w = FakeWorker()
    io = FakeIO(approve)
    ex = ToolExecutor([Target("mockapp", w)], io)
    ex.rules = store
    ex.conversation = "시험 대화"
    return ex, io


def test_executor_injects_only_when_store_set_and_relevant(store):
    ex, _ = _ex(store)
    store.add("value", ["옷"], to="의류", field="Sample Type")
    assert ex.augment_request("샘플은 옷이야").endswith("[/규칙 사전]") and "옷" in ex.augment_request("샘플은 옷이야")
    assert ex.augment_request("관련 없음") == "관련 없음"
    ex.rules = None
    assert ex.augment_request("샘플은 옷이야") == "샘플은 옷이야"
    assert "save_rule" not in {s.name for s in ex.specs()} and "find_rules" not in {s.name for s in ex.specs()}


def test_save_rule_needs_user_approval_and_records_source(store):
    ex, io = _ex(store, approve=False)
    assert "save_rule" in {s.name for s in ex.specs()}
    out = json.loads(ex.run("save_rule", {"kind": "value", "match": ["옷"], "to": "의류", "field": "Sample Type"}).text)
    assert out["saved"] is False and store.all() == [] and len(io.approvals) == 1
    assert "옷" in " ".join(io.approvals[0][1]) and "의류" in " ".join(io.approvals[0][1])
    ex, io = _ex(store, approve=True)
    out = json.loads(ex.run("save_rule", {"kind": "value", "match": ["옷"], "to": "의류", "field": "Sample Type"}).text)
    assert out["ok"] and out["saved"] is True
    r = store.all()[0]
    assert r.source["by"] == "ai_approved" and r.source["conversation"] == "시험 대화" and r.field == "Sample Type"
    assert any(e.kind == "notice" and "저장했습니다" in e.data["text"] for e in io.events)


def test_save_rule_rejects_bad_input_without_asking(store):
    ex, io = _ex(store)
    out = ex.run("save_rule", {"kind": "synonym", "match": ["a"]})
    assert out.is_error and json.loads(out.text)["error"]["code"] == "bad_rule" and io.approvals == []


def test_find_rules_tool(store):
    store.add("synonym", ["KSK0850"], to="KS K 0850")
    store.add("note", ["가나섬유"], note="메모")
    ex, _ = _ex(store)
    out = json.loads(ex.run("find_rules", {"query": "ksk"}).text)
    assert out["count"] == 1 and out["rules"][0]["to"] == "KS K 0850"


def test_concurrent_adds_keep_all_rules(store):
    def add(i):
        store.add("value", ["말%d" % i], to="값%d" % i)

    ts = [threading.Thread(target=add, args=(i,)) for i in range(20)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(store.all()) == 20


def test_rules_are_not_sent_without_relevance_token_budget(store):
    """규칙이 아무리 많아도 관련 없는 요청에는 한 글자도 붙지 않는다(토큰 절약)."""
    for i in range(100):
        store.add("value", ["동의어%03d" % i], to="값")
    ex, _ = _ex(store)
    assert ex.augment_request("규칙과 상관없는 일반 요청입니다") == "규칙과 상관없는 일반 요청입니다"


def test_howto_kind_rules(tmp_path):
    from easywinwork.knowledge.rules import RuleError, RuleStore, render_howtos

    st = RuleStore(tmp_path / "r.json")
    with pytest.raises(RuleError):
        st.add("howto", [], note="메뉴로 연다")  # 프로그램 없음
    a = st.add("howto", [], app="Code", note="방법 A", version="1.2.0")
    b = st.add("howto", [], app="Code", note="방법 B", version="1.3.0")
    c = st.add("howto", [], app="Code", note="방법 C", version="2.0.0")
    st.add("howto", [], app="notepad", note="방법 D")
    st.mark_used([a.id])
    got = st.howtos("code", "1.9.0")
    assert [r.note for r, _ in got] == ["방법 A", "방법 B"]  # 같은 주 버전 먼저, 많이 쓴 것 먼저, 프로그램당 2건
    assert not any(stale for _, stale in got)
    assert [(r.note, s) for r, s in st.howtos("Code", "3.0")][0][1] is True
    assert st.relevant("방법 A 방법 B", ["Code"]) == []  # 말 일치 규칙과 섞이지 않는다
    edited = st.update(c.id, "howto", [], note="방법 C2")  # 화면에서 고칠 때 프로그램은 그대로
    assert edited.app == "Code" and edited.note == "방법 C2"
    assert "[/작업 메모]" in render_howtos(got)


def test_merge_howto_keeps_other_lines():
    from easywinwork.knowledge.rules import merge_howto

    old = "- 줄 읽기: pagedown\n  이어지는 설명\n- 바꾸기: Edit > Replace"
    assert merge_howto(old, "- 바꾸기 : Replace All → No results 확인") == "- 줄 읽기: pagedown\n  이어지는 설명\n- 바꾸기 : Replace All → No results 확인"
    assert merge_howto(old, "- 새 파일: File > New") == old + "\n- 새 파일: File > New"

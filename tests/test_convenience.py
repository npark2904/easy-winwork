"""편의 기능(자주 쓰는 요청 저장소, 대화 고정·검색, 설정값, 계획 먼저 보기, 일괄 진행 이벤트)의 AI 없는 시험."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import pytest  # noqa: E402

from easywinwork.agent import history as H  # noqa: E402
from easywinwork.agent.prompt import system_prompt  # noqa: E402
from easywinwork.agent.settings import Settings  # noqa: E402
from easywinwork.app.templates import MAX_ITEMS, MAX_TEXT, TemplateStore  # noqa: E402


# ------------------------------------------------------------------ 자주 쓰는 요청
def test_template_add_search_delete_and_persist(tmp_path):
    p = tmp_path / "t.json"
    st = TemplateStore(p)
    a = st.add("접수 입력", "엑셀의 접수 건을 Fiti에 등록해줘")
    b = st.add("", "오늘 접수된 건 조회해줘")
    assert b["name"].startswith("오늘 접수된")  # 이름이 없으면 글 앞부분
    assert [x["id"] for x in st.search("")] == [b["id"], a["id"]]  # 최신이 위
    assert [x["id"] for x in st.search("fiti")] == [a["id"]]  # 대소문자 무시, 본문도 검색
    assert TemplateStore(p).items == st.items  # 파일에 남았다
    assert st.delete(a["id"]) and not st.delete(a["id"])
    assert len(TemplateStore(p).items) == 1


def test_template_same_text_is_merged_and_limits(tmp_path):
    st = TemplateStore(tmp_path / "t.json")
    a = st.add("하나", "같은 글")
    b = st.add("이름 바꿈", "같은 글")
    assert a["id"] == b["id"] and len(st.items) == 1 and st.items[0]["name"] == "이름 바꿈"
    with pytest.raises(ValueError):
        st.add("x", "   ")
    with pytest.raises(ValueError):
        st.add("x", "가" * (MAX_TEXT + 1))
    for i in range(MAX_ITEMS - 1):
        st.add("n%d" % i, "글 %d" % i)
    with pytest.raises(ValueError):
        st.add("넘침", "한 개 더")


def test_template_broken_file_is_ignored(tmp_path):
    p = tmp_path / "t.json"
    p.write_text("{깨진 파일", encoding="utf-8")
    assert TemplateStore(p).items == []
    p.write_text(json.dumps([{"id": "a", "name": "n", "text": "t"}, {"x": 1}, "str"]), encoding="utf-8")
    assert [x["id"] for x in TemplateStore(p).items] == ["a"]


# ------------------------------------------------------------------ 대화 고정·검색
def _store(tmp_path):
    return H.HistoryStore(tmp_path / "h.db")


def test_pin_orders_conversations_first(tmp_path):
    st = _store(tmp_path)
    a, b, c = (st.new_conversation(t) for t in ("가", "나", "다"))
    for cid in (a, b, c):
        st.append(cid, "user", {"text": "x"})
        time.sleep(0.01)
    assert [x["id"] for x in st.conversations()] == [c, b, a]
    st.set_pinned(a, True)
    got = st.conversations()
    assert [x["id"] for x in got] == [a, c, b] and got[0]["pinned"] and not got[1]["pinned"]
    st.set_pinned(a, False)
    assert [x["id"] for x in st.conversations()][0] == c


def test_old_history_file_gets_pinned_column(tmp_path):
    import sqlite3

    p = tmp_path / "old.db"
    db = sqlite3.connect(str(p))
    db.executescript("CREATE TABLE conv(id TEXT PRIMARY KEY, created REAL, updated REAL, title BLOB);"
                     "CREATE TABLE item(n INTEGER PRIMARY KEY AUTOINCREMENT, conv TEXT, ts REAL, kind TEXT, data BLOB);")
    db.execute("INSERT INTO conv VALUES('o1', 1, 1, ?)", (H._seal("옛 대화"),))
    db.commit()
    db.close()
    st = H.HistoryStore(p)  # 열 때 칸이 덧붙는다
    got = st.conversations()
    assert got[0]["id"] == "o1" and got[0]["pinned"] is False
    st.set_pinned("o1", True)
    assert st.conversations()[0]["pinned"] is True


def test_search_finds_title_and_encrypted_text_only_in_user_and_ai(tmp_path):
    st = _store(tmp_path)
    a = st.new_conversation("월간 보고")
    b = st.new_conversation("다른 일")
    c = st.new_conversation("세번째")
    st.append(b, "user", {"text": "KS K 0850 시험 접수해줘"})
    st.append(b, "ai", {"text": "접수했습니다"})
    st.append(c, "tool", {"name": "set_field", "ok": True})
    st.append(c, "card", {"question": "비밀키워드 확인?"})
    assert st.search("월간") == {a}
    assert st.search("ks k 0850") == {b}  # 대소문자 무시
    assert st.search("접수했") == {b}
    assert st.search("비밀키워드") == set()  # 카드·도구 기록은 검색 대상이 아니다
    assert st.search("   ") == set()
    # 파일에는 글이 평문으로 남지 않는다
    raw = (tmp_path / "h.db").read_bytes()
    assert "KS K 0850".encode() not in raw


# ------------------------------------------------------------------ 설정·프롬프트
def test_new_settings_defaults_and_roundtrip(tmp_path):
    s = Settings()
    assert (s.font_scale, s.always_on_top, s.notify, s.plan_first) == (100, False, True, False)
    p = tmp_path / "s.json"
    s2 = Settings(font_scale=130, always_on_top=True, notify=False, plan_first=True, theme="system")
    s2.save(p)
    got = Settings.load(p)
    assert (got.font_scale, got.always_on_top, got.notify, got.plan_first, got.theme) == (130, True, False, True, "system")


def test_plan_first_section_only_when_asked():
    base = system_prompt("대상")
    plan = system_prompt("대상", plan_first=True)
    assert plan != base and len(plan) > len(base)
    assert "계획 먼저" in plan and "propose_plan" in plan and "계획 먼저" not in base
    assert system_prompt("대상", plan_first=False) == base


# ------------------------------------------------------------------ 일괄 진행 이벤트
def test_batch_emits_progress_events(tmp_path):
    from test_attach_batch import ROWS, approve_batch, enter, register, setup

    ex, io, w, store = setup(tmp_path)
    approve_batch(ex)
    prog = [e.data for e in io.events if e.kind == "progress"]
    assert prog == [{"done": 0, "total": 3, "label": "등록"}]
    for i in range(2):
        enter(ex, i)
        assert register(ex)["ok"]
    prog = [e.data for e in io.events if e.kind == "progress"]
    assert [(p["done"], p["total"]) for p in prog] == [(0, 3), (1, 3), (2, 3)]
    assert len(ROWS) == 3

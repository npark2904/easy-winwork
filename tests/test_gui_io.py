"""GuiIO(카드 관리)와 대화 기록 저장소 시험. Qt·AI·워커 없이 돈다."""
from __future__ import annotations

import threading
import time

import pytest

from easywinwork.agent import events as E
from easywinwork.agent.gui_io import CANCELLED_TEXT, GuiIO
from easywinwork.agent.history import HistoryRecorder, HistoryStore
from easywinwork.agent.types import Event, PickRequest


class Sink:
    def __init__(self):
        self.events: list[Event] = []

    def __call__(self, ev):
        self.events.append(ev)

    def kinds(self):
        return [e.kind for e in self.events]

    def wait_card(self, kind, timeout=3):
        t0 = time.time()
        while time.time() - t0 < timeout:
            for e in self.events:
                if e.kind == kind:
                    return e.data["card_id"]
            time.sleep(0.01)
        raise AssertionError("카드 이벤트가 오지 않음: " + kind)


def _in_thread(fn, *a):
    box = {}
    t = threading.Thread(target=lambda: box.update(r=fn(*a)))
    t.start()
    return t, box


def test_ask_answer():
    sink = Sink()
    io = GuiIO(sink)
    t, box = _in_thread(io.ask, "어느 것?", ["A", "B"])
    cid = sink.wait_card(E.ASK)
    assert io.answer(cid, "B")
    t.join(3)
    assert box["r"] == "B"
    assert sink.events[-1].kind == E.CARD_STATE and sink.events[-1].data["state"] == "answered"


def test_second_answer_is_ignored():
    sink = Sink()
    io = GuiIO(sink)
    t, box = _in_thread(io.ask, "q", [])
    cid = sink.wait_card(E.ASK)
    assert io.answer(cid, "첫째") is True
    assert io.answer(cid, "둘째") is False
    t.join(3)
    assert box["r"] == "첫째"


def test_approve_and_decline_with_feedback():
    sink = Sink()
    io = GuiIO(sink)
    t, box = _in_thread(io.approve, "등록할까요?", ["a: 1"])
    cid = sink.wait_card(E.APPROVE)
    assert io.decide(cid, False, "값이 틀림")
    t.join(3)
    assert box["r"] == (False, "값이 틀림")
    assert "거절: 값이 틀림" in sink.events[-1].data["summary"]


def test_approve_expires():
    sink = Sink()
    io = GuiIO(sink, approve_ttl=0.15)
    ok, why = io.approve("등록?", [])
    assert ok is False and "시간" in why
    assert sink.events[-1].data["state"] == "expired"
    cid = sink.events[0].data["card_id"]
    assert io.decide(cid, True) is False  # 만료된 카드는 승인해도 소용없다


def test_stop_cancels_all_open_cards():
    sink = Sink()
    io = GuiIO(sink)
    t1, b1 = _in_thread(io.ask, "q", [])
    t2, b2 = _in_thread(io.approve, "x", [])
    sink.wait_card(E.ASK)
    sink.wait_card(E.APPROVE)
    assert io.stop() == 2
    t1.join(3), t2.join(3)
    assert b1["r"] == CANCELLED_TEXT
    assert b2["r"][0] is False
    assert not io.broker.active_ids()


def test_pick_round_trip_and_cancel():
    sink = Sink()
    io = GuiIO(sink)
    req = PickRequest("'납기일' 어느 칸?", reason="not_found",
                      candidates=[{"id": "k1", "label": "접수일자", "kind": "date"}])
    t, box = _in_thread(io.pick, req)
    cid = sink.wait_card(E.PICK)
    assert sink.events[0].data["candidates"][0]["id"] == "k1"
    io.pick_result(cid, "picked", candidate_id="k1", name="납기일", remember=True)
    t.join(3)
    r = box["r"]
    assert (r.status, r.candidate_id, r.name, r.remember) == ("picked", "k1", "납기일", True)

    sink2 = Sink()
    io2 = GuiIO(sink2)
    t, box = _in_thread(io2.pick, req)
    sink2.wait_card(E.PICK)
    io2.stop()
    t.join(3)
    assert box["r"].status == "cancelled"
    with pytest.raises(ValueError):
        io2.pick_result("x", "엉뚱한값")


def test_events_are_json_serializable():
    with pytest.raises(TypeError):
        E.make(E.NOTICE, text=object())
    assert E.make(E.NOTICE, level="warn", text="한도").data["text"] == "한도"


# ------------------------------------------------------------------ 대화 기록
@pytest.fixture
def store(tmp_path):
    s = HistoryStore(tmp_path / "h" / "history.db")
    yield s
    s.close()


def test_history_roundtrip_and_encrypted_at_rest(store):
    cid = store.new_conversation()
    store.append(cid, "user", {"text": "비밀직원홍길동 접수해줘"})
    assert store.load(cid)[0]["data"]["text"] == "비밀직원홍길동 접수해줘"
    store.close()
    raw = store.path.read_bytes()
    assert "비밀직원홍길동".encode("utf-8") not in raw  # 디스크에는 평문이 없다
    s2 = HistoryStore(store.path)
    assert s2.load(cid)[0]["data"]["text"] == "비밀직원홍길동 접수해줘"  # 다시 열어도 읽힘
    s2.close()


def test_recorder_keeps_only_safe_parts(store):
    cid = store.new_conversation()
    rec = HistoryRecorder(store, cid)
    rec(E.make(E.TURN_START, turn_id="t1", text="TEST-001 입력", attachments=[{"name": "a.xlsx", "path": "C:/x/a.xlsx"}]))
    rec(E.make(E.TOOL_START, name="set_field", args={"value": "비밀값"}))
    rec(E.make(E.TOOL_END, name="set_field", ok=True, elapsed=0.1, summary="비밀값 입력됨"))
    rec(E.make(E.TEXT_DELTA, msg_id="m1", delta="입력"))
    rec(E.make(E.TEXT_DELTA, msg_id="m1", delta="했습니다"))
    rec(E.make(E.TEXT_END, msg_id="m1"))
    rec(E.make(E.PICK, card_id="c1", question="어느 칸?", reason="not_found",
               candidates=[], screenshot={"mime": "image/png", "b64": "AAAA"}))
    rec(E.card_state("c1", "answered", "지정: 납기일"))
    items = store.load(cid)
    kinds = [i["kind"] for i in items]
    assert kinds == ["user", "tool", "ai", "card"]
    assert items[0]["data"]["attachments"] == ["a.xlsx"]  # 경로·내용 없이 이름만
    assert items[1]["data"] == {"name": "set_field", "ok": True}  # 인자·결과 원문 없음
    assert items[2]["data"]["text"] == "입력했습니다"  # 스트리밍 조각이 한 말로 합쳐짐
    assert "screenshot" not in items[3]["data"] and items[3]["data"]["summary"] == "지정: 납기일"
    assert store.conversations()[0]["title"] == "TEST-001 입력"


def test_recorder_disabled_writes_nothing(store):
    cid = store.new_conversation()
    rec = HistoryRecorder(store, cid, enabled=False)
    rec(E.make(E.TURN_START, turn_id="t", text="x", attachments=[]))
    assert store.load(cid) == []


def test_purge_and_delete(store):
    old = store.new_conversation("옛 대화")
    new = store.new_conversation("새 대화")
    store.append(old, "user", {"text": "a"})
    store.append(new, "user", {"text": "b"})
    store._db.execute("UPDATE conv SET updated=? WHERE id=?", (time.time() - 40 * 86400, old))
    store._db.commit()
    assert store.purge(30) == 1
    assert [c["id"] for c in store.conversations()] == [new]
    assert store.load(old) == []
    store.delete(new)
    assert store.conversations() == []
    store.append(store.new_conversation(), "user", {"text": "c"})
    store.delete_all()
    assert store.conversations() == []


def test_save_file_card_then_chooser_copies(tmp_path):
    src = tmp_path / "결과.csv"
    src.write_text("a,b\n1,2\n", encoding="utf-8")
    dest = tmp_path / "내가고른.csv"
    sink = Sink()
    io = GuiIO(sink)
    io.save_chooser = lambda name: str(dest) if name == "결과.csv" else None
    t, box = _in_thread(io.save_file, src, "결과.csv")
    cid = sink.wait_card(E.APPROVE)
    card = [e for e in sink.events if e.kind == E.APPROVE][0].data
    assert "결과.csv" in card["title"] and card["danger"] is False
    assert io.decide(cid, True)
    t.join(3)
    assert box["r"] == str(dest) and dest.read_text(encoding="utf-8") == "a,b\n1,2\n"


def test_save_file_declined_or_dialog_cancelled_saves_nothing(tmp_path):
    src = tmp_path / "x.csv"
    src.write_text("1", encoding="utf-8")
    for approve, chooser in ((False, lambda n: str(tmp_path / "no.csv")), (True, lambda n: None), (True, None)):
        sink = Sink()
        io = GuiIO(sink)
        io.save_chooser = chooser
        t, box = _in_thread(io.save_file, src, "x.csv")
        cid = sink.wait_card(E.APPROVE)
        io.decide(cid, approve, "")
        t.join(3)
        assert box["r"] is None
    assert not (tmp_path / "no.csv").exists()

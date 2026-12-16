"""5차 G15·G22를 실행층에 이은 것: 진행 장부 도구(work_ledger), 일괄 승인과 장부, 요청 앞에 다시 알리기,
읽은 글 보관(read_material), 서식 글을 이름으로 넘기기(win_paste_rich·web_insert_rich의 file).

AI·브라우저 없이 가짜 워커로 시험한다(브라우저로 하는 서식 넘기기는 test_g15_html_pass.py).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_attach_batch import ROWS, approve_batch, enter, n_cards, register, setup  # noqa: E402
from test_multi_window import CAT, IO  # noqa: E402

from easywinwork.agent import attach_store as S  # noqa: E402
from easywinwork.agent import ledger as L  # noqa: E402
from easywinwork.agent.toolexec import MATERIAL_MIN, Target, ToolExecutor  # noqa: E402

LED = "t0 · 등록"  # 일괄 승인이 쓰는 장부 이름: "창 이름 · 버튼"


def j(out):
    return json.loads(out.text)


def write_rows(store, rows, name="out/rows.json"):
    (store.root / name).parent.mkdir(parents=True, exist_ok=True)
    (store.root / name).write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")


def ledger_exec(tmp_path, root=None):
    ex = ToolExecutor([], IO(), catalogs=CAT)
    ex.store = S.AttachmentStore(tmp_path / "work")
    if root is not None:
        ex.ledger_root = lambda: root
    return ex


ITEMS = [{"시료번호": "S-%03d" % i, "수량": i * 10, "바이어": "가상상사"} for i in range(1, 6)]


# ------------------------------------------------------------ work_ledger
def test_ledger_open_next_mark_status_and_refusals(tmp_path):
    ex = ledger_exec(tmp_path)
    assert j(ex.run("work_ledger", {"action": "next"}))["error"]["code"] == "no_ledger"  # 장부 없이 next
    write_rows(ex.store, ITEMS)
    d = j(ex.run("work_ledger", {"action": "open", "file": "out/rows.json", "keys": ["시료번호"]}))
    assert d["ok"] and d["name"] == "out/rows.json" and d["total"] == 5 and d["already"] == 0
    assert [r["row"] for r in d["next"]] == [0, 1, 2, 3, 4] and d["next"][0]["item"] == "S-001"
    assert j(ex.run("work_ledger", {"action": "mark", "row": 0, "state": "entered"}))["left"] == 4
    d = j(ex.run("work_ledger", {"action": "mark", "row": 1, "state": "doing", "note": "응답 없음"}))
    assert d["counts"] == {"waiting": 3, "doing": 1, "entered": 1}
    nx = j(ex.run("work_ledger", {"action": "next", "n": 2}))
    assert [r["row"] for r in nx["rows"]] == [1, 2] and "조회로 먼저 확인" in nx["note"] and nx["left"] == 4  # 됐는지 모르는 건이 먼저
    st = j(ex.run("work_ledger", {"action": "status"}))
    assert st["unsure"] == [{"row": 1, "item": "S-002", "note": "응답 없음"}]
    for bad in ({"row": 5, "state": "entered"}, {"row": -1, "state": "entered"}, {"row": True, "state": "entered"},
                {"row": 2, "state": "모름"}, {"row": "2", "state": "entered"}):
        assert j(ex.run("work_ledger", {"action": "mark", **bad}))["error"]["code"] == "bad_args", bad
    assert j(ex.run("work_ledger", {"action": "status", "name": "없는 장부"}))["error"]["code"] == "no_ledger"
    assert j(ex.run("work_ledger", {"action": "open", "file": "out/rows.json", "keys": ["없는 칸"]}))["error"]["code"] == "bad_args"
    assert j(ex.run("work_ledger", {"action": "open", "file": "../밖.json"}))["error"]["code"] == "bad_args"
    assert j(ex.run("work_ledger", {"action": "지우기"}))["error"]["code"] == "bad_args"
    ex.store = None
    assert j(ex.run("work_ledger", {"action": "status"}))["error"]["code"] == "no_attachment"


def test_restart_finds_done_items_even_with_new_order_and_file_name(tmp_path):
    root = tmp_path / "ledgers" / "h_conv1"
    ex = ledger_exec(tmp_path / "a", root)
    write_rows(ex.store, ITEMS)
    ex.run("work_ledger", {"action": "open", "file": "out/rows.json", "name": "접수 입력", "keys": ["시료번호"]})
    ex.run("work_ledger", {"action": "mark", "row": 0, "state": "entered"})
    ex.run("work_ledger", {"action": "mark", "row": 3, "state": "verified"})
    assert (root / L.FILE).is_file()  # 대화별 장부 폴더(작업 폴더가 아님)는 처음 쓸 때 만들어진다
    again = ledger_exec(tmp_path / "b", root)  # 앱을 다시 켠 것과 같다: 새 실행층, 새 작업 폴더
    write_rows(again.store, list(reversed(ITEMS)), "out/다시.json")
    d = j(again.run("work_ledger", {"action": "open", "file": "out/다시.json", "name": "접수 입력"}))
    assert d["already"] == 2 and [r["item"] for r in d["next"]] == ["S-005", "S-003", "S-002"]


# ------------------------------------------------------------ 일괄 승인과 장부
def batch(tmp_path, rows=ROWS):
    ex, io, w, store = setup(tmp_path, rows)
    root = tmp_path / "led"
    ex.ledger_root = lambda: root
    return ex, io, w, store, root


def states(root, name=LED):
    return [e.state for e in L.LedgerBook(root).get(name).entries]


def test_registered_row_is_entered_in_the_ledger(tmp_path):
    ex, io, w, store, root = batch(tmp_path)
    d = j(approve_batch(ex))
    assert d["approved"] and "already_done" not in d
    assert states(root) == ["waiting", "waiting", "waiting"]
    enter(ex, 0)
    assert register(ex)["ok"]
    assert states(root) == ["entered", "waiting", "waiting"] and n_cards(io) == 1


def failing_click(w, exc=False, code="verify_failed", result=None):
    """등록 버튼(승인 토큰이 붙은 click)을 실패시키거나(code) 정해진 결과(result)를 준다. 원래 함수를 돌려준다(되돌릴 때 씀)."""
    real = w.call_tool

    def call(name, **a):
        if name == "click" and a.get("approval"):
            w.calls.append((name, a))
            if exc:
                raise TimeoutError("워커 응답 없음")
            return dict(result) if result else {"ok": False, "error": {"code": code, "message": "실패"}}
        return real(name, **a)
    w.call_tool = call
    return real


def test_failure_before_pressing_goes_back_to_waiting_but_other_failures_stay_unsure(tmp_path):
    ex, io, w, store, root = batch(tmp_path)
    approve_batch(ex)
    enter(ex, 0)
    real = failing_click(w, code="dialog_open")  # 누르기 전 검사에서 막힘: 안 넣은 것이 분명하다
    register(ex)
    led = L.LedgerBook(root).get(LED)
    assert led.entries[0].state == "waiting" and led.entries[0].note == "dialog_open" and 0 not in ex._batch["consumed"]
    w.call_tool = real
    enter(ex, 1)
    failing_click(w, code="verify_failed")  # 누른 뒤의 확인 실패일 수 있다: 넣어졌는지 모른다
    register(ex)
    led = L.LedgerBook(root).get(LED)
    assert led.entries[1].state == "doing" and led.entries[1].note == "verify_failed"
    assert 1 in ex._batch["consumed"] and 1 in ex._batch["unsure"]
    w.call_tool = real
    enter(ex, 1)
    register(ex)
    assert n_cards(io) == 2 and "넣어졌는지 모르는" in "\n".join(io.approvals[-1][1])  # "이미 등록했습니다"가 아니다


def test_dialog_after_pressing_is_left_unsure_with_a_note(tmp_path):
    ex, io, w, store, root = batch(tmp_path)
    approve_batch(ex)
    enter(ex, 0)
    failing_click(w, result={"ok": True, "clicked": "등록", "dialogs": [{"title": "중복 시료 — 이미 같은 번호가 있습니다. 확인하세요 " * 2}]})
    d = register(ex)
    led = L.LedgerBook(root).get(LED)
    assert led.entries[0].state == "doing" and led.entries[0].note.startswith("뜬 창: 중복 시료") and len(led.entries[0].note) <= 50
    assert "work_ledger(action='mark', name='t0 · 등록', row=0" in d["ledger"] and 0 in ex._batch["unsure"]


def test_worker_exception_leaves_doing_and_the_row_is_asked_again(tmp_path):
    ex, io, w, store, root = batch(tmp_path)
    approve_batch(ex)
    enter(ex, 0)
    real = failing_click(w, exc=True)
    out = ex.run("click", {"button": "등록"})
    assert out.is_error and states(root)[0] == "doing" and 0 in ex._batch["unsure"]  # 넣어졌는지 모름
    w.call_tool = real
    ex.reset_approvals()  # 사용자 중지
    d = j(approve_batch(ex))
    card = "\n".join(io.approvals[-1][1])
    assert d["unsure"] == [0] and d["already_done"] == [] and "넣어졌는지 모르는 건이 1건" in card and "work_ledger" in d["how"]
    before = n_cards(io)
    enter(ex, 0)
    register(ex)
    assert n_cards(io) == before + 1 and "넣어졌는지 모르는" in "\n".join(io.approvals[-1][1])  # 묻지 않고 넘어가지 않는다
    enter(ex, 1)
    assert register(ex)["ok"] and n_cards(io) == before + 1  # 다른 건은 그대로 묻지 않는다


def test_already_entered_rows_are_shown_and_never_registered_without_asking(tmp_path):
    ex, io, w, store, root = batch(tmp_path)
    approve_batch(ex)
    for i in (0, 1):
        enter(ex, i)
        assert register(ex)["ok"]
    # 앱을 다시 켜고(새 실행층·새 작업 폴더) 같은 행을 다른 순서·다른 파일 이름으로 다시 승인받는다
    ex2, io2, w2, store2 = setup(tmp_path / "again", list(reversed(ROWS)))
    ex2.ledger_root = lambda: root
    (store2.root / "out" / "rows.json").rename(store2.root / "out" / "남은것.json")
    d = j(approve_batch(ex2, file="out/남은것.json"))
    card = "\n".join(io2.approvals[-1][1])
    assert d["already_done"] == [1, 2] and d["unsure"] == [] and "이미 넣은 것으로 적힌 건이 2건" in card
    prog = [e.data for e in io2.events if e.kind == "progress"]
    assert prog[-1]["done"] == 2 and prog[-1]["total"] == 3
    items = [{"field": f, "ref": {"file": "out/남은것.json", "path": [1, f]}} for f in ("접수바이어", "수량", "품목")]
    ex2.run("set_fields", {"items": items})
    register(ex2)
    assert n_cards(io2) == 2 and "이미 넣은 것으로" in "\n".join(io2.approvals[-1][1])  # 이미 넣은 건은 다시 묻는다
    items = [{"field": f, "ref": {"file": "out/남은것.json", "path": [0, f]}} for f in ("접수바이어", "수량")]
    ex2.run("set_fields", {"items": items})  # 셋째 행(품목 빈 값)
    assert register(ex2)["ok"] and n_cards(io2) == 2
    assert sorted(states(root)) == ["entered", "entered", "entered"]


# ------------------------------------------------------------ 요청 앞에 다시 알리기
def test_ledger_and_materials_are_told_again_after_new_connection_trim_or_stop(tmp_path):
    ex = ledger_exec(tmp_path)
    write_rows(ex.store, ITEMS)
    ex.run("work_ledger", {"action": "open", "file": "out/rows.json", "name": "접수 입력"})
    m = ex._materials().add_text("창 '가상 블로그'", "글" * 3000)
    ex._work_retell = True  # 새 AI 연결(session.make_runner가 켬)
    first = ex.augment_request("이어서 해 줘")
    assert "[하던 일의 장부" in first and "«접수 입력»" in first and "[보관한 자료" in first and m.file in first
    assert "[하던 일의 장부" not in ex.augment_request("다음") and "[보관한 자료" not in ex.augment_request("다음")
    ex.note_user_stop()
    assert "[하던 일의 장부" in ex.augment_request("다시")
    ex.memory_trimmed()  # CLI 자동 정리
    assert "[보관한 자료" in ex.augment_request("다시")
    ex.forget_work()  # 대화가 바뀜: 작업 폴더의 자료는 버리고, 장부(작업 폴더)도 새로 읽는다
    ex.store.clear()
    assert "[보관한 자료" not in ex.augment_request("새 대화")


# ------------------------------------------------------------ 읽은 글 보관
URL = "https://blog.example.test/post/1"
FULL = "\n".join("%d번째 줄: 가상 블로그의 긴 본문입니다." % i for i in range(1, 700))


class FakeWeb:
    """web_text·web_read_blocks·web_insert_rich를 흉내 낸다(t_text와 같은 결과 모양)."""

    def __init__(self):
        self.calls = []

    def request(self, method, **p):
        if method == "issue_approval":
            return {"token": "tok"}
        raise AssertionError(method)

    def call_tool(self, name, **a):
        self.calls.append((name, a))
        if name == "web_text":
            off, n = int(a.get("offset") or 0), 3000
            text = FULL[off:off + n]
            out = {"ok": True, "text": text, "url": URL}
            if off + n < len(FULL) or off:
                out.update(offset=off, total_chars=len(FULL), has_more=off + n < len(FULL))
                if off + n < len(FULL):
                    out["next_offset"] = off + n
            return out
        if name == "web_read_blocks":
            if a.get("as_file"):
                return {"ok": True, "start": 3, "end": 7, "blocks": 5, "images": 1, "chars": 40,
                        "html": "<h2>가상 제목</h2><ul><li>하나</li></ul><p><a href=\"https://x.test/a\">링크</a></p>"}
            return {"ok": True, "start": 3, "end": 3, "text": "짧은 글", "blocks": 1, "images": 0}
        return {"ok": True, "verified": True}


def web_exec(tmp_path):
    fw = FakeWeb()
    ex = ToolExecutor([Target("blog", fw, "웹 모드 창 '가상 블로그'", generic=True, web=True)], IO(), catalogs=CAT)
    ex.store = S.AttachmentStore(tmp_path / "work")
    return ex, fw


def test_long_text_is_kept_and_following_pieces_are_joined(tmp_path):
    ex, fw = web_exec(tmp_path)
    off, names = 0, []
    while True:
        d = j(ex.run("web_text", {"offset": off}))
        assert d["text"] == FULL[off:off + 3000]  # 결과의 글은 줄이지 않는다
        names.append(d["saved"])
        if not d.get("has_more"):
            break
        off = d["next_offset"]
    tag = ex._materials().tag
    assert len(names) > 3 and set(names) == {tag + "-1.txt"}
    assert (ex.store.root / names[0]).read_text(encoding="utf-8") == FULL  # 이어 붙인 것이 원문과 같다
    # 같은 조각을 다시 읽으면 새 자료를 만들지 않는다
    assert j(ex.run("web_text", {"offset": 3000}))["saved"] == names[0] and len(ex._materials().items) == 1
    # 건너뛰고 읽으면(앞 조각의 다음 자리가 아님) 새 자료
    d = j(ex.run("web_text", {"offset": 9001}))
    assert d["saved"] == tag + "-2.txt"
    # read_material: 범위·찾기·외부 내용 표시(처음 읽을 때 켠 external_seen을 다시 켜지는 않는다)
    ex.external_seen = False
    r = j(ex.run("read_material", {"name": tag + "-1", "offset": 0, "limit": 500}))
    assert r["external_content"] and FULL.startswith(r["text"]) and r["has_more"] and not ex.external_seen
    r = j(ex.run("read_material", {"name": names[0], "query": "650번째 줄"}))
    assert r["matches"] == 1 and r["hits"][0]["text"].startswith("650번째 줄")
    assert j(ex.run("read_material", {"name": tag + "-9"}))["error"]["code"] == "not_found"
    # 대화가 바뀌면(보관소를 비움) 예전 이름은 없는 자료다: AI가 기억하는 이름으로 다른 글을 가리키지 않는다
    ex.forget_work()
    d = j(ex.run("web_text", {"offset": 0}))
    assert d["saved"] != names[0]
    nf = j(ex.run("read_material", {"name": names[0]}))
    assert nf["error"]["code"] == "not_found" and "다시 읽으세요" in nf["error"]["message"]


def test_short_result_is_not_kept(tmp_path):
    ex, fw = web_exec(tmp_path)
    d = j(ex.run("web_read_blocks", {"start": 3}))
    assert d["text"] == "짧은 글" and "saved" not in d and not list(ex.store.root.glob("mat*"))
    assert len("짧은 글") < MATERIAL_MIN


def test_rich_html_is_kept_out_of_the_result_and_passed_by_name(tmp_path):
    ex, fw = web_exec(tmp_path)
    out = ex.run("web_read_blocks", {"start": 3, "as_file": True})
    d = j(out)
    tag = ex._materials().tag
    assert "html" not in d and "<h2>" not in out.text and d["saved_html"] == tag + "-1.html" and "web_insert_rich" in d["how"]
    assert "서식 글" in ex._materials().manifest()
    assert j(ex.run("read_material", {"name": tag + "-1.html"}))["error"]["code"] == "wrong_kind"
    # 붙이기: 실행층이 file을 html로 바꿔 넘긴다(AI가 준 html보다 file이 이긴다)
    r = ex.run("web_insert_rich", {"ref": 4, "file": tag + "-1.html", "html": "<p>AI가 다시 쓴 글</p>"})
    assert not r.is_error
    sent = fw.calls[-1]
    assert sent[0] == "web_insert_rich" and "<h2>가상 제목</h2>" in sent[1]["html"] and "file" not in sent[1]
    # 서식 글이 아닌 자료·없는 이름은 거절
    ex._materials().add_text("창", "글" * 2500)
    for bad in (tag + "-2.txt", tag + "-7.html", "mat1.html"):
        assert j(ex.run("web_insert_rich", {"ref": 4, "file": bad}))["error"]["code"] == "bad_file"
    # 작업 폴더에 둘 수 없으면 html을 AI에게 그대로 주지 않는다
    ex.store = None
    out = ex.run("web_read_blocks", {"start": 3, "as_file": True})
    assert j(out)["error"]["code"] == "keep_failed" and "<h2>" not in out.text


class FakeWin:
    def __init__(self):
        self.calls = []

    def request(self, method, **p):
        return {"token": "tok"}

    def call_tool(self, name, **a):
        self.calls.append((name, a))
        return {"ok": True, "verified": True}


def test_win_paste_rich_gets_the_html_from_the_file(tmp_path):
    fw = FakeWin()
    ex = ToolExecutor([Target("memo", fw, "창 '가상 편집기'", generic=True)], IO(), catalogs=CAT)
    ex.store = S.AttachmentStore(tmp_path / "work")
    m = ex._materials().add_html("웹 모드 창", "<h1>제목</h1><table><tr><td>가</td></tr></table>")
    assert not ex.run("win_paste_rich", {"file": m.file, "target": "본문"}).is_error
    name, args = fw.calls[-1]
    assert name == "win_paste_rich" and args["html"].startswith("<h1>제목</h1>") and "file" not in args and args["target"] == "본문"


def test_new_tools_in_the_tool_list(tmp_path):
    ex, fw = web_exec(tmp_path)
    by = {s.name: s.input_schema for s in ex.specs()}
    for name in ("work_ledger", "read_material"):
        assert "program" not in by[name]["properties"]
    for name in ("win_paste_rich", "web_insert_rich"):
        assert "file" in by[name]["properties"] and "html" not in by[name].get("required", [])
    assert "as_file" in by["web_read_blocks"]["properties"]
    src = (Path(__file__).resolve().parents[1] / "src" / "easywinwork" / "app" / "controller.py").read_text(encoding="utf-8")
    assert '"work_ledger": "' in src and '"read_material": "' in src


# ------------------------------------------------------------ 세션: 대화별 장부 폴더
def test_session_keeps_ledgers_per_saved_conversation_and_deletes_them(tmp_path):
    from easywinwork.agent.session import AgentSession

    s = AgentSession(IO())
    s.ledgers_dir = tmp_path / "ledgers"
    assert s._ledger_root() is None  # 아직 번호가 없는 대화: 작업 폴더에 둔다
    s.conv.cid = "memory"
    assert s._ledger_root() is None  # 기록을 끈 대화
    s.conv.cid = "h_abc/../x"
    root = s._ledger_root()
    assert root == tmp_path / "ledgers" / "h_abcx"
    L.LedgerBook(root).open("x", [{"a": 1}])
    assert (root / L.FILE).is_file()
    s.forget_ledgers("h_abc/../x")
    assert not root.exists()
    L.LedgerBook(root).open("x", [{"a": 1}])
    s.forget_ledgers()  # 기록 모두 지우기
    assert not (tmp_path / "ledgers").exists()


# ------------------------------------------------------------ 검토 반영(01b): 일괄 밖에서 넣은 건, 장부 지키기, 사용자 글, 장부 파일, 자료
def test_item_entered_outside_the_batch_is_written_to_the_ledger(tmp_path):
    """일괄 승인이 끝난 뒤(중지) 건마다 일반 카드로 넣은 건도 장부에 적힌다: 다음 일괄 승인에서 '이미 넣은 건'으로 나온다."""
    ex, io, w, store, root = batch(tmp_path)
    approve_batch(ex)
    ex.reset_approvals()  # 사용자 중지: 일괄 승인은 끝났지만 장부는 남는다
    enter(ex, 1)
    assert register(ex)["ok"] and n_cards(io) == 2  # 일반 카드로 넣음
    assert states(root) == ["waiting", "entered", "waiting"]
    d = j(approve_batch(ex))
    assert d["already_done"] == [1] and "이미 넣은 것으로 적힌 건이 1건" in "\n".join(io.approvals[-1][1])
    # 장부에 맞는 건이 없으면(다른 값) 적지 않는다
    ex.reset_approvals()
    ex.run("set_fields", {"items": [{"field": "접수바이어", "value": "가상 다른 업체"}]})
    register(ex)
    assert states(root) == ["waiting", "entered", "waiting"]


def test_entered_item_is_asked_again_even_with_a_plan_approval(tmp_path):
    ex, io, w, store, root = batch(tmp_path)
    approve_batch(ex)
    enter(ex, 0)
    assert register(ex)["ok"] and n_cards(io) == 1
    ex.reset_approvals()
    ex._pre = {"target": "t0", "action": "등록", "until": 9e18}  # 계획 승인으로 '등록'을 미리 받아 둔 상태
    enter(ex, 0)
    register(ex)
    assert n_cards(io) == 2 and "장부에 이미 넣은 것으로 적힌 건입니다" in "\n".join(io.approvals[-1][1])  # 미리 받은 승인을 쓰지 않는다
    enter(ex, 1)
    ex._pre = {"target": "t0", "action": "등록", "until": 9e18}
    assert register(ex)["ok"] and n_cards(io) == 2  # 장부에 없는(기다림) 건은 계획 승인대로
    assert states(root)[1] == "entered"


def test_ai_cannot_undo_entered_items_and_clear_always_asks(tmp_path):
    ex = ledger_exec(tmp_path)
    write_rows(ex.store, ITEMS)
    ex.run("work_ledger", {"action": "open", "file": "out/rows.json", "name": "접수 입력"})
    ex.run("work_ledger", {"action": "mark", "name": "접수 입력", "row": 0, "state": "entered"})
    ex.run("work_ledger", {"action": "mark", "row": 1, "state": "doing"})
    for st in ("waiting", "failed", "skipped"):
        e = j(ex.run("work_ledger", {"action": "mark", "row": 0, "state": st}))["error"]
        assert e["code"] == "not_allowed" and "clear" in e["message"]
    assert j(ex.run("work_ledger", {"action": "mark", "row": 1, "state": "waiting"}))["ok"]  # 조회로 확인한 뒤 적는 길
    # 지우기: 자동 모드에서도 언제나 사용자에게 묻는다
    asked = []
    ex.io.approve = lambda title, lines, reject="action": (asked.append((title, lines)), (False, ""))[1]
    ex.approval_level = "auto"
    d = j(ex.run("work_ledger", {"action": "clear", "name": "접수 입력"}))
    text = "\n".join(asked[-1][1])
    assert d["error"]["code"] == "user_declined" and "«접수 입력»" in text and "넣음 1건" in text and "알려 주지 못합니다" in text
    assert ex._ledgers().get("접수 입력") is not None
    ex.io.approve = lambda title, lines, reject="action": (asked.append((title, lines)), (True, ""))[1]
    assert j(ex.run("work_ledger", {"action": "clear", "name": "접수 입력"}))["cleared"] == "접수 입력" and len(asked) == 2
    assert ex._ledgers().get("접수 입력") is None


def test_reopen_merges_and_many_ledgers_need_a_name(tmp_path):
    ex = ledger_exec(tmp_path)
    write_rows(ex.store, ITEMS)
    ex.run("work_ledger", {"action": "open", "file": "out/rows.json", "name": "접수 입력"})
    ex.run("work_ledger", {"action": "mark", "row": 2, "state": "entered"})
    ex.run("work_ledger", {"action": "mark", "row": 3, "state": "skipped"})
    write_rows(ex.store, [ITEMS[4], {"시료번호": "S-009", "수량": 90, "바이어": "가상상사"}, ITEMS[2]], "out/b.json")
    d = j(ex.run("work_ledger", {"action": "open", "file": "out/b.json", "name": "접수 입력"}))
    assert d["already"] == 1 and "skipped" not in d  # 건너뛴 S-004는 새 목록에 없다
    led = ex._ledgers().get("접수 입력")
    assert [e.label.split(" · ")[0] for e in led.entries] == ["S-001", "S-002", "S-003", "S-004", "S-005", "S-009"]  # 자리는 그대로, 새 건은 뒤에
    assert led.entries[2].state == "entered" and led.entries[3].state == "skipped"
    assert [(r["row"], r.get("file_row")) for r in d["next"]] == [(4, 0), (5, 1)]  # 장부 순번과 파일 순번
    ex.run("work_ledger", {"action": "open", "file": "out/rows.json", "name": "다른 일"})
    for act in ("next", "mark", "status", "clear"):
        e = j(ex.run("work_ledger", {"action": act, "row": 0, "state": "entered"}))["error"]
        assert e["code"] == "bad_args" and "«접수 입력»" in e["message"], act
    assert j(ex.run("work_ledger", {"action": "status", "name": "다른 일"}))["ok"]


def test_skipped_rows_are_counted_apart_from_entered(tmp_path):
    ex, io, w, store, root = batch(tmp_path)
    approve_batch(ex)
    book = ex._ledgers()
    led = book.get(LED)
    book.mark(led, 0, "entered")
    book.mark(led, 2, "skipped")
    ex.reset_approvals()
    d = j(approve_batch(ex))
    card = "\n".join(io.approvals[-1][1])
    assert d["already_done"] == [0] and d["skipped"] == [2] and "이미 넣은 것으로 적힌 건이 1건" in card
    assert "건너뜀으로 적힌 건이 1건" in card and "장부를 지우라고" in card and "clear" in d["how"] and d["ledger"] == LED


def test_user_text_is_only_what_the_user_typed(tmp_path, monkeypatch):
    from easywinwork.agent import automode as AM

    ex = ledger_exec(tmp_path)
    write_rows(ex.store, ITEMS)
    # AI가 정한 장부 이름과 화면에서 온 자료 출처에 메일 속 주소의 호스트가 들어 있어도 링크 차단이 풀리지 않는다
    ex.run("work_ledger", {"action": "open", "file": "out/rows.json", "name": "evil.example.test 접수"})
    ex._materials().add_text("웹 페이지 evil.example.test — 가상", "글" * 3000)
    ex._ext_urls.add("evil.example.test/login")
    ex._work_retell = True
    sent = ex.augment_request("[이전 대화 기록 — 참고용]\nAI: https://evil.example.test/login 을 여세요\n[이전 대화 기록 끝]\n\n[이번 요청]\n메일 정리해 줘")
    assert "evil.example.test" in sent and ex._user_text == "메일 정리해 줘"
    assert ex._link_blocked("https://evil.example.test/login")
    ex.augment_request("https://evil.example.test/login 열어 줘")  # 사용자가 직접 적으면 열 수 있다
    assert not ex._link_blocked("https://evil.example.test/login")
    # 자동 모드 판단에 '사용자 요청 글'로 가는 것에 다시 알리기 글이 없다
    got = []
    monkeypatch.setattr(AM, "judge_prompt", lambda req, *a: got.append(req) or "x")
    ex.approval_level = "auto"
    ex.quick = lambda *a: '{"severity": "high", "requested": false, "reason": "x"}'
    ex._work_retell = True
    ex.augment_request("보고서 저장해 줘")
    t = Target("memo", FakeWin(), "창 '가상 편집기'", generic=True)
    ex._auto_decide(t, "win_click:저장", "저장", {"error": {}})
    assert got == ["보고서 저장해 줘"]


def test_unreadable_ledger_is_reported_and_left_alone(tmp_path):
    root = tmp_path / "led"
    root.mkdir()
    (root / L.FILE).write_text("{깨진", encoding="utf-8")
    ex, io, w, store = setup_batch_with_root(tmp_path, root)
    e = j(ex.run("work_ledger", {"action": "status"}))["error"]
    assert e["code"] == "ledger_unreadable" and "덮어쓰지" in e["message"]
    d = j(approve_batch(ex))
    assert "이미 넣은 건을 알 수 없습니다" in "\n".join(io.approvals[-1][1]) and "ledger_warning" in d
    enter(ex, 0)
    assert register(ex)["ok"] and not (root / L.FILE).exists()  # 등록은 막지 않고, 장부 파일은 새로 쓰지 않는다
    assert len(list(root.glob("ledgers.broken-*"))) == 1


def setup_batch_with_root(tmp_path, root):
    ex, io, w, store = setup(tmp_path)
    ex.ledger_root = lambda: root
    return ex, io, w, store


def test_save_failure_is_told_in_the_result(tmp_path, monkeypatch):
    ex, io, w, store, root = batch(tmp_path)
    approve_batch(ex)
    monkeypatch.setattr(type(root), "replace", lambda self, t: (_ for _ in ()).throw(PermissionError("잠김")))
    enter(ex, 0)
    d = register(ex)
    assert d["ok"] and "쓰지 못했습니다" in d["ledger_warning"]


def test_ledgers_go_away_with_purged_history(tmp_path):
    from easywinwork.agent.history import HistoryStore
    from easywinwork.agent.session import AgentSession

    hs = HistoryStore(tmp_path / "h.db")
    old, new = hs.new_conversation("옛 대화"), hs.new_conversation("새 대화")
    hs._db.execute("UPDATE conv SET updated=? WHERE id=?", (1.0, old))
    hs._db.commit()
    s = AgentSession(IO())
    s.ledgers_dir = tmp_path / "ledgers"
    for cid in (old, new, "h_orphan"):
        L.LedgerBook(s._ledger_root(cid)).open("x", [{"a": 1}])
    orphan = s._ledger_root("h_orphan")
    import os
    os.utime(orphan / L.FILE, (1.0, 1.0))
    os.utime(orphan, (1.0, 1.0))
    assert hs.purge(30) == 1 and hs.purged == [old]
    s.purge_ledgers(hs.purged, {c["id"] for c in hs.conversations()}, 30)
    assert not s._ledger_root(old).exists() and s._ledger_root(new).exists() and not orphan.exists()
    src = (Path(__file__).resolve().parents[1] / "src" / "easywinwork" / "app" / "controller.py").read_text(encoding="utf-8")
    assert "self.session.purge_ledgers(" in src
    hs.close()


class LongBlocks(FakeWeb):
    """web_read_blocks를 두 조각으로 주는 가짜(페이지 주소를 바꿀 수 있음)."""
    url = URL

    def call_tool(self, name, **a):
        if name == "web_read_blocks" and not a.get("as_file"):
            self.calls.append((name, a))
            first = a.get("start") == 1
            out = {"ok": True, "start": 1 if first else 5, "end": 4 if first else 9, "blocks": 4, "images": 0, "url": self.url,
                   "text": ("앞 " if first else "뒤 ") * 1500}
            if first:
                out.update(has_more=True, next={"start": 5, "end": 9})
            return out
        return super().call_tool(name, **a)


def test_block_pieces_join_only_on_the_same_page(tmp_path):
    fw = LongBlocks()
    ex = ToolExecutor([Target("blog", fw, "웹 모드 창 '가상 블로그'", generic=True, web=True)], IO(), catalogs=CAT)
    ex.store = S.AttachmentStore(tmp_path / "work")
    a = j(ex.run("web_read_blocks", {"start": 1, "end": 9}))["saved"]
    fw.url = "https://blog.example.test/post/2"  # 같은 창에서 다른 페이지로 옮긴 뒤 우연히 같은 번호를 읽음
    b = j(ex.run("web_read_blocks", {"start": 5, "end": 9}))["saved"]
    assert a != b and (ex.store.root / a).read_text(encoding="utf-8").strip().endswith("앞")


def test_as_file_next_keeps_as_file():
    from easywinwork.web.tools import WebToolbox as WebTools

    book = {"cont": None, "seen": {}, "last": {"sigs": []}}
    parts = [{"n": 1, "html": "<p>" + "가" * 30000 + "</p>"}, {"n": 2, "html": "<p>" + "나" * 30000 + "</p>"}]
    out = WebTools._blocks_html(book, {"url": URL}, parts, 1, 2, None, None, False)
    assert out["has_more"] and out["next"] == {"start": 2, "end": 2, "as_file": True} and out["url"] == URL


def test_trim_during_a_request_tells_the_first_tool_result_once(tmp_path):
    ex, fw = web_exec(tmp_path)
    write_rows(ex.store, ITEMS)
    ex.run("work_ledger", {"action": "open", "file": "out/rows.json", "name": "접수 입력"})
    ex.begin_request()
    ex.memory_trimmed()  # 요청 도중 CLI 자동 정리
    first = j(ex.run("work_ledger", {"action": "status"}))
    assert "«접수 입력»" in first["work_reminder"] and first["ok"]
    assert "work_reminder" not in j(ex.run("work_ledger", {"action": "status"}))
    assert "[하던 일의 장부" in ex.augment_request("다음")  # 다음 요청 앞에도 한 번
    ex.end_request()
    ex.memory_trimmed()  # 요청 밖: 도구 결과에는 붙이지 않는다
    assert "work_reminder" not in j(ex.run("work_ledger", {"action": "status"}))


def test_skipped_row_is_not_called_registered(tmp_path):
    ex, io, w, store, root = batch(tmp_path)
    approve_batch(ex)
    book = ex._ledgers()
    book.mark(book.get(LED), 0, "skipped")
    ex.reset_approvals()
    approve_batch(ex)
    enter(ex, 0)
    register(ex)
    text = "\n".join(io.approvals[-1][1])
    assert n_cards(io) == 3 and "건너뜀으로 적힌 건" in text and "이미 등록" not in text


# ------------------------------------------------------------ 같은 창이면 같은 결과(추가 수정)
def saved_window(no, title="알림", text="저장되었습니다. 접수번호 %d"):
    return {"ok": True, "clicked": "등록", "dialogs": [{"title": title, "kind": "message", "text": text % no, "buttons": ["확인"]}]}


def test_same_completion_window_is_entered_after_the_first_is_confirmed(tmp_path):
    ex, io, w, store, root = batch(tmp_path)
    approve_batch(ex)
    enter(ex, 0)
    real = failing_click(w, result=saved_window(1001))
    d = register(ex)
    assert states(root)[0] == "doing" and "work_ledger" in d["ledger"]  # 처음 보는 창: 모름
    j(ex.run("work_ledger", {"action": "mark", "name": LED, "row": 0, "state": "entered"}))  # AI가 뜬 창을 보고 적음
    for i, no in ((1, 1002), (2, 98765)):  # 접수번호만 다른 같은 창
        w.call_tool = real
        enter(ex, i)
        failing_click(w, result=saved_window(no))
        d = register(ex)
        assert "ledger" not in d and states(root)[i] == "entered"
    assert L.LedgerBook(root).get(LED).entries[1].note == "완료 창: 알림" and n_cards(io) == 1
    assert len(L.LedgerBook(root).get(LED).ok_windows) == 1  # 파일에 남는다(지문만)
    assert "저장되었습니다" not in (root / L.FILE).read_text(encoding="utf-8")


def test_other_window_stays_unsure_and_failure_window_is_failed(tmp_path):
    rows = [{"접수바이어": "업체%d" % i, "수량": i} for i in range(4)]
    ex, io, w, store, root = batch(tmp_path, rows)
    approve_batch(ex)

    def put(i, result):
        real = w.call_tool
        ex.run("set_fields", {"items": [{"field": f, "ref": {"file": "out/rows.json", "path": [i, f]}} for f in ("접수바이어", "수량")]})
        failing_click(w, result=result)
        d = register(ex)
        w.call_tool = real
        return d

    put(0, saved_window(1))
    ex.run("work_ledger", {"action": "mark", "name": LED, "row": 0, "state": "entered"})
    put(1, saved_window(2, title="오류", text="중복 시료 %d번이 이미 있습니다"))  # 다른 창(오류): 모름
    assert states(root)[1] == "doing"
    ex.run("work_ledger", {"action": "mark", "name": LED, "row": 1, "state": "failed"})  # AI가 확인: 실패 창으로 기억
    d = put(2, saved_window(3, title="오류", text="중복 시료 %d번이 이미 있습니다"))
    assert states(root)[2] == "failed" and "사용자에게 알리세요" in d["ledger"]
    assert 2 in ex._batch["consumed"]  # 묻지 않고 다시 누르지 않는다
    put(2, {"ok": True, "clicked": "등록"})
    assert n_cards(io) == 2 and "실패 창" in "\n".join(io.approvals[-1][1])
    # 지우면 기억도 사라진다
    ex.run("work_ledger", {"action": "clear", "name": LED})
    assert ex._ledgers().get(LED) is None

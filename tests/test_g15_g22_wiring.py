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


def failing_click(w, exc=False):
    """등록 버튼(승인 토큰이 붙은 click)을 실패시킨다. 원래 함수를 돌려준다(되돌릴 때 씀)."""
    real = w.call_tool

    def call(name, **a):
        if name == "click" and a.get("approval"):
            w.calls.append((name, a))
            if exc:
                raise TimeoutError("워커 응답 없음")
            return {"ok": False, "error": {"code": "verify_failed", "message": "실패"}}
        return real(name, **a)
    w.call_tool = call
    return real


def test_worker_failure_puts_the_row_back_to_waiting(tmp_path):
    ex, io, w, store, root = batch(tmp_path)
    approve_batch(ex)
    enter(ex, 0)
    failing_click(w)
    register(ex)
    led = L.LedgerBook(root).get(LED)
    assert led.entries[0].state == "waiting" and led.entries[0].note == "verify_failed"


def test_worker_exception_leaves_doing_and_the_row_is_asked_again(tmp_path):
    ex, io, w, store, root = batch(tmp_path)
    approve_batch(ex)
    enter(ex, 0)
    real = failing_click(w, exc=True)
    out = ex.run("click", {"button": "등록"})
    assert out.is_error and states(root)[0] == "doing"  # 넣어졌는지 모름
    w.call_tool = real
    ex.reset_approvals()  # 사용자 중지
    d = j(approve_batch(ex))
    card = "\n".join(io.approvals[-1][1])
    assert d["unsure"] == [0] and d["already_done"] == [] and "넣어졌는지 모르는 건이 1건" in card and "work_ledger" in d["how"]
    before = n_cards(io)
    enter(ex, 0)
    register(ex)
    assert n_cards(io) == before + 1 and "넣어졌는지 모르는 건" in "\n".join(io.approvals[-1][1])  # 묻지 않고 넘어가지 않는다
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
    assert n_cards(io2) == 2 and "이미 등록" in "\n".join(io2.approvals[-1][1])  # 이미 넣은 건은 다시 묻는다
    items = [{"field": f, "ref": {"file": "out/남은것.json", "path": [0, f]}} for f in ("접수바이어", "수량")]
    ex2.run("set_fields", {"items": items})  # 셋째 행(품목 빈 값)
    assert register(ex2)["ok"] and n_cards(io2) == 2
    assert sorted(states(root)) == ["entered", "entered", "entered"]


# ------------------------------------------------------------ 요청 앞에 다시 알리기
def test_ledger_and_materials_are_told_again_after_new_connection_trim_or_stop(tmp_path):
    ex = ledger_exec(tmp_path)
    write_rows(ex.store, ITEMS)
    ex.run("work_ledger", {"action": "open", "file": "out/rows.json", "name": "접수 입력"})
    ex._materials().add_text("창 '가상 블로그'", "글" * 3000)
    ex._work_retell = True  # 새 AI 연결(session.make_runner가 켬)
    first = ex.augment_request("이어서 해 줘")
    assert "[하던 일의 장부" in first and "«접수 입력»" in first and "[보관한 자료" in first and "mat1.txt" in first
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
    assert len(names) > 3 and set(names) == {"mat1.txt"}
    assert (ex.store.root / "mat1.txt").read_text(encoding="utf-8") == FULL  # 이어 붙인 것이 원문과 같다
    # 건너뛰고 읽으면(앞 조각의 다음 자리가 아님) 새 자료
    d = j(ex.run("web_text", {"offset": 9000}))
    assert d["saved"] == "mat2.txt"
    # read_material: 범위·찾기·외부 내용 표시(처음 읽을 때 켠 external_seen을 다시 켜지는 않는다)
    ex.external_seen = False
    r = j(ex.run("read_material", {"name": "mat1", "offset": 0, "limit": 500}))
    assert r["external_content"] and FULL.startswith(r["text"]) and r["has_more"] and not ex.external_seen
    r = j(ex.run("read_material", {"name": "자료1", "query": "650번째 줄"}))
    assert r["matches"] == 1 and r["hits"][0]["text"].startswith("650번째 줄")
    assert j(ex.run("read_material", {"name": "mat9"}))["error"]["code"] == "not_found"


def test_short_result_is_not_kept(tmp_path):
    ex, fw = web_exec(tmp_path)
    d = j(ex.run("web_read_blocks", {"start": 3}))
    assert d["text"] == "짧은 글" and "saved" not in d and not list(ex.store.root.glob("mat*"))
    assert len("짧은 글") < MATERIAL_MIN


def test_rich_html_is_kept_out_of_the_result_and_passed_by_name(tmp_path):
    ex, fw = web_exec(tmp_path)
    out = ex.run("web_read_blocks", {"start": 3, "as_file": True})
    d = j(out)
    assert "html" not in d and "<h2>" not in out.text and d["saved_html"] == "mat1.html" and "web_insert_rich" in d["how"]
    assert "서식 글" in ex._materials().manifest()
    assert j(ex.run("read_material", {"name": "mat1.html"}))["error"]["code"] == "wrong_kind"
    # 붙이기: 실행층이 file을 html로 바꿔 넘긴다(AI가 준 html보다 file이 이긴다)
    r = ex.run("web_insert_rich", {"ref": 4, "file": "mat1.html", "html": "<p>AI가 다시 쓴 글</p>"})
    assert not r.is_error
    sent = fw.calls[-1]
    assert sent[0] == "web_insert_rich" and "<h2>가상 제목</h2>" in sent[1]["html"] and "file" not in sent[1]
    # 서식 글이 아닌 자료·없는 이름은 거절
    ex._materials().add_text("창", "글" * 2500)
    for bad in ("mat2.txt", "mat7.html"):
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

"""4차 F9 편집 전 백업: AI가 웹 탭을 처음 바꾸기 직전에 실행층이 보이는 글쓰기 영역을 작업 폴더 옆 폴더(<작업 폴더>.editbackup)에 두고,
사용자가 [자동 되돌리기]를 누르면(AI를 거치지 않음) 그 편집 영역 전체를 백업으로 바꾼 뒤 다시 읽어 비교한다.

브라우저 시험은 저장소 안의 모의 페이지(tests/web/editor/backup.html)를 임시 프로필의 헤드리스 브라우저로 연다.
실제 사이트·사용자 브라우저는 쓰지 않고, 시험이 띄운 브라우저만 닫는다(test_g24_web_outline.py와 같은 방식).
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_g24_web_outline import open_page, site  # noqa: E402,F401  (site는 pytest 준비물)
from test_multi_window import CAT, IO  # noqa: E402

from easywinwork.agent import attach_store as S  # noqa: E402
from easywinwork.agent.editbackup import KEEP, EditBackups, copy_formats, folder_for, preview_html, preview_text  # noqa: E402
from easywinwork.agent.toolexec import WEB_EDIT_TOOLS, Target, ToolExecutor  # noqa: E402
from easywinwork.web.tools import BACKUP_WAIT, TOOL_NAMES, WebToolbox, structure_diffs, text_diffs  # noqa: E402


class Client:
    """실행층이 부르는 워커 자리에 시험이 띄운 웹 도구 상자를 끼운다(워커의 call_tool·web_edit와 같은 길)."""

    def __init__(self, tb, fail_backup=False):
        self.tb, self.fail_backup, self.ops, self.last = tb, fail_backup, [], None

    def request(self, method, **p):
        if method == "issue_approval":
            return {"token": self.tb.approvals.issue(p["action"])}
        if method == "web_edit":
            self.ops.append(p["op"])
            if self.fail_backup and p["op"] == "backup":
                raise RuntimeError("페이지가 답하지 않음")
            self.last = self.tb.edit(p["op"], p.get("args"))
            return self.last
        raise AssertionError(method)

    def call_tool(self, name, **a):
        return self.tb.call(name, a)


def j(out):
    return json.loads(out.text)


def squash(s):
    return re.sub(r"\s+", "", s or "")


@pytest.fixture()
def page(site, tmp_path):
    t, bridge, close = open_page(site + "editor/backup.html")
    io = IO()
    client = Client(t)
    ex = ToolExecutor([Target("본문", client, "웹 모드 창 '편집 전 백업 시험 페이지'", generic=True, web=True)], io, catalogs=CAT)
    ex.store = S.AttachmentStore(tmp_path / "work")
    yield ex, t, bridge, io, client
    close()


def refs(ex):
    sn = j(ex.run("web_snapshot", {"limit": 100, "full": True}))  # 번호 목록 전체(두 번째부터는 바뀐 것만 오므로, 5차 G17)
    return {e["label"]: e["ref"] for e in sn["elements"]}


def page_calls(t):
    """페이지 부품에 보낸 edit_backup 명령을 센다(워커가 묻지 않고 넘긴 것은 세지 않는다)."""
    calls, real = [], t.bridge.request

    def wrapped(cmd, args=None, **kw):
        if cmd == "edit_backup":
            calls.append(dict(args or {}))
        return real(cmd, args, **kw)
    t.bridge.request = wrapped
    return calls


def inner_text(bridge, el_id):
    return bridge.evaluate_main("document.getElementById(%s).innerText" % json.dumps(el_id))["value"]


# ---------------------------------------------------------------- 브라우저(모의 편집기)
def test_backup_once_per_request_then_user_restores(page):
    ex, t, bridge, io, client = page
    before = inner_text(bridge, "ed")
    ex.begin_request()
    ed = refs(ex)["본문 편집기"]
    r1 = j(ex.run("web_insert_rich", {"ref": ed, "html": "<p>AI가 넣은 문단</p>"}))
    assert r1["ok"] and r1["verified"] and isinstance(r1["backup"], str), r1
    bid = r1["backup"]
    assert [e.data["id"] for e in io.events if e.kind == "edit_backup"] == [bid]  # 화면(요청 끝 줄)에 알림
    rec = ex.edit_backup_record(bid)
    assert "회의 기록" in rec["html"] and "<table" in rec["html"] and squash(rec["text"]) == squash(before)
    assert "pw-secret-1" not in json.dumps(rec, ensure_ascii=False) and "칸에-적은-값" not in rec["html"]  # 입력칸 값은 담지 않는다
    assert 'href="http://127.0.0.1:' in rec["html"]  # 상대 주소는 절대 주소로(되돌릴 때 링크가 살아 있게)
    assert rec["structure"]["images"] == 0 and rec["structure"]["links"] == 1
    # 같은 요청에서 같은 편집 영역을 더 고쳐도 백업은 더 만들지 않는다(결과에 backup 키도 없음)
    r2 = j(ex.run("web_replace_text", {"ref": ed, "block": 3, "find": "납기", "replace": "엉뚱한 말"}))
    assert r2["ok"] and "backup" not in r2, r2
    r3 = j(ex.run("web_delete_block", {"ref": ed, "block": 4}))
    assert r3["ok"] and "backup" not in r3, r3
    assert len(ex.edit_backups()) == 1
    assert "엉뚱한 말" in inner_text(bridge, "ed") and "첫째 할 일" not in inner_text(bridge, "ed")
    # AI가 작업 중(요청 처리 중)에는 되돌리지 않는다
    st = ex.edit_backup_state(bid)
    assert st["ready"] is False and "AI가 작업 중" in st["why"]
    assert ex.restore_edit_backup(bid)["ok"] is False
    ex.end_request()
    assert ex.edit_backup_state(bid) == {"ready": True, "why": ""}
    out = ex.restore_edit_backup(bid)
    assert out["ok"] and out["same"] and out["message"] == "되돌림 완료", out
    after = inner_text(bridge, "ed")
    assert squash(after) == squash(before) and "엉뚱한 말" not in after and "AI가 넣은 문단" not in after
    assert client.ops.count("restore") == 1
    # 다음 요청 앞에 AI에게 한 번 알린다(편집기 내용이 AI가 아는 것과 달라졌다)
    note = ex.augment_request("이어서 해 줘")
    assert "편집 전 백업(%s)으로 되돌렸습니다" % bid in note
    assert "되돌렸습니다" not in ex.augment_request("또")
    # 요청이 바뀌면 다시 한 번 백업한다
    ex.begin_request()
    r4 = j(ex.run("web_type", {"ref": ed, "text": "덧붙임"}))
    assert r4["ok"] and isinstance(r4["backup"], str) and r4["backup"] != bid, r4
    ex.end_request()
    assert [b["id"] for b in ex.edit_backups()] == [r4["backup"], bid]  # 최근 것부터


def test_editor_that_drops_pictures_shows_the_difference(page):
    ex, t, bridge, io, client = page
    ex.begin_request()
    ed = refs(ex)["그림 안 받는 편집기"]
    r = j(ex.run("web_insert_rich", {"ref": ed, "html": "<p>추가한 글</p>"}))
    assert r["ok"] and isinstance(r["backup"], str), r
    ex.end_request()
    out = ex.restore_edit_backup(r["backup"])
    assert out["ok"] and out["same"] is False, out
    assert {"before": "그림 1개", "after": "그림 0개"} in out["diffs"], out["diffs"]
    assert "추가한 글" not in inner_text(bridge, "lossy") and "끝 문단" in inner_text(bridge, "lossy")


def test_empty_editor_is_restored_to_empty(page):
    ex, t, bridge, io, client = page
    ex.begin_request()
    ed = refs(ex)["빈 편집기"]
    r = j(ex.run("web_insert_rich", {"ref": ed, "html": "<h2>새 제목</h2><p>새 글</p>"}))
    assert r["ok"] and isinstance(r["backup"], str), r
    ex.end_request()
    out = ex.restore_edit_backup(r["backup"])
    assert out["ok"] and out["same"], out
    assert squash(inner_text(bridge, "empty")) == ""


def test_restore_is_refused_after_the_tab_moved(page):
    ex, t, bridge, io, client = page
    ex.begin_request()
    ed = refs(ex)["본문 편집기"]
    r = j(ex.run("web_insert_rich", {"ref": ed, "html": "<p>고침</p>"}))
    bid = r["backup"]
    ex.end_request()
    bridge.evaluate_main("location.hash = 'doc-2'; 1")  # 해시로 문서를 바꾸는 사이트가 있어 # 뒤가 달라도 거절한다
    st = ex.edit_backup_state(bid)
    assert st["ready"] is False and "주소가 달라졌습니다" in st["why"] and "[복사]" in st["why"], st
    out = ex.restore_edit_backup(bid)
    assert out["ok"] is False and "주소가 달라졌습니다" in out["message"]
    assert "restore" not in client.ops  # 페이지에는 아무것도 보내지 않았다
    assert "고침" in inner_text(bridge, "ed")


def test_backup_failure_does_not_block_the_edit(page):
    ex, t, bridge, io, client = page
    client.fail_backup = True
    ex.begin_request()
    ed = refs(ex)["본문 편집기"]
    r = j(ex.run("web_insert_rich", {"ref": ed, "html": "<p>그래도 넣음</p>"}))
    assert r["ok"] and r["verified"] and r["backup"] is False and "백업하지 못했습니다" in r["backup_error"], r
    r2 = j(ex.run("web_insert_rich", {"ref": ed, "html": "<p>둘째</p>"}))  # 같은 요청에서는 다시 시도해 결과를 어지럽히지 않는다
    assert r2["ok"] and "backup" not in r2
    assert "그래도 넣음" in inner_text(bridge, "ed") and ex.edit_backups() == []
    # 일반 입력칸에 처음 쓸 때도 그 탭에 보이는 글쓰기 영역(가장 큰 것)을 백업한다. 작업 폴더가 없는 대화는 백업하지 않는다
    client.fail_backup = False
    ex.begin_request()
    r3 = j(ex.run("web_fill", {"ref": refs(ex)["제목 입력칸"], "text": "제목"}))
    assert r3["ok"] and isinstance(r3["backup"], str) and "회의 기록" in ex.edit_backup_record(r3["backup"])["html"], r3
    ex.begin_request()
    ex.store = None
    r4 = j(ex.run("web_type", {"ref": ed, "text": "x"}))
    assert r4["ok"] and "backup" not in r4


def test_code_run_backs_up_the_main_editor(page):
    ex, t, bridge, io, client = page
    ex.begin_request()
    r = j(ex.run("web_run", {"code": "document.getElementById('ed').insertAdjacentHTML('beforeend', '<p>코드가 넣음</p>'); 1",
                             "description": "문단 덧붙이기"}))
    assert r["ok"] and isinstance(r["backup"], str), r
    assert "코드가 넣음" not in ex.edit_backup_record(r["backup"])["text"]


# ---------------------------------------------------------------- 코드만(브라우저 없음)
def test_backup_tools_are_not_ai_tools():
    assert not {n for n in TOOL_NAMES if "backup" in n or "restore" in n}  # AI가 부르는 되돌리기 도구는 없다
    assert WEB_EDIT_TOOLS <= set(TOOL_NAMES)
    assert not any("backup" in d["name"] or "restore" in d["name"] for fam in CAT.values() for d in fam)


def test_only_the_latest_backups_are_kept(tmp_path):
    bk = EditBackups(tmp_path / "work")
    ids = [bk.save("본문", {"tab": 7, "url": "http://x.test/p", "title": "글 %d" % i, "html": "<p>%d</p>" % i, "text": str(i)})["id"]
           for i in range(KEEP + 2)]
    assert len(set(ids)) == KEEP + 2
    kept = bk.list()
    assert [b["id"] for b in kept] == list(reversed(ids))[:KEEP]
    assert bk.load(ids[0]) is None and bk.load(ids[-1])["html"] == "<p>%d</p>" % (KEEP + 1)
    assert bk.load("../../secret") is None and bk.load("") is None


def test_preview_and_copy_are_filtered():
    raw = ('<h2 onclick="x()">제목</h2><script>alert(1)</script><p style="color:red">글 <a href="https://x.test/a">링크</a></p>'
           '<img src="https://x.test/p.png" alt="사진"><img src="data:image/png;base64,AAAA"><iframe src="https://x.test"></iframe>')
    html, cut = preview_html(raw)
    assert not cut and "<h2>제목</h2>" in html and "글 링크" in html
    for bad in ("script", "onclick", "style", "href", "<img", "https://", "iframe", "alert"):
        assert bad not in html, bad
    assert html.count("[그림]") == 1  # 바깥 주소 그림은 alt 글만, data 그림은 자리 글자만(아무것도 불러오지 않는다)
    copy, text = copy_formats(raw, "제목\n글 링크")
    assert '<img src="https://x.test/p.png"' in copy and 'href="https://x.test/a"' in copy and "script" not in copy and "onclick" not in copy
    assert text == "제목\n글 링크"
    assert preview_html("<p>" + "가" * 300000 + "</p>")[1] is True
    # 보기 창에는 줄 글로 싣는다(화면은 글자 그대로 그린다: 서식 글 해석 없음)
    text, cut = preview_text('<h2>제목</h2><ul><li>하나</li><li>둘</li></ul><img src="https://x.test/p.png" alt="사진"><p>&lt;b&gt;굵게&lt;/b&gt;</p>')
    assert not cut and text.split("\n") == ["제목", "• 하나", "• 둘", "[그림: 사진]", "<b>굵게</b>"], text
    assert "https://" not in text


def test_text_and_structure_differences():
    assert text_diffs("가 나\n다", "가  나\n\n다 ") == []  # 공백·줄 나눔 차이는 보지 않는다
    d = text_diffs("첫째\n둘째\n셋째", "첫째\n바뀐 줄\n셋째")
    assert d == [{"before": "둘째", "after": "바뀐 줄"}]
    assert structure_diffs({"images": 2, "links": 1}, {"images": 0, "links": 1}) == [{"before": "그림 2개", "after": "그림 0개"}]
    assert structure_diffs(None, {"images": 1}) == []


class _Bridge:
    def __init__(self, tabs):
        self.tabs, self.sent = tabs, []

    def request(self, cmd, args=None, timeout=20.0):
        self.sent.append(cmd)
        if cmd == "tabs":
            return {"tabs": self.tabs}
        raise AssertionError(cmd)


def test_closed_tab_turns_the_button_off_without_touching_the_page():
    tb = WebToolbox(_Bridge([{"id": 2, "url": "http://x.test/edit", "title": "글"}]))
    assert tb.edit("check", {"tab": 5, "url": "http://x.test/edit"}) == {"ok": True, "ready": False, "why": "그 탭이 닫혔습니다."}
    assert tb.edit("check", {"tab": 2, "url": "http://x.test/edit"})["ready"] is True
    assert tb.edit("check", {"tab": 2, "url": "http://x.test/edit#c"})["ready"] is False  # # 뒤까지 같아야 한다
    out = tb.edit("restore", {"tab": 5, "url": "http://x.test/edit", "html": "<p>a</p>", "text": "a"})
    assert out["ok"] is False and out["error"]["code"] == "not_ready"
    assert tb.bridge.sent == ["tabs", "tabs", "tabs", "tabs"]  # 탭 목록만 봤다
    tb.stop.stop("시험")
    assert tb.edit("restore", {"tab": 2, "url": "http://x.test/edit", "html": "<p>a</p>"})["error"]["code"] == "stopped"
    assert tb.edit("bogus", {})["error"]["code"] == "bad_args"


# ---------------------------------------------------------------- 검토 반영(02b)
def test_backups_live_outside_the_folder_code_can_reach(tmp_path):
    """A: 백업은 run_python 실행기(격리 권한은 작업 폴더에만)와 web_upload(작업 폴더 안 파일만)가 닿지 않는 곳에 둔다."""
    from easywinwork.agent.pyrun import PythonRunner

    store = S.AttachmentStore(tmp_path / "work")
    bid = EditBackups(store.root).save("본문", {"tab": 3, "url": "http://x.test/e", "title": "글", "html": "<p>원래-글-77</p>", "text": "원래-글-77"})["id"]
    path = folder_for(store.root) / (bid + ".json")
    assert path.is_file() and store.root.resolve() not in path.resolve().parents
    code = ("import os\nfor p in [%r, os.path.join('..', %r, %r)]:\n"
            "    try:\n        print('READ', open(p, encoding='utf-8').read()[:20])\n    except OSError as e:\n        print('NOREAD', type(e).__name__)\n"
            "    try:\n        open(p, 'a').write('x')\n        print('WROTE')\n    except OSError:\n        print('NOWRITE')\n"
            "print('LIST', os.listdir('.'))\n" % (str(path), path.parent.name, path.name))
    r = PythonRunner(store.root).run(code, 60)  # 앱과 같은 격리(AppContainer)
    assert r.ok, (r.stderr, r.error)
    lines = r.stdout.split()
    assert "READ" not in lines and r.stdout.count("NOREAD PermissionError") == 2 and "WROTE" not in lines, r.stdout
    assert json.loads(path.read_text(encoding="utf-8"))["html"] == "<p>원래-글-77</p>"
    # web_upload로도 올릴 수 없다(작업 폴더 밖)
    ex = ToolExecutor([Target("본문", Client(None), "웹 모드 창", generic=True, web=True)], IO(), catalogs=CAT)
    ex.store = store
    for name in ("../%s/%s" % (path.parent.name, path.name), str(path)):
        with pytest.raises(ValueError):
            ex._work_files([name])
    # 대화를 바꾸면(작업 폴더를 비우면) 백업 폴더도 같이 지운다
    store.clear()
    assert not folder_for(store.root).exists() and EditBackups(store.root).list() == []


def test_restore_needs_the_same_editor_after_a_redraw(page):
    """B: 페이지 표가 달라졌거나 편집기가 다시 그려지면, 글쓰기 영역이 하나뿐이고 그 표식(id·aria-label 등)이 백업 때와 같을 때만 되돌린다."""
    ex, t, bridge, io, client = page
    ex.begin_request()
    ed = refs(ex)["본문 편집기"]
    bid = j(ex.run("web_insert_rich", {"ref": ed, "html": "<p>고친 글</p>"}))["backup"]
    ex.end_request()
    bridge.evaluate_main("document.getElementById('lossy').remove(); document.getElementById('empty').remove(); 1")
    # 같은 자리에 다른 편집기(댓글 창)만 남았다: 되돌리지 않는다
    bridge.evaluate_main("(() => { const o = document.getElementById('ed'), n = document.createElement('div'); n.id = 'comment';"
                         "n.setAttribute('contenteditable', 'true'); n.setAttribute('aria-label', '댓글 편집기'); n.innerHTML = '<p>댓글 쓰는 중</p>';"
                         "o.replaceWith(n); window.__old = o; return 1; })()")
    out = ex.restore_edit_backup(bid)
    assert out["ok"] is False and "알아볼 수 없어" in out["message"], out
    assert inner_text(bridge, "comment") == "댓글 쓰는 중"
    # 같은 편집기가 다시 그려진 것(같은 id·aria-label)이면 되돌린다
    bridge.evaluate_main("document.getElementById('comment').replaceWith(window.__old.cloneNode(true)); 1")
    out = ex.restore_edit_backup(bid)
    assert out["ok"], out
    assert "고친 글" not in inner_text(bridge, "ed") and "회의 기록" in inner_text(bridge, "ed")


def test_restore_waits_for_the_lock_and_rechecks_ai_work(tmp_path):
    """C: 확인한 뒤 잠금을 잡기 전에 AI 작업이 시작됐으면 되돌리지 않는다."""
    class W:
        ops: list = []

        def request(self, method, **p):
            self.ops.append(p.get("op"))
            if p.get("op") == "check":
                return {"ok": True, "ready": True, "why": ""}
            return {"ok": True, "same": True, "format_differs": False, "diffs": []}
    w = W()
    ex = ToolExecutor([Target("본문", w, "웹", generic=True, web=True)], IO(), catalogs=CAT)
    ex.store = S.AttachmentStore(tmp_path / "work")
    bid = EditBackups(ex.store.root).save("본문", {"tab": 1, "url": "http://x.test/e", "html": "<p>a</p>", "text": "a"})["id"]
    real = ex.edit_backup_state

    def late_start(b):  # 확인은 통과했고, 그 직후 요청이 시작됐다
        st = real(b)
        ex._in_request = True
        return st
    ex.edit_backup_state = late_start
    out = ex.restore_edit_backup(bid)
    assert out["ok"] is False and "AI가 작업 중" in out["message"] and "restore" not in w.ops
    ex._in_request = False
    ex.edit_backup_state = real
    out = ex.restore_edit_backup(bid)
    assert out["ok"] and out["same"] and out["message"] == "되돌림 완료"


def test_restore_keeps_formatting_and_logs_success(page):
    """D: 되돌릴 때는 가볍게만 거른다(style·data-*는 남김). 워커 결과에 ok가 있어 동작 기록에 성공으로 남는다."""
    ex, t, bridge, io, client = page
    ex.begin_request()
    ed = refs(ex)["본문 편집기"]
    bid = j(ex.run("web_insert_rich", {"ref": ed, "html": "<p>덧붙인 글</p>"}))["backup"]
    assert ex.edit_backup_record(bid)["fmt"] == {"styled": 1, "data": 1}
    ex.end_request()
    out = ex.restore_edit_backup(bid)
    assert out["ok"] and out["same"], out
    assert client.last["ok"] is True and client.last["same"] is True
    got = bridge.evaluate_main("const p = Array.from(document.querySelectorAll('#ed p')).find((x) => x.textContent.includes('가운데 정보'));"
                               "p ? [p.getAttribute('style'), p.getAttribute('data-macro')].join('|') : ''")["value"]
    assert "text-align: center" in got and got.endswith("|info"), got


def test_format_only_difference_is_not_reported_as_done():
    """D: 글·구조가 같아도 서식 표식 수가 다르면 '되돌림 완료'라 하지 않는다."""
    class Br(_Bridge):
        def request(self, cmd, args=None, timeout=20.0):
            if cmd == "edit_restore":
                self.sent.append(cmd)
                return {"ok": True, "method": "paste", "text": "가\n나", "structure": {"images": 0}, "fmt": {"styled": 0, "data": 0}}
            return super().request(cmd, args, timeout)
    tb = WebToolbox(Br([{"id": 2, "url": "http://x.test/edit"}]))
    out = tb.edit("restore", {"tab": 2, "url": "http://x.test/edit", "html": "<p>가</p>", "text": "가 나", "structure": {"images": 0},
                              "fmt": {"styled": 2, "data": 1}})
    assert out["ok"] is True and out["same"] is False and out["format_differs"] is True and out["diffs"] == []

    class W:
        def request(self, method, **p):
            return {"ok": True, "ready": True} if p.get("op") == "check" else out
    import tempfile

    ex = ToolExecutor([Target("본문", W(), "웹", generic=True, web=True)], IO(), catalogs=CAT)
    ex.store = S.AttachmentStore(Path(tempfile.mkdtemp(prefix="eww-f9-")) / "work")
    bid = EditBackups(ex.store.root).save("본문", {"tab": 2, "url": "http://x.test/edit", "html": "<p>가</p>", "text": "가"})["id"]
    res = ex.restore_edit_backup(bid)
    assert res["ok"] and res["same"] is False and "서식이나 매크로가 다를 수 있습니다" in res["message"]
    ex.store.clear()


def test_backup_with_nothing_restorable_does_not_empty_the_editor(page):
    """D: 걸러 낸 결과가 비었는데 백업 원문은 비어 있지 않으면 편집 영역을 비우지 않고 거절한다."""
    ex, t, bridge, io, client = page
    ex.begin_request()
    ed = refs(ex)["본문 편집기"]
    r = j(ex.run("web_type", {"ref": ed, "text": "x"}))
    ex.end_request()
    rec = ex.edit_backup_record(r["backup"])
    bid = EditBackups(ex.store.root).save("본문", {**rec, "html": '<iframe src="https://x.test/m"></iframe><object data="x"></object>', "text": ""})["id"]
    before = inner_text(bridge, "ed")
    out = ex.restore_edit_backup(bid)
    assert out["ok"] is False and "되돌릴 수 없는 요소" in out["message"], out
    assert inner_text(bridge, "ed") == before


def test_first_change_of_any_kind_backs_up_and_page_is_asked_once(page):
    """E: 누르기처럼 글을 넣지 않는 도구도 그 탭의 첫 변경이면 먼저 백업한다. 같은 요청·같은 페이지는 새 글쓰기 영역일 때만 페이지에 묻는다."""
    ex, t, bridge, io, client = page
    calls = page_calls(t)
    ex.begin_request()
    rf = refs(ex)
    r = j(ex.run("web_click", {"ref": rf["표시 단추"], "label": "표시"}))
    assert r["ok"] and isinstance(r["backup"], str), r
    assert "단추가 바꿈" not in ex.edit_backup_record(r["backup"])["text"] and "단추가 바꿈" in inner_text(bridge, "ed")
    n = len(calls)  # 1번(첫 조작 승인 카드가 뜨면 승인 뒤에 다시 읽어 2번)
    assert n in (1, 2), calls
    for _ in range(2):  # 같은 페이지의 일반 입력칸·이미 백업한 편집기: 페이지에 다시 묻지 않는다
        assert "backup" not in j(ex.run("web_fill", {"ref": rf["제목 입력칸"], "text": "제목"}))
    assert "backup" not in j(ex.run("web_type", {"ref": rf["본문 편집기"], "text": "y"}))
    assert len(calls) == n
    r2 = j(ex.run("web_type", {"ref": rf["빈 편집기"], "text": "새 글"}))  # 아직 안 본 글쓰기 영역
    assert isinstance(r2["backup"], str) and len(calls) == n + 1
    # 글쓰기 영역이 없는 페이지도 기억한다(주소가 바뀌면 다시 묻는다)
    bridge.evaluate_main("document.querySelectorAll('[contenteditable]').forEach((e) => e.remove());"
                         "history.pushState(null, '', '?plain=1'); 1")
    for _ in range(3):
        assert "backup" not in j(ex.run("web_fill", {"ref": rf["제목 입력칸"], "text": "다른 제목"}))
    assert len(calls) == n + 2
    ex.end_request()
    assert BACKUP_WAIT <= 5


def test_approval_tool_backs_up_after_approval_and_not_when_declined(page):
    """E: 승인이 필요한 도구는 승인을 받은 뒤 실행 직전에 백업한다. 거절하면 백업 줄이 생기지 않는다."""
    ex, t, bridge, io, client = page
    ex.begin_request()
    rf = refs(ex)
    io.approve = lambda title, lines, **kw: (False, "")
    r = j(ex.run("web_click", {"ref": rf["마지막 문단 삭제"], "label": "삭제"}))
    assert r.get("ok") is False and "backup" not in r, r
    assert ex.edit_backups() == [] and not [e for e in io.events if e.kind == "edit_backup"]
    asked = []

    def approve_after_user_edit(title, lines, **kw):  # 카드가 떠 있는 동안 사용자가 직접 고쳤다
        asked.append(title)
        bridge.evaluate_main("document.getElementById('ed').insertAdjacentHTML('afterbegin', '<p>사용자가 고친 글</p>'); 1")
        return True, ""
    io.approve = approve_after_user_edit
    r = j(ex.run("web_click", {"ref": rf["마지막 문단 삭제"], "label": "삭제"}))
    assert asked and r["ok"] and isinstance(r["backup"], str), r
    text = ex.edit_backup_record(r["backup"])["text"]
    assert "사용자가 고친 글" in text and "가운데 정보 문단" in text  # 승인 뒤, 지우기 직전의 내용
    assert "가운데 정보 문단" not in inner_text(bridge, "ed")
    ex.end_request()


def test_backup_hides_masked_text_and_has_no_side_effects(page):
    """F: 영역 안의 가린 칸 글은 담지 않고, 복제는 화면 없는 문서에서 해 사용자 정의 요소 코드를 돌리지 않는다."""
    ex, t, bridge, io, client = page
    made = bridge.evaluate_main("window.__made")["value"]
    ex.begin_request()
    r = j(ex.run("web_type", {"ref": refs(ex)["그림 안 받는 편집기"], "text": "z"}))
    rec = ex.edit_backup_record(r["backup"])
    assert "가린-글-123" not in json.dumps(rec, ensure_ascii=False) and "끝 문단" in rec["text"]
    assert bridge.evaluate_main("window.__made")["value"] == made
    ex.end_request()

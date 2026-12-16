"""4차 F9 편집 전 백업: AI가 웹 글 편집기에 처음 쓰기 직전에 실행층이 본문을 대화 작업 폴더 backups/에 두고,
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
from easywinwork.agent.editbackup import KEEP, EditBackups, copy_formats, preview_html  # noqa: E402
from easywinwork.agent.toolexec import WEB_EDIT_TOOLS, Target, ToolExecutor  # noqa: E402
from easywinwork.web.tools import TOOL_NAMES, WebToolbox, structure_diffs, text_diffs  # noqa: E402


class Client:
    """실행층이 부르는 워커 자리에 시험이 띄운 웹 도구 상자를 끼운다(워커의 call_tool·web_edit와 같은 길)."""

    def __init__(self, tb, fail_backup=False):
        self.tb, self.fail_backup, self.ops = tb, fail_backup, []

    def request(self, method, **p):
        if method == "issue_approval":
            return {"token": self.tb.approvals.issue(p["action"])}
        if method == "web_edit":
            self.ops.append(p["op"])
            if self.fail_backup and p["op"] == "backup":
                raise RuntimeError("페이지가 답하지 않음")
            return self.tb.edit(p["op"], p.get("args"))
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
    sn = j(ex.run("web_snapshot", {"limit": 100}))
    return {e["label"]: e["ref"] for e in sn["elements"]}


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
    bridge.evaluate_main("location.hash = 'x'; 1")  # 주소의 # 뒤만 바뀐 것은 같은 페이지
    assert ex.edit_backup_state(bid)["ready"] is True
    bridge.evaluate_main("history.pushState(null, '', '?moved=1'); 1")
    st = ex.edit_backup_state(bid)
    assert st["ready"] is False and "다른 페이지" in st["why"], st
    out = ex.restore_edit_backup(bid)
    assert out["ok"] is False and "다른 페이지" in out["message"]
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
    # 글쓰기 영역이 아닌 입력칸·작업 폴더가 없는 대화는 백업하지 않는다(결과에 키도 없음)
    client.fail_backup = False
    ex.begin_request()
    r3 = j(ex.run("web_fill", {"ref": refs(ex)["제목 입력칸"], "text": "제목"}))
    assert r3["ok"] and "backup" not in r3, r3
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
    bk = EditBackups(tmp_path)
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
    assert tb.edit("check", {"tab": 2, "url": "http://x.test/edit#c"})["ready"] is True
    out = tb.edit("restore", {"tab": 5, "url": "http://x.test/edit", "html": "<p>a</p>", "text": "a"})
    assert out["ok"] is False and out["error"]["code"] == "not_ready"
    assert tb.bridge.sent == ["tabs", "tabs", "tabs"]  # 탭 목록만 봤다
    tb.stop.stop("시험")
    assert tb.edit("restore", {"tab": 2, "url": "http://x.test/edit", "html": "<p>a</p>"})["error"]["code"] == "stopped"
    assert tb.edit("bogus", {})["error"]["code"] == "bad_args"

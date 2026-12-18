"""5차 G25 여러 종류의 웹 편집기에 서식 글·그림 넣기: 편집기 알아보기, 깊은 블록, 넣기 사다리(붙여넣기 → 편집 명령 → 사람처럼 치기),
결과 판정(다 들어감·안 들어감·일부만), pictures(작업 폴더 그림), 자료(file) 넣기, 사이트별 넣기 방법 기억.

구조가 서로 다른 가상의 모의 편집기 세 개(tests/web/editor3/)를 임시 프로필의 헤드리스 브라우저로 연다.
  가(a.html): 보이는 글쓰기 영역, 블록이 여러 겹 상자 안, 붙여넣기를 스스로 처리하고 제목을 꾸민 div로 바꿈
  나(b.html): 보이는 영역은 글쓰기가 꺼져 있고 화면 밖의 투명 textarea가 입력을 받음(편집 명령이 듣지 않음)
  다(c.html): 같은 출처 iframe 안에서 블록마다 따로 글쓰기 칸
판정은 각 편집기의 문서 모델(window.__state())로 한다. 실제 사이트·사용자 브라우저는 쓰지 않고, 시험이 띄운 브라우저만 닫는다.
"""
from __future__ import annotations

import base64
import json
import re
import struct
import sys
import time
import zlib
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_g24_web_outline import open_page, site  # noqa: E402,F401  (site는 pytest 준비물)
from test_multi_window import CAT, IO  # noqa: E402

from easywinwork.agent import attach_store as S  # noqa: E402
from easywinwork.agent.toolexec import Target, ToolExecutor  # noqa: E402
from easywinwork.knowledge.channels import ChannelStore, exe_key, insert_outcomes  # noqa: E402


def png(w=40, h=20, rgb=(200, 40, 40)) -> bytes:
    raw = b"".join(b"\0" + bytes(rgb) * w for _ in range(h))

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


HTML = ("<h2>점검 결과</h2><p>오늘 <strong>가상 장비</strong> 점검을 마쳤습니다.</p><ul><li>전원 정상</li><li>센서 정상</li></ul>"
        '<p><img data-pic="1"></p><p>다음 점검은 다음 달입니다.</p>')
WANT = [("heading", "점검 결과"), ("paragraph", "오늘 가상 장비 점검을 마쳤습니다."), ("list", "전원 정상|센서 정상"),
        ("image", ""), ("paragraph", "다음 점검은 다음 달입니다.")]
STATE = "JSON.stringify(document.getElementById('fr') ? document.getElementById('fr').contentWindow.__state() : window.__state())"


class Client:
    """실행층이 부르는 워커 자리에 시험이 띄운 웹 도구 상자를 끼운다. 부른 도구 이름을 적어 둔다(좌표·코드 도구를 안 썼는지 본다)."""

    def __init__(self, tb):
        self.tb, self.names = tb, []

    def request(self, method, **p):
        if method == "issue_approval":
            return {"token": self.tb.approvals.issue(p["action"])}
        if method == "web_edit":
            return self.tb.edit(p["op"], p.get("args"))
        raise AssertionError(method)

    def call_tool(self, name, **a):
        self.names.append(name)
        return self.tb.call(name, a)


def j(out):
    return json.loads(out.text)


def state(bridge):
    return json.loads(bridge.evaluate_main(STATE)["value"])


def flat(st):
    """모델 블록 → (종류, 글). 블록마다 편집기의 목록 항목(item)은 이어진 것끼리 목록 하나로 묶는다."""
    out = []
    for b in st["blocks"]:
        if b["type"] == "item":
            if out and out[-1][0] == "list" and out[-1][2]:
                out[-1] = ("list", out[-1][1] + "|" + b["text"], True)
            else:
                out.append(("list", b["text"], True))
            continue
        out.append((b["type"], "|".join(b["items"]) if b["type"] == "list" else b.get("text", ""), False))
    return [(t, x) for t, x, _ in out]


def bolds(st):
    return [x for b in st["blocks"] for x in b.get("bold") or []]


@pytest.fixture()
def make(site, tmp_path):
    """make('a.html') → (ex, t, bridge, client). 실행층(ToolExecutor) + 작업 폴더 + 통로 기억(시험 폴더)."""
    opened = []

    def go(page, channels=None):
        t, bridge, close = open_page(site + "editor3/" + page)
        opened.append(close)
        client = Client(t)
        ex = ToolExecutor([Target("편집기", client, "웹 모드 창 '편집기 시험'", generic=True, web=True)], IO(), catalogs=CAT)
        ex.store = S.AttachmentStore(tmp_path / "work")
        ex.channels = channels
        (ex.store.root / "pictures").mkdir(exist_ok=True)
        (ex.store.root / "pictures" / "점검.png").write_bytes(png())
        ex._note_grabbed("pictures/점검.png")  # web_grab_image로 받아 둔 그림처럼(받아 둔 그림은 승인 없이 넣는다)
        return ex, t, bridge, client
    yield go
    for close in opened:
        close()


def editor_ref(ex):
    sn = j(ex.run("web_snapshot", {"limit": 100}))
    eds = [e for e in sn["elements"] if e.get("kind") == "edit" and str(e.get("label", "")).startswith("편집기")]
    assert len(eds) == 1, sn["elements"]
    return eds[0]


@pytest.mark.parametrize("page,kind", [("a.html", "contenteditable"), ("b.html", "hidden-input"), ("c.html", "per-block")])
def test_heading_paragraph_bold_list_and_picture_go_in_with_one_call(make, page, kind):
    ex, t, bridge, client = make(page)
    before = flat(state(bridge))
    ed = editor_ref(ex)
    assert ed.get("editor", "contenteditable") == kind and ed.get("rich") in (True, "maybe")
    r = j(ex.run("web_insert_rich", {"ref": ed["ref"], "html": HTML, "pictures": ["pictures/점검.png"]}))
    assert r["ok"] and r["verified"], r
    assert r["editor"] == kind and r["method"] == "paste" and r["tried"] == ["paste:ok"]
    assert r["pictures"] == {"placed": 1, "missed": []} and not r["structure"]["mismatch"]
    assert "host" not in r  # 사이트 이름은 실행층만 쓴다
    st = state(bridge)
    assert flat(st) == before + WANT  # 제목·문단·목록·그림이 순서대로, 한 번만
    assert bolds(st) == ["가상 장비"]
    assert "web_mouse" not in client.names and "web_run" not in client.names


def test_hidden_input_editor_is_found_without_moving_focus_and_receiver_is_not_a_block(make):
    ex, t, bridge, client = make("b.html")
    assert state(bridge)["focused"] is False
    ed = editor_ref(ex)  # 읽기 도구는 포커스·선택을 옮기지 않는다
    assert ed["label"] == "편집기 나" and ed["rich"] == "maybe" and ed["editor"] == "hidden-input"
    assert state(bridge)["focused"] is False
    b = j(ex.run("web_blocks", {"ref": ed["ref"]}))
    assert [x["type"] for x in b["blocks"]] == ["paragraph"] and b["editor"] == "hidden-input"
    # 끝에 덧붙이기만 된다(다른 자리는 아무것도 바꾸지 않고 unsupported)
    r = j(ex.run("web_insert_rich", {"ref": ed["ref"], "html": "<p>가</p>", "mode": "after", "block": 1}))
    assert r["error"]["code"] == "unsupported"
    assert flat(state(bridge)) == [("paragraph", "처음 문단입니다.")]


@pytest.mark.parametrize("page", ["a.html", "c.html"])
def test_blocks_inside_wrappers_are_numbered_and_after_puts_it_there(make, page):
    ex, t, bridge, client = make(page)
    ed = editor_ref(ex)
    b = j(ex.run("web_blocks", {"ref": ed["ref"]}))
    assert b["ok"] and b["total"] == 2 and [x["type"] for x in b["blocks"]] == ["paragraph", "paragraph"]
    r = j(ex.run("web_insert_rich", {"ref": ed["ref"], "html": "<h2>끼운 제목</h2><p>끼운 <b>문단</b></p>", "mode": "after", "block": 1}))
    assert r["ok"] and r["verified"], r
    texts = [x for _, x in flat(state(bridge))]
    assert texts[1:3] == ["끼운 제목", "끼운 문단"] and texts[0].startswith("처음") and texts[3].startswith("둘째")
    assert [x["type"] for x in r["blocks"]][:3] == ["paragraph", "heading", "paragraph"]  # 꾸민 div 제목도 제목으로 보인다


def test_per_block_editor_refuses_replace_and_item_positions(make):
    ex, t, bridge, client = make("c.html")
    ed = editor_ref(ex)
    j(ex.run("web_blocks", {"ref": ed["ref"]}))
    before = state(bridge)
    for args in ({"mode": "replace"}, {"mode": "replace_block", "block": 1}):
        r = j(ex.run("web_insert_rich", dict(ref=ed["ref"], html="<p>바꿈</p>", **args)))
        assert r["error"]["code"] == "unsupported", r
    assert state(bridge) == before


def test_editor_that_turns_lists_into_paragraphs_stops_with_missing_and_no_second_insert(make):
    ex, t, bridge, client = make("a.html?droplist=1")
    ed = editor_ref(ex)
    r = j(ex.run("web_insert_rich", {"ref": ed["ref"], "html": HTML, "pictures": ["pictures/점검.png"]}))
    e = r["error"]
    assert e["code"] == "verify_failed" and e["tried"] == ["paste:unverified"]  # 다른 방법으로 다시 넣지 않았다
    assert {"what": "list_items", "expected": 2, "actual": 0} in e["missing"] and "두 번" in e["message"]
    texts = [x for _, x in flat(state(bridge))]
    assert texts.count("전원 정상") == 1 and texts.count("점검 결과") == 1  # 한 번만 들어갔다


@pytest.mark.parametrize("page", ["a.html?ignore=1", "b.html?ignore=1"])
def test_editor_that_takes_nothing_fails_and_nothing_changes(make, page):
    ex, t, bridge, client = make(page)
    before = state(bridge)
    ed = editor_ref(ex)
    r = j(ex.run("web_insert_rich", {"ref": ed["ref"], "html": HTML, "pictures": ["pictures/점검.png"]}))
    assert r["error"]["code"] == "insert_failed" and r["error"]["tried"] == ["paste:none", "command:none", "keys:none"], r
    assert state(bridge)["blocks"] == before["blocks"]


def test_edit_command_is_used_when_paste_is_not_taken_and_remembered_per_site(make, tmp_path):
    store = ChannelStore(tmp_path / "channels.json")
    ex, t, bridge, client = make("a.html?nopaste=1", channels=store)
    ed = editor_ref(ex)
    r = j(ex.run("web_insert_rich", {"ref": ed["ref"], "html": "<h2>첫째</h2><p>본문 <b>하나</b></p>"}))
    assert r["ok"] and r["verified"] and r["method"] == "insertHTML" and r["tried"] == ["paste:none", "command:ok"], r
    assert store.insert_start("웹:127.0.0.1") == {"contenteditable": "command"}
    r2 = j(ex.run("web_insert_rich", {"ref": ed["ref"], "html": "<h2>둘째</h2><p>본문 <b>둘</b></p>"}))
    assert r2["ok"] and r2["tried"] == ["command:ok"], r2  # 지난번에 통한 방법부터: 시도가 줄었다
    saved = (tmp_path / "channels.json").read_text(encoding="utf-8")
    assert "웹:127.0.0.1" in saved and "insert" in saved
    assert "http" not in saved and "nopaste" not in saved and "a.html" not in saved and "첫째" not in saved and "본문" not in saved
    assert [x for _, x in flat(state(bridge))][-4:] == ["첫째", "본문 하나", "둘째", "본문 둘"]


def test_memory_is_used_only_for_the_same_host():
    assert exe_key("웹:Example.TEST") == "웹:example.test" and exe_key("fiti") == "fiti.exe"
    assert insert_outcomes(["paste:none", "command:partial", "keys:ok", "x:ok"]) == [("paste", False), ("command", False), ("keys", True)]


def test_store_keeps_streaks_and_forgets_a_step_that_stopped_working(tmp_path):
    s = ChannelStore(tmp_path / "c.json")
    assert s.record_insert("웹:example.test", "per-block", [("paste", False), ("command", True)])
    assert s.insert_start("웹:example.test") == {"per-block": "command"}
    s.record_insert("웹:example.test", "per-block", [("command", False), ("keys", True)])
    assert s.insert_start("웹:example.test") == {"per-block": "keys"}
    assert not s.record_insert("fiti.exe", "per-block", [("paste", True)])  # 웹 사이트만
    assert not s.record_insert("웹:example.test", "모름", [("paste", True)])
    assert s.insert_start("웹:other.test") == {}


def test_pictures_outside_the_work_folder_or_not_pictures_are_refused(make, tmp_path):
    ex, t, bridge, client = make("a.html")
    ed = editor_ref(ex)
    before = state(bridge)
    outside = tmp_path / "밖.png"
    outside.write_bytes(png())
    (ex.store.root / "글.png").write_bytes(b"not a picture")
    for bad in (str(outside), "../밖.png", "글.png", "없는.png"):
        r = j(ex.run("web_insert_rich", {"ref": ed["ref"], "html": HTML, "pictures": [bad]}))
        assert r["error"]["code"] == "bad_image", (bad, r)
    r = j(ex.run("web_insert_rich", {"ref": ed["ref"], "html": HTML, "pictures": ["pictures/점검.png"] * 13}))
    assert r["error"]["code"] == "bad_image"
    assert state(bridge) == before  # 아무것도 넣지 않았다


def test_picture_slot_without_a_picture_is_dropped_and_told(make):
    ex, t, bridge, client = make("a.html")
    ed = editor_ref(ex)
    r = j(ex.run("web_insert_rich", {"ref": ed["ref"], "html": HTML}))
    assert r["ok"] and r["verified"] and "pictures" not in r and "그림 자리 1" in r["picture_note"], r
    assert ("image", "") not in flat(state(bridge))


def test_material_with_picture_slots_goes_in_with_the_grabbed_picture(site, tmp_path):
    """원본 글(src.html)을 as_file로 보관 → 그림 블록은 web_grab_image로 → 편집기 다에 file + pictures로 한 번에."""
    opened = []
    try:
        t1, b1, c1 = open_page(site + "editor3/src.html")
        opened.append(c1)
        t2, b2, c2 = open_page(site + "editor3/c.html")
        opened.append(c2)
        src, dst = Client(t1), Client(t2)
        ex = ToolExecutor([Target("원본", src, "웹 모드 창 '원본 글'", generic=True, web=True),
                           Target("편집기", dst, "웹 모드 창 '편집기 다'", generic=True, web=True)], IO(), catalogs=CAT)
        ex.store = S.AttachmentStore(tmp_path / "work")
        o = j(ex.run("web_outline", {"program": "원본"}))
        head = next(b for b in o["blocks"] if b.get("text") == "가상 측정기 점검 안내")
        d = j(ex.run("web_read_blocks", {"program": "원본", "start": head["n"], "as_file": True}))
        assert d["saved_html"] and d["pictures"] == [{"pic": 1, "block": head["n"] + 3}] and "pictures" in d["how"], d
        kept = (ex.store.root / d["saved_html"]).read_text(encoding="utf-8")
        assert 'data-pic="1"' in kept and "<img src" not in kept
        g = j(ex.run("web_grab_image", {"program": "원본", "block": d["pictures"][0]["block"]}))
        assert g["ok"] and g["file"].startswith("pictures/"), g
        ed = editor_ref_of(ex, "편집기")
        r = j(ex.run("web_insert_rich", {"program": "편집기", "ref": ed["ref"], "file": d["saved_html"], "pictures": [g["file"]]}))
        assert r["ok"] and r["verified"] and r["pictures"] == {"placed": 1, "missed": []}, r
        got = flat(state(b2))[2:]
        assert got == [("heading", "가상 측정기 점검 안내"), ("paragraph", "이 글은 가상 측정기 점검 순서를 설명합니다."),
                       ("list", "전원 확인|센서 닦기"), ("image", ""), ("paragraph", "점검이 끝나면 기록을 남깁니다.")]
        assert bolds(state(b2)) == ["가상 측정기"]
        assert "web_mouse" not in dst.names and "web_run" not in dst.names
    finally:
        for c in opened:
            c()


def editor_ref_of(ex, program):
    sn = j(ex.run("web_snapshot", {"program": program, "limit": 100}))
    return next(e for e in sn["elements"] if e.get("kind") == "edit")


def test_worker_reports_blocked_frames_when_no_editor_is_found(site):
    """글쓰기 칸이 아닌 것을 주면 not_rich. 막힌(다른 출처) 프레임이 있으면 그 안에 편집기가 있을 수 있다고 알린다."""
    t, bridge, close = open_page(site + "editor3/a.html")
    try:
        tok = t.approvals.issue("web_session:'%s' 탭에서 클릭·입력을 시작(10분간)" % t._title())
        sn = t.call("web_snapshot", limit=50)
        title = next(e["ref"] for e in sn["elements"] if e.get("label") == "글 제목")  # 서식 없는 한 줄 칸
        r = t.call("web_insert_rich", ref=title, html="<p>x</p>", approval=tok)
        assert r["error"]["code"] == "not_rich" and "다른 출처 프레임" not in r["error"]["message"], r
        t._blocked = 1  # 다른 출처 프레임을 하나 막았다고 친다(실제 다른 출처 프레임은 test_web_editor.py의 main.html)
        r = t.call("web_insert_rich", ref=title, html="<p>x</p>", approval=tok)
        assert r["error"]["code"] == "not_rich" and "다른 출처 프레임" in r["error"]["message"], r
        assert bridge.evaluate_main("document.getElementById('title').value")["value"] == ""
    finally:
        close()


def test_text_and_outline_read_open_shadow_text_so_nothing_is_reported_as_skipped(site):
    """열린 shadow 영역의 보이는 글도 읽는다(6차 18번). 읽었으므로 건너뛴 영역 수(shadow_skipped)는 나오지 않는다(자세한 시험: test_18_web_frames_drag.py)."""
    t, bridge, close = open_page(site + "editor3/src.html")
    try:
        tx = t.call("web_text")
        assert tx["ok"] and "shadow_skipped" not in tx and "그림자 영역 안의 안내 글" in tx["text"], tx
        o = t.call("web_outline")
        assert o["ok"] and "shadow_skipped" not in o and any("그림자 영역 안의 안내 글" in b.get("text", "") for b in o["blocks"]), o
    finally:
        close()


def test_executor_turns_picture_names_into_markers_and_bytes(tmp_path):
    """브라우저 없이: 그림 자리(<img data-pic>) → 자리표, 자리 없는 그림은 끝에, 그림 없는 자리는 빼고 알림, svg 도형은 그 뒤 번호."""

    class W:
        def __init__(self):
            self.calls = []

        def call_tool(self, name, **a):
            self.calls.append((name, a))
            return {"ok": True, "method": "paste", "verified": True, "tried": ["paste:ok"], "editor": "per-block", "host": "example.test"}

        def request(self, method, **p):
            return {}

    w = W()
    ex = ToolExecutor([Target("편집기", w, "웹 모드 창 '편집기'", generic=True, web=True)], IO(), catalogs=CAT)
    ex.store = S.AttachmentStore(tmp_path / "work")
    (ex.store.root / "a.png").write_bytes(png())
    (ex.store.root / "b.png").write_bytes(png(rgb=(0, 0, 200)))
    svg = '<svg xmlns="http://www.w3.org/2000/svg" width="40" height="20"><rect width="40" height="20" fill="#36c"/></svg>'
    out = j(ex.run("web_insert_rich", {"ref": 3, "html": '<p>앞</p><p><img data-pic="1"></p><img data-pic="3"><p>뒤</p>' + svg,
                                       "pictures": ["a.png", "b.png", {"marker": "가짜", "png_base64": "AAAA"}]}))
    assert out["ok"] and "host" not in out
    note = out["picture_note"]
    assert "그림 자리 3" in note and "끝에" in note and "이름이 아닌 1개" in note
    name, a = w.calls[-1]
    tag = re.search(r"\[\[EWW-PIC-([0-9a-f]+)-1\]\]", a["html"]).group(1)  # 부를 때마다 실행층이 만든 무작위 표
    m = lambda k: "[[EWW-PIC-%s-%d]]" % (tag, k)  # noqa: E731
    assert a["html"].startswith("<p>앞</p><p>%s</p><p>뒤</p>" % m(1)) and "<svg" not in a["html"] and "data-pic" not in a["html"]
    assert a["html"].index(m(3)) < a["html"].index(m(2))  # 도형은 제자리, 자리 없는 그림 2는 끝에
    assert [p["marker"] for p in a["pictures"]] == [m(1), m(2), m(3)]
    assert [p.get("upload") for p in a["pictures"]] == [True, True, None]  # 받아 둔 그림이 아닌 작업 폴더 파일은 승인 대상(워커가 묻는다), 도형은 아님
    assert [p["mime"] for p in a["pictures"]] == ["image/png"] * 3 and "memory" not in a
    assert base64.b64decode(a["pictures"][1]["png_base64"]) == png(rgb=(0, 0, 200))
    # 작업 폴더 밖은 워커에 넘기지 않고 bad_image
    assert j(ex.run("web_insert_rich", {"ref": 3, "html": "<p>x</p>", "pictures": ["../a.png"]}))["error"]["code"] == "bad_image"
    assert len(w.calls) == 1


def test_human_like_typing_is_the_last_step_and_keeps_the_words(make):
    """붙여넣기·편집 명령은 받지 않고 사람처럼 친 글자만 받는 편집기: 셋째 방법(브라우저 입력 명령)으로 한 줄 글은 들어간다."""
    ex, t, bridge, client = make("b.html?typed=1")
    assert t.real_input  # 시험 브라우저는 전용 브라우저 방식(브라우저 입력 명령이 있음)
    ed = editor_ref(ex)
    r = j(ex.run("web_insert_rich", {"ref": ed["ref"], "html": "<p>입력 문단</p>"}))
    assert r["ok"] and r["verified"] and r["method"] == "keys" and r["tried"] == ["paste:none", "command:none", "keys:ok"], r
    assert [x for _, x in flat(state(bridge))] == ["처음 문단입니다.", "입력 문단"]  # 한 번만


# ---- 5차 G25 독립 검토 반영(.tmp/devrun/review_b11.md) -------------------------------------------------------------

class RecIO(IO):
    """승인 카드를 모두 승인하되 무엇을 물었는지 적어 둔다."""

    def __init__(self):
        super().__init__()
        self.cards = []

    def approve(self, title, lines, reject="action", **_k):
        self.cards.append(title + "\n" + "\n".join(str(x) for x in lines))
        return True, ""


LONG = "가상 점검 기록의 한 줄입니다. " * 40  # 줄바꿈 없이 600자 남짓: 사람처럼 치기가 조각 셋으로 나눠 친다


def test_a_typing_stops_when_the_page_moves_focus_to_a_password_field(make):
    """A(검토 1): 조각마다 포커스를 다시 본다. 첫 조각 뒤 페이지가 비밀번호 칸으로 포커스를 옮기면 더 치지 않고 들어간 만큼을 알린다."""
    ex, t, bridge, client = make("d.html?steal=pw")
    ed = editor_ref(ex)
    r = j(ex.run("web_insert_rich", {"ref": ed["ref"], "html": "<p>%s</p>" % LONG}))
    e = r["error"]
    assert e["code"] == "verify_failed" and e["tried"] == ["paste:none", "command:none", "keys:stopped"], r
    assert "비밀번호 칸" in e["stopped"] and "일부만" in e["message"]
    st = state(bridge)
    assert st["pw"] == "" and 0 < len(st["typed"]) < len(LONG.replace(" ", "")) + 200  # 비밀번호 칸에는 한 글자도 가지 않았다
    assert LONG.startswith(st["typed"])  # 들어간 것은 앞 조각뿐


def test_a_typing_is_not_done_when_focus_is_in_a_cross_origin_frame_or_a_one_line_field(make):
    """A(검토 1): 포커스가 다른 출처 프레임 안(안이 안 보임)이거나 한 줄 칸이면 치지 않고 그 단계를 '쓸 수 없음'으로 끝낸다."""
    ex, t, bridge, client = make("d.html?steal=frame")
    ed = editor_ref(ex)
    r = j(ex.run("web_insert_rich", {"ref": ed["ref"], "html": "<p>프레임으로 가면 안 되는 글</p>"}))
    e = r["error"]
    assert e["code"] == "insert_failed" and e["tried"] == ["paste:none", "command:none", "keys:unusable"], r
    assert "다른 출처 프레임" in e["message"] and "아무것도 바뀌지 않음" in e["message"]
    time.sleep(0.3)
    st = state(bridge)
    assert st["typed"] == "" and st["frameTyped"] == ""
    ex2, t2, bridge2, _ = make("d.html?steal=title")
    ed2 = editor_ref(ex2)
    r2 = j(ex2.run("web_insert_rich", {"ref": ed2["ref"], "html": "<p>%s</p>" % LONG}))
    assert r2["error"]["tried"][-1] == "keys:stopped" and "여러 줄 글쓰기 칸이 아님(input)" in r2["error"]["stopped"], r2
    assert state(bridge2)["title"] == ""  # 한 줄 칸(제출될 수 있음)에는 치지 않았다


def test_a_web_type_checks_the_element_that_really_gets_the_text(make):
    """A(검토 4): ref가 숨은 입력칸 편집기의 보이는 영역이면 받는 칸에 포커스를 두고, 실제로 글을 받는 요소로 비밀번호 칸 검사를 한다."""
    ex, t, bridge, client = make("b.html?pwtrap=1")
    ed = editor_ref(ex)
    for tool, args in (("web_type", {"text": "비밀번호로 가면 안 됨"}), ("web_press", {"key": "a"})):
        r = j(ex.run(tool, dict(ref=ed["ref"], **args)))
        assert r["error"]["code"] == "secret", (tool, r)
    assert state(bridge)["pw"] == ""
    ex2, t2, bridge2, _ = make("b.html")  # 받는 칸이 정상이면 그 칸이 글자를 받는다
    ed2 = editor_ref(ex2)
    r = j(ex2.run("web_type", {"ref": ed2["ref"], "text": "받는 칸으로"}))
    assert r["ok"], r
    assert [x for _, x in flat(state(bridge2))][-1] == "받는 칸으로"


def test_b_enter_is_never_sent_so_a_chat_editor_does_not_send(make, tmp_path):
    """B(검토 2): 사람처럼 치기를 먼저 해 보게 기억돼 있어도 줄은 편집 명령으로 나눈다(Enter 키 없음): 'Enter로 보내는' 편집기가 보내지 않는다."""
    store = ChannelStore(tmp_path / "channels.json")
    store.record_insert("웹:127.0.0.1", "contenteditable", [("paste", False), ("command", False), ("keys", True)])
    assert store.insert_start("웹:127.0.0.1") == {"contenteditable": "keys"}
    ex, t, bridge, client = make("e.html", channels=store)
    ed = editor_ref(ex)
    r = j(ex.run("web_insert_rich", {"ref": ed["ref"], "html": "<p>첫 줄입니다</p><p>둘째 줄입니다</p><p>셋째 줄입니다</p>"}))
    assert r["ok"] and r["verified"] and r["tried"] == ["keys:ok"], r
    st = state(bridge)
    assert st["sent"] == [] and st["lines"] == ["첫 줄입니다", "둘째 줄입니다", "셋째 줄입니다"]  # 보내지 않았고, 줄은 나뉘었다


def test_b_editor_that_ignores_the_line_break_command_stops_and_tells(make):
    """B(검토 2): 편집기가 줄 나누기 명령을 받지 않으면(블록 수로 확인) 멈추고 들어간 것과 빠진 것을 알린다(다른 방법으로 다시 넣지 않음)."""
    ex, t, bridge, client = make("b.html?typed=1")
    ed = editor_ref(ex)
    r = j(ex.run("web_insert_rich", {"ref": ed["ref"], "html": "<h2>입력 제목</h2><p>입력 문단</p>"}))
    e = r["error"]
    assert e["code"] == "verify_failed" and e["tried"] == ["paste:none", "command:none", "keys:stopped"], r
    assert "줄 나누기" in e["stopped"] and "일부만" in e["message"]
    assert [x for _, x in flat(state(bridge))] == ["처음 문단입니다.", "입력 제목"]  # 첫 줄만, 한 번만


def test_c_fill_refuses_editors_and_keeps_working_on_a_one_line_editable(make):
    """C(검토 3): web_fill은 블록이 여럿인 편집기·숨은 입력칸·블록마다 편집기를 통째로 지우지 않는다. 한 줄짜리 작은 편집 칸은 그대로."""
    for page in ("a.html", "b.html", "c.html"):
        ex, t, bridge, client = make(page)
        before = state(bridge)
        ed = editor_ref(ex)
        r = j(ex.run("web_fill", {"ref": ed["ref"], "text": "통째로 바뀌면 안 됨"}))
        assert r["error"]["code"] == "rich_editor" and "web_insert_rich" in r["error"]["message"], (page, r)
        r = j(ex.run("web_do", {"steps": [{"do": "fill", "ref": ed["ref"], "text": "통째로 바뀌면 안 됨"}]}))
        assert r["ok"] is False and "rich_editor" in json.dumps(r, ensure_ascii=False), (page, r)
        assert state(bridge) == before, page
    ex, t, bridge, client = make("e.html")
    sn = j(ex.run("web_snapshot", {"limit": 50}))
    one = next(e["ref"] for e in sn["elements"] if e.get("label") == "한 줄 메모")
    r = j(ex.run("web_fill", {"ref": one, "text": "메모 한 줄"}))
    assert r["ok"] and r["verified"] and state(bridge)["one"] == "메모 한 줄", r


def test_c_hidden_input_and_per_block_editors_are_backed_up_for_view_and_copy_only(make):
    """C: 숨은 입력칸·블록마다 편집기도 편집 전 백업을 만든다([보기]·[복사]). [자동 되돌리기]는 끄고 까닭을 보인다."""
    for page, word in (("b.html", "입력을 받는 칸이 따로"), ("c.html", "블록마다")):
        ex, t, bridge, client = make(page)
        ed = editor_ref(ex)
        r = j(ex.run("web_insert_rich", {"ref": ed["ref"], "html": "<p>백업 뒤에 넣은 글</p>"}))
        assert r["ok"] and r.get("backup"), (page, r)
        rec = ex.edit_backup_record(r["backup"])
        assert rec["editor"] in ("hidden-input", "per-block") and "처음" in rec["text"] and "백업 뒤에" not in rec["text"], rec
        why = ex.edit_backup_state(r["backup"])
        assert why["ready"] is False and word in why["why"] and "[복사]" in why["why"], why
        res = ex.restore_edit_backup(r["backup"])
        assert res["ok"] is False and "백업 뒤에 넣은 글" in [x for _, x in flat(state(bridge))]  # 되돌리지 않았다


def test_d_replace_that_fails_everywhere_leaves_the_original(make):
    """D(검토 5): 바꾸기는 전체를 고른 뒤 넣기다(먼저 지우지 않음). 지우기만 받는 편집기에서 모든 방법이 실패해도 원래 글이 남는다."""
    ex, t, bridge, client = make("a.html?noinsert=1")
    before = state(bridge)
    ed = editor_ref(ex)
    r = j(ex.run("web_insert_rich", {"ref": ed["ref"], "html": "<h2>새 제목</h2><p>새 문단</p>", "mode": "replace"}))
    e = r["error"]
    assert e["code"] == "insert_failed" and "아무것도 바뀌지 않음" in e["message"] and e["changed"] is False, r
    assert state(bridge)["blocks"] == before["blocks"]


def test_d_failed_block_replace_says_what_changed(make):
    """D: 먼저 지우는 방법(replace_block)이 실패하면 잡아 둔 블록을 되돌려 보고, 못 되돌렸으면 '바뀌었다·줄었다'고 사실대로 알린다."""
    ex, t, bridge, client = make("a.html?noinsert=1")
    ed = editor_ref(ex)
    j(ex.run("web_blocks", {"ref": ed["ref"]}))
    r = j(ex.run("web_insert_rich", {"ref": ed["ref"], "html": "<p>바꾼 문단</p>", "mode": "replace_block", "block": 1}))
    e = r["error"]
    assert e["code"] == "insert_failed" and e["changed"] is True and e["restored_block"] is False, r
    assert "줄었음" in e["message"] and "아무것도 바뀌지 않음" not in e["message"]
    assert e["replaced_text"]["text"] == "처음 문단입니다."  # 사라진 글을 돌려준다
    assert [x for _, x in flat(state(bridge))] == ["둘째 문단입니다."]


def test_e_pictures_and_drawings_over_twelve_are_refused_before_anything(tmp_path):
    """E(검토 6): 그림 이름과 svg 도형은 합쳐 12개까지. 넘으면 실행층이 워커를 부르기 전에 거절한다."""
    calls = []

    class W:
        def call_tool(self, name, **a):
            calls.append(name)
            return {"ok": True}

        def request(self, method, **p):
            return {}

    ex = ToolExecutor([Target("편집기", W(), "웹 모드 창 '편집기'", generic=True, web=True)], IO(), catalogs=CAT)
    ex.store = S.AttachmentStore(tmp_path / "work")
    (ex.store.root / "a.png").write_bytes(png())
    svg = '<svg xmlns="http://www.w3.org/2000/svg" width="40" height="20"><rect width="40" height="20" fill="#36c"/></svg>'
    r = j(ex.run("web_insert_rich", {"ref": 3, "html": "<p>x</p>" + svg * 3, "pictures": ["a.png"] * 10}))
    assert r["error"]["code"] == "bad_image" and "합쳐" in r["error"]["message"] and "12" in r["error"]["message"], r
    assert calls == []


def test_e_marker_left_in_the_editor_is_not_success(make):
    """E(검토 6·13): 그림을 넣은 뒤 자리표 글자가 편집기에 남으면 성공으로 알리지 않는다(편집기 글을 직접 고치지 않는다)."""
    ex, t, bridge, client = make("a.html?nodelete=1")
    ed = editor_ref(ex)
    r = j(ex.run("web_insert_rich", {"ref": ed["ref"], "html": '<p>그림 앞</p><p><img data-pic="1"></p><p>그림 뒤</p>',
                                     "pictures": ["pictures/점검.png"]}))
    e = r["error"]
    assert e["code"] == "verify_failed", r
    assert any(x["what"] == "marker_text" and x["pictures"] == [1] for x in e["missing"]), e


def test_e_fake_and_duplicate_markers_are_neutralised(tmp_path):
    """E(검토 13): 자리표는 부를 때마다 무작위 표를 품고, 넣을 글에 원래 든 자리표 모양 글자는 빼며, 같은 data-pic은 첫 자리만 쓴다."""
    calls = []

    class W:
        def call_tool(self, name, **a):
            calls.append(a)
            return {"ok": True, "method": "paste", "verified": True}

        def request(self, method, **p):
            return {}

    ex = ToolExecutor([Target("편집기", W(), "웹 모드 창 '편집기'", generic=True, web=True)], IO(), catalogs=CAT)
    ex.store = S.AttachmentStore(tmp_path / "work")
    (ex.store.root / "a.png").write_bytes(png())
    html = '<p>[[EWW-PIC-1]] 가짜 [[EWW-PIC-abc-1]]</p><p><img data-pic="1"></p><p>사이</p><img data-pic="1">'
    out = j(ex.run("web_insert_rich", {"ref": 3, "html": html, "pictures": ["a.png"]}))
    out2 = j(ex.run("web_insert_rich", {"ref": 3, "html": html, "pictures": ["a.png"]}))
    a, b = calls
    m = a["pictures"][0]["marker"]
    assert re.fullmatch(r"\[\[EWW-PIC-[0-9a-f]{6}-1\]\]", m) and m != b["pictures"][0]["marker"]  # 부를 때마다 다른 표
    assert a["html"].count("EWW-PIC") == 1 and a["html"] == "<p> 가짜 </p><p>%s</p><p>사이</p>" % m
    assert "자리표 모양 글자 2개" in out["picture_note"] and "여러 번" in out["picture_note"] and out2["ok"]


def test_e_web_images_from_ai_html_are_not_inserted(make):
    """E(검토 14): AI가 쓴 html의 바깥 주소 그림은 넣지 않는다(실행층이 빼고, 페이지 부품도 한 번 더 뺀다)."""
    ex, t, bridge, client = make("a.html")
    ed = editor_ref(ex)
    html = '<p>글만</p><img src="https://example.invalid/t.png?q=%EB%8C%80%ED%99%94"><p>끝</p>'
    r = j(ex.run("web_insert_rich", {"ref": ed["ref"], "html": html}))
    assert r["ok"] and "바깥 주소 그림 1개" in r["picture_note"] and "web_grab_image" in r["picture_note"], r
    tok = t.approvals.issue("web_session:'%s' 탭에서 클릭·입력을 시작(10분간)" % t._title())
    t.grant_until = time.time() + 600
    r2 = t.call("web_insert_rich", ref=ed["ref"], html=html, approval=tok)  # 실행층을 거치지 않아도 페이지 부품이 뺀다
    assert r2["ok"] and "바깥 주소 그림" in r2["image_note"], r2
    assert ("image", "") not in flat(state(bridge))
    assert bridge.evaluate_main("document.querySelectorAll('#ed img').length")["value"] == 0


def test_e_work_folder_files_other_than_grabbed_pictures_ask_like_an_upload(make):
    """E(검토 7, 주 세션 판정): 받아 둔 그림(web_grab_image)·svg는 그대로 넣고, 그 밖의 작업 폴더 파일(첨부·받은 파일·이름만 pictures/로 옮긴 것)은
    파일 올리기처럼 넣을 때마다 승인(파일 이름과 사이트가 카드에). 자동 모드에서 외부 내용을 읽은 뒤면 언제나 묻는다."""
    from easywinwork.agent.automode import always_ask

    ex, t, bridge, client = make("a.html")
    io = ex.io = RecIO()
    ed = editor_ref(ex)
    r = j(ex.run("web_insert_rich", {"ref": ed["ref"], "html": '<p>받은 그림</p><p><img data-pic="1"></p>', "pictures": ["pictures/점검.png"]}))
    assert r["ok"] and r["verified"], r
    assert not any("파일 넣기" in c for c in io.cards), io.cards  # 받아 둔 그림은 묻지 않는다(첫 조작 승인만)
    (ex.store.root / "downloads").mkdir(exist_ok=True)
    (ex.store.root / "downloads" / "사진.png").write_bytes(png(rgb=(10, 120, 10)))
    (ex.store.root / "pictures" / "옮긴.png").write_bytes(png(rgb=(10, 10, 120)))  # 이름만 pictures/에 둔 파일(받아 둔 그림이 아님)
    for name in ("downloads/사진.png", "pictures/옮긴.png"):
        n0 = len(io.cards)
        r = j(ex.run("web_insert_rich", {"ref": ed["ref"], "html": '<p><img data-pic="1"></p>', "pictures": [name]}))
        assert r["ok"] and r.get("user_approved"), r
        card = "\n".join(io.cards[n0:])
        assert "파일 넣기" in card and name.split("/")[-1] in card and "127.0.0.1" in card, card
    act = "web_upload:'127.0.0.1' 편집기에 파일 넣기(downloads/사진.png)"
    assert always_ask(act, False, True) == "외부 내용을 읽은 뒤의 전송·게시" and always_ask(act, False, False) == ""
    # web_paste_image도 같다: 작업 폴더 파일이면 묻고, 받아 둔 그림이면 묻지 않는다
    n0 = len(io.cards)
    assert j(ex.run("web_paste_image", {"ref": ed["ref"], "file": "pictures/점검.png"}))["ok"]
    assert not any("파일 넣기" in c for c in io.cards[n0:])
    assert j(ex.run("web_paste_image", {"ref": ed["ref"], "file": "downloads/사진.png"}))["ok"]
    assert any("파일 넣기" in c and "사진.png" in c for c in io.cards[n0:])


def test_f_slow_editor_is_not_given_the_same_text_twice(make):
    """F(검토 8): 붙여넣기를 늦게(0.8초 뒤) 처리하는 편집기: '안 들어감'을 일찍 정하지 않아 다음 방법이 한 번 더 넣지 않는다."""
    ex, t, bridge, client = make("a.html?slow=800")
    ed = editor_ref(ex)
    r = j(ex.run("web_insert_rich", {"ref": ed["ref"], "html": "<h2>늦은 제목</h2><p>늦은 문단</p>"}))
    assert r["ok"] and r["tried"] == ["paste:ok"], r
    texts = [x for _, x in flat(state(bridge))]
    assert texts.count("늦은 제목") == 1 and texts.count("늦은 문단") == 1


def test_f_hidden_input_is_judged_by_what_the_editor_shows(make):
    """F(검토 9): 숨은 입력칸 편집기는 받는 칸이 아니라 보이는 내용으로 판단한다. 받는 칸에만 글이 들어가면 성공이 아니고, 남은 글은 되돌린다."""
    ex, t, bridge, client = make("f.html")
    ed = editor_ref(ex)
    assert ed["editor"] == "hidden-input"
    r = j(ex.run("web_insert_rich", {"ref": ed["ref"], "html": "<p>보이지 않는 칸에만</p>"}))
    assert r["ok"] is False and r["error"]["code"] == "insert_failed", r
    st = state(bridge)
    assert st["view"].strip() == "처음 문단입니다." and st["sink"] == ""


def test_f_append_that_lands_in_the_middle_is_not_success(make):
    """F(검토 10): 끝에 덧붙이기는 넣은 글이 정말 끝에 있는지 본다. 앞이나 중간에 들어갔으면 성공으로 알리지 않고 어디인지 알린다."""
    ex, t, bridge, client = make("a.html?atstart=1")
    ed = editor_ref(ex)
    r = j(ex.run("web_insert_rich", {"ref": ed["ref"], "html": "<p>끝에 가야 할 글</p>"}))
    e = r["error"]
    assert e["code"] == "verify_failed" and "중간" in e["message"], r
    pos = next(x for x in e["missing"] if x["what"] == "position")
    assert pos["after"].startswith("처음문단") and pos["after_chars"] > 0
    assert [x for _, x in flat(state(bridge))].count("끝에 가야 할 글") == 1  # 다시 넣지 않았다


def test_f_one_time_id_and_timeout_message_prevent_a_second_insert(make):
    """F(검토 11): 넣기마다 일회용 번호를 실어 페이지 부품이 같은 넣기를 두 번 하지 않는다. 시간 초과면 다시 넣지 말라고 알린다."""
    from easywinwork.web.bridge import BridgeError
    from easywinwork.web.tools import WebToolbox

    ex, t, bridge, client = make("a.html")
    ed = editor_ref(ex)
    args = dict(ref=ed["ref"], html="<p>한 번만</p>", mode="append", check_structure=True, keys=False, once="같은번호")
    r1 = t._ext("insert_rich", 25, True, **args)
    r2 = t._ext("insert_rich", 25, True, **args)
    assert r1["ok"] and r2["ok"] is False and r2["error"]["code"] == "duplicate", (r1, r2)
    assert [x for _, x in flat(state(bridge))].count("한 번만") == 1

    class Slow:
        stop_event = None
        connected = True
        REAL_INPUT = True

        def info(self):
            return {"version": 1}

        def request(self, cmd, args=None, timeout=20.0):
            if cmd == "tabs":
                return {"tabs": [{"id": 1, "title": "가상", "url": "https://example.test/a", "active": True}]}
            if cmd == "snapshot":
                return {"ok": True, "url": "https://example.test/a", "elements": [{"ref": 3, "kind": "edit", "tag": "div", "label": "본문", "rich": True}],
                        "total": 1}
            if cmd == "insert_rich":
                raise BridgeError("timeout", "브라우저가 25초 안에 답하지 않았습니다(Runtime.evaluate).")
            return {"ok": True}

    from easywinwork.automation.safety import Approvals, StopSwitch

    tb = WebToolbox(Slow(), approvals=Approvals(), stop=StopSwitch())
    tb.call("web_snapshot")
    tb.grant_until = time.time() + 600
    r = tb.call("web_insert_rich", ref=3, html="<p>x</p>")
    assert r["error"]["code"] == "timeout" and "다시 넣지 말고" in r["error"]["message"] and "web_blocks" in r["error"]["message"], r

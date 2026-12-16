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
import struct
import sys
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


def test_text_and_outline_tell_how_many_open_shadow_areas_were_skipped(site):
    """읽는 범위는 그대로 두고, 글이 든 열린 shadow 영역을 몇 개 건너뛰었는지만 알린다."""
    t, bridge, close = open_page(site + "editor3/src.html")
    try:
        tx = t.call("web_text")
        assert tx["ok"] and tx["shadow_skipped"] == 1 and "그림자 영역" not in tx["text"], tx
        o = t.call("web_outline")
        assert o["ok"] and o["shadow_skipped"] == 1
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
    assert a["html"].startswith("<p>앞</p><p>[[EWW-PIC-1]]</p><p>뒤</p>") and "<svg" not in a["html"] and "data-pic" not in a["html"]
    assert a["html"].index("[[EWW-PIC-3]]") < a["html"].index("[[EWW-PIC-2]]")  # 도형은 제자리, 자리 없는 그림 2는 끝에
    assert [p["marker"] for p in a["pictures"]] == ["[[EWW-PIC-1]]", "[[EWW-PIC-2]]", "[[EWW-PIC-3]]"]
    assert [p["mime"] for p in a["pictures"]] == ["image/png"] * 3 and "memory" not in a
    assert base64.b64decode(a["pictures"][1]["png_base64"]) == png(rgb=(0, 0, 200))
    # 작업 폴더 밖은 워커에 넘기지 않고 bad_image
    assert j(ex.run("web_insert_rich", {"ref": 3, "html": "<p>x</p>", "pictures": ["../a.png"]}))["error"]["code"] == "bad_image"
    assert len(w.calls) == 1


def test_human_like_typing_is_the_last_step_and_keeps_the_words(make):
    """붙여넣기·편집 명령은 받지 않고 사람처럼 친 글자만 받는 편집기: 셋째 방법(브라우저 입력 명령)으로 글은 들어가고 구조는 빠짐으로 알린다."""
    ex, t, bridge, client = make("b.html?typed=1")
    assert t.real_input  # 시험 브라우저는 전용 브라우저 방식(브라우저 입력 명령이 있음)
    ed = editor_ref(ex)
    r = j(ex.run("web_insert_rich", {"ref": ed["ref"], "html": "<h2>입력 제목</h2><p>입력 문단</p>"}))
    e = r["error"]
    assert e["code"] == "verify_failed" and e["tried"] == ["paste:none", "command:none", "keys:unverified"], r
    assert {"what": "headings", "expected": 1, "actual": 0} in e["missing"] or "headings" in e["structure"]["mismatch"]
    assert [x for _, x in flat(state(bridge))] == ["처음 문단입니다.", "입력 제목", "입력 문단"]  # 한 번만

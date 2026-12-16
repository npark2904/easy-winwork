"""4차 개선 2묶음(도구 결함): F10 원노트 현재 페이지 찾기, F3 svg → 그림, F4 캡처 붙이기 확인, F6 캔버스 입력."""
from __future__ import annotations

import base64

import pytest

from easywinwork.automation.com import ComToolbox


# ---------------------------------------------------------------- F10 원노트
HIER = ('<?xml version="1.0"?><one:Notebooks xmlns:one="http://schemas.microsoft.com/office/onenote/2013/onenote">'
        '<one:Notebook name="업무" ID="{nb}" isCurrentlyViewed="true"><one:Section name="회의" ID="{sec}" isCurrentlyViewed="true">'
        '<one:Page ID="{page-0}" name="지난 회의" />'
        '<one:Page ID="{page-1}" name="회의 메모" isCurrentlyViewed="true" />'
        '</one:Section></one:Notebook></one:Notebooks>')
PAGE = '<one:Page><one:Title><one:OE><one:T><![CDATA[회의 메모]]></one:T></one:OE></one:Title></one:Page>'


class OneNoteNoWindows:
    """사용자 PC처럼 Windows 속성이 없는(늦은 바인딩에서 이름을 못 찾는) 원노트."""

    def __init__(self, hier=HIER):
        self.hier, self.xml, self.updates = hier, PAGE, []

    def __getattr__(self, name):
        raise AttributeError("OneNote.Application.%s" % name)

    def GetHierarchy(self, start, scope):
        assert start == "" and scope == 4  # hsPages
        return self.hier

    def GetPageContent(self, pid):
        assert pid == "{page-1}"
        return self.xml

    def UpdatePageContent(self, xml):
        self.updates.append(xml)
        self.xml = xml


def one_box(app, tmp_path):
    return ComToolbox(1, "onenote", attach_fn=lambda h, k: (app, None), backup_dir=str(tmp_path / "bk"))


def test_onenote_without_windows_finds_current_page_from_hierarchy(tmp_path):
    app = OneNoteNoWindows()
    t = one_box(app, tmp_path)
    st = t.call("com_state", {})
    assert st["ok"] and st["page_id"] == "{page-1}" and st["page_title"] == "회의 메모", st
    assert "GetHierarchy" in st["page_found_by"]
    r = t.call("com_run", {"code": 'app.UpdatePageContent(page_xml.replace("회의 메모", "회의 메모2"))', "description": "제목"})
    assert r["ok"] and "회의 메모2" in app.xml and r["backup"]  # 승인 없이 바로(2026-12-15 사용자 결정), 페이지 사본은 뜬다


def test_onenote_no_current_page_explains_how_it_looked(tmp_path):
    app = OneNoteNoWindows(HIER.replace(' isCurrentlyViewed="true" />', " />"))
    st = one_box(app, tmp_path).call("com_state", {})
    assert st["ok"] is False and st["error"]["code"] == "no_page"
    msg = st["error"]["message"]
    assert "Windows.CurrentWindow" in msg and "GetHierarchy" in msg and "열어" in msg


def test_onenote_attach_tries_type_info_binding_first(monkeypatch):
    import win32com.client

    from easywinwork.automation import com

    seen = []
    monkeypatch.setattr(win32com.client.gencache, "EnsureDispatch", lambda prog: seen.append(("ensure", prog)) or "typed")
    monkeypatch.setattr(win32com.client, "Dispatch", lambda prog: seen.append(("late", prog)) or "late")
    assert com.attach_app(1, "onenote") == ("typed", None) and seen == [("ensure", "OneNote.Application")]

    def boom(prog):
        raise RuntimeError("형식 정보 없음")

    seen.clear()
    monkeypatch.setattr(win32com.client.gencache, "EnsureDispatch", boom)
    assert com.attach_app(1, "onenote") == ("late", None) and seen == [("late", "OneNote.Application")]


# ---------------------------------------------------------------- F3 svg → 그림(실행층)
FLOW = ('<svg xmlns="http://www.w3.org/2000/svg" width="300" height="80" viewBox="0 0 300 80">'
        '<rect x="5" y="20" width="90" height="40" fill="#dbe8ff" stroke="#335"/><text x="20" y="45">접수</text>'
        '<rect x="200" y="20" width="90" height="40" fill="#e6f5d8" stroke="#353"/><line x1="95" y1="40" x2="200" y2="40" stroke="#333"/></svg>')


def test_svg_is_drawn_to_png_with_markers_and_outside_addresses_dropped():
    from PySide6.QtGui import QImage

    from easywinwork.agent import svgpng

    html, pics, failed = svgpng.split_html("<p>앞</p>" + FLOW + "<p>뒤</p>" + FLOW.replace("접수", "판정"))
    assert failed == [] and len(pics) == 2
    assert html == "<p>앞</p><p>[[EWW-PIC-1]]</p><p>뒤</p><p>[[EWW-PIC-2]]</p>"
    img = QImage.fromData(base64.b64decode(pics[0]["png_base64"]))
    assert (img.width(), img.height()) == (300, 80) and (pics[0]["w"], pics[0]["h"]) == (300, 80)  # 원래 크기 그대로
    assert img.pixelColor(50, 40).name() == "#dbe8ff" and img.pixelColor(150, 5).name() == "#ffffff"  # 도형 색, 흰 바탕
    dirty = svgpng.clean('<svg><image href="http://evil.test/a.png"/><use xlink:href="http://evil.test/b#x"/>'
                         '<rect style="fill:url(http://evil.test/c)" onclick="x()"/><script>alert(1)</script></svg>')
    assert "evil.test" not in dirty and "script" not in dirty and "onclick" not in dirty
    bad = svgpng.split_html("<svg><rect></svg")[0]  # 닫히지 않은 svg는 건드리지 않는다
    assert "[[EWW-PIC" not in bad


class _WebClient:
    def __init__(self):
        self.calls = []

    def call_tool(self, name, **a):
        self.calls.append((name, a))
        return {"ok": True, "method": "paste", "verified": True, "pictures": {"placed": len(a.get("pictures") or []), "missed": []}}

    def request(self, method, **p):
        return {}


class _IO:
    def __init__(self):
        self.events, self.asked = [], []

    def event(self, ev):
        self.events.append(ev)

    def ask(self, q, options):
        self.asked.append((q, options))
        return options[0] if options else ""

    def approve(self, title, lines, reject="action"):
        return True, ""


def _web_exec():
    from easywinwork.agent.session import AgentSession
    from easywinwork.agent.toolexec import Target, ToolExecutor

    c = _WebClient()
    t = Target("편집기 — chrome", c, "웹", generic=True, web=True, access="write")
    ex = ToolExecutor([t], _IO(), catalogs=AgentSession.catalogs())
    return ex, c


def test_executor_turns_svg_into_pictures_for_web_insert_rich():
    ex, c = _web_exec()
    out = ex.run("web_insert_rich", {"program": "편집기 — chrome", "ref": 3, "html": "<p>흐름</p>" + FLOW,
                                     "pictures": [{"marker": "가짜", "png_base64": "AAAA"}]})
    assert not out.is_error, out.text
    name, a = c.calls[-1]
    mk = a["pictures"][0]["marker"]  # 자리표는 부를 때마다 실행층이 만든 무작위 표를 품는다(5차 G25 검토 13)
    assert name == "web_insert_rich" and "<svg" not in a["html"] and mk in a["html"] and mk.startswith("[[EWW-PIC-") and mk.endswith("-1]]")
    assert len(a["pictures"]) == 1  # AI가 준 pictures는 버린다
    assert base64.b64decode(a["pictures"][0]["png_base64"]).startswith(b"\x89PNG")
    ex.run("web_insert_rich", {"program": "편집기 — chrome", "ref": 3, "html": "<p>그림 없음</p>"})
    assert "pictures" not in c.calls[-1][1]


# ---------------------------------------------------------------- F4 캡처 붙이기: 붙이기 전에 AI에게 보여 주고, 본 그림을 그대로 붙인다
PNG = base64.b64encode(bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000002000000020802000000fdd49a73000000164944415478da63f8cfc0f09f818181e13f030303"
    "00001d0604fd8b7c2e9a0000000049454e44ae426082")).decode()


class _Src:
    def __init__(self):
        self.shots = []

    def call_tool(self, name, **a):
        self.shots.append((name, a))
        return {"ok": True, "png_base64": PNG, "w": 2, "h": 2}

    def request(self, method, **p):
        return {}


def _paste_exec():
    from easywinwork.agent.session import AgentSession
    from easywinwork.agent.toolexec import Target, ToolExecutor

    c, src = _WebClient(), _Src()
    web = Target("편집기 — chrome", c, "웹", generic=True, web=True, access="write")
    note = Target("원본 — notepad", src, "창", generic=True, access="read", hwnd=77)
    return ToolExecutor([web, note], _IO(), catalogs=AgentSession.catalogs()), c, src


def test_capture_paste_shows_the_crop_first_then_pastes_exactly_that():
    ex, c, src = _paste_exec()
    args = {"program": "편집기 — chrome", "ref": 3, "window": "원본 — notepad", "region": [10, 20, 300, 120]}
    out = ex.run("web_paste_image", dict(args))
    assert not out.is_error and out.images and "checked" in out.text, out.text  # 붙이지 않고 잘라낸 그림을 돌려준다
    assert not [x for x in c.calls if x[0] == "web_paste_image"]
    name, a = src.shots[-1]
    assert name == "win_screenshot" and a["region"] == [10.0, 20.0, 300.0, 120.0]
    assert a.get("keep_shot") is True and a.get("original") is True  # AI의 좌표 기준 그림을 덮지 않고, 원본 해상도로
    out = ex.run("web_paste_image", dict(args, checked=True))
    assert not out.is_error, out.text
    name, a = c.calls[-1]
    assert name == "web_paste_image" and a["png_base64"] == PNG and len(src.shots) == 1  # 다시 찍지 않고 본 그림 그대로
    out = ex.run("web_paste_image", dict(args, region=[0, 0, 5, 5], checked=True))  # 보지 않은 영역은 먼저 보여 준다
    assert out.images and len([x for x in c.calls if x[0] == "web_paste_image"]) == 1


def test_window_capture_for_paste_keeps_the_ai_shot_and_detects_scroll(monkeypatch):
    from easywinwork.automation import generic as G

    W, H = 100, 50
    page = {"img": bytes([255, 255, 255, 255]) * (W * H)}
    monkeypatch.setattr(G.w, "capture", lambda h: (W, H, page["img"]))
    monkeypatch.setattr(G.w, "rect", lambda h: (0, 0, W, H))
    monkeypatch.setattr(G.w, "caption", lambda h: "원본")
    monkeypatch.setattr(G.w, "IsWindow", lambda h: True)
    g = G.GenericToolbox()
    g.frame = g.cur = 5
    full = g.call("win_screenshot", {})
    assert full["ok"] and (full["w"], full["h"]) == (100, 50)
    shot0 = dict(g.shot)
    r = g.call("win_screenshot", {"region": [10, 10, 20, 10], "keep_shot": True, "original": True})
    assert r["ok"] and (r["w"], r["h"]) == (20, 10) and g.shot == shot0  # AI가 좌표를 잡은 그림은 그대로
    # 찍은 뒤 창 내용이 크게 바뀌면(스크롤 등) 붙이지 않는다
    img = bytearray(page["img"])
    for i in range(0, len(img) // 2, 4):
        img[i:i + 3] = b"\x00\x00\x00"
    page["img"] = bytes(img)
    r = g.call("win_screenshot", {"region": [10, 10, 20, 10], "keep_shot": True, "original": True})
    assert r["ok"] is False and r["error"]["code"] == "screen_changed", r


# ---------------------------------------------------------------- F6 캔버스 편집기: 클릭 직후 실제 키 입력
def test_typing_on_a_canvas_after_a_click_uses_real_keys():
    from test_r4_web_tools import BROWSERS, open_page, serve, state
    import json

    if not BROWSERS:
        pytest.skip("Edge/Chrome 없음")
    srv = serve()
    t, ap, bridge, close = open_page("http://127.0.0.1:%d/canvas.html" % srv.server_address[1])
    try:
        assert t.call("web_type", text="가A")["error"]["code"] == "no_focus"  # 클릭 전에는 칠 곳이 없다
        shot = t.call("web_screenshot")
        v = json.loads(bridge.evaluate_main("JSON.stringify({w: innerWidth, r: document.querySelector('canvas').getBoundingClientRect()})")["value"])
        k = shot["w"] / v["w"]
        r = t.call("web_mouse", action="click", x=round((v["r"]["x"] + 300) * k), y=round((v["r"]["y"] + 180) * k), label="작업판 빈 곳")
        assert r["ok"], r
        r = t.call("web_type", text="가A")
        assert r["ok"] and "실제 키" in r.get("note", ""), r
        assert json.loads(state(bridge, "__canvasState"))["typed"] == "가A"
        assert t.call("web_type", text="a\nb")["error"]["code"] == "newline"  # 줄바꿈(전송이 될 수 있음)은 web_press로
    finally:
        close()
        srv.shutdown()


def test_svg_goes_into_an_svg_dropping_editor_as_a_picture_and_after_block_keeps_others():
    """svg를 버리는 블록 편집기(컨플루언스류)에 도형이 그림으로 들어가고, 가운데 블록 뒤 삽입이 다른 블록을 지우지 않는다(F3)."""
    import json

    from test_r4_web_tools import BROWSERS, open_page, serve, state

    if not BROWSERS:
        pytest.skip("Edge/Chrome 없음")
    from easywinwork.agent import svgpng

    srv = serve()
    t, ap, bridge, close = open_page("http://127.0.0.1:%d/blocks.html?nosrc=1" % srv.server_address[1])
    try:
        snap = t.call("web_snapshot")
        ed = next(e["ref"] for e in snap["elements"] if e.get("rich"))
        assert t.call("web_insert_rich", ref=ed, html="<p>하나</p><p>둘</p><p>셋</p>")["ok"]
        before = [b["text"] for b in json.loads(state(bridge, "__blocksState"))["blocks"] if b["type"] == "p" and b["text"]]
        html, pics, failed = svgpng.split_html("<p>흐름도</p>" + FLOW)
        assert pics and not failed
        blocks = t.call("web_blocks", ref=ed)["blocks"]
        two = next(b["block"] for b in blocks if b.get("text", "").startswith("둘"))
        r = t.call("web_insert_rich", ref=ed, html=html, mode="after", block=two,
                   pictures=[{"marker": p["marker"], "png_base64": p["png_base64"]} for p in pics])
        assert r["ok"] and r["pictures"]["placed"] == 1 and not r["pictures"]["missed"], r
        st = json.loads(state(bridge, "__blocksState"))["blocks"]
        texts = [b["text"] for b in st if b["type"] == "p" and b["text"]]
        assert texts == ["하나", "둘", "흐름도", "셋"], st  # 가운데 뒤에 들어가고 다른 블록은 그대로
        assert sum(b.get("imgs", 0) for b in st) == 1 and not any("EWW-PIC" in b["text"] for b in st), st
        assert before == ["하나", "둘", "셋"]
    finally:
        close()
        srv.shutdown()


# ---------------------------------------------------------------- F5 목록 항목 단위 편집
def test_list_items_get_numbers_and_edits_keep_other_items():
    import json

    from test_r4_web_tools import BROWSERS, open_page, serve, state

    if not BROWSERS:
        pytest.skip("Edge/Chrome 없음")
    srv = serve()
    t, ap, bridge, close = open_page("http://127.0.0.1:%d/blocks.html?nosrc=1" % srv.server_address[1])
    try:
        ed = next(e["ref"] for e in t.call("web_snapshot")["elements"] if e.get("rich"))
        assert t.call("web_insert_rich", ref=ed, html="<h2>점검</h2><ul><li>하나</li><li>둘</li><li>셋</li></ul><p>끝 문단</p>")["ok"]
        bl = t.call("web_blocks", ref=ed)["blocks"]
        lst = next(b for b in bl if b["type"] == "list")
        n = lst["block"]
        assert [x["item"] for x in lst["items"]] == ["%d.1" % n, "%d.2" % n, "%d.3" % n]
        r = t.call("web_insert_rich", ref=ed, html="<li>둘 다음</li>", mode="after", block="%d.2" % n)
        assert r["ok"], r
        items = [x["text"] for x in next(b for b in r["blocks"] if b["type"] == "list")["items"]]
        assert items == ["하나", "둘", "둘 다음", "셋"], r["blocks"]
        r = t.call("web_insert_rich", ref=ed, html="<p>목록 사이 문단</p>", mode="after", block="%d.1" % n)
        assert r["ok"], r
        st = json.loads(state(bridge, "__blocksState"))["blocks"]
        texts = " | ".join(b["text"] for b in st if b["text"])
        assert all(w in texts for w in ("하나", "목록 사이 문단", "둘", "둘 다음", "셋", "끝 문단")), texts
        assert texts.index("하나") < texts.index("목록 사이 문단") < texts.index("둘 다음"), texts
        bl = t.call("web_blocks", ref=ed)["blocks"]
        two = next(x["item"] for b in bl if b["type"] == "list" for x in b["items"] if x["text"] == "둘")
        r = t.call("web_replace_text", ref=ed, block=two, find="둘", replace="둘째")
        assert r["ok"] and r["verified"], r
        r = t.call("web_replace_text", ref=ed, block=two, find="없는 글", replace="x")
        assert r["error"]["code"] == "not_found"
        # 목록 블록을 통째로 바꾸면 묻지 않고(2026-12-15 사용자 결정) 사라진 항목을 결과 replaced_text로 돌려준다
        blk = next(b["block"] for b in t.call("web_blocks", ref=ed)["blocks"] if b["type"] == "list" and any(x["text"] == "둘째" for x in b["items"]))
        r = t.call("web_insert_rich", ref=ed, html="<p>새 내용</p>", mode="replace_block", block=blk)
        assert r["ok"] and "둘째" in r["replaced_text"]["items"] and "둘째" in r["replaced_text"]["text"], r
        texts = " | ".join(b["text"] for b in json.loads(state(bridge, "__blocksState"))["blocks"] if b["text"])
        assert "새 내용" in texts and "둘째" not in texts, texts
    finally:
        close()
        srv.shutdown()

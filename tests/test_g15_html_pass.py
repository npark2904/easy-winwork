"""5차 G15 서식째 옮기기(브라우저): 원본 글의 한 구역을 web_read_blocks(as_file)로 읽으면 실행층이 서식을 작업 폴더에 보관하고
AI에게는 이름만 주며, 그 이름을 web_insert_rich(file)에 주면 같은 구조(제목·목록·표·링크)가 편집기에 들어간다.

저장소 안의 모의 페이지(tests/web/editor/copy.html)를 임시 프로필의 헤드리스 브라우저로 연다. 실제 사이트·사용자 브라우저는 쓰지 않고,
시험이 띄운 브라우저만 닫는다(test_g24_web_outline.py와 같은 방식).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_g24_web_outline import open_page, site  # noqa: E402,F401  (site는 pytest 준비물)
from test_multi_window import CAT, IO  # noqa: E402

from easywinwork.agent import attach_store as S  # noqa: E402
from easywinwork.agent.toolexec import Target, ToolExecutor  # noqa: E402


class Client:
    """실행층이 부르는 워커 자리에 시험이 띄운 웹 도구 상자를 끼운다. 승인 토큰은 도구 상자의 승인 장부가 낸다."""

    def __init__(self, tb):
        self.tb = tb

    def request(self, method, **p):
        assert method == "issue_approval", method
        return {"token": self.tb.approvals.issue(p["action"])}

    def call_tool(self, name, **a):
        return self.tb.call(name, a)


def j(out):
    return json.loads(out.text)


@pytest.fixture()
def page(site, tmp_path):
    t, bridge, close = open_page(site + "editor/copy.html")
    io = IO()
    ex = ToolExecutor([Target("copy", Client(t), "웹 모드 창 '서식째 옮기기 시험 페이지'", generic=True, web=True)], io, catalogs=CAT)
    ex.store = S.AttachmentStore(tmp_path / "work")
    yield ex, t, bridge
    close()


def test_section_is_kept_as_a_file_and_inserted_by_name(page):
    ex, t, bridge = page
    o = j(ex.run("web_outline", {}))
    head = next(b for b in o["blocks"] if b.get("text") == "준비물")
    out = ex.run("web_read_blocks", {"start": head["n"], "as_file": True})
    d = j(out)
    assert d["ok"] and "html" not in d and "<ul" not in out.text and "숨은 문구" not in out.text, d  # 서식은 AI에게 가지 않는다
    assert d["saved_html"] == ex._materials().tag + "-1.html" and d["end"] == head["end"] and d["chars"] > 30
    assert d["url"].endswith("/editor/copy.html")  # 이어 읽기 열쇠에 페이지 주소를 쓴다
    kept = (ex.store.root / d["saved_html"]).read_text(encoding="utf-8")
    assert "<h2>준비물</h2>" in kept and "<h3>" in kept and "<table>" in kept and "<li>측정기 본체</li>" in kept
    assert 'href="http://127.0.0.1:' in kept and "/doc/power.html" in kept  # 링크는 절대 주소
    assert "숨은 문구" not in kept and "복사" not in kept and "다음 구역" not in kept  # 숨긴 글·단추·범위 밖은 싣지 않는다
    assert j(ex.run("web_read_blocks", {"start": head["n"], "as_file": True, "offset": 3}))["error"]["code"] == "bad_args"

    sn = j(ex.run("web_snapshot", {"limit": 100}))
    dest = next(e["ref"] for e in sn["elements"] if e.get("label") == "붙일 편집기")
    r = j(ex.run("web_insert_rich", {"ref": dest, "file": d["saved_html"]}))
    assert r["ok"] and r["verified"] and r["user_approved"], r  # 처음 조작은 승인(시험 IO가 승인)
    want = {"headings": 2, "list_items": 3, "tables": 1, "rows": 3, "links": 1}
    assert {k: r["structure"]["actual"][k] for k in want} == want, r["structure"]
    got = bridge.evaluate_main("document.getElementById('dest').innerHTML")["value"]
    assert "<h2>준비물</h2>" in got and "센서" in got and "숨은 문구" not in got and "power.html" in got
    # 대화가 바뀐 뒤(보관소를 비움) AI가 기억하는 예전 이름으로는 붙이지 않는다
    ex.forget_work()
    assert j(ex.run("web_insert_rich", {"ref": dest, "file": d["saved_html"]}))["error"]["code"] == "bad_file"

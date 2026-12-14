"""S6: 화면 지도 학습 저장. 지정한 이름이 learned 파일에 저장되고, 새 세션(새 워커)에서 AI 도구가 그 이름을 쓴다."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
import yaml

from conftest import MockApp
from easywinwork.agent.toolexec import Target, ToolExecutor
from easywinwork.agent.types import PickResponse
from easywinwork.automation import win32 as w
from easywinwork.automation.client import launch_worker
from easywinwork.automation.screenmap import load_app
from easywinwork.knowledge import learned as L
from test_pick_worker import _style_no_id, center, phys, picker, trimmed_map

pytestmark = pytest.mark.mockapp


def _hashes(d: Path) -> dict[str, str]:
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in d.glob("*.yaml")}


def test_persist_field_writes_only_learned_file_and_reloads(mock: MockApp, tmp_path):
    d = trimmed_map(tmp_path, ("Style No",))
    base = _hashes(d)
    am = load_app(d)
    p, tb = picker(mock, am)
    h = mock.ctrl(_style_no_id(), cls="ThunderRT6TextBox")
    assert p.register_temp("w:%d" % h, "스타일번호")["ok"]
    _, sc = tb.s.current()
    path = L.persist_field(am, sc, "스타일번호")
    assert path.parent.name == "learned" and path.name == "il_general.yaml"
    assert _hashes(d) == base, "원래 지도 파일이 바뀌었다"
    f = tb.field("스타일번호")
    assert f.learned and not f.temp
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert doc["fields"][0]["name"] == "스타일번호" and doc["fields"][0]["locate"]["class"] == "ThunderRT6TextBox"
    assert "temp" not in doc["fields"][0] and "learned" not in doc["fields"][0]
    # 새로 읽으면 칸이 들어 있다
    am2 = load_app(d)
    f2 = am2.screen("il_general").field("스타일번호")
    assert f2.learned and f2.locate.id == _style_no_id()
    assert [x["name"] for x in L.list_learned(am2)] == ["스타일번호"]
    # 위험 표시를 바꿔 다시 저장하면 파일 항목이 하나로 유지되고 바뀐다
    L.persist_field(am, sc, "스타일번호", danger=True)
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert len(doc["fields"]) == 1 and doc["fields"][0]["danger"] is True
    # 원래 지도의 칸은 지울 수 없다. 저장한 칸은 지울 수 있다.
    with pytest.raises(L.LearnError):
        L.forget_field(am, sc, "접수일자")
    L.forget_field(am, sc, "스타일번호")
    assert yaml.safe_load(path.read_text(encoding="utf-8"))["fields"] == []
    assert load_app(d).screen("il_general").candidates("스타일번호") == [] or "스타일번호" not in [
        x.name for x in load_app(d).screen("il_general").fields]


def test_learned_name_never_overrides_map_and_bad_file_is_ignored(mock: MockApp, tmp_path):
    d = trimmed_map(tmp_path, ())
    ld = d / "learned"
    ld.mkdir()
    (ld / "il_general.yaml").write_text(yaml.safe_dump({"screen": "il_general", "fields": [
        {"name": "접수일자", "kind": "text", "locate": {"id": 1}}]}, allow_unicode=True), encoding="utf-8")
    sc = load_app(d).screen("il_general")
    assert sc.field("접수일자").kind == "date" and not sc.field("접수일자").learned  # 지도가 우선
    (ld / "il_general.yaml").write_text(": : 깨진 파일 [", encoding="utf-8")
    assert load_app(d).screen("il_general").field("접수일자").kind == "date"  # 깨져도 지도는 열린다


def test_persist_requires_temp_field(mock: MockApp, tmp_path):
    d = trimmed_map(tmp_path, ())
    am = load_app(d)
    _, tb = picker(mock, am)
    _, sc = tb.s.current()
    with pytest.raises(L.LearnError):
        L.persist_field(am, sc, "접수일자")


class _IO:
    def __init__(self, resp):
        self.resp, self.events, self.reqs = resp, [], []

    def event(self, ev):
        self.events.append(ev)

    def ask(self, q, o):
        return o[0] if o else ""

    def approve(self, t, l, reject="action"):
        return True, ""

    def pick(self, req):
        self.reqs.append(req)
        return self.resp(req)


def test_pick_target_remember_saves_and_new_session_uses_the_name(mock: MockApp, tmp_path):
    """종단: 사용자가 칸을 찍고 '다음에도 쓰게 저장' → 새 워커(새 대화)에서 AI 도구가 그 이름으로 입력."""
    d = trimmed_map(tmp_path, ("Style No",))
    h = mock.ctrl(_style_no_id(), cls="ThunderRT6TextBox")
    c1 = launch_worker("normal", str(d), hotkey=False)
    c2 = None
    try:
        c1.request("attach", hwnd=mock.frame)
        x, y = center(phys(h))
        io = _IO(lambda req: PickResponse(status="picked", point=(x, y), name="스타일번호", remember=True))
        ex = ToolExecutor([Target("mock", c1)], io)
        out = json.loads(ex.run("pick_target", {"question": "스타일 번호 칸이 어디인가요?", "query": "Style No", "kind": "field"}).text)
        assert out["ok"] and out["field"] == "스타일번호" and out["saved"] is True, out
        assert any("저장했습니다" in e.data.get("text", "") for e in io.events if e.kind == "notice")
        c1.close()
        c1 = None
        assert (d / "learned" / "il_general.yaml").is_file()
        # 새 세션: 지정 없이 바로 그 이름을 쓴다
        c2 = launch_worker("normal", str(d), hotkey=False)
        c2.request("attach", hwnd=mock.frame)
        ex2 = ToolExecutor([Target("mock", c2)], _IO(lambda r: None))
        r = json.loads(ex2.run("set_field", {"field": "스타일번호", "value": "LRN-007"}).text)
        assert r["ok"], r
        assert mock.dump()["model"]["style_no"] == "LRN-007"
        assert "스타일번호" in json.loads(ex2.run("get_state", {}).text)["text"]
        # 지우기
        res = c2.request("forget_learned", name="스타일번호")
        assert res["ok"]
        assert json.loads(ex2.run("read_field", {"field": "스타일번호"}).text)["error"]["code"] == "not_found"
    finally:
        for c in (c1, c2):
            if c:
                c.close()


def test_remember_false_is_session_only(mock: MockApp, tmp_path):
    d = trimmed_map(tmp_path, ("Style No",))
    h = mock.ctrl(_style_no_id(), cls="ThunderRT6TextBox")
    c = launch_worker("normal", str(d), hotkey=False)
    try:
        c.request("attach", hwnd=mock.frame)
        x, y = center(phys(h))
        io = _IO(lambda req: PickResponse(status="picked", point=(x, y), name="임시스타일", remember=False))
        out = json.loads(ToolExecutor([Target("mock", c)], io).run("pick_target", {"question": "?", "query": "Style No"}).text)
        assert out["ok"] and out.get("temporary") and "saved" not in out
        assert not (d / "learned").exists()
        assert c.request("list_learned")["items"][0]["saved"] is False
    finally:
        c.close()


def test_toolbar_alias_persist(mock: MockApp, tmp_path):
    d = trimmed_map(tmp_path, ())
    am = load_app(d)
    p, tb = picker(mock, am)
    assert p.register_temp("m:toolbar:조회", "검색실행")["ok"]
    L.persist_toolbar(am, "검색실행")
    assert yaml.safe_load((d / "learned" / "_app.yaml").read_text(encoding="utf-8"))["toolbar"]["검색실행"]["x"] > 0
    assert load_app(d).toolbar.buttons["검색실행"].learned

"""화면 지도(YAML) 형식 검사 — MockApp을 띄우지 않는 빠른 테스트."""
from __future__ import annotations

import pytest

from easywinwork.automation.screenmap import UnknownName, load_app, norm

APP = load_app("mockapp")


def test_app_map_loads_both_screens():
    assert set(APP.loaded) == {"il_general", "general"}
    assert APP.toolbar.buttons["등록"].danger and not APP.toolbar.buttons["조회"].danger
    assert APP.menus.items["접수관리"].items[:2] == ["접수_일반검사", "접수_IL_GENERAL"]
    assert APP.screen("접수_IL_GENERAL").screen == "il_general"


@pytest.mark.parametrize("screen", ["il_general", "general"])
def test_names_unique_and_references_valid(screen):
    sc = APP.loaded[screen]
    names = [f.name for f in sc.fields]
    assert len(names) == len(set(names))
    for f in sc.fields:
        if f.lookup:
            for ref in (f.lookup.button, f.lookup.code):
                if ref:
                    assert sc.field(ref)  # 연결된 버튼·숨은 코드 칸이 있어야 함
        for ts, tab in f.tab.items():
            assert tab in sc.tabsets[ts].tabs
        if f.kind == "button" and any(wd in f.name for wd in ("등록", "삭제")):
            assert f.danger, f.name
    for ts in sc.tabsets.values():
        if ts.parent:
            assert ts.parent.tab in sc.tabsets[ts.parent.tabset].tabs


def test_required_fields_marked():
    sc = APP.loaded["il_general"]
    req = {f.name for f in sc.fields if f.required}
    assert req == {"접수바이어", "신청업체 코드", "Protocol / Standard", "Sample Type", "접수일자"}


def test_name_resolution():
    sc = APP.loaded["il_general"]
    assert sc.field("style no").name == "Style No"
    assert sc.field("바이어").name == "접수바이어"
    assert sc.tab_of("입력항목2") == ("inner", "입력항목2")
    assert sc.tab_path("inner", "입력항목2") == [("outer", "기본내역"), ("inner", "입력항목2")]
    with pytest.raises(UnknownName) as e:
        sc.field("Stile No")
    assert "Style No" in e.value.candidates
    assert norm(" Protocol / Standard ") == "protocolstandard"

"""S4: 진행 칸 강조용 위치 조회(워커 focus_rects)와 실행층 힌트."""
from __future__ import annotations

import pytest

from easywinwork.agent.toolexec import focus_hint
from easywinwork.automation import win32 as w
from easywinwork.automation.client import launch_worker


def test_focus_hint_names_only_no_values():
    assert focus_hint("set_field", {"field": "접수바이어", "value": "비밀값"}) == {"fields": ["접수바이어"], "program": None}
    h = focus_hint("set_fields", {"items": [{"field": "A", "value": 1}, {"field": "B", "value": 2}]})
    assert h["fields"] == ["A", "B"] and "value" not in str(h)
    assert focus_hint("click", {"button": "등록"})["fields"] == ["등록"]
    assert focus_hint("win_click", {"label": "확인", "control": 3})["control"] == 3
    assert focus_hint("win_click", {"label": "확인", "x": 10, "y": 20})["point"] == [10, 20]
    assert focus_hint("win_uia_do", {"element": 5, "action": "click", "label": "저장"})["element"] == 5
    assert focus_hint("get_state", {}) is None and focus_hint("ask_user", {"question": "?"}) is None


@pytest.mark.mockapp
def test_focus_rects_mapped_fields_toolbar_and_unknown(mock):
    c = launch_worker("normal", "mockapp", hotkey=False)
    try:
        c.request("attach", hwnd=mock.frame)
        res = c.control("focus_rects", hint={"fields": ["접수일자", "등록", "없는칸"]})
        assert res["exposed"]
        labels = {b["label"]: b["rect"] for b in res["boxes"]}
        assert set(labels) == {"접수일자", "등록"}  # 모르는 이름은 조용히 제외
        fl, ft, fr, fb = res["frame_rect"]
        for r in labels.values():
            assert fl <= r[0] < r[2] <= fr and ft <= r[1] < r[3] <= fb
        # 읽기 전용: 호출해도 값이 바뀌지 않는다
        assert c.control("focus_rects", hint={"fields": ["접수일자"]})["boxes"]
        assert c.control("focus_rects", hint={})["boxes"] == []
    finally:
        c.close()


@pytest.mark.mockapp
def test_focus_rects_hidden_when_target_covered_or_minimized(mock):
    c = launch_worker("normal", "mockapp", hotkey=False)
    try:
        c.request("attach", hwnd=mock.frame)
        w.ShowWindow(mock.frame, 6)  # SW_MINIMIZE
        import time

        time.sleep(0.4)
        res = c.control("focus_rects", hint={"fields": ["접수일자"]})
        assert res["exposed"] is False and res["boxes"] == []
        w.ShowWindow(mock.frame, 4)  # SW_SHOWNOACTIVATE
    finally:
        c.close()


@pytest.mark.mockapp
def test_focus_rects_generic_control(mock):
    c = launch_worker("normal", "generic", hotkey=False)
    try:
        c.request("attach_generic", hwnd=mock.frame)
        ctl = c.call_tool("win_controls")["controls"]
        ed = next(x for x in ctl if x["kind"] == "edit" and x.get("enabled", True))
        res = c.control("focus_rects", hint={"control": ed["n"], "label": "입력칸"})
        assert res["exposed"] and res["boxes"][0]["label"] == "입력칸"
        assert c.control("focus_rects", hint={"control": 9999})["boxes"] == []
    finally:
        c.close()

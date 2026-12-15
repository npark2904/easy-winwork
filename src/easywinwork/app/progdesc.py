"""창 칩 '프로그램 정보'(4차 F18): 어떤 구조의 프로그램이고 이 앱이 어떻게 다루는지 짧게 설명하는 글을 만든다.

자료는 워커가 이미 갖고 있는 판정(`win_state`의 `adapters[상태·정확도·이유]`, 창 클래스·컨트롤 수)이다. 화면은 여기서 만든 줄을 그대로 보인다.
"""
from __future__ import annotations

ORDER = ["office_com", "web_extension", "win32", "uia", "vision"]
HOW = {"office_com": "오피스 직접(COM)", "web_extension": "웹 확장", "win32": "창 메시지(표준 컨트롤)",
       "uia": "접근성(UI Automation)", "vision": "화면 보고 좌표 클릭(비전)"}
NAME = {"office_com": "오피스 자동화(COM)", "web_extension": "웹 확장", "win32": "표준 컨트롤", "uia": "접근성(UIA)", "vision": "비전"}


def _built(cands: dict, cls: str) -> str:
    st = {k: v.get("status") for k, v in cands.items()}
    if st.get("office_com") == "ready":
        return "오피스 프로그램"
    if cls.startswith("Chrome_WidgetWin"):
        return "웹 화면(Chromium·Electron)"
    if st.get("win32") == "ready":
        return "표준 윈도우 컨트롤"
    if st.get("win32") == "partial":
        return "표준 컨트롤 일부 + 자체 그림 컨트롤"
    if st.get("uia") in ("ready", "partial"):
        return "자체 그림 화면(접근성 정보 있음)"
    return "자체 그림 화면(읽을 수 있는 컨트롤·접근성 정보 없음)"


def describe(kind: str, program: str, state: dict | None = None) -> dict:
    """kind: generic | web | excel | mapped. state: 일반 모드면 워커 `win_state` 결과.
    돌려주는 것: {program, rows: [[이름, 값]...], reasons: [..], visionOnly}"""
    state = state or {}
    reasons: list[str] = []
    vision = False
    if kind == "web":
        built, how, acc = "웹 화면(브라우저 페이지)", "웹 요소(페이지 구조를 직접 읽고 씀, 마우스·키보드를 쓰지 않음)", "높음"
        reasons.append("브라우저에 연결해 페이지 구조를 읽습니다.")
    elif kind == "excel":
        built, how, acc = "오피스 프로그램(엑셀)", "엑셀 직접(COM: 셀을 직접 읽고 씀)", "높음"
        reasons.append("엑셀에 COM(자동화)으로 붙었습니다.")
    elif kind == "mapped":
        built, how, acc = "표준 윈도우 컨트롤(화면 지도 있음)", "화면 지도(칸 이름) + 창 메시지", "높음"
        reasons.append("이 프로그램용 화면 지도가 있어 칸을 이름으로 다룹니다.")
    else:
        cands = {c.get("adapter"): c for c in state.get("adapters") or [] if c.get("adapter")}
        cls = str(state.get("class") or "")
        built = _built(cands, cls)
        use = [a for a in ORDER if cands.get(a, {}).get("status") == "ready" and a != "vision"][:1]
        use += [a for a in ORDER if cands.get(a, {}).get("status") == "partial"]
        use.append("vision")
        how = " + ".join(HOW[a] for a in use)
        acc = cands.get(use[0], {}).get("accuracy") or ("낮음" if use[0] == "vision" else "-")
        vision = use[0] == "vision"
        for a in ORDER:
            c = cands.get(a)
            if c and c.get("status") != "n/a" and c.get("reason"):
                reasons.append("%s: %s" % (NAME[a], c["reason"]))
        ctl = state.get("controls") or {}
        if cls or ctl:
            reasons.append("창 클래스 %s · 표준 컨트롤 %s개 · 자체 그림 %s개" % (cls or "?", ctl.get("std", "?"), ctl.get("custom", "?")))
        if not cands:
            how, acc = "판정 정보를 읽지 못했습니다", "-"
    rows = [["프로그램", program or "-"], ["만든 방식", built], ["조작 방식", how], ["정확도", acc]]
    return {"program": program, "rows": rows, "reasons": reasons, "visionOnly": vision}

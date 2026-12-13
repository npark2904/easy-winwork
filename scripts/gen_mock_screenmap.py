"""MockApp을 띄워 컨트롤 목록(테스트 훅)을 읽고 screenmaps/mockapp/*.yaml을 만든다.

MockApp 전용이다(실제 Fiti에는 테스트 훅이 없음). 실제 Fiti 지도는 P5 화면 학습으로 만든다.
    uv run python scripts/gen_mock_screenmap.py
"""
from __future__ import annotations

import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests"), str(ROOT)]

from conftest import MockApp  # noqa: E402
from easywinwork.automation.screenmap import MAPS_DIR, dump_yaml, is_danger_text, load_app  # noqa: E402
from mockapp.activebar import MENU_ITEMS  # noqa: E402

GRID_NAMES = {"samples": "시료 목록", "tests": "시험항목 목록", "sample_names": "시료명 목록",
              "packages": "패키지 목록", "fee_grid": "수수료 목록"}
ALIASES = {"buyer_name": ["바이어", "buyer"], "applicant_code": ["신청업체", "업체코드"], "protocol": ["Protocol", "프로토콜"],
           "style_no": ["스타일번호", "style"], "po_no": ["PO번호", "po"], "receipt_date": ["접수일"],
           "sample_type": ["시료종류"], "test_code": ["시험코드"]}
SHIFT = 5000


def norm_x(x: int) -> int:
    """비활성 탭 때문에 밀린 x를 활성 위치로 되돌린다(-5000 단위)."""
    while x < -SHIFT // 2:
        x += SHIFT
    return x


def base_name(name: str) -> str:
    name = re.sub(r"\s*\(.*\)$", "", name).strip()
    return re.sub(r"\s+코드$", "", name)


def build_screen(d: dict) -> dict:
    ctrls = d["controls"]
    required = set(d.get("required", []))
    code_owner = {c["code_key"]: c for c in ctrls if c.get("code_key")}
    tabsets: dict[str, dict] = {}
    for c in ctrls:
        if c["kind"] == "tab":
            ts = {"locate": {"class": c["win_class"], "x": norm_x(c["x"]), "y": c["y"], "w": c["w"], "h": c["h"]},
                  "tabs": c["tab_names"], "header_h": 20}
            if c["tabs"]:
                ts["parent"] = {"tabset": c["tabs"][-1][0], "tab": c["tabs"][-1][1]}
            tabsets[c["label"]] = ts

    fields, used = [], set()
    by_key = {c["key"]: c for c in ctrls if c["key"]}
    names: dict[str, str] = {}
    last_input = None
    for c in ctrls:
        kind = c["kind"]
        if kind in ("frame", "tab") or (c["w"] == 0 and c["h"] == 0):
            continue
        hidden = not c["visible"]
        if kind == "button":
            name = c["text"] or c["label"]
            if not name and c["search"] and last_input:
                name = base_name(names[last_input["key"]]) + " 검색"
            if not name:
                continue
        elif kind == "grid":
            if hidden or c["key"] not in GRID_NAMES:
                continue
            name = GRID_NAMES[c["key"]]
        else:
            if not c["label"]:
                continue
            if c["key"] in code_owner:  # 숨은 코드 칸
                kind = "code"
                name = base_name(code_owner[c["key"]]["label"]) + " 숨은코드"
            else:
                name = c["label"]
                if c.get("lookup"):
                    kind = "lookup"
                elif kind == "text" and c.get("number"):
                    kind = "number"
        base, n = name, 2
        while name in used:
            name = "%s (%d)" % (base, n)
            n += 1
        used.add(name)
        if c["key"]:
            names[c["key"]] = name
        if kind in ("text", "number", "lookup") and c["key"]:
            last_input = c

        loc = {"id": c["id"], "class": c["win_class"]} if c["id"] else \
              {"class": c["win_class"], "x": norm_x(c["x"]), "y": c["y"], "w": c["w"], "h": c["h"]}
        if kind == "button" and not c["id"] and c["text"]:
            loc["text"] = c["text"]
        f = {"name": name, "kind": kind, "locate": loc}
        if c["tabs"]:
            f["tab"] = {ts: tab for ts, tab in c["tabs"]}
        if kind == "button" and (c["danger"] or is_danger_text(name)):
            f["danger"] = True
        if hidden:
            f["hidden"] = True
        if c["options"]:
            f["options"] = c["options"]
        if c.get("columns"):
            f["columns"] = c["columns"]
        if c["key"] in ALIASES:
            f["aliases"] = ALIASES[c["key"]]
        if c["key"]:
            f["test_key"] = c["key"]
        fields.append(f)

    # 필수 칸(숨은 코드가 필수면 그 검색 연동 칸을 필수로 표시)
    by_name = {f["name"]: f for f in fields}
    for key in required:
        owner = code_owner.get(key)
        nm = names.get(owner["key"] if owner else key)
        if nm:
            by_name[nm]["required"] = True

    # 검색 연동 칸 ↔ 검색 버튼/숨은 코드 연결
    for f in fields:
        if f["kind"] != "lookup":
            continue
        c = by_key[f["test_key"]]
        lk = {}
        btn = base_name(f["name"]) + " 검색"
        if any(x["name"] == btn for x in fields):
            lk["button"] = btn
        if c.get("code_key") and c["code_key"] in names:
            lk["code"] = names[c["code_key"]]
        fills = [names[k] for k in c.get("fill_keys", []) if k in names]
        if fills:
            lk["fills"] = fills
        f["lookup"] = lk
        f["description"] = "검색 연동 칸: 이름을 정확히 넣으면 코드가 채워지고, 아니면 검색 팝업으로 선택"
    return {"screen": d["screen"], "title": d["title"],
            "match": {"class": "ThunderRT6FormDC", "title": d["title"]},
            "open": {"menu": ["접수관리", d["title"]]},
            "tabsets": tabsets, "fields": fields}


def build_app(d: dict, screens: list[str]) -> dict:
    top = d["bars"]["DockTop"]
    menus = {it[0]: {"x": it[1] + it[3] // 2, "y": it[2] + it[4] // 2} for it in top if it[2] == 0}
    for head, items in MENU_ITEMS.items():
        menus[head]["items"] = [t for cid, t in items if cid]
    tools = {}
    for label, x, y, cw, ch, enabled in top:
        if y == 0:
            continue
        b = {"x": x + cw // 2, "y": y + ch // 2}
        if is_danger_text(label):
            b["danger"] = True
        if not enabled:
            b["enabled"] = False
        tools[label] = b
    dock = {"class": "ABSActiveBarDockWnd", "text": "DockTop"}
    return {
        "app": "mockapp", "title": "MockApp (모의 Fiti 시험관리시스템)",
        "match": {"class": "ThunderRT6MDIForm", "title_contains": "시험관리시스템"},
        "toolbar": {"window": dock, "buttons": tools},
        "menus": {"window": dock, "items": menus},
        "lookup_popup": {"match": {"class": "ThunderRT6FormDC", "title_contains": "검색"},
                         "keyword": {"id": 1, "class": "ThunderRT6TextBox"},
                         "search": {"id": 2, "class": "ThunderRT6CommandButton"},
                         "select": {"id": 3, "class": "ThunderRT6CommandButton"},
                         "close": {"id": 4, "class": "ThunderRT6CommandButton"},
                         "grid": {"class": "SPR32X60_SpreadSheet"}, "header_h": 20, "row_h": 18},
        "dialog_title": "시험관리시스템",
        "screens": screens,
    }


def main():
    out = MAPS_DIR / "mockapp"
    out.mkdir(parents=True, exist_ok=True)
    screens, app_doc = [], None
    for scr in ["il_general", "general"]:
        tmp = Path(tempfile.mkdtemp(prefix="eww_map_"))
        m = MockApp(tmp, screen=scr)
        try:
            d = m.dump()
        finally:
            m.close()
        doc = build_screen(d)
        (out / f"{scr}.yaml").write_text("# 자동 생성: scripts/gen_mock_screenmap.py (MockApp 전용)\n" + dump_yaml(doc),
                                         encoding="utf-8")
        screens.append(scr)
        app_doc = app_doc or d
        print(scr, "칸", len(doc["fields"]), "탭묶음", list(doc["tabsets"]))
    (out / "app.yaml").write_text("# 자동 생성: scripts/gen_mock_screenmap.py\n" + dump_yaml(build_app(app_doc, screens)),
                                  encoding="utf-8")
    am = load_app("mockapp")  # 형식 검사
    print("검사 통과:", {k: len(v.fields) for k, v in am.loaded.items()})


if __name__ == "__main__":
    main()

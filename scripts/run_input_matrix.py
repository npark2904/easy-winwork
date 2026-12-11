"""입력 방식 매트릭스 측정: 칸 종류 × 입력 방식마다 '화면 값'과 '내부 값(VB6 모델)'이 반영되는지 MockApp으로 잰다.

    uv run python scripts/run_input_matrix.py            # 결과를 doc/specs/input_matrix.md 표에 기록
    uv run python scripts/run_input_matrix.py --no-desktop   # 실제 키보드·마우스(SendInput) 방식은 건너뜀
    uv run python scripts/run_input_matrix.py --python <32bit python>   # 32bit MockApp으로

MockApp은 테스트 훅으로 내부 값을 볼 수 있다. 실제 Fiti는 내부 값을 직접 볼 수 없으므로
검사기 v4 쓰기 테스트(다시 읽기·다른 칸 변화)로 비교한다(문서의 '실제 Fiti' 열).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests"), str(ROOT)]

from conftest import MockApp  # noqa: E402
from easywinwork.automation import inputs  # noqa: E402
from easywinwork.automation import win32 as w  # noqa: E402

DOC = ROOT / "doc" / "specs" / "input_matrix.md"
DESKTOP = {"sendinput", "sendinput_click", "ctrl_c_sendinput"}


def ctl(d, key):
    return next(c for c in d["controls"] if c["key"] == key)


def ctx_for(app):
    # 매트릭스는 실제 키 입력(sendinput) 방식도 측정하므로 맨 앞으로 가져오기를 허용한다
    return inputs.Ctx(form=app.form(), frame=app.frame, fg=inputs.ForegroundPolicy(allow=True))


# 각 사례: (칸 종류 설명, 화면, 칸 key, 값, 방식들, 확인 함수)
def case_text(app, method, key="style_no", value="ST-9"):
    d = app.dump()
    h = ctl(d, key)["hwnd"]
    inputs.METHODS["text"][method](h, value, ctx_for(app))
    time.sleep(0.2)
    m = app.dump()["model"]
    return w.get_text(h), m[key], ""


def case_number(app, method):
    d = app.dump()
    h = ctl(d, "order_qty")["hwnd"]
    inputs.METHODS["text"][method](h, "12a3", ctx_for(app))
    time.sleep(0.2)
    scr, internal = w.get_text(h), app.dump()["model"]["order_qty"]
    note = "숫자 필터 통과" if scr == "123" else ("필터 우회(12a3)" if scr == "12a3" else "")
    return scr, internal, note


def case_lookup(app, method):
    d = app.dump()
    h = ctl(d, "buyer_name")["hwnd"]
    inputs.METHODS["text"][method](h, "NORTHSTAR OUTDOOR", ctx_for(app))
    time.sleep(0.25)
    m = app.dump()["model"]
    return w.get_text(h), m["buyer_code"] or "(빈 값)", "내부 이름=%s" % m["buyer_name"]


def case_combo(app, method):
    d = app.dump()
    h = ctl(d, "sample_type")["hwnd"]
    inputs.METHODS["combo"][method](h, "의류", ctx_for(app))
    time.sleep(0.2)
    return inputs.read_combo(h), app.dump()["model"]["sample_type"], ""


def case_chain(app, method):
    d = app.dump()
    h = ctl(d, "category1")["hwnd"]
    cur = inputs.read_combo(h)
    first = next(o for o in w.combo_items(h) if o and o != cur)  # 기본값과 다른 항목
    inputs.METHODS["combo"][method](h, first, ctx_for(app))
    time.sleep(0.2)
    d2 = app.dump()
    sub = [o for o in w.combo_items(ctl(d2, "category2")["hwnd"]) if o]
    return inputs.read_combo(h), d2["model"]["category1"], "중분류 %d개" % len(sub)


def case_date(app, method):
    d = app.dump()
    h = ctl(d, "receipt_date")["hwnd"]
    inputs.METHODS["date"][method](h, "2030-01-15", ctx_for(app))
    time.sleep(0.2)
    return w.get_text(h), app.dump()["model"]["receipt_date"], ""


def case_check(app, method):
    d = app.dump()
    h = ctl(d, "sample_photo")["hwnd"]
    inputs.METHODS["check"][method](h, True, ctx_for(app))
    time.sleep(0.2)
    return inputs.read_check(h, ctx_for(app)), app.dump()["model"]["sample_photo"], "화면 값=캡처 판별"


def case_tab(app, method):
    inner = next(h for h in w.children(app.frame) if w.class_name(h) == "SSTabCtlWndClass" and w.rect(h)[2] < 1000)
    cw, _ = w.client_size(inner)
    fn = inputs.click_sendinput if method == "sendinput_click" else inputs.click_msg
    fn(inner, cw // 3 + cw // 6, 10, ctx_for(app))
    time.sleep(0.25)
    d = app.dump()
    shown = w.rect_in(ctl(d, "color")["hwnd"], app.form())[0] > 0
    return ("입력항목2" if shown else "그대로"), d["tabs"].get("inner"), ""


def _toolbar(app, method, strict):
    d = app.dump()
    item = next(i for i in d["bars"]["DockTop"] if i[0] == "조회")
    bar = next(h for h in w.children(app.frame) if w.class_name(h) == "ABSActiveBarDockWnd" and w.caption(h) == "DockTop")
    _, x, y, cw, ch, _ = item
    if method == "msg_click":
        w.SetCursorPos(5, 5)
        inputs.click_msg(bar, x + cw // 2, y + ch // 2, ctx_for(app))
    else:
        inputs.click_sendinput(bar, x + cw // 2, y + ch // 2, ctx_for(app))
    box = app.wait_popup("#32770", 2.0)
    opened = bool(box)
    if box:
        w.post(box, w.WM_CLOSE)
        w.wait(lambda: not w.IsWindow(box), 2)
    return ("반응" if opened else "무반응"), ("실행됨" if opened else "실행 안 됨"), "strict 모드" if strict else ""


def case_toolbar(app, method):
    return _toolbar(app, method, False)


def case_toolbar_strict(app, method):
    return _toolbar(app, method, True)


def case_grid(app, method):
    d = app.dump()
    outer = next(h for h in w.children(app.frame) if w.class_name(h) == "SSTabCtlWndClass" and w.rect(h)[2] > 1000)
    cw, _ = w.client_size(outer)
    w.post_click(outer, cw * 3 // 4, 8)
    time.sleep(0.2)
    w.set_text(ctl(d, "test_code")["hwnd"], "T003")
    btn = next(c for c in d["controls"] if c["text"] == "확인")
    w.post(btn["hwnd"], w.BM_CLICK)
    time.sleep(0.3)
    rows = inputs.read_grid(ctl(d, "tests")["hwnd"], ctx_for(app), method)
    return ("%d행 읽음" % len(rows) if rows else "읽지 못함"), "-", ""


def case_button(app, method):
    d = app.dump()
    w.set_text(ctl(d, "sample_input")["hwnd"], "원단 A")
    btn = next(c for c in d["controls"] if c["text"] == "시료추가")
    if method == "bm_click":
        w.post(btn["hwnd"], w.BM_CLICK)
    else:
        inputs.click_msg(btn["hwnd"], 10, 10, ctx_for(app))
    time.sleep(0.3)
    n = len(app.dump()["model"]["samples"])
    return ("Click 발생" if n else "무반응"), "시료 %d행" % n, ""


CASES = [
    ("TextBox(일반)", "il_general", case_text, ["settext", "settext_focus", "chars", "sendinput", "uia"], "ST-9"),
    ("TextBox(숫자 칸에 '12a3')", "il_general", case_number, ["settext", "settext_focus", "chars", "sendinput"], "123"),
    ("TextBox(검색 연동, 숨은 코드)", "il_general", case_lookup, ["settext", "settext_focus", "chars", "uia"], "NORTHSTAR OUTDOOR"),
    ("ComboBox", "il_general", case_combo, ["setcursel", "setcursel_notify", "keys", "sendinput"], "의류"),
    ("ComboBox(연쇄)", "general", case_chain, ["setcursel", "setcursel_notify", "keys"], None),
    ("DTPicker", "il_general", case_date, ["settext", "keys", "sendinput"], "2030-01-15"),
    ("AfxWnd40 체크", "il_general", case_check, ["bm_click", "msg_click", "space", "sendinput"], True),
    ("SSTab 탭 머리글", "il_general", case_tab, ["msg_click", "sendinput_click"], "입력항목2"),
    ("ActiveBar 툴바", "il_general", case_toolbar, ["msg_click"], None),
    ("ActiveBar 툴바(strict)", "il_general", case_toolbar_strict, ["msg_click", "sendinput_click"], None),
    ("Spread 그리드 읽기", "il_general", case_grid, ["ctrl_c_post", "ctrl_c_attach", "ctrl_c_sendinput"], None),
    ("CommandButton", "il_general", case_button, ["bm_click", "msg_click"], None),
]


def judge(expected, scr, internal, fn_name):
    if fn_name in ("case_toolbar", "case_toolbar_strict"):
        return scr == "반응", internal == "실행됨"
    if fn_name == "case_grid":
        return scr.endswith("읽음"), None
    if fn_name == "case_button":
        return scr == "Click 발생", internal != "시료 0행"
    if fn_name == "case_chain":
        return bool(scr), internal == scr
    if fn_name == "case_number":
        return scr == "123", internal == "123"
    if fn_name == "case_lookup":
        return scr == expected, internal == "B0003"
    return scr == expected, internal == expected


def run(args):
    rows = []
    py = args.python
    for title, screen, fn, methods, expected in CASES:
        for m in methods:
            if args.no_desktop and m in DESKTOP:
                rows.append({"kind": title, "method": m, "screen": None, "internal": None, "note": "건너뜀(--no-desktop)"})
                continue
            tmp = Path(tempfile.mkdtemp(prefix="eww_mx_"))
            extra = ["--strict-hittest"] if fn is case_toolbar_strict else []
            app = MockApp(tmp, screen=screen, extra=extra, python=py)
            try:
                scr, internal, note = fn(app, m)
                ok_s, ok_i = judge(expected, scr, internal, fn.__name__)
                err = app.stderr()
                if "Traceback" in err:
                    note += " (MockApp 오류)"
            except Exception as e:  # noqa: BLE001
                scr, internal, note, ok_s, ok_i = "오류", "-", "%s: %s" % (type(e).__name__, e), False, False
            finally:
                app.close()
            rows.append({"kind": title, "method": m, "screen": ok_s, "internal": ok_i, "screen_value": str(scr),
                         "internal_value": str(internal), "note": note})
            print("%-24s %-18s 화면=%-5s 내부=%-5s %s / %s %s" % (title, m, ok_s, ok_i, scr, internal, note), flush=True)
    return rows


def mark(v):
    return {True: "✅", False: "❌", None: "—"}[v]


def to_markdown(rows, label):
    out = ["| 칸 종류 | 방식 | 화면 반영 | 내부 값 반영 | 읽은 값 / 내부 값 · 비고 | 실제 Fiti |", "|---|---|---|---|---|---|"]
    for r in rows:
        if r["screen"] is None and r["internal"] is None and "건너뜀" in r["note"]:
            out.append("| %s | `%s` | — | — | %s |  |" % (r["kind"], r["method"], r["note"]))
            continue
        detail = "%s / %s" % (r.get("screen_value", ""), r.get("internal_value", ""))
        if r["note"]:
            detail += " · " + r["note"]
        out.append("| %s | `%s` | %s | %s | %s |  |" % (r["kind"], r["method"], mark(r["screen"]),
                                                         mark(r["internal"]), detail.replace("|", "/")))
    return "\n".join(out) + "\n\n측정: %s, %s\n" % (label, time.strftime("%Y-%m-%d %H:%M"))


def main():
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser()
    p.add_argument("--no-desktop", action="store_true")
    p.add_argument("--python", default=None, help="MockApp을 실행할 Python(예: 32bit)")
    p.add_argument("--no-write", action="store_true")
    p.add_argument("--json", default=str(ROOT / ".tmp" / "input_matrix.json"))
    a = p.parse_args()
    rows = run(a)
    Path(a.json).parent.mkdir(parents=True, exist_ok=True)
    Path(a.json).write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    label = "MockApp(%s)" % ("32bit" if a.python and "x86" in a.python else "64bit")
    md = to_markdown(rows, label)
    if not a.no_write and DOC.exists():
        s = DOC.read_text(encoding="utf-8")
        s = re.sub(r"(<!-- MATRIX_START -->\n).*?(<!-- MATRIX_END -->)", lambda m: m.group(1) + md + m.group(2), s,
                   flags=re.S)
        DOC.write_text(s, encoding="utf-8")
        print("기록:", DOC)
    else:
        print(md)


if __name__ == "__main__":
    main()

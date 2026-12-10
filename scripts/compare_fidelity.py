"""검사기 로그 두 개(실제 Fiti, MockApp)의 통계를 비교해 마크다운 표로 출력한다.

    uv run python scripts/compare_fidelity.py <실제 로그.txt> <MockApp 결과 zip 또는 로그.txt> [--write doc/specs/mockapp.md]

통계 수치만 출력한다(창 제목·사용자 정보 등은 옮기지 않음).
"""
from __future__ import annotations

import argparse
import io
import re
import sys
import zipfile


def load(path: str) -> str:
    if path.lower().endswith(".zip"):
        with zipfile.ZipFile(path) as z:
            name = next(n for n in z.namelist() if n.endswith(".txt"))
            return z.read(name).decode("utf-8-sig").replace("\r\n", "\n")
    return open(path, encoding="utf-8-sig").read().replace("\r\n", "\n")


def section(text, title):
    m = re.search(r"【%s】[^\n]*\n=+\n(.*?)(?:\n=+\n【|\Z)" % re.escape(title), text, re.S)
    return m.group(1) if m else ""


def kv_list(line):
    return {k: int(v) for k, v in re.findall(r"([^\s,=]+)=(\d+)", line)}


def stats(text: str) -> dict:
    s = {}
    m = re.search(r"화면 요소 전체 (\d+)개 \| 조작 요소\(보이는 것\) (\d+)개 \| 이름 읽힘 (\d+)% \| 직접 조작 가능 (\d+)% \| "
                  r"입력칸 (\d+)개\(값 입력 가능 (\d+)개\)", text)
    s["total"], s["inter"], s["named"], s["act"], s["edits"], s["edits_ok"] = map(int, m.groups())
    s["win32"] = int(re.search(r"Win32 컨트롤 (\d+)개", text).group(1))
    s["verdict"] = re.search(r"판정: (.+)", text).group(1).strip()
    s["bits"] = "32비트" if "32비트 프로그램" in text else "64비트"
    w32 = section(text, "4")
    s["w32_classes"] = kv_list(re.search(r"클래스별 개수: (.*)", w32).group(1))
    rows = re.findall(r"^(\S+)\t[^\t]*\tid=-?\d+\t(visible|hidden)\t@(-?\d+),(-?\d+),(\d+)x(\d+)", w32, re.M)
    s["neg_x"] = sum(1 for r in rows if int(r[2]) < -1000)
    s["neg_x2"] = sum(1 for r in rows if int(r[2]) < -6000)
    u = section(text, "5")
    s["types"] = kv_list(re.search(r"요소 종류별: (.*)", u).group(1))
    s["patterns"] = kv_list(re.search(r"지원 패턴별\(조작 방법\): (.*)", u).group(1))
    s["unnamed"] = kv_list(re.search(r"이름 없는 조작요소 클래스별: (.*)", u).group(1))
    tree = section(text, "8")
    s["spread_children"] = 0
    s["spread_named_cells"] = 0
    lines = tree.splitlines()
    for i, ln in enumerate(lines):
        if "class=SPR32X60_SpreadSheet" in ln:
            ind = len(ln) - len(ln.lstrip())
            for nxt in lines[i + 1:]:
                if len(nxt) - len(nxt.lstrip()) <= ind:
                    break
                if "ScrollBar" not in nxt and "스크롤" not in nxt and "Thumb" not in nxt and "페이지" not in nxt:
                    s["spread_named_cells"] += 1
    s["activebar_children"] = 0
    for i, ln in enumerate(lines):
        if "class=ABSActiveBarDockWnd" in ln:
            ind = len(ln) - len(ln.lstrip())
            if i + 1 < len(lines) and len(lines[i + 1]) - len(lines[i + 1].lstrip()) > ind:
                s["activebar_children"] += 1
    s["dtp_children"] = sum(1 for i, ln in enumerate(lines) if "class=DTPicker20WndClass" in ln and i + 1 < len(lines)
                            and len(lines[i + 1]) - len(lines[i + 1].lstrip()) > len(ln) - len(ln.lstrip()))
    s["afx_toggle"] = sum(1 for ln in lines if "class=AfxWnd40" in ln and "Toggle" in ln)
    return s


def pct_diff(a, b):
    if a == 0:
        return "-"
    return "%+.0f%%" % (100.0 * (b - a) / a)


def table(real: dict, mock: dict) -> str:
    out = ["| 항목 | 실제 Fiti (화면 ①) | MockApp (화면 ①) | 차이 |", "|---|---|---|---|"]

    def row(name, a, b, diff=True):
        out.append("| %s | %s | %s | %s |" % (name, a, b, pct_diff(a, b) if diff and isinstance(a, int) else ("같음" if a == b else "다름")))

    row("검사기 판정", real["verdict"], mock["verdict"], False)
    row("비트", real["bits"], mock["bits"], False)
    row("UIA 요소 전체", real["total"], mock["total"])
    row("조작 요소(보이는 것)", real["inter"], mock["inter"])
    row("이름 읽힘 %", real["named"], mock["named"])
    row("직접 조작 가능 %", real["act"], mock["act"])
    row("입력칸(Edit) / 값 입력 가능", "%d / %d" % (real["edits"], real["edits_ok"]),
        "%d / %d" % (mock["edits"], mock["edits_ok"]), False)
    row("Win32 컨트롤", real["win32"], mock["win32"])
    row("화면 밖 좌표(x<-1000) Win32 컨트롤", real["neg_x"], mock["neg_x"])
    row("이중 비활성 탭(x<-6000) 컨트롤", real["neg_x2"], mock["neg_x2"])
    row("Spread 안의 셀/행 요소", real["spread_named_cells"], mock["spread_named_cells"], False)
    row("ActiveBar 자식 요소", real["activebar_children"], mock["activebar_children"], False)
    row("DTPicker 자식 요소", real["dtp_children"], mock["dtp_children"], False)
    row("AfxWnd40 Toggle 패턴", real["afx_toggle"], mock["afx_toggle"], False)
    for k in sorted(set(real["w32_classes"]) | set(mock["w32_classes"]), key=lambda k: -real["w32_classes"].get(k, 0)):
        row("Win32 `%s`" % k, real["w32_classes"].get(k, 0), mock["w32_classes"].get(k, 0))
    for k in sorted(set(real["types"]) | set(mock["types"]), key=lambda k: -real["types"].get(k, 0)):
        row("UIA 종류 %s" % k, real["types"].get(k, 0), mock["types"].get(k, 0))
    for k in sorted(set(real["patterns"]) | set(mock["patterns"]), key=lambda k: -real["patterns"].get(k, 0)):
        row("UIA 패턴 %s" % k, real["patterns"].get(k, 0), mock["patterns"].get(k, 0))
    for k in sorted(set(real["unnamed"]) | set(mock["unnamed"]), key=lambda k: -real["unnamed"].get(k, 0)):
        row("이름 없는 조작요소 `%s`" % k, real["unnamed"].get(k, 0), mock["unnamed"].get(k, 0))
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("real")
    ap.add_argument("mock")
    ap.add_argument("--write", help="표를 넣을 마크다운 파일(<!-- FIDELITY_TABLE --> 구간 교체)")
    a = ap.parse_args()
    t = table(stats(load(a.real)), stats(load(a.mock)))
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
    print(t)
    if a.write:
        doc = open(a.write, encoding="utf-8").read()
        doc = re.sub(r"<!-- FIDELITY_TABLE -->.*?<!-- /FIDELITY_TABLE -->",
                     lambda m: "<!-- FIDELITY_TABLE -->\n" + t + "\n<!-- /FIDELITY_TABLE -->", doc, flags=re.S)
        open(a.write, "w", encoding="utf-8").write(doc)


if __name__ == "__main__":
    main()

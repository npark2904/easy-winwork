"""자동입력 데모(dev/자동입력_데모.bat): MockApp을 띄우고 워커 도구로 접수 화면을 채운 뒤 등록까지 한다.

AI 없이 정해진 시나리오를 실행한다. 등록 전에 사용자에게 승인을 묻는다(--yes면 자동 승인).
끝나면 MockApp DB에 저장된 내부 값과 입력값을 비교해 보여 준다.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from . import win32 as w
from .client import ROOT, launch_worker

# 가상의 접수 내용(화면 ② 접수_IL_GENERAL). 모두 MockApp의 가상 데이터.
SCENARIO = [
    ("접수바이어", "NORTHSTAR OUTDOOR"),
    ("계산바이어", "ACME KIDS"),
    ("신청업체 코드", "C1002"),
    ("계산업체 코드", "C1003"),
    ("담당자명", "김가상"),
    ("E-MAIL", "mock.user@example.com"),
    ("접수구분", "일반"),
    ("발급구분", "국영문"),
    ("접수일자", "2026-12-21"),
    ("발급예정일", "2026-12-28"),
    ("Protocol / Standard", "MS 0850"),
    ("Sample Type", "의류"),
    ("Mill", "가상방직"),
    ("Supplier", "가상상사"),
    ("Country of Origin", "VIETNAM"),
    ("Style No", "NS-2026-001"),
    ("Po No", "PO-7781"),
    ("Sample Description", "남성 자켓(가상)"),
    ("Product Type", "일반"),
    ("시료반납", True),
    ("샘플사진", True),
    ("Color", "NAVY"),
    ("Fiber Composition", "COTTON 100%"),
    ("Season", "FW"),
    ("Order Qty", "1200"),
    ("선적예정일", "2027-01-15"),
    ("긴급", True),
]
TESTS = ["T001", "T003"]


def start_mock(tmp: Path, screen="il_general"):
    tag = "DEMO%d" % (time.time() % 100000)
    db = tmp / "demo.sqlite"
    proc = subprocess.Popen([sys.executable, "-m", "mockapp", "--screen", screen, "--db", str(db),
                             "--title-suffix", tag], cwd=str(ROOT))
    frame = w.wait(lambda: next((h for h in w.top_windows() if w.class_name(h) == "ThunderRT6MDIForm"
                                 and tag in w.caption(h)), 0), 20)
    if not frame:
        raise RuntimeError("MockApp이 시작되지 않았습니다.")
    return proc, frame, db, tag


def compare_table(saved: dict, screen_vals: dict) -> list[str]:
    """화면 값(도구가 다시 읽어 검증한 값) vs 실제 등록값(MockApp DB의 내부 값) 비교표."""
    from .screenmap import load_app

    sc = load_app("mockapp").loaded["il_general"]
    print("\n   %-22s %-28s %-28s %s" % ("칸", "화면 값", "등록값(DB)", "일치"))
    print("   " + "-" * 86)
    bad = []
    for name, (shown, code) in screen_vals.items():
        f = sc.field(name)
        got = saved.get(f.test_key)
        same = got == shown
        extra = ""
        if code is not None and f.lookup and f.lookup.code:
            got_code = saved.get(sc.field(f.lookup.code).test_key)
            same = same and got_code == code
            extra = " [코드 %s/%s]" % (code, got_code)
        if not same:
            bad.append(name)
        print("   %-22s %-28s %-28s %s%s" % (name, str(shown)[:28], str(got)[:28], "✓" if same else "✗", extra))
    print("   " + "-" * 86)
    print("   일치 %d / %d" % (len(screen_vals) - len(bad), len(screen_vals)))
    return bad


def main(argv=None) -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
    p = argparse.ArgumentParser(prog="easywinwork demo")
    p.add_argument("--mode", choices=["normal", "admin", "x86"], default="normal")
    p.add_argument("--yes", action="store_true", help="등록 승인을 묻지 않음")
    p.add_argument("--keep", action="store_true", help="끝나도 MockApp을 닫지 않음")
    p.add_argument("--slow", type=float, default=0.15, help="칸 사이 대기(초, 눈으로 보기 좋게)")
    a = p.parse_args(argv)

    tmp = Path(tempfile.mkdtemp(prefix="eww_demo_"))
    print("1) MockApp 실행...")
    mock, frame, db, tag = start_mock(tmp)
    mock_pid = w.pid_of(frame)
    print("2) 워커 실행(%s)..." % a.mode)
    c = launch_worker(a.mode)
    ok = False
    try:
        c.request("attach", hwnd=frame)
        st = c.call_tool("get_state")
        print("   화면: %s / 탭: %s" % (st["screen"], st["tabs"]))
        print("3) 칸 %d개 입력" % len(SCENARIO))
        fails = []
        screen_vals = {}
        t0 = time.time()
        for name, value in SCENARIO:
            r = c.call_tool("set_field", field=name, value=value)
            if r.get("ok"):
                screen_vals[name] = (r["value"], r.get("code"))
                extra = (" (코드 %s)" % r["code"]) if r.get("code") else ""
                print("   ✓ %-22s = %s%s  [%s]" % (name, r["value"], extra, r.get("method")))
            else:
                fails.append(name)
                print("   ✗ %-22s : %s" % (name, r["error"]["message"]))
            time.sleep(a.slow)
        print("4) 시험항목 추가: %s" % ", ".join(TESTS))
        c.call_tool("switch_tab", tab="시험항목")
        for code in TESTS:
            c.call_tool("set_field", field="시험항목 코드", value=code)
            c.call_tool("click", button="확인")
            time.sleep(a.slow)
        g = c.call_tool("read_grid", grid="시험항목 목록")
        for row in g.get("rows", []):
            print("   - " + " | ".join(row))
        print("   수수료합계 = %s" % c.call_tool("read_field", field="수수료합계").get("value"))
        print("   입력 소요: %.1f초, 실패 %d건" % (time.time() - t0, len(fails)))

        print("5) 등록")
        r = c.call_tool("click", button="등록")
        if r.get("error", {}).get("code") == "needs_approval":
            yn = "y" if a.yes else input("   등록할까요? (y/n): ").strip().lower()
            if yn not in ("y", "yes", "예"):
                print("   취소했습니다.")
                return 1
            tok = c.request("issue_approval", action=r["error"]["action"])["token"]
            r = c.call_tool("click", button="등록", approval=tok)
        c.call_tool("wait_for", what="dialog", timeout=3)
        d = c.call_tool("read_dialog")["dialogs"]
        print("   대화상자: %s" % (d[0]["text"] if d else "없음"))
        c.call_tool("answer_dialog", button="예")
        c.call_tool("wait_for", what="dialog", timeout=3)
        d = c.call_tool("read_dialog")["dialogs"]
        print("   결과: %s" % (d[0]["text"].replace("\n", " ") if d else "없음"))
        if d:
            c.call_tool("answer_dialog", button=d[0]["buttons"][0])

        print("6) DB 확인(내부 값)")
        row = sqlite3.connect(db).execute("SELECT receipt_no, data FROM receipts ORDER BY id DESC").fetchone()
        if not row:
            print("   ✗ 저장된 접수가 없습니다.")
            return 1
        saved = json.loads(row[1])
        print("   접수번호 %s, 시험항목 %d건" % (row[0], len(saved.get("tests", []))))
        mismatch = compare_table(saved, screen_vals)
        ok = not fails and not mismatch
        print("\n완료: %s" % ("모든 칸 입력·등록 성공, 화면 값과 등록값 100% 일치" if ok else
                              "문제 있음: 입력 실패 %s / 불일치 %s" % (", ".join(fails) or "없음", ", ".join(mismatch) or "없음")))
        return 0 if ok else 1
    finally:
        c.close()
        if not a.keep:
            time.sleep(1.0)
            subprocess.run(["taskkill", "/PID", str(mock_pid), "/F"], capture_output=True)
            if mock.poll() is None:
                mock.kill()


if __name__ == "__main__":
    sys.exit(main())

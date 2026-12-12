"""더블클릭용 bat의 메뉴(한글 처리는 Python에서: cmd의 UTF-8 해석 불안정을 피함).

    python scripts\\menu.py mockapp | demo | console | chat
"""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src")]

PY = ROOT / ".venv" / "Scripts" / "python.exe"
PY32 = ROOT / ".venv32" / "Scripts" / "python.exe"
DB = ROOT / "data" / "mockapp.sqlite"


def choose(title: str, options: list[str], default=1) -> int:
    print("=" * 60)
    print(" " + title)
    print("=" * 60)
    for i, o in enumerate(options, 1):
        print(" %d. %s%s" % (i, o, "  (기본)" if i == default else ""))
    print()
    while True:
        s = input("번호를 고르세요 [%d]: " % default).strip()
        if not s:
            return default
        if s.isdigit() and 1 <= int(s) <= len(options):
            return int(s)
        print("1~%d 중에서 고르세요." % len(options))


def ensure_x86() -> bool:
    if PY32.exists():
        return True
    print("32bit 환경(.venv32)이 없어 만듭니다(처음 한 번, 1~2분)...")
    subprocess.run(["cmd", "/c", str(ROOT / "scripts" / "setup_x86.bat"), "nopause"], cwd=str(ROOT))
    return PY32.exists()


def mockapp():
    n = choose("MockApp - 모의 Fiti 시험관리시스템 (가상 데이터)", [
        "화면 ② 접수_IL_GENERAL",
        "화면 ① 접수_일반검사",
        "빈 화면 (메뉴 [접수관리]에서 직접 열기)",
        "화면 ② 를 32bit로 실행 (실제 Fiti와 같은 32bit)",
        "화면 ② 를 관리자 권한으로 실행 (UAC 확인 창이 뜹니다)",
        "화면 ② + 툴바 엄격 모드 (마우스 위치를 검사: 메시지 클릭은 무시됨)",
    ])
    DB.parent.mkdir(parents=True, exist_ok=True)
    args = ["-m", "mockapp", "--db", str(DB)]
    args += {2: ["--screen", "general"], 3: ["--screen", "none"], 6: ["--strict-hittest"]}.get(n, [])
    py = PY
    if n == 4:
        if not ensure_x86():
            print("[오류] 32bit 환경을 만들지 못했습니다.")
            return 1
        py = PY32
    if n == 5:
        from easywinwork.automation.client import _runas

        _runas(str(PY), subprocess.list2cmdline(args), str(ROOT))
    else:
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        subprocess.Popen([str(py), *args], cwd=str(ROOT), creationflags=flags, close_fds=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print("\nMockApp을 실행했습니다. 등록한 접수는 data\\mockapp.sqlite에 저장됩니다.")
    print("이 창은 잠시 후 닫힙니다.")
    time.sleep(3)
    return 0


def worker_mode(title: str) -> str:
    n = choose(title, ["일반 워커 (64bit)", "32bit 워커",
                       "관리자 권한 워커 (UAC 확인 창. 관리자 권한으로 실행한 프로그램을 조작할 때)"])
    if n == 2 and not ensure_x86():
        print("[오류] 32bit 환경을 만들지 못했습니다. 일반 워커로 진행합니다.")
        return "normal"
    return {1: "normal", 2: "x86", 3: "admin"}[n]


def demo():
    mode = worker_mode("자동입력 데모 - MockApp을 띄워 27개 칸을 자동 입력하고 등록합니다(가상 데이터)")
    print("\n중간에 멈추려면 Ctrl+Alt+Q (비상정지)\n")
    from easywinwork.automation.demo import main as run

    rc = run(["--mode", mode, "--slow", "0.3", "--keep"])
    print("\n데모가 끝났습니다. MockApp 창은 직접 닫아 주세요(저장하지 않아도 됩니다).")
    return rc


def console():
    print("먼저 dev/MockApp_실행.bat 으로 MockApp을 띄워 두세요.\n")
    mode = worker_mode("도구 콘솔 - AI 없이 자동화 도구를 한글 명령으로 직접 실행")
    from easywinwork.automation.console import main as run

    return run(["--mode", mode])


def chat():
    print("먼저 dev/MockApp_실행.bat 으로 MockApp을 띄워 두세요.")
    print("AI는 Claude Code 로그인(구독)으로 동작합니다. 처음이면 Claude Code에서 로그인해 두세요.\n")
    mode = worker_mode("AI 채팅 - 요청하면 AI가 MockApp을 조작합니다")
    from easywinwork.agent.chat import main as run

    return run(["--mode", mode])


def main():
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    fn = {"mockapp": mockapp, "demo": demo, "console": console, "chat": chat}.get(cmd)
    if fn is None:
        print(__doc__)
        return 2
    try:
        return fn() or 0
    except KeyboardInterrupt:
        return 1
    except Exception as e:  # noqa: BLE001
        print("[오류] %s: %s" % (type(e).__name__, e))
        return 1


if __name__ == "__main__":
    sys.exit(main())

"""검사기(probe.py)를 대화형 입력 없이 실행하는 보조 스크립트.

검사기와 같은 임베디드 Python으로 실행한다:
    doc\\EasyWinProbe\\python\\python.exe scripts\\run_probe.py --title "창 제목 일부"

결과 zip 경로를 마지막 줄에 `ZIP=<경로>`로 출력한다. 탐색기 창은 열지 않는다.
"""
import argparse
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROBE_DIR = os.path.join(os.path.dirname(HERE), "doc", "EasyWinProbe")
sys.path.insert(0, PROBE_DIR)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--title", help="창 제목에 포함된 글자")
    ap.add_argument("--hwnd", help="창 핸들(16진수 가능)")
    ap.add_argument("--no-content", action="store_true", help="캡처/입력칸 내용 제외")
    args = ap.parse_args()

    real_popen = subprocess.Popen

    def no_explorer(cmd, *a, **k):
        if isinstance(cmd, list) and cmd and str(cmd[0]).lower().startswith("explorer"):
            return None
        return real_popen(cmd, *a, **k)

    subprocess.Popen = no_explorer
    import probe

    wins = probe.list_top_windows()
    hwnd = None
    if args.hwnd:
        hwnd = int(args.hwnd, 0)
    else:
        for h in wins:
            if args.title and args.title in probe.win_text(h):
                hwnd = h
                break
    if not hwnd:
        print("창을 찾지 못했습니다:", args.title)
        return 2
    before = set()
    res_dir = os.path.join(PROBE_DIR, "검사결과")
    if os.path.isdir(res_dir):
        before = set(os.listdir(res_dir))
    probe.analyze(hwnd, wins, not args.no_content)
    after = set(os.listdir(res_dir))
    new = sorted(after - before)
    for n in new:
        if n.endswith(".zip"):
            print("ZIP=" + os.path.join(res_dir, n))
    return 0


if __name__ == "__main__":
    sys.exit(main())

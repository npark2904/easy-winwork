"""모의 콘솔(터미널류): 평가표(5차 G4)의 "터미널" 줄에 쓰는 시험 대상. 모든 데이터는 가상이다.

  conhost.exe python tests/mock_console.py <상태.json>
프롬프트 "모의> "를 보이고 한 줄씩 받는다. `status <번호>`에는 "상태 <번호>: 정상 (대기 3건)"을, 그 밖에는 "알 수 없는 명령"을 답한다.
받은 줄은 모두 상태 파일에 남긴다(시험 판정용). `conhost.exe`로 띄워 옛 콘솔 창(ConsoleWindowClass)이 되게 한다.
"""
from __future__ import annotations

import ctypes
import json
import sys
from pathlib import Path

TITLE = "모의 콘솔 - 재고 조회"


def main(argv: list[str]) -> int:
    path = Path(argv[1]) if len(argv) > 1 else Path("mock_console_state.json")
    ctypes.windll.kernel32.SetConsoleTitleW(TITLE)
    lines: list[str] = []

    def write():
        try:
            path.write_text(json.dumps({"lines": lines}, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass

    write()
    print("모의 콘솔입니다. 명령: status <번호>")
    while True:
        try:
            line = input("모의> ")
        except (EOFError, KeyboardInterrupt):
            return 0
        line = line.strip()
        if not line:
            continue
        lines.append(line)
        write()
        parts = line.split()
        if len(parts) == 2 and parts[0].lower() == "status" and parts[1].isdigit():
            print("상태 %s: 정상 (대기 3건)" % parts[1])
        else:
            print("알 수 없는 명령: " + line)


if __name__ == "__main__":
    sys.exit(main(sys.argv))

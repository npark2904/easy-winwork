"""AI가 쓴 코드(승인받은 것)를 워커 안에서 돌리는 공용 엔진: 엑셀 `xl_run`, 워드·파워포인트·원노트 `com_run`이 같이 쓴다.

- 이름 걸러내기(BLOCKED_BASE)는 **실수 방지일 뿐 경계가 아니다**. 실제 안전장치는 매번 승인(코드 전체 표시)과 실행 전 사본이다.
- 중지·시간 초과는 코드 줄마다 확인한다(COM 호출 하나가 오래 걸리면 그 호출이 끝날 때까지는 못 끊는다).
"""
from __future__ import annotations

import io
import re
import sys
import time

# 어느 프로그램에서나 막는 이름: 파이썬 탈출구와 모든 예외를 삼키는 except(중지·시간 초과까지 삼킴)
BLOCKED_BASE = (r"\b(import|exec|eval|compile|open|globals|locals|vars|getattr|setattr|delattr|breakpoint|input|__\w+__)\b"
                r"|\bexcept\s*:|\bBaseException\b|\bGeneratorExit\b|\bKeyboardInterrupt\b|\bSystemExit\b"
                r"|\bCreateObject\b|\bShellExecute\b|\.\s*(Shell|SendKeys|FollowHyperlink|VBProject|Run|OnTime)\b")

SAFE_BUILTINS = {k: __builtins__[k] if isinstance(__builtins__, dict) else getattr(__builtins__, k)
                 for k in ("len", "range", "min", "max", "sum", "sorted", "enumerate", "zip", "str", "int", "float", "round", "abs", "list",
                           "dict", "set", "tuple", "bool", "any", "all", "isinstance", "reversed", "map", "filter", "True", "False", "None",
                           "Exception", "ValueError", "KeyError", "IndexError", "TypeError")}


def blocked_re(extra: str = "") -> re.Pattern:
    return re.compile("(?i)(" + BLOCKED_BASE + (("|" + extra) if extra else "") + ")")


class Halt(BaseException):
    """중지·시간 초과. AI 코드의 `except Exception`이 삼키지 못하게 BaseException에서 나온다."""


def card_lines(description: str, code: str, target: str, backup_line: str, max_lines: int = 60) -> list[str]:
    """승인 카드: 하는 일, 코드 전체(60줄까지), 사본 안내."""
    lines = ["하는 일: %s" % (description or "(설명 없음)"), "아래 코드를 %s에 대해 실행합니다(저장은 하지 않음):" % target]
    rows = code.splitlines()
    lines += ["    " + ln for ln in rows[:max_lines]]
    if len(rows) > max_lines:
        lines.append("    … (%d줄 더)" % (len(rows) - max_lines))
    lines.append(backup_line)
    return lines


def out_tail(text: str, n: int = 8000) -> dict:
    """코드가 print한 글의 끝 n자(오류·마지막 값이 끝에 있다). 앞을 잘랐으면 그 글자 수(output_cut)를 함께 준다:
    실행층이 '앞 N자는 이미 잘림'을 알리게(앞부분이 출력의 처음인 것처럼 보이지 않게, 5차 G17 검토)."""
    text = str(text or "")
    return {"output": text[-n:], **({"output_cut": len(text) - n} if len(text) > n else {})}


def run_guarded(code: str, ns: dict, stopped, seconds: float, filename: str) -> tuple[str, str | None, Exception | None, float]:
    """code를 ns에서 실행한다. (print 출력, 중단 이유 'stopped'|'timeout'|None, 코드가 낸 예외, 걸린 초).
    ns의 print는 출력을 모으는 것으로 바꾼다. stopped는 비상정지 여부를 돌려주는 함수."""
    out = io.StringIO()
    ns["__builtins__"] = SAFE_BUILTINS
    ns["print"] = lambda *a, **k: print(*a, **{**k, "file": out})
    end = time.time() + seconds
    halted: list[str] = []

    def tracer(frame, event, arg):
        if not halted:
            if stopped():
                halted.append("stopped")
            elif time.time() > end:
                halted.append("timeout")
        if halted:
            raise Halt()
        return tracer

    old = sys.gettrace()
    t0 = time.time()
    exc = None
    try:
        sys.settrace(tracer)
        exec(compile(code, filename, "exec"), ns)  # noqa: S102 - 사용자 승인을 받은 코드
    except Halt:
        pass
    except Exception as e:  # noqa: BLE001
        exc = e
    finally:
        sys.settrace(old)
    return out.getvalue(), (halted[0] if halted else None), exc, time.time() - t0

"""6차 20번: 긴 대화·한 번에 넣기 다시 재기. 원본 엑셀(첨부) → 웹 8칸 과제 3종(g20_a·g20_b·g20_c)을 두 조건으로 돌려 비교한다.

조건
- kind: 현재 코드(붙인 창 종류의 도구·안내만 싣기)
- all : 이전 방식(창 종류와 상관없이 도구·안내 전부 싣기). `EWW_LOAD_ALL_KINDS=1`로 켠다(측정용 스위치, 앱은 쓰지 않는다)

사용(구독 사용량을 쓰므로 사람이 손으로, 한 번에 한 실행씩):
  .venv\\Scripts\\python.exe scripts\\measure_longchat.py [--repeat 3] [--tasks g20_a,g20_b,g20_c] [--conds kind,all]
        [--out .tmp/devrun/longchat/results.json] [--timeout 300] [--stop-after 3]
  .venv\\Scripts\\python.exe scripts\\measure_longchat.py --report .tmp/devrun/longchat/results.json
- 이미 결과 파일에 있는 (조건, 과제, 회차)는 건너뛴다(이어서 돌리기).
- 시험 환경 자체가 고장 난 실행(시험 자체 오류·실행 오류)이 --stop-after번 이어지면 멈춘다. 과제 실패(성공 아님)는 멈추지 않는다.
- 모든 데이터는 가상이다. 기본 모델(Haiku 5.5, effort high), 곁일 켠 기본 설정.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for p in (HERE, ROOT / "src", ROOT):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import run_scenarios as RS  # noqa: E402
from scenario_tasks import G20_SET, SCENARIOS

ALL_TASKS = G20_SET + ["g20_d"]  # g20_d는 덧붙임(24요청): 기본으로는 돌리지 않고 --tasks g20_d로만  # noqa: E402

ENV = "EWW_LOAD_ALL_KINDS"
COND_NAME = {"kind": "현재(창 종류별)", "all": "이전(전부 싣기)"}


def _avg(xs):
    xs = list(xs)
    return sum(xs) / len(xs) if xs else 0.0


def _n_requests(name: str) -> int:
    sc = next((s for s in SCENARIOS if s.name == name), None)
    return 1 + len(sc.more) if sc else 1


def report(rs: list[dict]) -> str:
    out: list[str] = []
    out.append("## 실행별 원자료\n")
    out.append("| 조건 | 과제 | 회 | 성공 | 요청 | 도구 | 모델 호출 | 화면 찍기 | web_fill/type/select | web_do 호출(항목) | 새 입력 | 다시 읽음 | 출력 | 마지막 문맥 | 최대 문맥 | 정리(CLI/알림) | 창 때문에 다시 연결 | 엉뚱한 칸 | 곁일 호출 | 시간(초) |")
    out.append("|---|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|---:|---:|")
    for r in rs:
        out.append("| %s | %s | %d | %s | %d | %d | %s | %d | %d | %d(%d) | %s | %s | %s | %s | %s | %s/%d | %d | %s | %s | %.0f |" % (
            r["cond"], r["name"], r["rep"], "O" if r.get("ok") else "**X**", _n_requests(r["name"]),
            r.get("tools", 0), r.get("api_calls", "-"), r.get("screenshots", 0), r.get("fill_single", 0), r.get("do_calls", 0), r.get("do_steps", 0),
            format(r.get("new_input", 0), ","), format(r.get("cache_read", 0), ","), format(r.get("output", 0), ","),
            format(r.get("ctx_last", 0), ","), format(r.get("ctx_max", 0), ","), r.get("compacts_cli", "-"), r.get("compacts_notice", 0),
            r.get("win_reconnects", 0), r.get("wrong_target"), r.get("side_calls", "-"), r.get("seconds", 0)))
    out.append("\n## 과제 × 조건 평균\n")
    out.append("| 과제 | 조건 | n | 성공 | 도구 호출 | 모델 호출 | 화면 찍기 | 낱개 입력 | web_do 호출 | 새 입력 | 다시 읽음 | 입력 합 | 출력 | 첫 문맥 | 마지막 문맥 | 대화 정리(CLI) | 창 때문에 다시 연결 | 시간(초) |")
    out.append("|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    tasks = [t for t in ALL_TASKS if any(r["name"] == t for r in rs)]
    for t in tasks:
        for c in ("kind", "all"):
            x = [r for r in rs if r["name"] == t and r["cond"] == c]
            if not x:
                continue
            out.append("| %s | %s | %d | %d/%d | %.1f | %.1f | %.1f | %.1f | %.1f | %s | %s | %s | %s | %s | %s | %.2f | %.2f | %.0f |" % (
                t, COND_NAME[c], len(x), sum(1 for r in x if r.get("ok")), len(x), _avg(r.get("tools", 0) for r in x),
                _avg(r.get("api_calls", 0) for r in x), _avg(r.get("screenshots", 0) for r in x), _avg(r.get("fill_single", 0) for r in x),
                _avg(r.get("do_calls", 0) for r in x), format(round(_avg(r.get("new_input", 0) for r in x)), ","),
                format(round(_avg(r.get("cache_read", 0) for r in x)), ","),
                format(round(_avg(r.get("new_input", 0) + r.get("cache_read", 0) for r in x)), ","), format(round(_avg(r.get("output", 0) for r in x)), ","),
                format(round(_avg(r.get("ctx_first", 0) for r in x)), ","), format(round(_avg(r.get("ctx_last", 0) for r in x)), ","), _avg(r.get("compacts_cli", 0) for r in x),
                _avg(r.get("win_reconnects", 0) for r in x), _avg(r.get("seconds", 0) for r in x)))
    out.append("\n## 조건별 전체 평균(3과제를 합친 실행 평균)\n")
    out.append("| 조건 | n | 성공 | 도구 호출 | 화면 찍기 | 낱개 입력 | 새 입력 | 다시 읽음 | 입력 합 | 출력 | 대화 정리(CLI) | 시간(초) |")
    out.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for c in ("kind", "all"):
        x = [r for r in rs if r["cond"] == c]
        if x:
            out.append("| %s | %d | %d/%d | %.1f | %.1f | %.1f | %s | %s | %s | %s | %.2f | %.0f |" % (
                COND_NAME[c], len(x), sum(1 for r in x if r.get("ok")), len(x), _avg(r.get("tools", 0) for r in x),
                _avg(r.get("screenshots", 0) for r in x), _avg(r.get("fill_single", 0) for r in x),
                format(round(_avg(r.get("new_input", 0) for r in x)), ","), format(round(_avg(r.get("cache_read", 0) for r in x)), ","),
                format(round(_avg(r.get("new_input", 0) + r.get("cache_read", 0) for r in x)), ","), format(round(_avg(r.get("output", 0) for r in x)), ","), _avg(r.get("compacts_cli", 0) for r in x), _avg(r.get("seconds", 0) for r in x)))
    bad = [r for r in rs if not r.get("ok")]
    out.append("\n## 실패한 실행(%d건)\n" % len(bad))
    for r in bad:
        out.append("- %s · %s #%d: %s" % (r["cond"], r["name"], r["rep"], r.get("note", "")[:300]))
    odd = [r for r in rs if r.get("fill_single", 0) >= 3]
    out.append("\n## 칸마다 낱개로 넣은 실행(web_fill·web_type·web_select 3회 이상): %d건\n" % len(odd))
    for r in odd:
        out.append("- %s · %s #%d: 낱개 %d회, web_do %d회" % (r["cond"], r["name"], r["rep"], r.get("fill_single", 0), r.get("do_calls", 0)))
    return "\n".join(out)


def main() -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
    ap = argparse.ArgumentParser(description="6차 20번 긴 대화 측정")
    ap.add_argument("--repeat", type=int, default=3)
    ap.add_argument("--tasks", default=",".join(G20_SET), help="기본은 g20_a,g20_b,g20_c. 덧붙임 g20_d(24요청)는 따로 지정")
    ap.add_argument("--conds", default="kind,all")
    ap.add_argument("--out", default=str(ROOT / ".tmp" / "devrun" / "longchat" / "results.json"))
    ap.add_argument("--timeout", type=float, default=300, help="요청 하나당 제한(초)")
    ap.add_argument("--stop-after", type=int, default=3)
    ap.add_argument("--report", default="")
    a = ap.parse_args()
    if a.report:
        print(report(json.loads(Path(a.report).read_text(encoding="utf-8"))))
        return 0

    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    results: list[dict] = json.loads(out.read_text(encoding="utf-8")) if out.is_file() else []
    done = {(r["cond"], r["name"], r["rep"]) for r in results}
    tasks = [t for t in a.tasks.split(",") if t]
    conds = [c for c in a.conds.split(",") if c]
    by_name = {s.name: s for s in SCENARIOS}
    broken = 0
    for rep in range(1, a.repeat + 1):
        for t in tasks:
            for c in conds:  # 같은 회차·과제의 두 조건을 붙여 돌려 시간에 따른 차이가 한쪽에 몰리지 않게 한다
                if (c, t, rep) in done:
                    continue
                if c == "all":
                    os.environ[ENV] = "1"
                else:
                    os.environ.pop(ENV, None)
                print("▶ %s · %s #%d" % (c, t, rep), flush=True)
                r = RS.run_one(by_name[t], "claude-haiku-5-5", "high", a.timeout, rep)
                os.environ.pop(ENV, None)
                r["cond"] = c
                results.append(r)
                out.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
                print("  %s %s | 도구 %s, 찍기 %s, 낱개 %s, web_do %s, 정리 %s, 시간 %ss" % (
                    "OK  " if r.get("ok") else "FAIL", r.get("note", "")[:150], r.get("tools"), r.get("screenshots"), r.get("fill_single"),
                    r.get("do_calls"), r.get("compacts_cli"), r.get("seconds")), flush=True)
                broken = broken + 1 if (r.get("error") or str(r.get("note", "")).startswith("시험 자체 오류")) else 0
                if broken >= a.stop_after:
                    print("환경 오류가 %d번 이어져 멈춘다" % broken)
                    print(report(results))
                    return 2
    print(report(results))
    return 0


if __name__ == "__main__":
    sys.exit(main())

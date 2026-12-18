"""사용 기록 요약 도구: 이 PC의 사용 기록을 **내용 없이 숫자와 이름만** 뽑아 보여 준다(2026-12-18).

다른 PC(사내 PC 등)에서 돌려 나온 숫자만 개발자에게 보내면, 왜 토큰이 많이 드는지·대화 정리가 왜 잦은지 따질 수 있다.
배포판에서는 `app\\python\\python.exe -m easywinwork.diag`로 돌린다(개발 폴더에서는 `python -m easywinwork.diag`).

읽는 것(전부 읽기만 한다. 바꾸거나 지우지 않는다):
- `data/usage.db`: 요청별 새 입력·다시 읽음·출력·모델 호출 수·도구 호출 수·마지막 문맥(이미 숫자만 저장된 표).
- `data/logs/actions-*.jsonl`: 평문 필드(시각·도구 이름·성공·걸린 시간)만. 암호화된 `sealed`(인자·결과)는 열지 않는다.
- Claude CLI의 이 앱 대화 기록(`~/.claude/projects/<작업 폴더>/`): 응답별 문맥 크기·자동 정리(compact_boundary)의 숫자·곁일 호출 수.

내지 않는 것: 사용자가 친 글, AI가 쓴 글, 도구 인자·결과, 창 제목, 파일 이름, 사용자 이름이 든 폴더 경로. 이름으로 내는 것은
도구 이름·모델 이름·연결 종류처럼 정해진 낱말(안전한 글자만 허용, 그 밖은 '(기타)')뿐이다.
"""
from __future__ import annotations

import argparse
import datetime as dt
import glob
import json
import os
import re
import sqlite3
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]  # 배포판: app/ , 개발 폴더: 저장소 루트
SAFE_NAME = re.compile(r"^[A-Za-z0-9_.:\-]{1,70}$")
MODEL_RE = re.compile(r"^[A-Za-z0-9_.\-]{1,70}$")


def safe(name) -> str:
    """도구·모델 이름처럼 정해진 낱말만 내보낸다. 이상한 글자가 든 값(내용이 섞였을 수 있는 값)은 숨긴다."""
    s = str(name or "")
    return s if SAFE_NAME.match(s) else "(기타)"


def _stamp(v) -> str:
    """시각 글자(2026-12-16T16:09:58.639Z 꼴)만 내보낸다."""
    s = str(v or "")[:24]
    return s if re.fullmatch(r"[0-9T:.\-Z+]*", s) else ""


def _int(v) -> int:
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


def sessions_dir(data: Path) -> Path:
    """CLI가 이 앱의 대화를 저장하는 폴더(agent/backends/claude_cli.sessions_dir과 같은 규칙. SDK를 불러오지 않으려고 따로 적는다)."""
    base = Path(os.environ.get("CLAUDE_CONFIG_DIR") or (Path.home() / ".claude"))
    return base / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(Path(data).resolve() / "agent"))


def kinds(n: int) -> str:
    return "{:,}".format(int(n))


# ------------------------------------------------------------------ 1. 요청별 기록(usage.db)
def read_requests(data: Path, limit: int) -> list[dict]:
    db = data / "usage.db"
    if not db.is_file():
        return []
    try:
        con = sqlite3.connect("file:%s?mode=ro" % db.as_posix(), uri=True)
        try:
            base = "ts,provider,model,new_in,cread,outp,model_calls,tool_calls,last_ctx,seconds,max_quiet,stalls,reconnects,ended"
            try:
                rows = con.execute("SELECT %s,win_reconnects FROM request ORDER BY ts DESC LIMIT ?" % base, (int(limit),)).fetchall()
            except sqlite3.OperationalError:  # 옛 파일(창 때문에 다시 연결한 횟수 칸이 없다)
                rows = [tuple(r) + (0,) for r in con.execute("SELECT %s FROM request ORDER BY ts DESC LIMIT ?" % base, (int(limit),)).fetchall()]
        finally:
            con.close()
    except sqlite3.Error:
        return []
    keys = ("ts", "provider", "model", "new_in", "cread", "outp", "calls", "tools", "last_ctx", "seconds", "max_quiet", "stalls",
            "reconnects", "ended", "win_reconnects")
    return [dict(zip(keys, r)) for r in rows]


# ------------------------------------------------------------------ 2. 동작 기록(평문 필드만)
def read_actions(data: Path, since: float) -> list[tuple[float, str, bool]]:
    """(시각, 도구 이름, 성공)의 목록. sealed는 열지 않는다."""
    out = []
    for f in sorted(glob.glob(str(data / "logs" / "actions-*.jsonl")))[-8:]:
        try:
            if os.path.getmtime(f) < since:
                continue
            with open(f, encoding="utf-8", errors="replace") as fp:
                for line in fp:
                    try:
                        rec = json.loads(line)
                        t = dt.datetime.fromisoformat(rec["time"]).timestamp()
                    except (ValueError, KeyError, TypeError):
                        continue
                    if t >= since:
                        out.append((t, safe(rec.get("tool")), bool(rec.get("ok"))))
        except OSError:
            continue
    return out


def is_picture(tool: str) -> bool:
    return "screenshot" in tool


# ------------------------------------------------------------------ 3. CLI 대화 기록(숫자만)
def _calls(path: str) -> tuple[list[dict], list[dict], Counter]:
    """한 대화 파일에서 (응답별 사용량, 자동 정리 기록, 도구 이름 수)를 뽑는다. 글·인자는 읽어도 내보내지 않는다."""
    calls, compacts, tools = [], [], Counter()
    seen: set[str] = set()
    try:
        with open(path, encoding="utf-8", errors="replace") as fp:
            for line in fp:
                if '"usage"' not in line and "compact_boundary" not in line:
                    continue
                try:
                    o = json.loads(line)
                except ValueError:
                    continue
                kind = o.get("type")
                if kind == "system" and o.get("subtype") == "compact_boundary":
                    m = o.get("compactMetadata") or {}
                    trig = str(m.get("trigger") or "")
                    compacts.append({"time": _stamp(o.get("timestamp")), "pre": _int(m.get("preTokens")),
                                     "post": _int(m.get("postTokens")), "trigger": trig if trig in ("auto", "manual") else "(기타)"})
                elif kind == "assistant":
                    msg = o.get("message") or {}
                    u = msg.get("usage") or {}
                    key = str(msg.get("id") or o.get("requestId") or o.get("uuid") or "")
                    if key in seen:  # 한 응답이 블록마다 줄로 나뉘어도 한 번만 센다
                        continue
                    seen.add(key)
                    ctx = _int(u.get("input_tokens")) + _int(u.get("cache_read_input_tokens")) + _int(u.get("cache_creation_input_tokens"))
                    calls.append({"time": _stamp(o.get("timestamp")), "ctx": ctx, "out": _int(u.get("output_tokens")),
                                  "side": bool(o.get("isSidechain"))})
                    content = msg.get("content")
                    if isinstance(content, list):
                        for b in content:
                            if isinstance(b, dict) and b.get("type") == "tool_use":
                                tools[safe(b.get("name"))] += 1
    except OSError:
        pass
    return calls, compacts, tools


def read_sessions(sdir: Path, limit: int) -> list[dict]:
    files = sorted(glob.glob(str(sdir / "*.jsonl")), key=lambda p: os.path.getmtime(p), reverse=True)[:limit]
    out = []
    for f in files:
        calls, compacts, tools = _calls(f)
        side_calls, side_ctx = [], []
        sub = Path(f[:-len(".jsonl")]) / "subagents"
        for sf in sorted(glob.glob(str(sub / "*.jsonl"))):
            c, _, t = _calls(sf)
            side_calls += c
            tools.update(t)
        main = [c for c in calls if not c["side"]]
        side_calls += [c for c in calls if c["side"]]
        side_ctx = [c["ctx"] for c in side_calls]
        out.append({"id": "대화%d" % (len(out) + 1), "modified": time.strftime("%m-%d %H:%M", time.localtime(os.path.getmtime(f))),
                    "main": main, "compacts": compacts, "side_n": len(side_calls), "side_max": max(side_ctx) if side_ctx else 0,
                    "tools": tools})
    return out


# ------------------------------------------------------------------ 보고서 만들기
def build(data: Path, sdir: Path, limit: int = 20, now: float | None = None) -> str:
    now = now if now is not None else time.time()
    reqs = read_requests(data, limit)
    since = min([r["ts"] - r["seconds"] - 5 for r in reqs] or [now - 86400 * 2])
    actions = read_actions(data, since)
    L: list[str] = ["== EasyWinWork 사용 기록 요약 (내용 없이 숫자·이름만) ==",
                    "만든 때: %s" % time.strftime("%Y-%m-%d %H:%M", time.localtime(now))]
    L.append("")
    L.append("[1] 요청별 기록 (최근 %d건, 새것부터) — 새 입력/다시 읽음/출력은 토큰, 문맥은 그 요청 마지막 모델 호출의 입력 크기" % limit)
    if not reqs:
        L.append("  (기록 없음)")
    else:
        L.append("  시각         연결 모델              새입력  다시읽음  출력  모델호출 도구 마지막문맥  초 그림도구 창재연결 끝")
        for r in reqs:
            lo, hi = r["ts"] - r["seconds"] - 3, r["ts"] + 3
            inside = [a for a in actions if lo <= a[0] <= hi]
            pics = sum(1 for a in inside if is_picture(a[1]))
            L.append("  %s %-5s %-19s %7s %9s %5s %7d %5d %9s %4d %6d %7d %s" % (
                time.strftime("%m-%d %H:%M", time.localtime(r["ts"])), safe(r["provider"])[:5], safe(r["model"])[:19], kinds(_int(r["new_in"])),
                kinds(_int(r["cread"])), kinds(_int(r["outp"])), _int(r["calls"]), _int(r["tools"]), kinds(_int(r["last_ctx"])),
                _int(r["seconds"]), pics, _int(r.get("win_reconnects")), safe(r["ended"])[:12]))
        n = len(reqs)
        L.append("  평균: 모델 호출 %.1f, 도구 호출 %.1f, 마지막 문맥 %s; 창 때문에 다시 연결(창재연결) 합계 %d회" % (
            sum(_int(r["calls"]) for r in reqs) / n, sum(_int(r["tools"]) for r in reqs) / n,
            kinds(sum(_int(r["last_ctx"]) for r in reqs) // n), sum(_int(r.get("win_reconnects")) for r in reqs)))
    L.append("")
    L.append("[2] 도구 동작 기록 (같은 기간, 도구 이름별 횟수)")
    if not actions:
        L.append("  (기록 없음)")
    else:
        cnt = Counter(a[1] for a in actions)
        pics = sum(c for t, c in cnt.items() if is_picture(t))
        L.append("  전체 %d회, 그림 도구(screenshot) %d회, 실패 %d회" % (len(actions), pics, sum(1 for a in actions if not a[2])))
        L.append("  " + ", ".join("%s %d" % (t, c) for t, c in cnt.most_common(15)))
    L.append("")
    L.append("[3] CLI 대화 기록 (최근 대화별 — 문맥은 모델 호출마다 읽은 입력 크기)")
    sess = read_sessions(sdir, 5) if sdir.is_dir() else []
    if not sess:
        L.append("  (기록 없음)")
    for s in sess:
        ctxs = [c["ctx"] for c in s["main"]]
        L.append("  %s (마지막 수정 %s): 주 대화 모델 호출 %d회, 첫 호출 문맥 %s, 최대 %s, 마지막 %s; 곁일 호출 %d회(최대 문맥 %s)" % (
            s["id"], s["modified"], len(ctxs), kinds(ctxs[0]) if ctxs else "-", kinds(max(ctxs)) if ctxs else "-",
            kinds(ctxs[-1]) if ctxs else "-", s["side_n"], kinds(s["side_max"])))
        for c in s["compacts"]:
            L.append("    자동 정리(%s) %s: 정리 직전 %s → 직후 %s 토큰" % (c["trigger"], c["time"], kinds(c["pre"]), kinds(c["post"])))
        if s["tools"]:
            L.append("    부른 도구: " + ", ".join("%s %d" % (t.replace("mcp__eww__", ""), n) for t, n in s["tools"].most_common(12)))
    L.append("")
    L.append("이 요약에는 대화 글·도구 인자와 결과·창 제목·파일 이름이 들어 있지 않습니다.")
    return "\n".join(L)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="사용 기록을 내용 없이 숫자로 요약한다.")
    ap.add_argument("--data", default=str(ROOT / "data"), help="앱 data 폴더(기본: 이 프로그램 옆 data)")
    ap.add_argument("--sessions", default="", help="CLI 대화 기록 폴더(기본: 자동)")
    ap.add_argument("--limit", type=int, default=20, help="요청 기록 개수")
    ap.add_argument("--no-save", action="store_true", help="파일로 저장하지 않고 화면에만 낸다")
    a = ap.parse_args(argv)
    data = Path(a.data)
    text = build(data, Path(a.sessions) if a.sessions else sessions_dir(data), a.limit)
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass
    print(text)
    if a.no_save:
        return 0
    try:
        out = data / ("diag-요약-%s.txt" % time.strftime("%Y%m%d"))
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
        print("\n저장: data\\%s (이 파일의 숫자만 보내 주세요)" % out.name)
    except OSError as e:
        print("\n(파일로 저장하지 못했습니다: %s)" % type(e).__name__)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

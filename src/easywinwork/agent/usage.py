"""사용 통계 저장소(SQLite). 요청 한 번(AI가 도구를 여러 번 부려 끝낸 한 건)마다 토큰 수와 추정 비용을 한 줄 남긴다.

- 숫자만 저장한다(대화 내용·창 이름·파일 이름은 넣지 않는다). 그래서 암호화하지 않는다.
- 비용은 Claude CLI가 알려 주는 값(total_cost_usd)을 쓰고, 없으면 모델별 단가로 계산한다.
  **구독(Pro/Max) 로그인이면 실제 청구가 아니라 'API로 썼다면 이만큼'이라는 환산 추정값이다.**
"""
from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path

from .types import Usage

DEFAULT_PATH = Path(__file__).resolve().parents[3] / "data" / "usage.db"
# 100만 토큰당 달러(입력, 출력). 요청 입력 10만 토큰 이하 기준. CLI가 비용을 안 주는 경우의 대비용 추정이다.
PRICES = {"claude-haiku-5-5": (0.10, 0.50), "claude-sonnet-5-5": (2.0, 10.0), "claude-opus-5-5": (4.0, 20.0)}
CACHE_READ_RATE, CACHE_WRITE_RATE = 0.1, 1.25  # 입력 단가 대비 배율


def estimate_cost(model: str, u: Usage) -> float | None:
    p = PRICES.get(model)
    if p is None:
        return None
    pin, pout = p
    return (u.input_tokens * pin + u.cache_read_tokens * pin * CACHE_READ_RATE
            + u.cache_write_tokens * pin * CACHE_WRITE_RATE + u.output_tokens * pout) / 1_000_000


class UsageStore:
    def __init__(self, path: Path | str = DEFAULT_PATH):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(str(self.path), check_same_thread=False)
        self._db.execute("CREATE TABLE IF NOT EXISTS turn(ts REAL, model TEXT, inp INTEGER, cread INTEGER, cwrite INTEGER,"
                         " outp INTEGER, cost REAL, est INTEGER)")
        self._db.execute("CREATE INDEX IF NOT EXISTS turn_ts ON turn(ts)")
        # 요청별 기록(G2·G3): 숫자와 정해진 낱말(연결 종류·모델 이름·끝난 모양)만. 대화 내용·창 이름은 넣지 않는다
        self._db.execute("CREATE TABLE IF NOT EXISTS request(ts REAL, provider TEXT, model TEXT, new_in INTEGER, cread INTEGER,"
                         " outp INTEGER, model_calls INTEGER, tool_calls INTEGER, last_ctx INTEGER, seconds INTEGER,"
                         " max_quiet INTEGER, stalls INTEGER, reconnects INTEGER, ended TEXT)")
        self._db.execute("CREATE INDEX IF NOT EXISTS request_ts ON request(ts)")
        if "win_reconnects" not in {r[1] for r in self._db.execute("PRAGMA table_info(request)")}:  # 옛 파일 이전: 창 때문에 다시 연결한 횟수 칸(끝에 더한다)
            self._db.execute("ALTER TABLE request ADD COLUMN win_reconnects INTEGER NOT NULL DEFAULT 0")
        if "part" not in {r[1] for r in self._db.execute("PRAGMA table_info(turn)")}:  # 옛 파일 이전: 한 요청이 모델 둘을 썼을 때 둘째 줄 표시
            self._db.execute("ALTER TABLE turn ADD COLUMN part INTEGER NOT NULL DEFAULT 0")
        self._db.commit()

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def record(self, model: str, u: Usage, ts: float | None = None, part: int = 0) -> None:
        """part=1이면 같은 요청의 두 번째 이후 모델 줄(요청 수에서 빠진다)."""
        cost, est = u.cost_usd, 0
        if cost is None:
            cost, est = estimate_cost(model, u), 1
        with self._lock:
            self._db.execute("INSERT INTO turn(ts,model,inp,cread,cwrite,outp,cost,est,part) VALUES(?,?,?,?,?,?,?,?,?)",
                             (ts if ts is not None else time.time(), model, u.input_tokens, u.cache_read_tokens,
                              u.cache_write_tokens, u.output_tokens, cost, est, part))
            self._db.commit()

    def record_request(self, by_model: dict[str, Usage], ts: float | None = None) -> None:
        """요청 하나가 쓴 모델별 사용량을 남긴다(정밀 모델로 이어갔으면 두 줄, 요청 수는 1)."""
        ts = ts if ts is not None else time.time()
        for i, (model, u) in enumerate(by_model.items()):
            self.record(model, u, ts, part=1 if i else 0)

    REQUEST_KEEP = 500  # 요청별 기록은 최근 것만 둔다

    def record_meta(self, meta: dict, ts: float | None = None) -> None:
        """요청 하나의 모양을 남긴다: 모델 호출 수·도구 호출 수·마지막 문맥 크기·걸린 시간·가장 길게 조용했던 시간·무응답·다시 연결 횟수."""
        def n(k):
            return int(meta.get(k) or 0)

        with self._lock:
            self._db.execute("INSERT INTO request(ts,provider,model,new_in,cread,outp,model_calls,tool_calls,last_ctx,seconds,max_quiet,"
                             "stalls,reconnects,ended,win_reconnects) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                             (ts if ts is not None else time.time(), str(meta.get("provider", ""))[:40], str(meta.get("model", ""))[:80],
                              n("new_input"), n("cache_read"), n("output"), n("model_calls"), n("tool_calls"), n("last_context"),
                              n("seconds"), n("max_quiet"), n("stalls"), n("reconnects"), str(meta.get("ended", ""))[:40], n("win_reconnects")))
            self._db.execute("DELETE FROM request WHERE rowid NOT IN (SELECT rowid FROM request ORDER BY ts DESC LIMIT ?)", (self.REQUEST_KEEP,))
            self._db.commit()

    def recent_requests(self, limit: int = 10) -> list[dict]:
        """최근 요청별 기록(새것부터)."""
        keys = ("ts", "provider", "model", "new_input", "cache_read", "output", "model_calls", "tool_calls", "last_context",
                "seconds", "max_quiet", "stalls", "reconnects", "ended", "win_reconnects")
        with self._lock:
            rows = self._db.execute("SELECT ts,provider,model,new_in,cread,outp,model_calls,tool_calls,last_ctx,seconds,max_quiet,stalls,"
                                    "reconnects,ended,win_reconnects FROM request ORDER BY ts DESC LIMIT ?", (int(limit),)).fetchall()
        return [dict(zip(keys, r)) for r in rows]

    def by_model(self, since: float | None = None) -> list[dict]:
        """모델별 합계(요청 수는 그 모델을 쓴 요청 수). 이번 달 등 기간은 since로."""
        q = "SELECT model, COUNT(*), SUM(cost), COALESCE(SUM(inp+cread+cwrite),0), COALESCE(SUM(outp),0) FROM turn" \
            + (" WHERE ts >= ?" if since is not None else "") + " GROUP BY model ORDER BY SUM(cost) DESC"
        with self._lock:
            rows = self._db.execute(q, (since,) if since is not None else ()).fetchall()
        return [{"model": m, "requests": n, "cost": None if c is None else float(c), "input": i, "output": o} for m, n, c, i, o in rows]

    def clear(self) -> None:
        with self._lock:
            self._db.execute("DELETE FROM turn")
            self._db.execute("DELETE FROM request")
            self._db.commit()
            self._db.execute("VACUUM")

    def _agg(self, since: float | None) -> dict:
        q = "SELECT COALESCE(SUM(part=0),0), COALESCE(SUM(inp+cread+cwrite),0), COALESCE(SUM(outp),0), COALESCE(SUM(cost),0), COALESCE(SUM(est),0)," \
            " COALESCE(SUM(cost IS NULL),0), COALESCE(SUM(cost IS NOT NULL),0), COALESCE(SUM(cread),0) FROM turn" \
            + (" WHERE ts >= ?" if since is not None else "")
        with self._lock:
            n, inp, outp, cost, est, unknown, known, cread = self._db.execute(q, (since,) if since is not None else ()).fetchone()
        # input은 읽은 것 전부(옛 표시와 같은 값). 그중 cache_read는 이미 읽은 대화를 다시 읽은 것, new_input은 새로 읽은 것(G3)
        return {"requests": n, "input": inp, "new_input": inp - cread, "cache_read": cread, "output": outp, "cost": float(cost),
                "estimated": est > 0, "unknown": unknown > 0, "known": known > 0}

    def summary(self, now: float | None = None) -> dict:
        """오늘·이번 달·전체 합계. 시각은 이 PC의 현지 시간 기준.
        (이번 달 예상은 없앴다: 지금까지 쓴 양을 날짜로 나눠 곱하는 계산이라 믿을 수 없음, 2026-12-15 사용자 결정)"""
        now = now if now is not None else time.time()
        lt = time.localtime(now)
        day0 = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1))
        mon0 = time.mktime((lt.tm_year, lt.tm_mon, 1, 0, 0, 0, 0, 0, -1))
        today, month, total = self._agg(day0), self._agg(mon0), self._agg(None)
        with self._lock:
            first = self._db.execute("SELECT MIN(ts) FROM turn").fetchone()[0]
        return {"today": today, "month": month, "total": total, "since": first}

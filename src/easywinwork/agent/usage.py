"""사용 통계 저장소(SQLite). 요청 한 번(AI가 도구를 여러 번 부려 끝낸 한 건)마다 토큰 수와 추정 비용을 한 줄 남긴다.

- 숫자만 저장한다(대화 내용·창 이름·파일 이름은 넣지 않는다). 그래서 암호화하지 않는다.
- 비용은 Claude CLI가 알려 주는 값(total_cost_usd)을 쓰고, 없으면 모델별 단가로 계산한다.
  **구독(Pro/Max) 로그인이면 실제 청구가 아니라 'API로 썼다면 이만큼'이라는 환산 추정값이다.**
"""
from __future__ import annotations

import calendar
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
            self._db.commit()
            self._db.execute("VACUUM")

    def _agg(self, since: float | None) -> dict:
        q = "SELECT COALESCE(SUM(part=0),0), COALESCE(SUM(inp+cread+cwrite),0), COALESCE(SUM(outp),0), COALESCE(SUM(cost),0), COALESCE(SUM(est),0)," \
            " COALESCE(SUM(cost IS NULL),0), COALESCE(SUM(cost IS NOT NULL),0) FROM turn" + (" WHERE ts >= ?" if since is not None else "")
        with self._lock:
            n, inp, outp, cost, est, unknown, known = self._db.execute(q, (since,) if since is not None else ()).fetchone()
        return {"requests": n, "input": inp, "output": outp, "cost": float(cost), "estimated": est > 0, "unknown": unknown > 0,
                "known": known > 0}

    def summary(self, now: float | None = None) -> dict:
        """오늘·이번 달·전체 합계와 이번 달 예상 합계. 시각은 이 PC의 현지 시간 기준."""
        now = now if now is not None else time.time()
        lt = time.localtime(now)
        day0 = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1))
        mon0 = time.mktime((lt.tm_year, lt.tm_mon, 1, 0, 0, 0, 0, 0, -1))
        today, month, total = self._agg(day0), self._agg(mon0), self._agg(None)
        days_in_month = calendar.monthrange(lt.tm_year, lt.tm_mon)[1]
        elapsed = max((now - mon0) / 86400.0, 1.0)  # 하루 미만이면 하루로 본다(첫날의 과대 예측 방지)
        projected = month["cost"] / elapsed * days_in_month if month["requests"] else 0.0
        with self._lock:
            first = self._db.execute("SELECT MIN(ts) FROM turn").fetchone()[0]
        return {"today": today, "month": month, "total": total, "projected_month": projected,
                "days_in_month": days_in_month, "elapsed_days": elapsed, "since": first}

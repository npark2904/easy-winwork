"""사용 통계: 기록·합계·이번 달 예상·비용 추정(CLI가 비용을 안 줄 때)·숫자만 저장."""
import sqlite3
import time

from easywinwork.agent.types import Usage
from easywinwork.agent.usage import UsageStore, estimate_cost


def _at(y, m, d, h=12):
    return time.mktime((y, m, d, h, 0, 0, 0, 0, -1))


def test_summary_today_month_total_and_projection(tmp_path):
    s = UsageStore(tmp_path / "u.db")
    s.record("claude-haiku-5-5", Usage(1000, 500, 0, 200, 0.02), ts=_at(2026, 11, 30))   # 지난달
    s.record("claude-haiku-5-5", Usage(2000, 0, 0, 300, 0.03), ts=_at(2026, 12, 2))
    s.record("claude-haiku-5-5", Usage(1000, 1000, 0, 100, 0.05), ts=_at(2026, 12, 10))  # 오늘
    now = _at(2026, 12, 10, 18)
    r = s.summary(now)
    assert r["today"]["requests"] == 1 and abs(r["today"]["cost"] - 0.05) < 1e-9
    assert r["month"]["requests"] == 2 and abs(r["month"]["cost"] - 0.08) < 1e-9
    assert r["total"]["requests"] == 3 and r["total"]["input"] == 1000 + 500 + 2000 + 2000
    assert r["total"]["output"] == 600
    assert r["days_in_month"] == 31
    # 12월 1일 0시~10일 18시 = 9.75일 경과, 비용 0.08 → 31일로 늘리면 약 0.254
    assert abs(r["projected_month"] - 0.08 / 9.75 * 31) < 1e-6
    assert s.summary(_at(2027, 1, 1))["month"]["requests"] == 0  # 달이 바뀌면 이번 달은 0
    s.clear()
    assert s.summary(now)["total"]["requests"] == 0


def test_cost_estimated_when_cli_gives_none_and_flagged(tmp_path):
    s = UsageStore(tmp_path / "u.db")
    u = Usage(1_000_000, 0, 0, 1_000_000, None)
    assert abs(estimate_cost("claude-haiku-5-5", u) - 0.60) < 1e-9
    s.record("claude-haiku-5-5", u)
    s.record("모르는-모델", Usage(10, 0, 0, 10, None))  # 단가를 모르면 비용 없음(0으로 합산하되 unknown 표시)
    r = s.summary()
    assert r["total"]["estimated"] and abs(r["total"]["cost"] - 0.60) < 1e-9 and r["total"]["unknown"]


def test_only_numbers_are_stored(tmp_path):
    s = UsageStore(tmp_path / "u.db")
    s.record("claude-haiku-5-5", Usage(1, 2, 3, 4, 0.01))
    cols = [r[1] for r in sqlite3.connect(str(tmp_path / "u.db")).execute("PRAGMA table_info(turn)")]
    assert cols == ["ts", "model", "inp", "cread", "cwrite", "outp", "cost", "est", "part"]  # 글을 담는 칸이 없다

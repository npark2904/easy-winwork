"""AI 무응답 감지(소식 시계). 두 AI 연결(Claude CLI·Antigravity CLI)이 같이 쓴다. 명세: doc/specs/agent.md 5-4.

CLI 프로세스가 살아 있어도 AI 쪽 소식(글·도구 호출·사용량 등 무엇이든)이 끊길 수 있다. 여기서는
- 마지막 소식 뒤로 흐른 시간을 세고(도구를 실행하는 동안과 승인을 기다리는 동안은 세지 않는다),
- `notice_after`초를 넘으면 화면에 기다린 시간을 알리고(`ai_wait` 이벤트),
- `ask_after`초를 넘으면 카드로 묻는다: 계속 기다리기 / 다시 연결해 이어서 / 중지.
  자동 모드에서는 요청마다 한 번은 묻지 않고 다시 연결한다.
다시 연결하는 방법은 연결마다 다르므로(CLI를 끄고 같은 대화에 다시 붙기) 이 모듈은 무엇을 할지만 돌려준다.
AI 회사 SDK를 import하지 않는다.
"""
from __future__ import annotations

import asyncio
import re
import time
from pathlib import Path

from . import events as E

WAIT, RECONNECT, STOP = "계속 기다리기", "다시 연결해 이어서", "중지"
STALL_TAG = "ai_stall"  # 이 물음 카드만 골라 닫을 때 쓰는 표시
STOP_NOTE = "[알림: 직전 작업은 사용자가 중지했습니다. 사용자가 다시 시키지 않으면 그 작업을 이어서 하지 않습니다.]"
NOTICE_AFTER, ASK_AFTER = 60.0, 180.0


def clock_text(seconds: float) -> str:
    s = int(seconds)
    return "%d분 %d초" % (s // 60, s % 60) if s >= 60 else "%d초" % s


class Liveness:
    def __init__(self, execu, notice_after: float = NOTICE_AFTER, ask_after: float = ASK_AFTER, clock=time.monotonic):
        self.execu = execu
        self.notice_after, self.ask_after = float(notice_after), float(ask_after)
        self._clock = clock
        self.begin()

    @property
    def io(self):
        return self.execu.io

    # ------------------------------------------------------------ 요청 하나의 시작
    def begin(self) -> None:
        self._close_card("새 요청을 시작했습니다")  # 앞 요청이 오류로 끝나며 남긴 물음 카드
        self.last = self._clock()  # 마지막 소식(또는 도구가 끝난) 때
        self.last_wall = time.time()
        self.max_quiet = 0.0  # 이 요청에서 가장 길게 조용했던 시간(초)
        self.stalls = 0  # 물음 시간(ask_after)을 넘긴 횟수
        self.reconnects = 0
        self.win_reconnects = 0  # 새 종류의 창이 붙어 도구 목록을 새로 받으려고 다시 연결한 횟수(무응답 때문이 아님)
        self._shown = 0  # 화면에 알린 '기다린 초'
        self._fut = None  # 열린 물음 카드의 답을 기다리는 일
        self._ignore = False  # 카드가 떠 있는 사이 소식이 다시 왔다: 그 답은 쓰지 않는다
        self._news = 0  # 받은 소식 수(카드를 띄운 뒤 소식이 왔는지 보려고)
        self._news_at_ask = 0

    def _close_card(self, reason: str) -> None:
        fut = getattr(self, "_fut", None)
        if fut is not None and not fut.done():
            cancel = getattr(self.io, "cancel_tagged", None)
            if cancel is not None:
                cancel(STALL_TAG, reason)

    def end(self) -> None:
        """요청이 끝났다(정상·중지·오류 모두). 떠 있는 물음 카드와 '기다리는 중' 표시를 치운다."""
        self._close_card("요청이 끝났습니다")
        self._fut = None
        if self._shown:
            self._shown = 0
            self.io.event(E.make(E.AI_WAIT, seconds=0))

    def rest(self) -> None:
        """사용자의 답을 기다린 시간처럼 AI의 침묵이 아닌 시간이 지났다: 시계를 지금으로 맞춘다(침묵으로 세지 않는다)."""
        self.last, self.last_wall = self._clock(), time.time()

    def beat(self) -> None:
        """AI 쪽에서 무엇이든 받았다(도구 실행층이 도구 호출의 시작·끝에도 부른다). 어느 스레드에서 불러도 된다."""
        now = self._clock()
        self.max_quiet = max(self.max_quiet, now - self.last)
        self.last, self.last_wall = now, time.time()
        self._news += 1
        if self._shown:
            self._shown = 0
            self.io.event(E.make(E.AI_WAIT, seconds=0))
        fut = self._fut
        if fut is not None and not fut.done() and not self._ignore:
            self._ignore = True
            cancel = getattr(self.io, "cancel_tagged", None)
            if cancel is not None:
                cancel(STALL_TAG, "AI가 다시 응답했습니다")

    def quiet(self) -> float:
        """소식 없이 흐른 시간(초). 도구를 실행하는 동안(승인 대기 포함)은 0이다."""
        now = self._clock()
        if getattr(self.execu, "tool_active", 0):
            self.last = now
            return 0.0
        return max(0.0, now - self.last)

    def reconnected(self) -> None:
        self.last = self._clock()
        if self._shown:
            self._shown = 0
            self.io.event(E.make(E.AI_WAIT, seconds=0))

    def record(self) -> dict:
        """요청 기록에 남길 숫자(내용 없음)."""
        rec = {"max_quiet": int(round(self.max_quiet)), "stalls": self.stalls, "reconnects": self.reconnects}
        if self.win_reconnects:  # 창 때문에 다시 연결한 요청만 더한다(없으면 옛 꼴 그대로)
            rec["win_reconnects"] = self.win_reconnects
        return rec

    # ------------------------------------------------------------ 받는 고리가 1초쯤마다 부른다
    async def tick(self) -> str | None:
        """소식이 없는 동안 부른다. 돌려주는 값: None(계속 기다림) / "reconnect" / "stop"."""
        q = self.quiet()
        self.max_quiet = max(self.max_quiet, q)
        sec = max(1, int(q))
        if q >= self.notice_after and sec != self._shown:
            self._shown = sec
            self.io.event(E.make(E.AI_WAIT, seconds=sec))
        if self._fut is not None:
            if not self._fut.done():
                return None
            fut, self._fut = self._fut, None
            try:
                ans = fut.result()
            except Exception:  # noqa: BLE001 - 물음 자체가 실패하면 계속 기다린다
                ans = WAIT
            # 카드가 떠 있는 사이 AI가 다시 응답했거나 도구가 돌고 있다: 연결은 살아 있다
            alive = self._ignore or self._news != self._news_at_ask or bool(getattr(self.execu, "tool_active", 0))
            self._ignore = False
            self.last = self._clock()
            if ans == STOP:  # 중지는 사용자의 뜻이므로 그 사이 소식이 왔어도 따른다
                note = getattr(self.execu, "note_user_stop", None)
                if note is not None:
                    note()
                return "stop"
            if ans == RECONNECT and not alive:  # 살아 있는 연결은 끊지 않는다(돌고 있는 동작을 두 번 하지 않게)
                self.reconnects += 1
                return "reconnect"
            return None  # 계속 기다리기, 카드가 닫힘, 살아난 연결
        if q < self.ask_after:
            return None
        self.stalls += 1
        if getattr(self.execu, "approval_level", "") == "auto" and self.reconnects == 0:
            self.reconnects += 1
            self.last = self._clock()
            self.io.event(E.make(E.NOTICE, level="warn", text="AI 응답이 %s 넘게 없어 다시 연결해 이어갑니다(자동 모드)."
                                 % clock_text(self.ask_after)))
            return "reconnect"
        question = ("AI 응답이 %s 넘게 없습니다. 어떻게 할까요?\n(AI 쪽이 느리거나 연결이 끊겼을 수 있습니다. "
                    "다시 연결하면 같은 대화를 이어가고, 이미 끝난 동작은 다시 하지 않도록 AI에게 알립니다.)" % clock_text(q))
        self._ignore = False
        self._news_at_ask = self._news
        self._fut = asyncio.get_running_loop().run_in_executor(None, self._ask, question)
        return None

    def _ask(self, question: str) -> str:
        tagged = getattr(self.io, "ask_tagged", None)
        if tagged is not None:
            return tagged(question, [WAIT, RECONNECT, STOP], STALL_TAG)
        return self.io.ask(question, [WAIT, RECONNECT, STOP])


# ---------------------------------------------------------------- CLI 자체 기록에서 원인 실마리만 뽑기
_GLOG = re.compile(r"^([WEF])(\d{4}) (\d\d:\d\d:\d\d)\.\d+\s+\d+\s+([\w./-]+:\d+)\]?\s*(.*)$")
_PATHS = re.compile(r"(?i)(?:[a-z]:|/[a-z])?[\\/]+(?:users|home|documents and settings)[\\/]+[^\s\"']*")
_QUOTED = re.compile(r"\"[^\"]*\"|'[^']*'")
_LONG = re.compile(r"[A-Za-z0-9_\-+/=.]{24,}")  # 토큰·식별값처럼 긴 덩어리
_SENSITIVE = re.compile(r"(?i)token|secret|passw|bearer|authoriz|api[_-]?key|[?&]key=|cookie|credential|account|e-?mail|login|user(?:name)?[ =:]")


def cli_log_clues(path: Path | str, limit: int = 20) -> list[str]:
    """CLI가 남긴 기록에서 **경고·오류 줄의 시각·위치·앞부분**만 뽑는다(원인을 나중에 알아보려고).
    계정·비밀이 드러날 수 있는 줄(@, 토큰·계정·로그인 같은 말이 든 줄)은 버린다. 남긴 줄에서도 따옴표 안의 글,
    사용자 폴더 경로, 긴 덩어리(식별값)는 가린다. 기록이 없으면 빈 목록."""
    try:
        lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    out: list[str] = []
    for ln in lines:
        m = _GLOG.match(ln)
        if not m or "@" in ln or _SENSITIVE.search(ln):
            continue
        level, _, clock, where, msg = m.groups()
        msg = _LONG.sub("<…>", _PATHS.sub("<경로>", _QUOTED.sub('"…"', msg)))
        out.append("%s %s %s %s" % (level, clock, where, msg[:160]))
    return out[-limit:]

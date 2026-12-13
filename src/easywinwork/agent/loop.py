"""AgentLoop: 우리가 직접 돌리는 도구 루프(Runner). AI 회사 API(Claude API, Gemini …)용.

Claude CLI 방식은 루프를 CLI가 돌리지만(backends/claude_cli.py), API 방식은 이 루프가 돈다.
회사마다 다른 것은 `ModelBackend.step()`(모델 호출 1회)뿐이다. 안전장치(승인·검증·비상정지)는 ToolExecutor와 워커에 있으므로
어떤 회사로 바꿔도 그대로 동작한다. 이 파일에는 회사 SDK·주소를 쓰지 않는다(doc/specs/agent.md 2장).

- 대화 기록은 이 루프가 들고 있다(공통 형식 `Message`). 회사 전용 값(생각 블록, 서명 등)은 `Message.state`에 그대로 두었다가
  다음 호출 때 돌려보낸다.
- 요청 1회 입력이 너무 커지지 않게(기본 추정 9만 토큰) 오래된 도구 결과·그림을 줄이고, 그래도 넘으면 오래된 요청부터 뺀다.
"""
from __future__ import annotations

import asyncio
import itertools
from dataclasses import dataclass, field
from typing import Any, Protocol

from .prompt import system_for
from .toolexec import ToolExecutor
from .types import Event, ToolOutput, ToolSpec, Usage
from .usage import estimate_cost

MAX_ROUNDS = 60  # 요청 하나에서 AI가 도구를 부릴 수 있는 왕복 상한(CLI 방식 max_turns와 같음)
TOKEN_BUDGET = 90_000  # 요청 1회 입력 상한(추정). 10만을 넘으면 Haiku 단가가 5배가 된다
IMAGE_TOKENS = 1_500  # 그림 하나의 추정 토큰
CHARS_PER_TOKEN = 2.5  # 한글·JSON 섞인 글의 보수적 추정
OLD_RESULT = '{"omitted":"오래된 도구 결과는 토큰 절약을 위해 줄였습니다. 필요하면 다시 조회하세요."}'
KEEP_RECENT_TOOLS = 2  # 이만큼의 최근 도구 결과 묶음은 줄이지 않는다


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict[str, Any]
    wire_id: str = ""  # 회사가 준 호출 번호 그대로(없으면 빈 글). 결과를 돌려줄 때 회사가 요구하면 쓴다


@dataclass
class Message:
    """대화 기록 한 칸. role: user | assistant | tool"""

    role: str
    text: str = ""
    images: list[tuple[str, str]] = field(default_factory=list)  # user: 첨부 그림 (mime, base64)
    calls: list[ToolCall] = field(default_factory=list)  # assistant: 부른 도구
    results: list[tuple[ToolCall, ToolOutput]] = field(default_factory=list)  # tool: 도구 결과
    state: Any = None  # 회사 전용 원본(assistant 메시지 통째). 백엔드가 그대로 돌려보낸다


@dataclass
class StepResult:
    text: str
    calls: list[ToolCall]
    usage: Usage
    state: Any = None
    stop: str = "end"  # end | tool_use | max_tokens | blocked
    note: str = ""  # blocked·max_tokens일 때 사용자에게 보일 설명


class ModelBackend(Protocol):
    """모델 호출 1회. 블로킹(별도 스레드에서 불림). 실패는 예외(메시지는 사용자가 읽을 수 있게)로 알린다."""

    model: str

    def step(self, system: str, history: list[Message], tools: list[ToolSpec]) -> StepResult: ...


def estimate_tokens(history: list[Message], system: str = "", tools: list[ToolSpec] | None = None) -> int:
    import json

    n = len(system) + sum(len(t.name) + len(t.description) + len(json.dumps(t.input_schema)) for t in tools or [])
    img = 0
    for m in history:
        n += len(m.text)
        img += len(m.images)
        for c in m.calls:
            n += len(c.name) + len(json.dumps(c.args, ensure_ascii=False))
        for _c, o in m.results:
            n += len(o.text)
            img += len(o.images)
    return int(n / CHARS_PER_TOKEN) + img * IMAGE_TOKENS


def trim_history(history: list[Message], limit: int, system: str = "", tools: list[ToolSpec] | None = None) -> int:
    """입력이 limit(추정 토큰)을 넘으면 줄인다. 줄인 곳 수를 돌려준다.

    1) 오래된 도구 결과(최근 KEEP_RECENT_TOOLS개 묶음 제외)의 그림을 빼고 글을 줄인다.
    2) 그래도 넘으면 가장 오래된 요청(사용자 글~다음 사용자 글 직전)부터 통째로 뺀다. 마지막 요청은 남긴다.
       도구 호출과 결과는 항상 같이 빠지므로 짝이 깨지지 않는다."""
    changed = 0
    if estimate_tokens(history, system, tools) <= limit:
        return 0
    tool_idx = [i for i, m in enumerate(history) if m.role == "tool"]
    for i in tool_idx[:-KEEP_RECENT_TOOLS] if len(tool_idx) > KEEP_RECENT_TOOLS else []:
        m = history[i]
        new = []
        for c, o in m.results:
            if o.images or len(o.text) > len(OLD_RESULT):
                new.append((c, ToolOutput(OLD_RESULT, [], o.is_error)))
                changed += 1
            else:
                new.append((c, o))
        m.results = new
        if estimate_tokens(history, system, tools) <= limit:
            return changed
    starts = [i for i, m in enumerate(history) if m.role == "user"]
    while len(starts) > 1 and estimate_tokens(history, system, tools) > limit:
        del history[starts[0]:starts[1]]
        starts = [i for i, m in enumerate(history) if m.role == "user"]
        changed += 1
    return changed


class AgentLoop:
    """Runner 구현. `AgentLoop(execu, backend)` — backend가 모델 호출을 맡는다."""

    def __init__(self, execu: ToolExecutor, backend: ModelBackend, stream: bool = False,
                 token_budget: int = TOKEN_BUDGET, max_rounds: int = MAX_ROUNDS):
        self.execu = execu
        self.io = execu.io
        self.backend = backend
        self.budget = token_budget
        self.max_rounds = max_rounds
        self.history: list[Message] = []
        self.total = Usage()
        self._cancel: asyncio.Event | None = None
        self._ids = itertools.count(1)

    # --- Runner
    async def start(self) -> None:
        self._cancel = asyncio.Event()
        check = getattr(self.backend, "check", None)  # 키가 없는 등 시작할 수 없는 상태를 일찍 알린다
        if check:
            check()

    async def interrupt(self) -> None:
        if self._cancel is not None:
            self._cancel.set()

    async def close(self) -> None:
        self.history.clear()

    # --- 한 요청
    async def send(self, text: str, images: list[tuple[str, str]] | None = None) -> Usage:
        assert self._cancel is not None, "start()를 먼저 부르세요"
        self._cancel.clear()
        self.history.append(Message("user", text=self.execu.augment_request(text), images=list(images or [])))
        used = Usage()
        rounds = 0
        done_subtype = "success"
        for _ in range(self.max_rounds):
            system = system_for(self.execu)
            tools = self.execu.specs()
            cut = trim_history(self.history, self.budget, system, tools)
            if cut:
                self.io.event(Event("notice", {"text": "대화가 길어져 오래된 도구 결과나 앞부분 요청 %d곳을 줄여서 AI에 보냅니다." % cut}))
            res = await self._cancellable(asyncio.to_thread(self.backend.step, system, list(self.history), tools))
            if res is None:  # 사용자가 중지
                self.history.append(Message("assistant", text="(사용자가 중지했습니다)"))
                done_subtype = "interrupted"
                break
            rounds += 1
            used.add(res.usage)
            calls = [ToolCall(c.id or "c%d" % next(self._ids), c.name, c.args, c.wire_id) for c in res.calls]
            self.history.append(Message("assistant", text=res.text, calls=calls, state=res.state))
            if res.text.strip():
                self.io.event(Event("text", {"text": res.text}))
            if res.note:
                self.io.event(Event("notice", {"level": "warn", "text": res.note}))
            if not calls:
                if res.stop in ("blocked", "max_tokens"):
                    done_subtype = res.stop
                break
            results: list[tuple[ToolCall, ToolOutput]] = []
            for c in calls:
                if self._cancel.is_set():
                    results.append((c, ToolOutput('{"ok":false,"error":{"code":"stopped","message":"사용자가 중지했습니다"}}', [], True)))
                    continue
                out = await asyncio.to_thread(self.execu.run, c.name, c.args)
                results.append((c, out))
            self.history.append(Message("tool", results=results))
            if self._cancel.is_set():
                self.history.append(Message("assistant", text="(사용자가 중지했습니다)"))
                done_subtype = "interrupted"
                break
        else:
            done_subtype = "max_rounds"
            self.io.event(Event("error", {"text": "AI가 도구를 %d번 넘게 불러 멈췄습니다. 요청을 나눠서 다시 해 보세요." % self.max_rounds}))
        used.cost_usd = estimate_cost(getattr(self.backend, "model", ""), used)
        self.total.add(used)
        self.io.event(Event("usage", {"turn": used, "total": self.total, "num_turns": rounds}))
        self.io.event(Event("done", {"subtype": done_subtype}))
        return used

    async def _cancellable(self, aw):
        """aw가 끝나길 기다리되 중지(interrupt)가 먼저 오면 None. 중지돼도 스레드의 HTTP 호출은 끝날 때까지 남지만 결과는 버린다."""
        task = asyncio.ensure_future(aw)
        waiter = asyncio.ensure_future(self._cancel.wait())
        try:
            await asyncio.wait({task, waiter}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            waiter.cancel()
        if task.done():
            return task.result()
        task.add_done_callback(lambda t: t.exception())  # 버려진 호출의 예외가 경고로 새지 않게
        return None

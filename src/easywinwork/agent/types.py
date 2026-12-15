"""에이전트 공통 형식. AI 회사·방식(Claude CLI, Claude API, Gemini …)과 무관하다.

AI 회사 SDK는 여기서 import하지 않는다(`agent/backends/`에서만). 명세: doc/specs/agent.md
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass
class ToolSpec:
    """AI에게 보여 줄 도구 하나. 각 방식에 맞는 형식으로는 백엔드가 바꾼다."""

    name: str
    description: str
    input_schema: dict[str, Any]


@dataclass
class ToolOutput:
    """도구 실행 결과. text는 JSON 글자, images는 (mime, base64) 목록."""

    text: str
    images: list[tuple[str, str]] = field(default_factory=list)
    is_error: bool = False


@dataclass
class Usage:
    input_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float | None = None  # 추정값(구독 방식이면 실제 청구와 무관)

    def add(self, o: "Usage"):
        self.input_tokens += o.input_tokens
        self.cache_read_tokens += o.cache_read_tokens
        self.cache_write_tokens += o.cache_write_tokens
        self.output_tokens += o.output_tokens
        if o.cost_usd is not None:
            self.cost_usd = (self.cost_usd or 0.0) + o.cost_usd


@dataclass
class Event:
    """Runner가 화면(GUI·콘솔)에 알리는 일.

    kind: text(AI 글) | tool_start | tool_end | notice(경고·안내) | usage | done | error
    (GUI용 종류는 agent/events.py: turn_start, text_delta, text_end, ask, approve, pick, card_state …)
    """

    kind: str
    data: dict[str, Any] = field(default_factory=dict)


PICK_STATUS = ("picked", "none", "cancelled", "text")


@dataclass
class PickRequest:
    """지정 카드 요청: 못 찾은/애매한 칸을 사용자가 알려 주게 한다(doc/specs/chat-ui.md 6장)."""

    question: str
    reason: str = "unsure"  # not_found | ambiguous | unsure
    kind: str = "any"  # field | button | window | any
    candidates: list[dict[str, Any]] = field(default_factory=list)  # {id, label, kind, value?, rect?}
    program: str | None = None
    screenshot: dict[str, Any] | None = None  # {mime, b64, origin, scale}


@dataclass
class PickResponse:
    status: str  # PICK_STATUS 중 하나
    candidate_id: str | None = None
    point: tuple[int, int] | None = None  # 화면 좌표(실제 화면/캡처에서 찍은 경우)
    text: str = ""  # 글로 설명한 경우
    name: str = ""  # 이름 없던 칸에 사용자가 붙인 이름
    remember: bool = False  # 화면 지도·규칙 사전에 저장 제안(P5)


class Rejection(str):
    """거절 답: 글(이유, 비어 있을 수 있음)에 사용자가 고른 다음 행동(kind)을 함께 둔다.
    "fix" 고쳐서 다시 / "skip" 이 동작만 건너뛰기 / "stop" 작업 중단 / "" 선택 없음(중지·시간 초과 등)."""

    kind: str

    def __new__(cls, text: str = "", kind: str = ""):
        o = super().__new__(cls, text)
        o.kind = kind
        return o


class UserIO(Protocol):
    """사용자와 주고받기. 콘솔·GUI가 구현한다. 모두 블로킹 호출(별도 스레드에서 불림)."""

    def event(self, ev: Event) -> None: ...

    def ask(self, question: str, options: list[str]) -> str:
        """질문 카드. options가 있으면 그중 하나(또는 사용자가 직접 쓴 답)를 돌려준다."""
        ...

    def approve(self, title: str, lines: list[str], reject: str = "action") -> tuple[bool, str]:
        """승인 카드. (승인 여부, 사용자 의견). 화면 쪽 구현은 키워드 changes(코드 요약, F13)를 더 받을 수 있다
        (실행층은 받는 구현에만 넘긴다: `toolexec.ToolExecutor._approve`)."""
        ...

    def pick(self, req: PickRequest) -> PickResponse:
        """지정 카드. 사용자가 후보·화면에서 칸을 골라 준다."""
        ...

    def save_file(self, src: "Path", suggested_name: str) -> str | None:
        """(선택) AI가 만든 파일을 사용자가 확인하고 저장 위치를 골라 저장한다. 저장한 경로, 취소면 None. 구현하지 않아도 된다."""
        ...


class Runner(Protocol):
    """대화 진행자. 바꿀 수 있는 단위 ① (기본: Claude CLI/Agent SDK)."""

    async def start(self) -> None: ...

    async def send(self, text: str, images=None, precise: bool = False) -> Usage:
        """사용자 요청 하나를 처리한다(도구 호출 여러 번 포함). 진행 상황은 UserIO.event로 알린다. precise면 이 요청만 정밀 모델로."""
        ...

    async def interrupt(self) -> None: ...

    async def close(self) -> None: ...

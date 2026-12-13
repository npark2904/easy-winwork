"""ModelBackend: Claude API(Messages). `AgentLoop`가 부른다. 키는 keyring → ANTHROPIC_API_KEY 순.

공식 SDK 대신 표준 라이브러리 HTTP로 부른다(새 패키지 설치 없이). 규칙(Claude 5.5 계열 기준):
- thinking은 보내지 않는다(기본 적응형). 생각 깊이는 output_config.effort. 생각 블록은 다음 호출에 그대로 돌려보낸다(state).
- 캐시: 최상위 cache_control(자동 캐시). 도구 정의·시스템 글은 바뀌지 않게 둔다.
- 도구 선택은 auto만 쓴다(강제 선택은 400).
"""
from __future__ import annotations

from ...common.secrets import get_key
from ..loop import Message, StepResult, ToolCall
from ..types import ToolSpec, Usage
from .http import ApiError, post_json

URL = "https://api.anthropic.com/v1/messages"
VERSION = "2023-06-01"
MAX_TOKENS = 16000


class ClaudeApiBackend:
    def __init__(self, model: str = "claude-haiku-5-5", effort: str = "high", url: str = URL, key: str | None = None):
        self.model, self.effort, self.url, self._key = model, effort, url, key

    def check(self) -> None:
        if not (self._key or get_key("anthropic")):
            raise ApiError("Claude API 키가 없습니다. 설정 → AI 연결에서 키를 저장하세요.")

    def step(self, system: str, history: list[Message], tools: list[ToolSpec]) -> StepResult:
        key = self._key or get_key("anthropic")
        if not key:
            raise ApiError("Claude API 키가 없습니다. 설정 → AI 연결에서 키를 저장하세요.")
        body = {
            "model": self.model, "max_tokens": MAX_TOKENS, "system": system,
            "tools": [{"name": t.name, "description": t.description, "input_schema": t.input_schema} for t in tools],
            "messages": to_messages(history),
            "output_config": {"effort": self.effort},
            "cache_control": {"type": "ephemeral"},
        }
        d = post_json(self.url, {"x-api-key": key, "anthropic-version": VERSION}, body)
        return parse_response(d)


def _img(mime: str, b64: str) -> dict:
    return {"type": "image", "source": {"type": "base64", "media_type": mime, "data": b64}}


def to_messages(history: list[Message]) -> list[dict]:
    out: list[dict] = []

    def add(role: str, blocks: list[dict]) -> None:
        if out and out[-1]["role"] == role:  # 같은 역할이 이어지면 합친다(중지 뒤 등)
            out[-1]["content"].extend(blocks)
        else:
            out.append({"role": role, "content": list(blocks)})

    for m in history:
        if m.role == "user":
            add("user", [{"type": "text", "text": m.text}] + [_img(a, b) for a, b in m.images])
        elif m.role == "assistant":
            if m.state:
                add("assistant", list(m.state))  # 생각 블록 포함 원본 그대로
            else:
                blocks = ([{"type": "text", "text": m.text}] if m.text.strip() else [])
                blocks += [{"type": "tool_use", "id": c.id, "name": c.name, "input": c.args} for c in m.calls]
                add("assistant", blocks or [{"type": "text", "text": "(내용 없음)"}])
        else:  # tool
            blocks = []
            for c, o in m.results:
                content = [{"type": "text", "text": o.text or "(빈 결과)"}] + [_img(a, b) for a, b in o.images]
                blocks.append({"type": "tool_result", "tool_use_id": c.id, "content": content, "is_error": o.is_error})
            add("user", blocks)
    return out


def parse_response(d: dict) -> StepResult:
    content = d.get("content") or []
    text = "".join(b.get("text", "") for b in content if b.get("type") == "text")
    calls = [ToolCall(b["id"], b["name"], b.get("input") or {}) for b in content if b.get("type") == "tool_use"]
    u = d.get("usage") or {}
    usage = Usage(int(u.get("input_tokens") or 0), int(u.get("cache_read_input_tokens") or 0),
                  int(u.get("cache_creation_input_tokens") or 0), int(u.get("output_tokens") or 0))
    sr = d.get("stop_reason") or "end_turn"
    stop, note = "end", ""
    if calls:
        stop = "tool_use"
    elif sr == "refusal":
        stop, note = "blocked", "AI가 이 요청을 처리하지 않았습니다(안전 규칙). 요청을 바꿔서 다시 해 보세요."
    elif sr == "max_tokens":
        stop, note = "max_tokens", "AI의 답이 길이 제한에서 잘렸습니다. 요청을 나눠서 다시 해 보세요."
    return StepResult(text, calls, usage, state=content, stop=stop, note=note)

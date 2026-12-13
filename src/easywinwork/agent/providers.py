"""AI 회사·방식 목록. 설정의 `provider`가 고르고, 세션이 `make_runner`로 Runner를 만든다.

| id | 방식 | 인증 |
|---|---|---|
| claude_cli | Claude CLI(Agent SDK). 루프는 CLI가 돌린다 | Claude 구독 로그인(브라우저) |
| claude_api | Claude API. 우리 루프(`AgentLoop`) | API 키(keyring) |
| gemini_api | Gemini API. 우리 루프(`AgentLoop`) | API 키(keyring) |

AI 회사 SDK는 이 파일에서 import하지 않는다(필요할 때 backends 안의 함수만 불러 쓴다).
새 회사를 더하려면: ModelBackend 구현(backends/) + 여기에 한 줄 + (키 방식이면) common/secrets.KEYS에 한 줄.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from ..common import secrets


@dataclass(frozen=True)
class Provider:
    id: str
    label: str
    kind: str  # cli | api
    models: tuple[str, ...]
    key_company: str = ""  # API 키 방식이면 secrets.KEYS의 키
    uses_effort: bool = False  # 생각 깊이(effort) 설정을 쓰는가
    note: str = ""  # 설정 화면 안내
    key_help: str = field(default="", compare=False)  # 키 발급 안내 주소


PROVIDERS: dict[str, Provider] = {p.id: p for p in [
    Provider("claude_cli", "Claude (구독 로그인)", "cli", ("claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"),
             uses_effort=True, note="Claude 구독 계정으로 로그인합니다(브라우저가 열립니다). 구독 한도 안에서 쓰므로 따로 청구되지 않습니다."),
    Provider("claude_api", "Claude (API 키)", "api", ("claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"), "anthropic", True,
             "Anthropic API 키로 쓴 만큼 청구됩니다. 키는 이 PC의 Windows 자격 증명 관리자에만 저장됩니다.",
             "https://platform.claude.com"),
    Provider("gemini_api", "Gemini (API 키)", "api", ("gemini-3-flash-preview",), "gemini", False,
             "Google AI Studio에서 받은 API 키를 씁니다. 무료 등급은 입력이 Google의 제품 개선에 쓰일 수 있으니 업무 화면을 보내기 전에 약관과 사내 규정을 확인하세요.",
             "https://aistudio.google.com"),
]}
DEFAULT = "claude_cli"


def get(pid: str) -> Provider:
    return PROVIDERS.get(pid) or PROVIDERS[DEFAULT]


def default_model(pid: str) -> str:
    return get(pid).models[0]


def make_runner(pid: str, execu, model: str, effort: str, stream: bool = True):
    """설정에 맞는 Runner. 키가 없으면 start()에서 알기 쉬운 오류를 낸다."""
    p = get(pid)
    if p.id == "claude_cli":
        from .backends.claude_cli import ClaudeCliRunner

        return ClaudeCliRunner(execu, model, effort, stream=stream)
    from .loop import AgentLoop

    if p.id == "claude_api":
        from .backends.claude_api import ClaudeApiBackend

        return AgentLoop(execu, ClaudeApiBackend(model, effort), stream=stream)
    if p.id == "gemini_api":
        from .backends.gemini import GeminiBackend

        return AgentLoop(execu, GeminiBackend(model), stream=stream)
    raise ValueError("알 수 없는 AI 방식: %s" % pid)


def auth_status(pid: str) -> dict:
    """{"logged_in": bool, "method": str, "plan": str, "error": str}. API 키 방식은 키가 저장돼 있는지만 본다(값은 읽어 보여 주지 않는다)."""
    p = get(pid)
    if p.kind == "cli":
        from .backends.claude_cli import auth_status as cli_status

        return cli_status()
    ok = secrets.has_key(p.key_company)
    return {"logged_in": ok, "method": "api_key", "plan": "", "error": "" if ok else "API 키가 없습니다"}

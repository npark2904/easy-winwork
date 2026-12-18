"""AI 제공사(설정 ai_provider)별 차이를 한곳에: 화면에 보일 이름·모델 목록, 로그인 확인, Runner 만들기.

새 제공사는 Runner 파일을 만들고 여기에 더한다. AI 회사 SDK를 쓰는 Runner는 필요할 때만 import한다.
"""
from __future__ import annotations

INFO = {
    "claude_cli": {
        "name": "Claude",
        "login_hint": "Claude 구독 계정으로 로그인합니다(브라우저가 열립니다). API 키 방식은 나중에 필요할 때 설정합니다.",
        "models": ["claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"],
        "precise_models": ["claude-sonnet-5-5", "claude-opus-5-5", "claude-haiku-5-5"],
        "model_key": "model", "precise_key": "model_precise",
        "has_effort": True, "auto_escalate": True,
        "precise_cost": "사용량이 훨씬 많이 듭니다(단가 약 20배).",
        "usage_note": "금액은 AI 회사 API 요금표로 환산한 추정값입니다. Claude 구독(Pro/Max)으로 로그인해 쓰는 중이라면 실제 청구 금액이 아니라 "
                      "'API로 썼다면 이만큼'이라는 참고용 숫자이고, 실제로는 구독 한도 안에서 사용됩니다. 숫자만 저장하며 대화 내용은 담지 않습니다.",
    },
    "antigravity_cli": {
        "name": "Gemini",
        "login_hint": "Google 구독 계정으로 로그인합니다(Antigravity CLI, 브라우저가 열립니다). 한 계정을 여러 사람이 함께 쓸 수 없습니다.",
        "models": ["gemini-4-hydrogen-%s" % e for e in ("low", "medium", "high", "xhigh")]
                  + ["gemini-4-neon-%s" % e for e in ("low", "medium", "high", "xhigh")],
        "precise_models": ["gemini-4-neon-high", "gemini-4-neon-xhigh", "gemini-4-carbon-high", "gemini-4-hydrogen-xhigh"],
        "model_key": "agy_model", "precise_key": "agy_model_precise",
        "has_effort": False,  # 생각 깊이는 모델 이름에 들어 있다
        "auto_escalate": False,  # 요청 도중에는 모델을 바꿀 수 없어 '정밀' 단추만 지원한다
        "precise_cost": "사용량이 더 많이 듭니다.",
        "usage_note": "Gemini는 요금표가 없어 금액을 계산하지 않고 토큰 수만 셉니다(비용 알 수 없음). "
                      "숫자만 저장하며 대화 내용은 담지 않습니다.",
    },
}


def info(provider: str) -> dict:
    return INFO.get(provider) or INFO["claude_cli"]


def current_models(settings) -> tuple[str, str]:
    """(기본 모델, 정밀 모델): 고른 제공사의 설정 값."""
    i = info(settings.ai_provider)
    return getattr(settings, i["model_key"]), getattr(settings, i["precise_key"])


def quota(provider: str) -> list[dict] | None:
    """남은 한도를 바로 물어볼 수 있는 제공사만 목록을 돌려준다. 그 밖(Claude)은 None: 요청 중에 받은 알림을 쓴다."""
    if provider != "antigravity_cli":
        return None
    from . import antigravity_cli

    return antigravity_cli.quota()


def auth_status(provider: str) -> dict:
    if provider == "antigravity_cli":
        from . import antigravity_cli as m
    else:
        from . import claude_cli as m
    return m.auth_status()


def start_login(provider: str):
    if provider == "antigravity_cli":
        from . import antigravity_cli as m
    else:
        from . import claude_cli as m
    return m.start_login()


def make_runner(execu, settings, stream: bool, resume: str = ""):
    """resume: 이어받을 CLI 대화 번호(같은 제공사에서 저장한 것만). 빈 글자면 새 대화."""
    model, precise = current_models(settings)
    if settings.ai_provider == "antigravity_cli":
        from .antigravity_cli import AntigravityCliRunner

        return AntigravityCliRunner(execu, model, stream=stream, precise_model=precise, resume=resume,
                                    retention_days=getattr(settings, "retention_days", 30),
                                    side=bool(getattr(settings, "side_agents", False)))
    from .claude_cli import ClaudeCliRunner

    # 곁일 에이전트(G16): 두 연결 모두 설정 side_agents를 따른다(Antigravity는 2026-12-19 확인 실험 뒤)
    return ClaudeCliRunner(execu, model, settings.effort, stream=stream, precise_model=precise, resume=resume,
                           side=bool(getattr(settings, "side_agents", False)))


def purge_sessions(days: float) -> None:
    """두 CLI가 저장한 대화 중 보관 기간이 지난 것을 지운다(앱 시작 때). CLI가 없거나 폴더가 없으면 아무것도 안 한다."""
    from . import claude_cli

    claude_cli.purge_sessions(days)
    from . import antigravity_cli

    base = antigravity_cli.home_dir()
    for home in [base] + [base.with_name("%s-%d" % (base.name, i)) for i in range(2, 9)]:
        if home.is_dir():
            antigravity_cli.purge_history(home, days)


def forget_session(ref: dict | None) -> None:
    """앱에서 지운 대화의 CLI 쪽 기록도 지운다. ref = {"provider", "id"}."""
    if not ref or not ref.get("id"):
        return
    if ref.get("provider") == "antigravity_cli":
        from . import antigravity_cli

        base = antigravity_cli.home_dir()
        for home in [base] + [base.with_name("%s-%d" % (base.name, i)) for i in range(2, 9)]:
            if home.is_dir():
                antigravity_cli.forget_conversation(home, str(ref["id"]))
        return
    from . import claude_cli

    claude_cli.forget_session(str(ref["id"]))

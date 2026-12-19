"""모델 승격 신호 세기(코드가 확실히 정할 수 있는 것만). 명세: doc/specs/agent.md 모델 계층화.

"이 요청이 어려운가"를 미리 맞히지 않는다. 요청 하나를 처리하는 동안 도구 결과에서 아래 신호를 세고, 기준을 넘으면
사용자에게 '정밀 모델로 이어갈까요?'를 묻는다(설정 auto_escalate면 묻지 않고 전환).
- 입력 뒤 재검증 불일치(verify_failed·verified=false) 2회
- 같은 도구가 같은 오류 코드로 3회 실패
- 도구 호출 40회를 넘도록 계획 제안(propose_plan·propose_batch)이 없음(계획 도구를 쓸 수 있는 화면 지도 창이 있을 때만)
요청이 끝나면 기본 모델로 돌아간다. AI 회사 SDK를 쓰지 않는다(전환 자체는 agent/backends/ 안).
"""
from __future__ import annotations

from dataclasses import dataclass

# 승인 절차·사용자 중지와 '검색 결과 없음'(없는 값을 물어본 것일 뿐, 모델을 바꿔도 같다)은 어려움 신호가 아니다.
# 사용자가 PC를 쓰거나 창을 옮겨서 미뤄진 것(user_busy 등)도 마찬가지다.
NOT_FAILURES = {"needs_approval", "dialog_unknown", "user_declined", "stopped", "read_only_window", "no_result",
                "user_busy", "user_interrupted", "needs_foreground", "covered", "window_moved",
                "page_dialog", "popup_open", "step_needs_approval"}  # 창이 떠서 멈춘 것은 프로그램이 한 일이지 AI의 실패가 아니다
# step_needs_approval: 동작 목록(G9)이 승인이 따로 필요한 단계에서 멈춘 것(그 단계를 낱개로 부르면 된다)
PLAN_TOOLS = {"propose_plan", "propose_batch"}
NO_COUNT = {"ask_user", "request_window", "find_rules", "save_rule"}  # 사용자와 대화하는 도구는 호출 수에 넣지 않는다


@dataclass
class Thresholds:
    verify_fail: int = 2
    same_error: int = 3
    tool_calls: int = 40


def model_label(model: str) -> str:
    """claude-haiku-5-5 → Haiku 5.5, gemini-4-neon-high → Gemini 4 Neon (High) (화면 표시용). 모르는 이름은 그대로."""
    parts = (model or "").split("-")
    if len(parts) == 3 and parts[0] == "gemini":  # gemini-helium-high → Gemini Helium (High)
        return "Gemini %s (%s)" % (parts[1].capitalize(), "XHigh" if parts[2] == "xhigh" else parts[2].capitalize())
    if len(parts) == 4 and parts[0] == "gemini":
        return "Gemini %s %s (%s)" % (parts[1], parts[2].capitalize(), "XHigh" if parts[3] == "xhigh" else parts[3].capitalize())
    if len(parts) >= 3 and parts[0] == "claude":
        return "%s %s" % (parts[1].capitalize(), ".".join(p for p in parts[2:] if p.isdigit())) if any(p.isdigit() for p in parts[2:]) else parts[1].capitalize()
    return model or "?"


def verify_failures(res: dict) -> int:
    """도구 결과 한 건에서 재검증 불일치가 몇 번 있었는가."""
    n = 0
    err = res.get("error") if isinstance(res.get("error"), dict) else {}
    if err.get("code") == "verify_failed":
        n += 1
    if res.get("verified") is False:
        n += 1
    for it in res.get("failed") or []:
        if isinstance(it, dict) and (it.get("error") or {}).get("code") == "verify_failed":
            n += 1
    return n


class EscalationMonitor:
    def __init__(self, th: Thresholds | None = None):
        self.th = th or Thresholds()
        self.begin(False)

    def begin(self, precise: bool) -> None:
        """새 요청 시작. 이미 정밀 모델로 시작했으면 더 올릴 곳이 없어 신호를 세지 않는다."""
        self.done = bool(precise)  # True면 신호를 더 내지 않는다(이미 정밀, 또는 이번 요청에서 한 번 물었음)
        self.verify = 0
        self.errors: dict[tuple[str, str], int] = {}
        self.calls = 0
        self.planned = False

    def decided(self) -> None:
        """사용자가 답했거나(전환·그대로) 자동 전환했다. 같은 요청에서 다시 묻지 않는다."""
        self.done = True

    def observe(self, name: str, res: dict, plan_available: bool = True) -> str | None:
        """도구 결과 하나를 본다. 기준을 처음 넘으면 이유 글을, 아니면 None."""
        if self.done or name in NO_COUNT:
            return None
        code = (res.get("error") or {}).get("code", "") if isinstance(res.get("error"), dict) else ""
        if name in PLAN_TOOLS and not code:
            self.planned = True
        if code in NOT_FAILURES:
            return None
        self.calls += 1
        self.verify += verify_failures(res)
        if code:
            k = (name, code)
            self.errors[k] = self.errors.get(k, 0) + 1
        if self.verify >= self.th.verify_fail:
            return "입력한 값이 다시 읽은 값과 맞지 않는 일이 %d번 있었습니다" % self.verify
        for (tool, c), n in self.errors.items():
            if n >= self.th.same_error:
                return "'%s'이(가) 같은 오류(%s)로 %d번 실패했습니다" % (tool, c, n)
        if plan_available and self.calls > self.th.tool_calls and not self.planned:
            return "계획 없이 도구를 %d번 넘게 불렀는데 아직 끝나지 않았습니다" % self.th.tool_calls
        return None

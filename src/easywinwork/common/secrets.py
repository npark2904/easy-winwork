"""API 키 보관. 조회 순서: keyring(Windows 자격 증명 관리자) → 환경변수.

AI 회사마다 키 이름이 다르다(`anthropic`, `gemini`). 키는 파일·로그·화면·대화에 남기지 않는다.
화면에는 '저장됨/없음'만 보여 준다.
"""
from __future__ import annotations

import getpass
import os

SERVICE = "EasyWinWork"
# 회사 → (keyring 사용자 이름, 환경변수 이름 목록)
KEYS = {
    "anthropic": ("anthropic_api_key", ("ANTHROPIC_API_KEY",)),
    "gemini": ("gemini_api_key", ("GEMINI_API_KEY", "GOOGLE_API_KEY")),
}
USERNAME = KEYS["anthropic"][0]  # 옛 이름(호환)


def get_key(company: str) -> str | None:
    user, envs = KEYS[company]
    try:
        import keyring

        k = keyring.get_password(SERVICE, user)
        if k:
            return k
    except Exception:  # noqa: BLE001
        pass
    for e in envs:
        if os.environ.get(e):
            return os.environ[e]
    return None


def has_key(company: str) -> bool:
    return bool(get_key(company))


def set_key(company: str, key: str) -> None:
    import keyring

    keyring.set_password(SERVICE, KEYS[company][0], key.strip())


def delete_key(company: str) -> None:
    try:
        import keyring

        keyring.delete_password(SERVICE, KEYS[company][0])
    except Exception:  # noqa: BLE001 - 없으면 그대로 둔다
        pass


def get_api_key() -> str | None:
    """Claude API 키(옛 이름)."""
    return get_key("anthropic")


GUIDES = {
    "anthropic": """Claude API 키 저장
  발급: https://platform.claude.com 로그인 → Settings → API keys → Create Key
        (claude.ai 구독과는 별도. Billing에서 크레딧 충전과 지출 한도 설정 필요)""",
    "gemini": """Gemini API 키 저장
  발급: https://aistudio.google.com 로그인 → Get API key → Create API key
        (무료 등급이 있지만 무료 등급의 입력은 Google의 제품 개선에 쓰일 수 있습니다. 업무 화면을 보내기 전에 약관과 사내 규정을 확인하세요)""",
}
TAIL = """  키는 이 PC의 Windows 자격 증명 관리자에만 저장되고, 파일·로그에는 남지 않습니다.
  키를 채팅·메일·메모에 붙여넣지 마세요.
"""


def set_key_interactive(company: str = "anthropic") -> int:
    print(GUIDES[company] + "\n" + TAIL)
    if get_key(company):
        print("이미 저장된 키가 있습니다. 새 키를 넣으면 바뀝니다(그대로 두려면 Enter만).")
    key = getpass.getpass("API 키를 붙여넣고 Enter (화면에 표시되지 않음): ").strip()
    if not key:
        print("입력이 없어 취소했습니다.")
        return 1
    set_key(company, key)
    print("저장했습니다(Windows 자격 증명 관리자). 키 끝 4자리: ****" + key[-4:])
    return 0

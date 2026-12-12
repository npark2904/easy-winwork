"""API 키 보관. 조회 순서: keyring(Windows 자격 증명 관리자) → ANTHROPIC_API_KEY → (SDK 기본: ant 프로필).

키는 파일·로그·화면에 남기지 않는다.
"""
from __future__ import annotations

import getpass
import os

SERVICE = "EasyWinWork"
USERNAME = "anthropic_api_key"


def get_api_key() -> str | None:
    try:
        import keyring

        k = keyring.get_password(SERVICE, USERNAME)
        if k:
            return k
    except Exception:
        pass
    return os.environ.get("ANTHROPIC_API_KEY") or None


GUIDE = """Claude API 키 저장
  발급: https://platform.claude.com 로그인 → Settings → API keys → Create Key
        (claude.ai 구독과는 별도. Billing에서 크레딧 충전과 지출 한도 설정 필요)
  키는 이 PC의 Windows 자격 증명 관리자에만 저장되고, 파일·로그에는 남지 않습니다.
  키를 채팅·메일·메모에 붙여넣지 마세요.
"""


def set_key_interactive() -> int:
    print(GUIDE)
    if get_api_key():
        print("이미 저장된 키가 있습니다. 새 키를 넣으면 바뀝니다(그대로 두려면 Enter만).")
    key = getpass.getpass("Claude API 키를 붙여넣고 Enter (화면에 표시되지 않음): ").strip()
    if not key:
        print("입력이 없어 취소했습니다.")
        return 1
    import keyring

    keyring.set_password(SERVICE, USERNAME, key)
    print("저장했습니다(Windows 자격 증명 관리자). 키 끝 4자리: ****" + key[-4:])
    return 0

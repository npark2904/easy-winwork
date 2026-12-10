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


def set_key_interactive() -> int:
    key = getpass.getpass("Claude API 키를 붙여넣고 Enter (화면에 표시되지 않음): ").strip()
    if not key:
        print("입력이 없어 취소했습니다.")
        return 1
    import keyring

    keyring.set_password(SERVICE, USERNAME, key)
    print("저장했습니다(Windows 자격 증명 관리자). 키 끝 4자리: ****" + key[-4:])
    return 0

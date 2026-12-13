"""제공사 이름(설정 ai_provider) → CLI 설치 부품, 그리고 지금 쓸 CLI가 어디 있는지 찾기(N7).

새 CLI 제공사는 `<제공사>_install.py`를 만들고 여기 표에 한 줄 더한다.
"""
from __future__ import annotations

from pathlib import Path

from .antigravity_install import AntigravityInstaller
from .claude_install import ClaudeInstaller
from .install import ProviderInstaller, find_on_path, install_dir, installed_exe

INSTALLERS = {"claude_cli": ClaudeInstaller, "antigravity_cli": AntigravityInstaller}
SIZE_HINT = {"claude_cli": "약 300MB", "antigravity_cli": "약 290MB"}  # 2026-12-13 실측: 293MB, 286MB


def installer_for(provider: str) -> ProviderInstaller:
    return INSTALLERS.get(provider, ClaudeInstaller)()


def locate(provider: str) -> tuple[str | None, str]:
    """(경로, 출처). 출처: "bundled"(zip에 포함) | "app"(앱이 설치) | "system"(PATH·공식 설치 위치) | ""(없음)."""
    inst = installer_for(provider)
    if inst.provider == "claude_cli":
        from .claude_cli import cli_exe  # 번들 → 앱 → PATH → 공식 위치(SDK에 넘기는 것과 같은 규칙)

        p = cli_exe()
    else:
        e = installed_exe(inst) or find_on_path(inst.exe_name) or next(
            (o for o in inst.official_paths() if o.is_file()), None)
        p = str(e) if e else None
    if not p:
        return None, ""
    if Path(p).parent == install_dir(inst.provider):
        return p, "app"
    return p, ("bundled" if "_bundled" in Path(p).parts else "system")

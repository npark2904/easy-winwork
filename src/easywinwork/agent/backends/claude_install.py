"""Claude CLI 설치 정보(N7). 주소·매니페스트 형식은 공식 install.cmd(2026-12-13)를 읽어 맞춘 것이다.

- 버전은 **우리가 시험한 짝**으로 고정한다: 설치된 claude_agent_sdk에 번들된 CLI 버전(`_cli_version`).
  최신(`/latest`)을 받으면 SDK와 통신 형식이 어긋날 수 있다.
- 매니페스트: `<BASE>/<버전>/manifest.json` → platforms.<플랫폼>.{checksum(SHA-256), size}
- 실행 파일: `<BASE>/<버전>/<플랫폼>/claude.exe`
"""
from __future__ import annotations

import os
from pathlib import Path

from .install import MANIFEST, VERSION_RE, InstallError, Release, get_json, get_text

BASE = "https://downloads.claude.ai/claude-code-releases"
HOSTS = ("downloads.claude.ai",)


def tested_version() -> str:
    from claude_agent_sdk._cli_version import __cli_version__

    return str(__cli_version__)


def platform() -> str:
    arch = (os.environ.get("PROCESSOR_ARCHITEW6432") or os.environ.get("PROCESSOR_ARCHITECTURE") or "").upper()
    return "win32-arm64" if arch == "ARM64" else "win32-x64"


class ClaudeInstaller:
    provider = "claude_cli"
    exe_name = "claude.exe"

    def __init__(self, base: str = BASE, version: str | None = None, hosts: tuple[str, ...] = HOSTS):
        self.base = base.rstrip("/")
        self.version = version
        self.hosts = hosts

    def latest(self) -> str:
        """참고용(화면에 '새 버전 있음' 정도). 설치는 tested_version()으로 한다."""
        v = get_text(f"{self.base}/latest", limit=64).strip()
        if not VERSION_RE.match(v):
            raise InstallError(MANIFEST, "latest 형식")
        return v

    def release(self) -> Release:
        ver = self.version or tested_version()
        if not VERSION_RE.match(ver):
            raise InstallError(MANIFEST, f"버전 형식: {ver!r}")
        m = get_json(f"{self.base}/{ver}/manifest.json")
        plat = platform()
        try:
            p = m["platforms"][plat]
            digest, size = str(p["checksum"]), int(p["size"])
        except (KeyError, TypeError, ValueError) as e:
            raise InstallError(MANIFEST, f"platforms.{plat}") from e
        if str(m.get("version", ver)) != ver:
            raise InstallError(MANIFEST, "매니페스트 버전이 요청과 다름")
        return Release(ver, f"{self.base}/{ver}/{plat}/claude.exe", "sha256", digest, size)

    def official_paths(self) -> list[Path]:
        return [Path.home() / ".local" / "bin" / "claude.exe"]

"""Antigravity CLI(`agy`) 설치 정보(N7). 주소·매니페스트 형식은 공식 install.cmd(2026-12-13)를 읽어 맞춘 것이다.

- 매니페스트: `<BASE>/manifests/<플랫폼>.json` → {version, url, sha512}. 최신 하나뿐이라 버전을 고정할 수 없다
  (설치 후 --version을 기록한다).
- 실행 파일 주소(`url`)는 storage.googleapis.com이어야 한다. 다른 곳이면 받지 않는다.
- N6(Antigravity 연결)이 실험을 통과하기 전에는 설치만 가능하고 대화에는 쓰지 않는다.
"""
from __future__ import annotations

import os
from pathlib import Path

from .install import MANIFEST, VERSION_RE, InstallError, Release, get_json

BASE = "https://antigravity-cli-auto-updater-974169037036.us-central1.run.app"
HOSTS = ("storage.googleapis.com",)


def platform() -> str:
    arch = (os.environ.get("PROCESSOR_ARCHITEW6432") or os.environ.get("PROCESSOR_ARCHITECTURE") or "").upper()
    return "windows_arm64" if arch == "ARM64" else "windows_amd64"


class AntigravityInstaller:
    provider = "antigravity_cli"
    exe_name = "agy.exe"

    def __init__(self, base: str = BASE, hosts: tuple[str, ...] = HOSTS):
        self.base = base.rstrip("/")
        self.hosts = hosts

    def release(self) -> Release:
        m = get_json(f"{self.base}/manifests/{platform()}.json")
        try:
            ver, url, digest = str(m["version"]), str(m["url"]), str(m["sha512"])
        except KeyError as e:
            raise InstallError(MANIFEST, f"항목 없음: {e}") from e
        if not VERSION_RE.match(ver):
            raise InstallError(MANIFEST, f"버전 형식: {ver!r}")
        return Release(ver, url, "sha512", digest, None)

    def official_paths(self) -> list[Path]:
        la = os.environ.get("LOCALAPPDATA")
        return [Path(la) / "agy" / "bin" / "agy.exe"] if la else []

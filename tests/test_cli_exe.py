"""Claude CLI 위치 찾기(cli_exe): 번들 → PATH의 claude.exe → ~/.local/bin/claude.exe 순서, .cmd는 거부."""
from __future__ import annotations

from pathlib import Path

import claude_agent_sdk

from easywinwork.agent.backends import claude_cli as C


def _no_bundle(monkeypatch, tmp_path):
    fake_sdk = tmp_path / "sdk" / "claude_agent_sdk"
    fake_sdk.mkdir(parents=True)
    monkeypatch.setattr(claude_agent_sdk, "__file__", str(fake_sdk / "__init__.py"))


def test_bundled_cli_wins(monkeypatch, tmp_path):
    _no_bundle(monkeypatch, tmp_path)
    b = tmp_path / "sdk" / "claude_agent_sdk" / "_bundled"
    b.mkdir()
    (b / "claude.exe").write_bytes(b"x")
    assert C.cli_exe() == str(b / "claude.exe")


def test_path_then_official_install_dir_and_cmd_is_ignored(monkeypatch, tmp_path):
    _no_bundle(monkeypatch, tmp_path)
    home = tmp_path / "home"
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    bindir = tmp_path / "bin"
    bindir.mkdir()
    monkeypatch.setenv("PATH", str(bindir))
    assert C.cli_exe() is None
    (bindir / "claude.cmd").write_text("@echo off")  # npm 껍데기는 쓰지 않는다
    assert C.cli_exe() is None
    official = home / ".local" / "bin"
    official.mkdir(parents=True)
    (official / "claude.exe").write_bytes(b"x")
    assert C.cli_exe() == str(official / "claude.exe")
    (bindir / "claude.exe").write_bytes(b"x")  # PATH가 공식 위치보다 먼저
    assert C.cli_exe() == str(bindir / "claude.exe")

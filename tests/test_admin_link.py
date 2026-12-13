"""관리자 워커의 연결 방향: 앱이 파이프를 만들고 워커가 접속한다(UAC 없이, _runas만 일반 실행으로 바꿔 시험).

관리자 프로세스가 만든 파이프는 일반 권한 앱이 열 수 없어(WinError 5) 방향을 뒤집었다. 실제 UAC 흐름은 사람이 확인한다.
"""
from __future__ import annotations

import subprocess

import pytest

from easywinwork.automation import client as cl


def _as_normal(monkeypatch, started: list):
    def fake_runas(exe, params, cwd):
        p = subprocess.Popen('"%s" %s' % (exe, params), cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        started.append(p)
        return 0

    monkeypatch.setattr(cl, "_runas", fake_runas)


def test_admin_worker_connects_back_to_app(monkeypatch):
    started: list = []
    _as_normal(monkeypatch, started)
    c = cl.launch_worker("admin", "generic", hotkey=False)
    try:
        assert c.request("ping")
        assert c.control("ping")  # 두 번째(제어) 연결
    finally:
        c.close()
    assert started[0].wait(15) == 0  # 주 연결이 닫히면 워커도 끝난다


def test_admin_worker_ends_when_app_disconnects(monkeypatch):
    started: list = []
    _as_normal(monkeypatch, started)
    c = cl.launch_worker("admin", "generic", hotkey=False)
    c.close(shutdown=False)  # 앱이 인사 없이 끊긴 경우
    assert started[0].wait(15) == 0


def test_admin_worker_that_never_connects_times_out(monkeypatch):
    monkeypatch.setattr(cl, "_runas", lambda *a: 0)
    with pytest.raises(RuntimeError, match="접속이 오지 않았습니다"):
        cl.launch_worker("admin", "generic", hotkey=False, timeout=1.0)

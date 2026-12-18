"""테스트 공통: MockApp 실행 픽스처.

환경변수 EWW_MOCK_PYTHON으로 MockApp을 실행할 Python을 고를 수 있다(예: 32bit Python 경로).
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from easywinwork.automation import win32 as w  # noqa: E402

DUMP_MSG = "EasyWinWork.MockApp.DumpState"


class MockApp:
    def __init__(self, tmp: Path, screen="il_general", extra=(), python=None):
        self.db = tmp / "mock.sqlite"
        self.state = tmp / "state.json"
        self.tag = "T" + uuid.uuid4().hex[:6]
        py = python or os.environ.get("EWW_MOCK_PYTHON") or sys.executable
        cmd = [py, "-m", "mockapp", "--screen", screen, "--db", str(self.db), "--state-file", str(self.state),
               "--title-suffix", self.tag, *extra]
        self.err = open(tmp / "mock_err.txt", "w", encoding="utf-8")
        self.proc = subprocess.Popen(cmd, cwd=str(ROOT), stderr=self.err)
        self.frame = 0
        deadline = time.time() + 20
        while time.time() < deadline and not self.frame:
            # venv의 python.exe는 실제 Python을 자식 프로세스로 띄우므로 창 제목의 태그로 찾는다
            for h in w.top_windows():
                if w.class_name(h) == "ThunderRT6MDIForm" and self.tag in w.caption(h):
                    self.frame = h
                    self.pid = w.pid_of(h)
            time.sleep(0.1)
        if not self.frame:
            self.close()
            raise RuntimeError("MockApp 창을 찾지 못함: " + (tmp / "mock_err.txt").read_text(encoding="utf-8"))
        self.msg = w.RegisterWindowMessageW(DUMP_MSG)
        # 본 창은 화면(--screen)을 다 만들기 전에 보인다(mockapp/app.py: 창 보이기 → 화면 열기 → 최소화 → 메시지 루프).
        # 다른 프로세스가 보낸 메시지는 루프에 들어간 뒤에야 처리되므로, 빈 메시지 하나로 "다 만들었다"를 기다린다.
        # 고정 대기(0.3초)만 두었을 때는 느린 때에 칸·표가 덜 만들어지거나 --show minimized가 아직 최소화 전이었다.
        try:
            w.send(self.frame, w.WM_NULL, 0, 0, 15000)
        except Exception:  # noqa: BLE001 - 응답이 없으면 아래 고정 대기로
            pass
        time.sleep(0.3)

    def dump(self) -> dict:
        w.send(self.frame, self.msg, 0, 0, 5000)
        return json.loads(self.state.read_text(encoding="utf-8"))

    def form(self, title=None) -> int:
        for h in w.children(self.frame):
            if w.class_name(h) == "ThunderRT6FormDC" and (title is None or w.caption(h) == title):
                return h
        return 0

    def ctrl(self, cid: int, form=None, cls=None) -> int:
        f = form or self.form()
        for h in w.children(f):
            if w.GetDlgCtrlID(h) == cid and (cls is None or w.class_name(h) == cls):
                return h
        raise LookupError("컨트롤 ID %d 없음" % cid)

    def popups(self):
        """MockApp 프로세스의 보이는 최상위 창(메시지박스, 검색창) 중 프레임이 아닌 것."""
        return [h for h in w.top_windows(self.pid) if h != self.frame]

    def wait_popup(self, cls=None, timeout=5.0):
        end = time.time() + timeout
        while time.time() < end:
            for h in self.popups():
                if cls is None or w.class_name(h) == cls:
                    return h
            time.sleep(0.05)
        return 0

    def stderr(self) -> str:
        if not self.err.closed:
            self.err.flush()
        return Path(self.err.name).read_text(encoding="utf-8")

    def close(self):
        if getattr(self, "pid", None):
            subprocess.run(["taskkill", "/PID", str(self.pid), "/F"], capture_output=True)
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait(5)
        self.err.close()


@pytest.fixture
def mock(tmp_path):
    app = MockApp(tmp_path)
    yield app
    err = app.stderr()
    app.close()
    assert "Traceback" not in err, err


@pytest.fixture
def mock_general(tmp_path):
    app = MockApp(tmp_path, screen="general")
    yield app
    err = app.stderr()
    app.close()
    assert "Traceback" not in err, err


def wait_until(fn, timeout=3.0, step=0.05):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(step)
    return fn()


def fake_real_input(g, monkeypatch):
    """실제 입력이 켜진 것처럼 두되 실제 키는 보내지 않는다(보낸 조합은 돌려주는 목록에 쌓는다).
    조합키는 설정이 꺼져 있으면 승인을 묻기 전에 needs_foreground로 거절되므로(6차 17번 재확인), 승인 흐름을 보는 시험이 쓴다."""
    import contextlib

    from easywinwork.automation import win32 as _w
    chords: list = []
    g.allow_real = True
    monkeypatch.setattr(g, "_real_input", lambda: contextlib.nullcontext())
    monkeypatch.setattr(g, "_refuse_secret_focus", lambda: None)
    monkeypatch.setattr(_w, "chord", lambda *keys: chords.append(keys))
    monkeypatch.setattr(_w, "hands_down", lambda: None)
    return chords

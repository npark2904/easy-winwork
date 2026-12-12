"""대화 세션 조립(Qt 없음): 대상 창마다 워커를 띄우고, 도구 실행층과 AI 연결(Runner)을 만든다.

콘솔 채팅(chat.py)과 GUI(app/)가 같이 쓴다. 대상은 중간에 바꿀 수 있다(바꾸면 Runner를 새로 만든다).
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from ..automation.client import WorkerClient, WorkerError, launch_worker
from ..automation.screenmap import MAPS_DIR
from .settings import Settings
from .toolexec import Target, ToolExecutor
from .types import UserIO


def known_apps(maps_dir: Path = MAPS_DIR) -> dict[str, dict]:
    """화면 지도가 있는 앱 목록: {앱 id: app.yaml의 match(class, title_contains …)}."""
    out: dict[str, dict] = {}
    if not maps_dir.is_dir():
        return out
    for d in sorted(maps_dir.iterdir()):
        f = d / "app.yaml"
        if f.is_file():
            try:
                raw = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
            except (OSError, yaml.YAMLError):
                continue
            out[d.name] = {"title": raw.get("title", d.name), "match": raw.get("match") or {}}
    return out


def find_app_for_window(cls: str, title: str, maps_dir: Path = MAPS_DIR) -> str | None:
    """창(클래스·제목)에 맞는 화면 지도 앱 id. 없으면 None(일반 모드는 아직 없음)."""
    for app, info in known_apps(maps_dir).items():
        m = info["match"]
        if m.get("class") and m["class"] != cls:
            continue
        if m.get("title_contains") and m["title_contains"] not in title:
            continue
        if m.get("title") and m["title"] != title:
            continue
        if m.get("class") or m.get("title_contains") or m.get("title"):
            return app
    return None


class AgentSession:
    def __init__(self, io: UserIO, settings: Settings | None = None):
        self.io = io
        self.settings = settings or Settings()
        self.targets: list[Target] = []
        self.clients: list[WorkerClient] = []
        self.rules = None  # RuleStore(GUI·콘솔이 설정). 없으면 규칙 사전 기능을 끈다
        self.conversation_name = ""

    # ------------------------------------------------------------ 대상
    def add_target(self, hwnd: int, app: str | None, elevated: bool = False, name: str | None = None,
                   title_hint: str = "") -> dict[str, Any]:
        """창 하나를 대상으로 추가한다. 워커를 띄워 붙이고 attach 결과를 돌려준다.

        app이 None이면 화면 지도가 없는 프로그램으로 보고 **일반 모드**(doc/specs/adapters.md)로 연결한다.
        """
        generic = app is None
        if self.settings.allowed_apps and (generic or app not in self.settings.allowed_apps):
            raise WorkerError({"code": "app_not_allowed",
                               "message": "설정의 '허용 앱 목록'에 없는 프로그램입니다: %s" % (app or title_hint)})
        client = launch_worker("admin" if elevated else "normal", "generic" if generic else app)
        try:
            res = client.request("attach_generic", hwnd=hwnd) if generic else client.request("attach", hwnd=hwnd)
        except Exception:
            client.close()
            raise
        self.clients.append(client)
        if self.settings.allow_real_input:
            client.request("set_allow_foreground", allow=True)
        title = res.get("title", title_hint)
        if generic:
            desc = "창 '%s' (일반 모드, 화면 지도 없음. 조작 방식: %s)" % (title, res.get("adapter", ""))
            self.targets.append(Target(name or "프로그램", client, desc, generic=True))
        else:
            self.targets.append(Target(name or app, client, "창 '%s' (화면 지도: %s)" % (title, app)))
        return res

    def clear_targets(self) -> None:
        for c in self.clients:
            try:
                c.close()
            except Exception:  # noqa: BLE001
                pass
        self.clients, self.targets = [], []

    # ------------------------------------------------------------ AI 연결
    def make_runner(self, stream: bool = True):
        """현재 대상과 설정으로 Runner를 만든다. (SDK는 backends 안에서만 import)"""
        from .backends.claude_cli import ClaudeCliRunner

        for c in self.clients:  # 설정이 바뀌었을 수 있다
            try:
                c.request("set_allow_foreground", allow=bool(self.settings.allow_real_input))
            except Exception:  # noqa: BLE001
                pass
        execu = ToolExecutor(self.targets, self.io)
        execu.allow_screenshots = self.settings.allow_screenshots
        execu.preapprove_plan = self.settings.preapprove_plan
        execu.rules = self.rules
        execu.conversation = self.conversation_name
        return ClaudeCliRunner(execu, self.settings.model, self.settings.effort, stream=stream)

    # ------------------------------------------------------------ 중지
    def stop_workers(self, reason: str = "사용자 중지") -> None:
        """진행 중인 워커 동작을 멈춘다(비상정지와 같은 장치)."""
        for c in self.clients:
            try:
                getattr(c, "control", c.request)("stop", reason=reason)
            except Exception:  # noqa: BLE001
                pass

    def resume_workers(self) -> None:
        for c in self.clients:
            try:
                getattr(c, "control", c.request)("resume")
            except Exception:  # noqa: BLE001
                pass

    def close(self) -> None:
        self.clear_targets()

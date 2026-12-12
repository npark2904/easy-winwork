"""브라우저 창을 대상으로 고를 때의 자동 전환 시험: 확장이 연결돼 있으면 웹 모드, 없으면 일반 모드(접근성·비전).

실제 워커 프로세스를 띄운다. 브라우저 대신 MockApp 창을 "브라우저 창"으로 판정하게 바꿔서(is_browser_window) 시험한다.
"""
from __future__ import annotations

import json
import threading
import time
from multiprocessing.connection import Client

import pytest

from easywinwork.agent import session as S
from easywinwork.agent.settings import Settings
from easywinwork.agent.toolexec import ToolExecutor
from easywinwork.web.bridge import bridge_file


class NullIO:
    def event(self, e): ...


def test_no_extension_falls_back_to_generic_with_notice(mock, tmp_path, monkeypatch):
    monkeypatch.setenv("EWW_WEB_DIR", str(tmp_path / "web"))
    monkeypatch.setattr(S, "is_browser_window", lambda h: True)
    monkeypatch.setattr(S, "WEB_WAIT", 0.5)
    ses = S.AgentSession(NullIO(), Settings(use_web_extension=True))
    try:
        res = ses.add_target(mock.frame, None, title_hint="브라우저")
        assert "읽기 위주" in res["adapter"] and res.get("generic") and not res.get("web")
        t = ses.targets[0]
        assert t.generic and not t.web
        names = {d["name"] for d in t.client.request("list_tools")}
        assert "win_state" in names and "web_state" not in names
        assert len(ses.clients) == 1  # 워커를 하나만 쓴다(웹 시도에 쓴 것을 일반 모드로 이어 씀)
    finally:
        ses.clear_targets()


def test_setting_off_skips_web_attempt(mock, tmp_path, monkeypatch):
    monkeypatch.setenv("EWW_WEB_DIR", str(tmp_path / "web"))
    monkeypatch.setattr(S, "is_browser_window", lambda h: True)
    ses = S.AgentSession(NullIO(), Settings(use_web_extension=False))
    try:
        res = ses.add_target(mock.frame, None)
        assert "읽기 위주" in res["adapter"] and not res.get("web")  # 평소 브라우저 안내는 항상 붙는다
    finally:
        ses.clear_targets()


def test_extension_connected_becomes_web_target_and_tools_work(mock, tmp_path, monkeypatch):
    web = tmp_path / "web"
    monkeypatch.setenv("EWW_WEB_DIR", str(web))
    monkeypatch.setattr(S, "is_browser_window", lambda h: True)
    monkeypatch.setattr(S, "WEB_WAIT", 8.0)
    stop = threading.Event()
    seen = []

    def fake_extension():  # 워커가 브리지를 만들면 붙어서 확장 역할을 한다(호스트와 같은 방식으로 bridge.json을 읽음)
        c = None
        while not stop.is_set() and c is None:
            try:
                d = json.loads(bridge_file(web).read_text(encoding="utf-8"))
                c = Client(d["pipe"], family="AF_PIPE", authkey=bytes.fromhex(d["authkey"]))
            except Exception:  # noqa: BLE001
                time.sleep(0.1)
        if c is None:
            return
        c.send({"type": "hello", "version": 1, "browser": "edge", "ext_version": "0.1.0"})
        while not stop.is_set():
            try:
                if not c.poll(0.1):
                    continue
                m = c.recv()
            except (EOFError, OSError):
                return
            seen.append(m["cmd"])
            res = {"tabs": [{"id": 1, "title": "가상 페이지", "url": "https://example.test/", "active": True}]} if m["cmd"] == "tabs" \
                else {"ok": True, "url": "https://example.test/", "title": "t", "elements": [], "total": 0, "truncated": False}
            c.send({"type": "response", "id": m["id"], "ok": True, "result": res})

    th = threading.Thread(target=fake_extension, daemon=True)
    th.start()
    ses = S.AgentSession(NullIO(), Settings(use_web_extension=True))
    try:
        res = ses.add_target(mock.frame, None, title_hint="브라우저")
        assert res["web"] and res["connected"] and "정확도 높음" in res["adapter"]
        t = ses.targets[0]
        assert t.web and t.generic
        execu = ToolExecutor(ses.targets, NullIO())
        names = {s.name for s in execu.specs()}
        assert {"web_state", "web_snapshot", "web_fill", "web_click"} <= names
        assert "propose_plan" not in names and "pick_target" not in names and "win_state" not in names
        out = execu.run("web_state", {})
        assert not out.is_error and "가상 페이지" in out.text
        out = execu.run("web_snapshot", {})
        assert not out.is_error
        assert "tabs" in seen and "snapshot" in seen
        # 프롬프트에 웹 모드 안내가 들어간다
        from easywinwork.agent.prompt import system_prompt
        p = system_prompt(execu.describe_targets(), generic=False, web=True)
        assert "web_snapshot" in p and "데이터" in p
    finally:
        stop.set()
        ses.clear_targets()

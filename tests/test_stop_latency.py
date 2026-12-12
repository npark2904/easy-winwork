"""S3: 긴 도구 호출 도중 '중지'가 1초 안에 반영된다(별도 제어 연결 + 긴 대기가 중지 신호에 반응)."""
from __future__ import annotations

import threading
import time

import pytest

from easywinwork.automation.client import launch_worker


def _run_long(client, name, args, out):
    t0 = time.time()
    try:
        out["res"] = client.call_tool(name, **args)
    except Exception as e:  # noqa: BLE001
        out["exc"] = e
    out["secs"] = time.time() - t0


@pytest.mark.parametrize("mode", ["mapped", "generic"])
def test_stop_during_long_call_is_fast(mock, mode):
    client = launch_worker("normal", "mockapp", hotkey=False)
    try:
        if mode == "generic":
            client.request("attach_generic", hwnd=mock.frame)
            name, args = "win_uia_tree", None
        else:
            client.request("attach", hwnd=mock.frame)
        out: dict = {}
        if mode == "mapped":
            # 일어나지 않을 대화상자를 30초 기다리는 도구 호출
            t = threading.Thread(target=_run_long, args=(client, "wait_for", {"what": "dialog", "timeout": 30}, out))
            t.start()
            time.sleep(0.8)
            t0 = time.time()
            client.control("stop", reason="시험")
            ctl_secs = time.time() - t0
            t.join(5)
            assert not t.is_alive(), "중지했는데 도구 호출이 끝나지 않았다"
            assert ctl_secs < 1.0, "중지 요청이 도구 호출에 막혔다(%.2fs)" % ctl_secs
            assert out["secs"] < 0.8 + 1.5, "중지 뒤 도구 호출이 1.5초 안에 끝나지 않았다(%.2fs)" % out["secs"]
            assert out["res"]["ok"] is False and out["res"]["error"]["code"] == "stopped"
            # 재개하면 다시 쓸 수 있다
            client.control("resume")
            assert client.call_tool("get_state")["ok"]
        else:
            # 일반 모드: 사용자 휴지를 기다리는 호출(5초 대기) 도중 중지 — 요청 자체가 막히지 않아야 한다
            client.request("call_tool", name="win_state", args={})
            t0 = time.time()
            client.control("stop", reason="시험")
            assert time.time() - t0 < 1.0
            r = client.call_tool("win_state")
            assert r["ok"] is False and r["error"]["code"] == "stopped"
            client.control("resume")
            assert client.call_tool("win_state")["ok"]
    finally:
        client.close()


def test_control_is_not_blocked_by_pending_request(mock):
    """도구 호출이 진행 중이어도 control 요청은 별도 연결로 바로 처리된다(상태 조회로 확인)."""
    client = launch_worker("normal", "mockapp", hotkey=False)
    try:
        client.request("attach", hwnd=mock.frame)
        out: dict = {}
        t = threading.Thread(target=_run_long, args=(client, "wait_for", {"what": "dialog", "timeout": 6}, out))
        t.start()
        time.sleep(0.5)
        t0 = time.time()
        st = client.control("status")
        assert time.time() - t0 < 1.0 and st["attached"]
        client.control("stop")
        t.join(5)
        assert out["res"]["error"]["code"] == "stopped"
        client.control("resume")
    finally:
        client.close()

"""일반 모드 S2: 사용자 입력 감지(미루기), 맨 앞 창 복구, 실제 입력(SendInput) 대체 경로. PowerShell WinForms 시험 창(가상 데이터)."""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import subprocess
import time
import uuid

import pytest

from easywinwork.automation import win32 as w
from easywinwork.automation.generic import GenericToolbox

PS = r"""
Add-Type -AssemblyName System.Windows.Forms
$f = New-Object System.Windows.Forms.Form
$f.Text = '%(title)s'; $f.Width = 420; $f.Height = 240; $f.StartPosition = 'Manual'; $f.Left = %(left)d; $f.Top = 200
$tb = New-Object System.Windows.Forms.TextBox; $tb.Left = 20; $tb.Top = 20; $tb.Width = 250
$lb = New-Object System.Windows.Forms.Label; $lb.Left = 20; $lb.Top = 100; $lb.Width = 360; $lb.Text = '대기'
$ok = New-Object System.Windows.Forms.Button; $ok.Left = 20; $ok.Top = 60; $ok.Text = '확인'
$ok.Add_Click({ $lb.Text = '눌림: ' + $tb.Text })
$f.Controls.AddRange(@($tb, $ok, $lb))
[System.Windows.Forms.Application]::Run($f)
"""


def _launch(tmp_path, name, left):
    title = "EWW-%s-%s" % (name, uuid.uuid4().hex[:6])
    script = tmp_path / (name + ".ps1")
    script.write_text(PS % {"title": title, "left": left}, encoding="utf-8-sig")
    proc = subprocess.Popen(["powershell", "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass", "-File", str(script)])
    hwnd = 0
    end = time.time() + 25
    while time.time() < end and not hwnd:
        for h in w.top_windows():
            if title in w.caption(h):
                hwnd = h
        time.sleep(0.2)
    if not hwnd:
        proc.kill()
        pytest.skip("PowerShell WinForms 창을 띄우지 못했습니다")
    return proc, hwnd


@pytest.fixture
def forms(tmp_path):
    p1, target = _launch(tmp_path, "T", 100)
    p2, holder = _launch(tmp_path, "H", 700)  # 나중에 뜬 창 = 사용자가 쓰던 창 역할
    time.sleep(0.5)
    yield target, holder
    for p in (p1, p2):
        subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)


def _ctrl(g, kind, text=None):
    res = g.call("win_controls", {})
    return next(c for c in res["controls"] if c["kind"] == kind and (text is None or c.get("text") == text))


def _label(g):
    res = g.call("win_controls", {})
    return next((c["text"] for c in res["controls"] if c["kind"] == "label" and c.get("text", "").startswith(("눌림", "대기"))), "")


def _cursor():
    p = wt.POINT()
    ctypes.windll.user32.GetCursorPos(ctypes.byref(p))
    return (p.x, p.y)


def test_user_busy_defers_click_then_runs_when_idle(forms, monkeypatch):
    target, _ = forms
    g = GenericToolbox()
    g.attach(target)
    g.grant_until = time.time() + 100
    g.user_wait = 0.2
    btn = _ctrl(g, "button", "확인")
    # 사용자가 계속 입력 중인 척
    monkeypatch.setattr(w, "idle_ms", lambda: 10)
    monkeypatch.setattr(w, "wait_user_idle", lambda idle=0.5, timeout=5.0: False)
    r = g.call("win_click", {"label": "확인 버튼", "control": btn["n"]})
    assert r["ok"] is False and r["error"]["code"] == "user_busy"
    time.sleep(0.4)
    assert _label(g) == "대기", "미뤄야 하는데 클릭이 실행됐다"
    # 사용자가 쉬면 실행된다
    monkeypatch.setattr(w, "idle_ms", lambda: 5000)
    r = g.call("win_click", {"label": "확인 버튼", "control": btn["n"]})
    assert r["ok"]
    time.sleep(0.4)
    assert _label(g).startswith("눌림")


def test_typing_is_not_deferred_while_user_active(forms, monkeypatch):
    """글자 입력(창 메시지)은 새 창을 띄우지 않으므로 사용자가 입력 중이어도 미루지 않는다."""
    target, _ = forms
    g = GenericToolbox()
    g.attach(target)
    g.grant_until = time.time() + 100
    monkeypatch.setattr(w, "idle_ms", lambda: 10)
    monkeypatch.setattr(w, "wait_user_idle", lambda idle=0.5, timeout=5.0: False)
    ed = _ctrl(g, "edit")
    r = g.call("win_type", {"text": "가상 입력", "control": ed["n"], "replace": True})
    assert r["ok"] and r["verified"] is True


def test_foreground_restored_when_target_takes_it(forms):
    """호출 중 대상이 맨 앞을 가져가고 사용자 입력이 없었으면 원래 맨 앞 창을 되돌린다."""
    target, holder = forms
    g = GenericToolbox()
    g.attach(target)
    assert w.force_foreground(holder)
    time.sleep(0.3)
    assert w.root_of(w.fg()) == w.root_of(holder)

    real_once = g._call_once

    def steal(name, args):
        w.give_foreground(target)  # 대상이 스스로 앞으로 나온 상황(키 입력 없이)
        return real_once(name, args)

    g._call_once = steal
    r = g.call("win_state", {})
    assert r["ok"] and r.get("foreground_restored") is True
    time.sleep(0.2)
    assert w.root_of(w.fg()) == w.root_of(holder)


def test_foreground_not_restored_when_user_switched(forms, monkeypatch):
    """그 사이 사용자 입력이 있었으면(사용자가 직접 바꿈) 되돌리지 않는다."""
    target, holder = forms
    g = GenericToolbox()
    g.attach(target)
    assert w.force_foreground(holder)
    time.sleep(0.3)
    real_once = g._call_once
    ticks = iter(range(1000, 2000))
    monkeypatch.setattr(w, "last_input_tick", lambda: next(ticks))  # 호출할 때마다 달라짐 = 사용자 입력 있음

    def steal(name, args):
        w.give_foreground(target)
        return real_once(name, args)

    g._call_once = steal
    r = g.call("win_state", {})
    assert r["ok"] and "foreground_restored" not in r
    assert w.root_of(w.fg()) == w.root_of(target)


def test_real_input_requires_permission(forms):
    target, _ = forms
    g = GenericToolbox()
    g.attach(target)
    g.grant_until = time.time() + 100
    ed = _ctrl(g, "edit")
    r = g.call("win_type", {"text": "x", "control": ed["n"], "real": True})
    assert r["ok"] is False and r["error"]["code"] == "needs_foreground"
    r = g.call("win_key", {"key": "tab", "control": ed["n"], "real": True})
    assert r["error"]["code"] == "needs_foreground"
    assert _ctrl(g, "edit").get("text", "") == ""


@pytest.mark.desktop
def test_real_input_types_clicks_and_restores_cursor_and_foreground(forms):
    target, holder = forms
    g = GenericToolbox()
    g.allow_real = True
    g.attach(target)
    g.grant_until = time.time() + 100
    ed, btn = _ctrl(g, "edit"), _ctrl(g, "button", "확인")
    assert w.force_foreground(holder)
    time.sleep(0.3)
    cur0 = _cursor()
    r = g.call("win_type", {"text": "Real Kim 123", "control": ed["n"], "real": True, "replace": True})
    assert r["ok"] and r["real"] and r["verified"] is True, r
    # 실제 클릭: 화면 좌표로 버튼 중앙
    shot = g.call("win_screenshot", {"max_side": 1600})
    assert shot["ok"]
    wx, wy, ww, wh = w.rect(target)
    bx, by, bw, bh = btn["pos"]
    k = shot["w"] / max(1, w.capture(target)[0])
    r = g.call("win_click", {"label": "확인 버튼", "x": (bx + bw / 2) * k, "y": (by + bh / 2) * k, "real": True})
    assert r["ok"] and r["real"], r
    time.sleep(0.4)
    assert _label(g) == "눌림: Real Kim 123"
    time.sleep(0.2)
    assert _cursor() == cur0, "마우스 커서를 되돌리지 않았다"
    assert w.root_of(w.fg()) == w.root_of(holder), "맨 앞 창을 되돌리지 않았다"


@pytest.mark.desktop
def test_real_typing_stops_when_user_types(forms, monkeypatch):
    """보내는 도중 사용자 입력이 끼면 즉시 멈추고 나머지를 보내지 않는다."""
    target, holder = forms
    g = GenericToolbox()
    g.allow_real = True
    g.attach(target)
    g.grant_until = time.time() + 100
    ed = _ctrl(g, "edit")
    assert w.force_foreground(holder)
    time.sleep(0.3)
    real_tick = w.last_input_tick
    sent = {"n": 0}
    orig = w.type_unicode

    def counted(text, delay=0.0):
        sent["n"] += len(text)
        return orig(text, delay)

    monkeypatch.setattr(w, "type_unicode", counted)
    calls = {"n": 0}

    def ticks():
        calls["n"] += 1
        # 3번째 글자 앞에서 사용자 입력이 생긴 것처럼 값이 달라진다
        return real_tick() + (1 if sent["n"] >= 2 and calls["n"] % 2 == 1 else 0)

    monkeypatch.setattr(w, "last_input_tick", ticks)
    r = g.call("win_type", {"text": "ABCDEFGH", "control": ed["n"], "real": True, "replace": True})
    assert r["ok"] is False and r["error"]["code"] == "user_interrupted", r
    assert sent["n"] < 8
    assert w.root_of(w.fg()) == w.root_of(holder)

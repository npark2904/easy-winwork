"""일반 모드의 UI Automation 도구 시험: PowerShell로 띄운 WinForms 시험 창(가상 데이터)을 마우스 없이 조작한다."""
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
$f.Text = '%(title)s'; $f.Width = 420; $f.Height = 260; $f.StartPosition = 'Manual'; $f.Left = 200; $f.Top = 200
$tb = New-Object System.Windows.Forms.TextBox; $tb.Left = 20; $tb.Top = 20; $tb.Width = 250; $tb.AccessibleName = '이름 입력'
$cb = New-Object System.Windows.Forms.CheckBox; $cb.Left = 20; $cb.Top = 60; $cb.Text = '동의'; $cb.AccessibleName = '동의'
$lb = New-Object System.Windows.Forms.Label; $lb.Left = 20; $lb.Top = 140; $lb.Width = 360; $lb.Text = '대기'
$ok = New-Object System.Windows.Forms.Button; $ok.Left = 20; $ok.Top = 100; $ok.Text = '확인'
$ok.Add_Click({ $lb.Text = '받음: ' + $tb.Text + ' / 동의=' + $cb.Checked })
$del = New-Object System.Windows.Forms.Button; $del.Left = 120; $del.Top = 100; $del.Text = '삭제'
$del.Add_Click({ $lb.Text = '삭제됨' })
$f.Controls.AddRange(@($tb, $cb, $ok, $del, $lb))
[System.Windows.Forms.Application]::Run($f)
"""


@pytest.fixture
def form(tmp_path):
    title = "EWW-UIA-" + uuid.uuid4().hex[:6]
    script = tmp_path / "form.ps1"
    script.write_text(PS % {"title": title}, encoding="utf-8-sig")  # PowerShell 5.1은 BOM 없는 UTF-8을 ANSI로 읽는다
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
    time.sleep(0.5)
    yield hwnd
    subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)


def by_name(tree, name, kind=None):
    return next(e for e in tree["elements"] if e["name"] == name and (kind is None or e["kind"] == kind))


def test_uia_set_toggle_click_read_without_touching_user_input(form):
    g = GenericToolbox()
    g.attach(form)
    fg0 = w.fg()
    p = wt.POINT()
    ctypes.windll.user32.GetCursorPos(ctypes.byref(p))
    cur0 = (p.x, p.y)

    tree = g.call("win_uia_tree", {})
    assert tree["ok"]
    edit = by_name(tree, "이름 입력", "edit")
    assert "set" in edit["actions"]
    # 처음 조작은 승인 필요
    r = g.call("win_uia_do", {"element": edit["n"], "action": "set", "label": "이름 입력", "text": "가상인물 Kim"})
    assert r["error"]["code"] == "needs_approval"
    tok = g.approvals.issue(r["error"]["action"], "")
    r = g.call("win_uia_do", {"element": edit["n"], "action": "set", "label": "이름 입력", "text": "가상인물 Kim", "approval": tok})
    assert r["ok"] and r["verified"] is True

    chk = by_name(tree, "동의")
    assert g.call("win_uia_do", {"element": chk["n"], "action": "toggle", "label": "동의 체크"})["state"] == "on"
    ok = by_name(tree, "확인", "button")
    assert g.call("win_uia_do", {"element": ok["n"], "action": "click", "label": "확인 버튼"})["ok"]
    time.sleep(0.4)
    tree = g.call("win_uia_tree", {})
    shown = [e["name"] for e in tree["elements"] if e["name"].startswith("받음")]
    assert shown == ["받음: 가상인물 Kim / 동의=True"], tree["elements"]
    assert w.fg() == fg0
    ctypes.windll.user32.GetCursorPos(ctypes.byref(p))
    assert (p.x, p.y) == cur0


def test_uia_danger_label_needs_own_approval_and_does_not_click(form):
    g = GenericToolbox()
    g.attach(form)
    g.grant_until = time.time() + 100
    tree = g.call("win_uia_tree", {})
    dele = by_name(tree, "삭제", "button")
    r = g.call("win_uia_do", {"element": dele["n"], "action": "click", "label": "삭제 버튼"})
    assert r["error"]["code"] == "needs_approval" and "삭제" in r["error"]["action"]
    time.sleep(0.3)
    tree = g.call("win_uia_tree", {})
    assert not any(e["name"] == "삭제됨" for e in tree["elements"]), "승인 없이 삭제가 실행됐다"
    tok = g.approvals.issue(r["error"]["action"], "")
    assert g.call("win_uia_do", {"element": dele["n"], "action": "click", "label": "삭제 버튼", "approval": tok})["ok"]


def test_uia_bad_args(form):
    g = GenericToolbox()
    g.attach(form)
    g.grant_until = time.time() + 100
    g.call("win_uia_tree", {})
    assert g.call("win_uia_do", {"element": 999, "action": "click", "label": "x"})["error"]["code"] == "not_found"
    assert g.call("win_uia_do", {"element": 1, "action": "fly", "label": "x"})["error"]["code"] == "bad_args"
    assert g.call("win_uia_do", {"element": 1, "action": "set", "label": "x"})["error"]["code"] == "bad_args"


def test_uia_text_reads_whole_text_in_pages_and_reports_cuts(tmp_path):
    """긴 여러 줄 입력칸: 요소 나열은 잘렸다고 알리고, win_uia_text는 화면 밖 줄까지 나눠 읽는다."""
    title = "EWW-UIA-" + uuid.uuid4().hex[:6]
    script = tmp_path / "long.ps1"
    script.write_text("""
Add-Type -AssemblyName System.Windows.Forms
$f = New-Object System.Windows.Forms.Form
$f.Text = '%s'; $f.Width = 420; $f.Height = 260
$tb = New-Object System.Windows.Forms.TextBox; $tb.Multiline = $true; $tb.ScrollBars = 'Vertical'; $tb.Left = 20; $tb.Top = 20; $tb.Width = 360; $tb.Height = 120
$tb.AccessibleName = '본문'
$tb.Text = (1..200 | ForEach-Object { '가상 줄 ' + $_ }) -join "`r`n"
$pw = New-Object System.Windows.Forms.TextBox; $pw.Left = 20; $pw.Top = 160; $pw.UseSystemPasswordChar = $true; $pw.Text = 'secret-test-value'
$f.Controls.AddRange(@($tb, $pw))
[System.Windows.Forms.Application]::Run($f)
""" % title, encoding="utf-8-sig")
    proc = subprocess.Popen(["powershell", "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass", "-File", str(script)])
    try:
        hwnd, end = 0, time.time() + 25
        while time.time() < end and not hwnd:
            hwnd = next((h for h in w.top_windows() if title in w.caption(h)), 0)
            time.sleep(0.2)
        if not hwnd:
            pytest.skip("PowerShell WinForms 창을 띄우지 못했습니다")
        time.sleep(0.5)
        g = GenericToolbox()
        g.attach(hwnd)
        tree = g.call("win_uia_tree", {})
        assert tree["cut_texts"] >= 1 and by_name(tree, "본문", "edit")["cut"]
        got, offset = "", 0
        while True:
            r = g.call("win_uia_text", {"offset": offset, "max": 500})
            assert r["ok"] and r["complete"], r
            got += r["text"]
            offset += len(r["text"])
            if not r["has_more"]:
                break
        assert "가상 줄 1" in got and "가상 줄 200" in got and "secret-test-value" not in got
        assert len(got) == r["total_chars"]
    finally:
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)

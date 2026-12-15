"""일반 모드 입력 개선: 여러 줄 글, 표준 입력칸 Delete, 클립보드 붙여넣기, 스크롤. PowerShell WinForms 시험 창(가상 데이터)."""
from __future__ import annotations

import subprocess
import time
import uuid

import pytest

from easywinwork.automation import win32 as w
from easywinwork.automation.generic import GenericToolbox

PS = r"""
Add-Type -AssemblyName System.Windows.Forms
$f = New-Object System.Windows.Forms.Form
$f.Text = '%(title)s'; $f.Width = 460; $f.Height = 380; $f.StartPosition = 'Manual'; $f.Left = 120; $f.Top = 160
$one = New-Object System.Windows.Forms.TextBox; $one.Left = 20; $one.Top = 20; $one.Width = 300
$many = New-Object System.Windows.Forms.TextBox; $many.Left = 20; $many.Top = 60; $many.Width = 300; $many.Height = 100
$many.Multiline = $true; $many.AcceptsReturn = $true
$lb = New-Object System.Windows.Forms.ListBox; $lb.Left = 20; $lb.Top = 180; $lb.Width = 200; $lb.Height = 100
1..80 | ForEach-Object { [void]$lb.Items.Add("item $_") }
$ok = New-Object System.Windows.Forms.Button; $ok.Left = 340; $ok.Top = 20; $ok.Text = 'OK'
$f.Controls.AddRange(@($one, $many, $lb, $ok))
[System.Windows.Forms.Application]::Run($f)
"""


@pytest.fixture
def form(tmp_path):
    title = "EWW-input-%s" % uuid.uuid4().hex[:6]
    script = tmp_path / "f.ps1"
    script.write_text(PS % {"title": title}, encoding="utf-8-sig")
    proc = subprocess.Popen(["powershell", "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass", "-File", str(script)])
    hwnd, end = 0, time.time() + 25
    while time.time() < end and not hwnd:
        hwnd = next((h for h in w.top_windows() if title in w.caption(h)), 0)
        time.sleep(0.2)
    if not hwnd:
        proc.kill()
        pytest.skip("PowerShell WinForms 창을 띄우지 못했습니다")
    time.sleep(0.5)
    yield hwnd
    subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)


@pytest.fixture
def box(form):
    g = GenericToolbox()
    g.attach(form)
    g.grant_until = time.time() + 200
    ctrls = g.call("win_controls", {})["controls"]
    edits = sorted((c for c in ctrls if c["kind"] == "edit"), key=lambda c: c["pos"][1])
    ns = {"one": edits[0]["n"], "many": edits[1]["n"],
          "list": next(c["n"] for c in ctrls if c["kind"] == "list"),
          "button": next(c["n"] for c in ctrls if c["kind"] == "button")}
    return g, ns


@pytest.fixture
def clipboard():
    """시험이 클립보드를 쓰므로 원래 내용을 되돌린다. 그림·파일이 들어 있으면 건드리지 않고 건너뛴다."""
    saved = w.clipboard_snapshot()
    if saved is None:
        pytest.skip("클립보드에 그림·파일이 있어 시험하지 않습니다")
    yield
    w.clipboard_put(saved)


def _text(g, n):
    return g.call("win_read", {"control": n})["text"].replace("\r\n", "\n")


def test_multiline_goes_into_standard_box_without_enter_or_approval(box):
    g, n = box
    r = g.call("win_type", {"text": "첫 줄\n둘째 줄\n\n넷째 줄", "control": n["many"], "replace": True})
    assert r["ok"] and r["verified"] is True, r
    assert _text(g, n["many"]) == "첫 줄\n둘째 줄\n\n넷째 줄"
    r = g.call("win_type", {"text": "a\nb", "control": n["one"]})
    assert r["error"]["code"] == "bad_args"


def test_multiline_that_needs_enter_keys_asks_once_with_full_text(box):
    g, n = box
    args = {"text": "안녕하세요\n확인 부탁드립니다", "control": n["button"]}
    g.allow_real = False
    r = g.call("win_type", args)  # 표준 입력칸이 아닌 곳의 줄바꿈은 창 메시지로 안 된다 → 글자를 넣기 전에 실제 입력이 필요하다고 알린다
    assert r["error"]["code"] == "needs_foreground" and r["error"]["retry_real"], r
    g.allow_real = True
    args["paste"] = False  # 붙여넣기면 Enter 키를 누르지 않아 승인이 없다. 키로 누를 때만 글 전체를 보여 주고 승인
    r = g.call("win_type", args)
    assert r["error"]["code"] == "needs_approval", r
    detail = "\n".join(r["error"]["detail"])
    assert "안녕하세요" in detail and "확인 부탁드립니다" in detail and "Enter" in detail
    token = g.approvals.issue(r["error"]["action"], "")
    other = g.call("win_type", dict(args, text="다른 글\n입니다", approval=token))
    assert other["error"]["code"] == "needs_approval", "승인은 보여 준 글에만 통해야 한다"
    done = g.call("win_type", dict(args, approval=g.approvals.issue(r["error"]["action"], "")))
    if done.get("ok") is False and done["error"]["code"] in ("foreground_failed", "user_busy", "user_interrupted"):
        pytest.skip("이 PC에서 시험 창을 맨 앞으로 가져오지 못함")
    assert done["ok"], done


def test_delete_in_standard_box_needs_no_approval(box):
    g, n = box
    assert g.call("win_key", {"key": "delete", "control": n["one"]})["ok"]
    assert g.call("win_key", {"key": "delete", "control": n["list"]})["error"]["code"] == "needs_approval"
    assert g.call("win_key", {"key": "delete"})["error"]["code"] == "needs_approval"
    assert g.call("win_key", {"key": "enter", "control": n["one"]})["error"]["code"] == "needs_approval"


def test_scroll_moves_list_without_changing_it(box):
    g, n = box
    h = g.ctrls[n["list"]]
    top = lambda: w.send(h, 0x018E, 0, 0)  # LB_GETTOPINDEX
    assert top() == 0
    r = g.call("win_scroll", {"direction": "down", "control": n["list"]})
    assert r["ok"] and r["by"] == "scrollbar", r
    assert top() > 0
    g.call("win_scroll", {"direction": "up", "control": n["list"], "pages": 10})
    assert top() == 0
    r = g.call("win_scroll", {"direction": "down"})  # 번호 없이: 가장 큰 스크롤 영역
    assert r["ok"], r
    assert top() > 0
    assert w.send(h, 0x018B, 0, 0) == 80  # LB_GETCOUNT


def test_clipboard_snapshot_refuses_non_text(clipboard):
    assert w.clipboard_put_text("원래 복사한 글")
    snap = w.clipboard_snapshot()
    assert snap and any(fmt == w.CF_UNICODETEXT for fmt, _ in snap)
    assert w.clipboard_put([(8, bytes(44))])  # CF_DIB(그림)
    assert w.clipboard_snapshot() is None
    assert w.clipboard_put([])
    assert w.clipboard_snapshot() == []


@pytest.mark.desktop
def test_long_real_input_pastes_and_restores_clipboard(box, clipboard):
    g, n = box
    g.allow_real = True
    assert w.clipboard_put_text("원래 복사한 글")
    before = w.real_input_state()["seq"]
    text = "가상 업무 보고 첫 줄입니다.\n둘째 줄: Style TEST-009, 수량 3."
    r = g.call("win_type", {"text": text, "control": n["many"], "replace": True, "real": True})
    assert r["ok"] and r.get("pasted") and r["verified"] is True, r
    assert w.clipboard_text() == "원래 복사한 글"
    assert w.real_input_state() == {"active": False, "seq": before + 1}
    # 같은 글을 이어 붙여도(이미 있는 글) 되돌리기 전에 붙는 것을 확인한다
    r = g.call("win_type", {"text": text, "control": n["many"], "real": True})
    assert r["ok"] and _text(g, n["many"]).count("Style TEST-009") == 2, r
    assert w.clipboard_text() == "원래 복사한 글"


@pytest.mark.desktop
def test_real_multiline_typing_without_paste_needs_approval_then_uses_shift_enter(box, clipboard):
    g, n = box
    g.allow_real = True
    g.allow_paste = False
    args = {"text": "one\ntwo", "control": n["many"], "replace": True, "real": True}
    r = g.call("win_type", args)
    assert r["error"]["code"] == "needs_approval" and "Shift+Enter" in "".join(r["error"]["detail"]), r
    r = g.call("win_type", dict(args, approval=g.approvals.issue(r["error"]["action"], "")))
    assert r["ok"] and "pasted" not in r and r["verified"] is True, r


def test_winforms_password_box_is_recognized():
    from unittest import mock

    from easywinwork.automation import win32 as w

    with mock.patch.object(w, "class_name", return_value="WindowsForms10.EDIT.app.0.141b42a_r9_ad1"), \
            mock.patch.object(w, "style", return_value=w.ES_PASSWORD):
        assert w.is_password(1)

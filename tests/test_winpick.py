"""창 고르기 부품(easywinwork.winpick) 테스트. 검사기 GUI와 본 앱(P4)이 같이 쓴다."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from conftest import MockApp, wait_until
from easywinwork.winpick import wininfo as wi

PY32 = Path.home() / "AppData/Roaming/uv/python/cpython-3.12-windows-x86-none/python.exe"


def test_quote_args():
    assert wi.quote_args(['a', 'b c', '', 'x"y']) == 'a "b c" "" "x\\"y"'


@pytest.mark.mockapp
def test_list_and_point_lookup(mock):
    infos = {i.hwnd: i for i in wi.list_windows()}
    assert mock.frame in infos
    info = infos[mock.frame]
    assert info.exe_name.lower().startswith('python')
    assert info.elevated is False and info.is32 is False and not info.needs_admin
    assert '시험관리시스템' in info.title
    # 자기 프로세스 창은 목록에서 빠진다
    assert all(i.pid != os.getpid() for i in infos.values())
    l, t, r, b = wi.window_rect(mock.frame)
    assert wi.top_window_at((l + r) // 2, (t + b) // 2) == mock.frame
    # 제외 목록에 있으면 그 아래 창을 찾는다
    assert wi.top_window_at((l + r) // 2, (t + b) // 2, exclude={mock.frame}) != mock.frame


@pytest.mark.mockapp
@pytest.mark.skipif(not PY32.exists(), reason="32bit Python 없음")
def test_32bit_badge(tmp_path):
    app = MockApp(tmp_path, python=str(PY32))
    try:
        info = wi.window_info(app.frame)
        assert info.is32 is True and '32비트' in info.badges()
    finally:
        app.close()


@pytest.mark.mockapp
def test_picker_widget_selects_window(mock):
    from PySide6.QtWidgets import QApplication
    from easywinwork.winpick.picker import WindowPicker

    app = QApplication.instance() or QApplication([])
    # 앞 시험이 위젯 없는 QGuiApplication을 남겼으면 위젯을 만들 때 Qt가 프로세스째 끝낸다(전체 시험의 도중 종료). 실패로 알린다
    assert isinstance(app, QApplication), "이 프로세스에 위젯 없는 QGuiApplication이 있다: 앞 시험이 QApplication이 아닌 것을 만들었다"
    w = WindowPicker(refresh_ms=100000)
    w.resize(900, 500)
    w.show()
    got = []
    w.selectionChanged.connect(got.append)
    assert w.select_hwnd(mock.frame)
    app.processEvents()
    assert w.current().hwnd == mock.frame and got and got[-1].hwnd == mock.frame
    assert '시험관리시스템' in w.detail.text()
    # 찾기 칸: 맞지 않는 글자면 숨김
    w.filter.setText('zzzz-없는-창')
    assert all(w.list.item(i).isHidden() for i in range(w.list.count()))
    w.filter.clear()
    # 창이 닫히면 다음 새로고침에서 빠지고 선택이 풀린다
    mock.close()
    assert wait_until(lambda: not wi.IsWindow(mock.frame), 5)
    w.refresh()
    assert w.current() is None and got[-1] is None
    w.close()


@pytest.mark.mockapp
@pytest.mark.parametrize("appwindow", [True, False])
def test_vb6_hidden_owner_window_is_listed(tmp_path, appwindow):
    """VB6 본 창은 숨은 ThunderRT6Main이 주인(owner)이다. 검사기 v3은 주인 있는 창을 빼서 Fiti가 목록에 안 나왔다."""
    import subprocess
    app = MockApp(tmp_path, extra=() if appwindow else ("--no-appwindow",))
    try:
        owner = wi.hv(wi.GetWindow(app.frame, wi.GW_OWNER))
        assert owner and wi.class_of(owner) == "ThunderRT6Main" and not wi.IsWindowVisible(owner)
        ex = wi.GetWindowLongW(app.frame, wi.GWL_EXSTYLE)
        assert bool(ex & wi.WS_EX_APPWINDOW) == appwindow
        assert app.frame in {i.hwnd for i in wi.list_windows()}
        # 터미널 방식(probe.py)의 창 목록에도 나와야 함
        probe_dir = Path(__file__).resolve().parents[1] / "doc" / "EasyWinProbe"
        emb = probe_dir / "python" / "python.exe"
        if emb.exists():
            r = subprocess.run([str(emb), "-c", "import sys; sys.path.insert(0, %r); import probe; print(%d in probe.list_top_windows())" % (str(probe_dir), app.frame)],
                               cwd=probe_dir, capture_output=True, text=True, timeout=60)
            assert r.stdout.strip().endswith("True"), r.stdout + r.stderr
    finally:
        app.close()

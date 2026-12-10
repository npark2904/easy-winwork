"""P2.5: 검사기 v4 쓰기 테스트(doc/EasyWinProbe/writetest.py)를 MockApp에 실행해 '원래 값으로 복원'을 확인한다.

사내 PC에서와 같은 임베디드 Python 3.12.8로 실행한다. 완료 기준:
- 검사기가 보고한 "값이 달라진 칸" 0개
- MockApp 내부 값(모델)이 시험 전과 같음(등록/저장을 누르지 않았고 모두 복원됨)
- 예상한 입력 방식 결과(DTPicker settext 실패, 체크 bm_click 실패, 그리드 post 실패/attach 성공 등)
"""
from __future__ import annotations

import json
import subprocess
import zipfile
from pathlib import Path

import pytest

from conftest import MockApp

pytestmark = pytest.mark.mockapp

ROOT = Path(__file__).resolve().parents[1]
PROBE = ROOT / "doc" / "EasyWinProbe"
EMB_PY = PROBE / "python" / "python.exe"
PY32 = Path.home() / "AppData/Roaming/uv/python/cpython-3.12-windows-x86-none/python.exe"


def run_writetest(app: MockApp, tabs: int) -> dict:
    r = subprocess.run(
        [str(EMB_PY), str(PROBE / "writetest.py"), "--hwnd", str(app.frame), "--consent",
         "--sendinput", "n", "--tabs", str(tabs), "--no-explorer"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        stdin=subprocess.DEVNULL, timeout=300)
    zips = [l[4:] for l in r.stdout.splitlines() if l.startswith("ZIP=")]
    assert r.returncode == 0 and zips, r.stdout[-3000:] + r.stderr[-2000:]
    zp = Path(zips[0])
    try:
        with zipfile.ZipFile(zp) as z:
            assert sorted(z.namelist()) == ["쓰기테스트_결과.json", "쓰기테스트_결과.txt"]
            return json.loads(z.read("쓰기테스트_결과.json").decode("utf-8"))
    finally:
        zp.unlink(missing_ok=True)


def result(data: dict, kind: str, method: str) -> list[bool]:
    return [t["screen"] for t in data["tests"] if t["kind"] == kind and t["method"] == method]


def check_common(data: dict, before: dict, app: MockApp) -> None:
    assert data["restore_diff"] == []
    assert not data.get("errors"), data.get("errors")
    assert all(t["restored"] is not False for t in data["tests"]), [t for t in data["tests"] if t["restored"] is False]
    after = app.dump()["model"]
    assert {k: (before[k], after.get(k)) for k in before if before[k] != after.get(k)} == {}
    assert app.popups() == []
    assert result(data, "날짜", "settext") == [False]
    assert result(data, "날짜", "keys") == [True]
    assert set(result(data, "체크", "bm_click")) == {False}
    assert set(result(data, "체크", "msg_click")) == {True}
    assert result(data, "탭", "msg_click") == [True]


@pytest.mark.skipif(not EMB_PY.exists(), reason="검사기 임베디드 Python 없음(HANDOFF 7장)")
def test_writetest_restores_screen2(tmp_path):
    app = MockApp(tmp_path)  # 화면 ②(64bit)
    try:
        before = app.dump()["model"]
        data = run_writetest(app, tabs=2)
        check_common(data, before, app)
        assert data["lookup_popup"]["class"] == "ThunderRT6FormDC"
        assert set(result(data, "입력칸", "settext")) == {True}
    finally:
        app.close()


@pytest.mark.skipif(not (EMB_PY.exists() and PY32.exists()), reason="임베디드 Python 또는 32bit Python 없음")
def test_writetest_restores_screen1_x86(tmp_path):
    app = MockApp(tmp_path, screen="general", python=str(PY32))  # 화면 ①, 32bit 대상
    try:
        before = app.dump()["model"]
        data = run_writetest(app, tabs=3)
        check_common(data, before, app)
        assert data["env"]["target_32bit"] == 1
        assert result(data, "표", "ctrl_c_post") == [False]
        assert result(data, "표", "ctrl_c_attach") == [True]
        # 연쇄 콤보: 알림이 있는 방식만 다른 목록을 따라 바꾼다
        combos = [t for t in data["tests"] if t["kind"] == "목록"]
        assert any(t["method"] == "setcursel_notify" and t["side_effects"] for t in combos)
        assert not any(t["method"] == "setcursel" and t["side_effects"] for t in combos)
    finally:
        app.close()

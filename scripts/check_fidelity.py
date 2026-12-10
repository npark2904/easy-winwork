"""충실도 검증: MockApp 화면 ①을 32bit로 띄워 검사기(v3 읽기 모드)로 검사하고, 실제 로그와 비교한다.

    uv run python scripts/check_fidelity.py [--real test_result/1번화면분석-분석결과_상세로그.txt] [--write]

--write를 주면 doc/specs/mockapp.md의 비교표를 갱신한다.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "src"))
PY32 = Path(os.environ.get("APPDATA", "")) / "uv" / "python" / "cpython-3.12-windows-x86-none" / "python.exe"
EMBED = ROOT / "doc" / "EasyWinProbe" / "python" / "python.exe"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--real", default=str(ROOT / "test_result" / "1번화면분석-분석결과_상세로그.txt"))
    ap.add_argument("--python", default=str(PY32) if PY32.exists() else sys.executable)
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()
    from conftest import MockApp

    app = MockApp(Path(tempfile.mkdtemp()), screen="general", python=a.python)
    try:
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        r = subprocess.run([str(EMBED), str(ROOT / "scripts" / "run_probe.py"), "--hwnd", str(app.frame)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
        zips = [ln[4:] for ln in r.stdout.splitlines() if ln.startswith("ZIP=")]
        if not zips:
            print(r.stdout[-2000:], r.stderr[-2000:])
            return 1
    finally:
        app.close()
    cmd = [sys.executable, str(ROOT / "scripts" / "compare_fidelity.py"), a.real, zips[0]]
    if a.write:
        cmd += ["--write", str(ROOT / "doc" / "specs" / "mockapp.md")]
    return subprocess.call(cmd)


if __name__ == "__main__":
    sys.exit(main())

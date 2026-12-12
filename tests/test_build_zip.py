"""배포 zip 빌드 → 새 폴더에 풀어 GUI·워커가 뜨는지 확인(CLI는 크기 때문에 뺀 zip으로 시험)."""
from __future__ import annotations

import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

pytestmark = pytest.mark.skipif(not (ROOT / "doc" / "EasyWinProbe" / "python" / "python.exe").is_file(),
                                reason="임베디드 Python이 없는 PC")


def test_build_zip_has_expected_layout_and_no_dev_files(tmp_path):
    import build_app_zip as b

    zp = b.build(tmp_path, no_cli=True, stamp="t")
    with zipfile.ZipFile(zp) as z:
        names = z.namelist()
    assert "EasyWinWork/python/python.exe" in names
    assert "EasyWinWork/src/easywinwork/__main__.py" in names
    assert "EasyWinWork/EasyWinWork_실행.bat" in names and "EasyWinWork/0_먼저_읽어보세요.txt" in names
    assert "EasyWinWork/파일목록_SHA256.txt" in names
    assert "EasyWinWork/webext/manifest.json" in names and "EasyWinWork/webext/page_agent.js" in names and "EasyWinWork/웹확장_등록.bat" in names
    assert any(n.startswith("EasyWinWork/screenmaps/mockapp/") for n in names)
    bad = [n for n in names if "/learned/" in n or "/__pycache__/" in n or "_pytest" in n or n.startswith("EasyWinWork/tests/")
           or n.startswith("EasyWinWork/data/") or "claude_agent_sdk/_bundled" in n]
    assert not bad, bad[:5]
    pth = zipfile.ZipFile(zp).read("EasyWinWork/python/python312._pth").decode()
    assert "..\\src" in pth and "import site" in pth


def test_build_zip_extracts_and_runs(tmp_path):
    import build_app_zip as b
    import verify_app_zip as v

    zp = b.build(tmp_path, no_cli=True, stamp="t")
    assert v.verify(zp, log=lambda *a: None) == []

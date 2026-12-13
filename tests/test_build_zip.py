"""배포 zip 빌드 → 새 폴더에 풀어 GUI·워커가 뜨는지 확인(기본 zip은 CLI 없음)."""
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

    zp = b.build(tmp_path, stamp="t")
    with zipfile.ZipFile(zp) as z:
        names = z.namelist()
    assert "EasyWinWork/app/python/python.exe" in names
    # 릴리즈: 소스(.py) 없이 컴파일본(.pyc)만, 맨 위는 exe 런처
    assert "EasyWinWork/app/src/easywinwork/__main__.pyc" in names
    assert not [n for n in names if n.startswith("EasyWinWork/app/src/") and n.endswith(".py")]
    assert "EasyWinWork/EasyWinWork.exe" in names and "EasyWinWork/읽어보세요.txt" in names
    assert "EasyWinWork/app/파일목록_SHA256.txt" in names
    assert "EasyWinWork/app/webext/manifest.json" in names and "EasyWinWork/app/webext/page_agent.js" in names and "EasyWinWork/app/웹확장_등록.bat" in names
    assert any(n.startswith("EasyWinWork/app/screenmaps/mockapp/") for n in names)
    bad = [n for n in names if "/learned/" in n or "/__pycache__/" in n or "_pytest" in n or n.startswith("EasyWinWork/app/tests/")
           or n.startswith("EasyWinWork/app/data/") or "claude_agent_sdk/_bundled" in n]
    assert not bad, bad[:5]
    assert not [n for n in names if "Qt6QuickControls2Material" in n or "opengl32sw" in n]  # 안 쓰는 Qt 스타일·소프트웨어 GL은 뺌
    pth = zipfile.ZipFile(zp).read("EasyWinWork/app/python/python312._pth").decode()
    assert "..\\src" in pth and "import site" in pth


def test_build_zip_extracts_and_runs(tmp_path):
    import build_app_zip as b
    import verify_app_zip as v

    zp = b.build(tmp_path, stamp="t")
    assert v.verify(zp, log=lambda *a: None) == []


def test_make_tree_keeps_user_data(tmp_path):
    import build_app_zip as b

    zp = tmp_path / "p.zip"
    with zipfile.ZipFile(zp, "w") as z:
        z.writestr("EasyWinWork/app/new.txt", "new")
    old = tmp_path / "out" / "EasyWinWork" / "app"
    (old / "data").mkdir(parents=True)
    (old / "data" / "settings.json").write_text("mine", encoding="utf-8")
    (old / "old.txt").write_text("old", encoding="utf-8")
    tree = b.make_tree(zp, tmp_path / "out")
    assert (tree / "app" / "data" / "settings.json").read_text(encoding="utf-8") == "mine"
    assert (tree / "app" / "new.txt").is_file() and not (tree / "app" / "old.txt").exists()
    assert not (tmp_path / "out" / ".data_keep").exists()

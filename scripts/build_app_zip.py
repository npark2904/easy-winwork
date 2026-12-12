"""사내 PC 배포용 EasyWinWork 패키지(zip)를 만든다. 설치 없이 풀어서 쓰는 방식.

    uv run python scripts/build_app_zip.py [--out dist] [--no-cli] [--x86-python 폴더]

구성(zip 안의 맨 위 폴더 EasyWinWork/):
    python/            임베디드 Python 3.12(64bit) + 필요한 라이브러리(.venv에서 복사, 개발용·시험용은 뺌)
    src/easywinwork/   프로그램 코드
    screenmaps/        화면 지도(학습 폴더 learned/ 는 뺌)
    EasyWinWork_실행.bat, 0_먼저_읽어보세요.txt, 보안팀_자료.md
    python32/          (선택, --x86-python) 32bit 워커용 Python. 32bit 프로그램을 조작해야 할 때만.

사전 준비: doc/EasyWinProbe/python(임베디드 3.12.8 64bit, HANDOFF 7장)과 .venv(uv sync)가 있어야 한다.
Claude CLI(claude_agent_sdk/_bundled, 약 295MB)는 기본으로 넣는다. 대상 PC에 claude CLI가 따로 설치돼 있으면 --no-cli로 뺄 수 있다.
데이터(data/: 대화 기록·설정·규칙 사전)는 넣지 않는다. 처음 실행할 때 만들어진다. API 키·로그인 정보도 넣지 않는다.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import os
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EMB = ROOT / "doc" / "EasyWinProbe" / "python"
SITE = ROOT / ".venv" / "Lib" / "site-packages"
TOP = "EasyWinWork"

# site-packages에서 빼는 것: 개발·시험 도구, 설명 파일, 그림 소스
SKIP_TOP = {"pytest", "_pytest", "pluggy", "iniconfig", "pip", "setuptools", "pkg_resources", "wheel", "pygments",
            "_editable_impl_easywinwork.pth", "easywinwork.pth", "PyWin32.chm", "__pycache__", "colorama"}
SKIP_TOP_PREFIX = ("pytest-", "pluggy-", "iniconfig-", "pip-", "setuptools-", "wheel-", "pygments-", "colorama-",
                   "easywinwork-")
# PySide6 안에서 빼는 것(디자이너·도움말·언어 도구·번역·개발 헤더)
PYSIDE_SKIP_NAMES = {"translations", "include", "typesystems", "glue", "scripts", "examples", "metatypes",
                     "assistant.exe", "designer.exe", "linguist.exe", "lupdate.exe", "lrelease.exe", "qmlls.exe",
                     "qmllint.exe", "qmlformat.exe", "qmlcachegen.exe", "qmltyperegistrar.exe", "svgtoqml.exe",
                     "pyside6-designer.exe", "balsam.exe", "balsamui.exe", "qsb.exe", "rcc.exe", "uic.exe",
                     "qtdiag.exe", "qmlimportscanner.exe", "qmltestrunner.exe", "lconvert.exe", "qdbus.exe",
                     "qtpaths.exe", "qmake.exe", "tracegen.exe", "qdbuscpp2xml.exe", "qdbusxml2cpp.exe"}
PYSIDE_SKIP_PREFIX = ("Qt6Designer", "Qt6Help", "Qt6Test", "Qt6Sql", "Qt6Quick3D", "Qt63D", "Qt6Pdf", "Qt6Location",
                      "Qt6Charts", "Qt6DataVis", "Qt6WebEngine", "Qt6Multimedia", "Qt6Bluetooth", "Qt6Nfc", "Qt6Sensors",
                      "Qt6SerialPort", "Qt6RemoteObjects", "Qt6Scxml", "Qt6TextToSpeech", "Qt6VirtualKeyboard")
PYSIDE_SKIP_SUFFIX = (".pyi", ".qmltypes")
PYSIDE_SKIP_DIRS = {"designer", "qmltooling", "sqldrivers"}  # plugins 아래

PTH = "python312.zip\n.\nLib\\site-packages\n..\\src\nimport site\n"  # src 를 경로에 넣는다(-m easywinwork 용)

LAUNCHER = r"""@echo off
chcp 65001 >nul
title EasyWinWork
cd /d "%~dp0"
set "PYTHONIOENCODING=utf-8"
set "PYTHONDONTWRITEBYTECODE=1"
python\python.exe -m easywinwork gui %*
if errorlevel 1 pause
"""

WEB_BAT = r"""@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PYTHONIOENCODING=utf-8"
echo 브라우저 확장이 AI 프로그램과 대화하도록 호스트를 등록합니다(현재 사용자만, 관리자 권한 불필요).
python\python.exe -m easywinwork.web.install --install
echo.
echo 이어서 브라우저에서 확장을 설치하세요: 웹확장_설치안내.md 참고 (확장 폴더: %~dp0webext)
pause
"""

README = """EasyWinWork — 처음 읽어 보세요
==============================

이 프로그램은 AI가 업무 프로그램(Fiti 등)의 창을 대신 조작해 입력·조회를 도와 줍니다.
설치가 필요 없습니다. 압축을 풀고 EasyWinWork_실행.bat 를 더블클릭하세요.

1. 압축 풀기
   - 쓰기 권한이 있는 폴더(예: 바탕화면, 문서)에 풉니다. Program Files 같은 곳은 피하세요.
   - 폴더 경로에 한글·공백이 있어도 됩니다.
2. 실행
   - EasyWinWork_실행.bat 를 더블클릭. 처음에는 Windows 보안 경고가 뜰 수 있습니다(서명 안 된 프로그램).
   - 회사 보안 프로그램이 막으면 우회하지 말고 보안팀에 허용을 요청하세요(보안팀_자료.md 참고).
3. AI 로그인
   - Claude 구독 로그인(Claude CLI) 또는 API 키를 씁니다. 키는 Windows 자격 증명 관리자에만 저장되고
     이 폴더의 파일·로그에는 남지 않습니다. API 키 저장: python\\python.exe -m easywinwork set-key
4. 사용
   - 화면 왼쪽 위 "대상 선택"에서 조작할 프로그램 창을 고르고, 채팅으로 요청합니다.
   - 등록·저장·삭제 같은 되돌리기 어려운 동작은 항상 사용자의 승인 카드가 나옵니다.
   - 긴급 중지: Ctrl+Alt+Q 또는 화면의 중지 버튼.
5. 저장되는 것
   - data\\ 폴더: 대화 기록, 설정, 규칙 사전, 작업 로그. 지우면 처음 상태가 됩니다.
   - screenmaps\\<프로그램>\\learned\\ : 사용자가 알려 준 칸 이름.
6. 브라우저(크롬·엣지) 화면을 정확히 읽고 싶으면
   - 웹확장_등록.bat 를 실행하고 웹확장_설치안내.md 대로 확장을 설치하세요. 설치하지 않아도 브라우저는 일반 모드(정확도 보통)로 조작됩니다.
7. 32bit 프로그램을 조작해야 하면
   - python32\\ 폴더(32bit 임베디드 Python)를 함께 받은 경우에만 가능합니다. 담당자에게 문의하세요.

문제가 생기면 data\\logs\\ 폴더의 파일(화면 글자가 들어 있을 수 있으니 확인 후)을 담당자에게 보내 주세요.
"""

SECURITY = ROOT / "doc" / "SECURITY_BRIEFING.md"
WEB_DOC = ROOT / "doc" / "WEB_EXTENSION.md"


def skip_site(rel: Path) -> bool:
    parts = rel.parts
    top = parts[0]
    if top in SKIP_TOP or top.startswith(SKIP_TOP_PREFIX) or "__pycache__" in parts or rel.suffix in (".pyc", ".pyo"):
        return True
    if top == "PySide6" and len(parts) >= 2:
        n = parts[1]
        if n in PYSIDE_SKIP_NAMES or n.startswith(PYSIDE_SKIP_PREFIX) or n.endswith(PYSIDE_SKIP_SUFFIX):
            return True
        if parts[1] == "plugins" and len(parts) >= 3 and parts[2] in PYSIDE_SKIP_DIRS:
            return True
        if rel.suffix == ".pyi" or rel.name.endswith(".qmltypes"):
            return True
    return False


def crlf(data: bytes) -> bytes:
    return data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")


def collect(no_cli: bool, x86: Path | None) -> list[tuple[Path | bytes, str]]:
    items: list[tuple[Path | bytes, str]] = []
    if not (EMB / "python.exe").is_file():
        raise SystemExit(f"임베디드 Python이 없습니다: {EMB} (HANDOFF 7장)")
    if not (SITE / "PySide6" / "QtQuick.pyd").is_file():
        raise SystemExit(".venv에 PySide6(QtQuick)가 없습니다. 먼저 uv sync")
    # 1) 임베디드 Python 본체(검사기용으로 넣어 둔 site-packages는 빼고 .venv에서 새로 채운다)
    for p in sorted(EMB.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(EMB)
        if rel.parts[:2] == ("Lib", "site-packages") or "__pycache__" in rel.parts or rel.name == "python312._pth":
            continue
        items.append((p, f"{TOP}/python/{rel.as_posix()}"))
    items.append((PTH.encode("ascii"), f"{TOP}/python/python312._pth"))
    # 2) 라이브러리
    for p in sorted(SITE.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(SITE)
        if skip_site(rel):
            continue
        if no_cli and rel.parts[:2] == ("claude_agent_sdk", "_bundled"):
            continue
        items.append((p, f"{TOP}/python/Lib/site-packages/{rel.as_posix()}"))
    # 3) 프로그램 코드와 화면 지도
    for p in sorted((ROOT / "src" / "easywinwork").rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts and p.suffix not in (".pyc", ".pyo"):
            items.append((p, f"{TOP}/src/easywinwork/{p.relative_to(ROOT / 'src' / 'easywinwork').as_posix()}"))
    for p in sorted((ROOT / "screenmaps").rglob("*")):
        rel = p.relative_to(ROOT / "screenmaps")
        if p.is_file() and "learned" not in rel.parts and "__pycache__" not in rel.parts:
            items.append((p, f"{TOP}/screenmaps/{rel.as_posix()}"))
    for p in sorted((ROOT / "webext").rglob("*")):  # 브라우저 확장(웹 어댑터)
        if p.is_file() and "__pycache__" not in p.parts:
            items.append((p, f"{TOP}/webext/{p.relative_to(ROOT / 'webext').as_posix()}"))
    # 4) 안내문·실행 파일
    items.append((crlf(LAUNCHER.encode("utf-8")), f"{TOP}/EasyWinWork_실행.bat"))
    items.append((crlf(WEB_BAT.encode("utf-8")), f"{TOP}/웹확장_등록.bat"))
    items.append((crlf(README.encode("utf-8")), f"{TOP}/0_먼저_읽어보세요.txt"))
    if WEB_DOC.is_file():
        items.append((WEB_DOC, f"{TOP}/웹확장_설치안내.md"))
    if SECURITY.is_file():
        items.append((SECURITY, f"{TOP}/보안팀_자료.md"))
    # 5) 선택: 32bit 워커 Python
    if x86:
        if not (x86 / "python.exe").is_file():
            raise SystemExit(f"32bit Python이 없습니다: {x86}")
        for p in sorted(x86.rglob("*")):
            if p.is_file() and "__pycache__" not in p.parts:
                items.append((p, f"{TOP}/python32/{p.relative_to(x86).as_posix()}"))
    return items


def build(out_dir: Path, no_cli: bool = False, x86: Path | None = None, stamp: str | None = None) -> Path:
    items = collect(no_cli, x86)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = stamp or dt.date.today().strftime("%Y%m%d")
    name = f"EasyWinWork_{stamp}{'_nocli' if no_cli else ''}.zip"
    zp = out_dir / name
    if zp.exists():
        zp.unlink()
    manifest = []
    with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for src, arc in items:
            data = src if isinstance(src, bytes) else None
            zi = zipfile.ZipInfo(arc, date_time=(2026, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.flag_bits |= 0x800  # 파일 이름은 UTF-8
            if data is None:
                zi.date_time = dt.datetime.fromtimestamp(Path(src).stat().st_mtime).timetuple()[:6]
                if zi.date_time[0] < 1980:
                    zi.date_time = (1980, 1, 1, 0, 0, 0)
                with open(src, "rb") as f, z.open(zi, "w") as w:
                    h = hashlib.sha256()
                    while chunk := f.read(1 << 20):
                        h.update(chunk)
                        w.write(chunk)
                manifest.append(f"{h.hexdigest()}  {arc}")
            else:
                z.writestr(zi, data)
                manifest.append(f"{hashlib.sha256(data).hexdigest()}  {arc}")
        mi = zipfile.ZipInfo(f"{TOP}/파일목록_SHA256.txt", date_time=(2026, 1, 1, 0, 0, 0))
        mi.flag_bits |= 0x800
        z.writestr(mi, "\n".join(manifest).encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
    return zp


def main() -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "dist"))
    ap.add_argument("--no-cli", action="store_true", help="Claude CLI(약 295MB)를 넣지 않는다")
    ap.add_argument("--x86-python", default=None, help="32bit 임베디드 Python 폴더(선택)")
    a = ap.parse_args()
    zp = build(Path(a.out), a.no_cli, Path(a.x86_python) if a.x86_python else None)
    mb = zp.stat().st_size / 1e6
    print(f"만들었습니다: {zp} ({mb:.0f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

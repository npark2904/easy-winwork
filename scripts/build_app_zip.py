"""사내 PC 배포용 EasyWinWork 패키지(zip)를 만든다. 설치 없이 풀어서 쓰는 방식.

    uv run python scripts/build_app_zip.py [--out release] [--with-cli] [--keep-source] [--x86-python 폴더]

구성(zip 안의 맨 위 폴더 EasyWinWork/. 사용자가 보는 것은 EasyWinWork.exe·읽어보세요.txt 둘뿐이고 나머지는 app/ 안):
    python/            임베디드 Python 3.12(64bit) + 필요한 라이브러리(.venv에서 복사, 개발용·시험용·안 쓰는 Qt 부품은 뺌)
    src/easywinwork/   프로그램 코드 — 릴리즈는 .py 소스 없이 컴파일된 .pyc만 넣는다(--keep-source로 소스 포함)
    screenmaps/        화면 지도(학습 폴더 learned/ 는 뺌)
    (맨 위) EasyWinWork.exe(런처, csc.exe로 빌드), 읽어보세요.txt / (app 안) 문서/보안팀_자료.md 등
    python32/          (선택, --x86-python) 32bit 워커용 Python. 32bit 프로그램을 조작해야 할 때만.

사전 준비: doc/EasyWinProbe/python(임베디드 3.12.8 64bit, HANDOFF 7장)과 .venv(uv sync)가 있어야 한다.
AI 연결 프로그램(CLI)은 넣지 않는다: 첫 실행의 설정 마법사가 공식 주소에서 받아 data/cli/에 설치한다(N7). 내려받기를 못 하는 PC에만
--with-cli로 Claude CLI(claude_agent_sdk/_bundled, 약 295MB)를 넣는다.
이미 있는 release/EasyWinWork/app/data(대화 기록·설정·설치한 CLI)는 실행 폴더를 새로 풀어도 남긴다.
데이터(data/: 대화 기록·설정·규칙 사전)는 넣지 않는다. 처음 실행할 때 만들어진다. API 키·로그인 정보도 넣지 않는다.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import importlib.util
import marshal
import os
import subprocess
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
# 릴리즈 용량 줄이기: 화면은 Basic 스타일만 쓰므로 다른 Qt Quick 스타일·애니메이션·테스트용 부품과 소프트웨어 OpenGL(D3D11 사용)을 뺀다
PYSIDE_SLIM_PREFIX = ("Qt6QuickControls2Fusion", "Qt6QuickControls2Imagine", "Qt6QuickControls2Material",
                      "Qt6QuickControls2Universal", "Qt6QuickControls2FluentWinUI3", "Qt6QuickControls2Windows",
                      "Qt6QuickControls2Native", "Qt6QuickNativeStyle", "Qt6LabsStyleKit", "Qt6Lottie", "Qt6QuickParticles",
                      "Qt6QuickTimeline", "Qt6QuickVectorImageGenerator", "Qt6QuickVectorImageHelpers", "Qt6QuickTest",
                      "Qt6QuickWidgets", "Qt6SvgWidgets", "Qt6UiTools", "Qt6QmlDesignSupport", "Qt6OpenGLWidgets", "Qt6Xml",
                      "Qt6Concurrent", "Qt6LabsWavefrontMesh", "Qt6LabsAnimation", "opengl32sw",
                      "QtDesigner", "QtHelp", "QtLabsStyleKit", "QtOpenGLWidgets", "QtQuickTest", "QtQuickWidgets", "QtSql", "QtSvgWidgets",
                      "QtTest", "QtUiTools", "QtXml", "QtConcurrent", "QtDBus", "QtQmlFeatures")
PYSIDE_SLIM_QML_CONTROLS = {"Fusion", "Imagine", "Material", "Universal", "FluentWinUI3", "Windows", "Native", "designer"}
SKIP_TOP_SLIM = {"isapi", "adodbapi"}  # pywin32 부속(IIS·ADO). pythonwin/은 win32ui(pywinauto가 씀)가 있어 둔다
PYSIDE_SKIP_PREFIX = ("Qt6Designer", "Qt6Help", "Qt6Test", "Qt6Sql", "Qt6Quick3D", "Qt63D", "Qt6Pdf", "Qt6Location",
                      "Qt6Charts", "Qt6DataVis", "Qt6WebEngine", "Qt6Multimedia", "Qt6Bluetooth", "Qt6Nfc", "Qt6Sensors",
                      "Qt6SerialPort", "Qt6RemoteObjects", "Qt6Scxml", "Qt6TextToSpeech", "Qt6VirtualKeyboard")
PYSIDE_SKIP_SUFFIX = (".pyi", ".qmltypes")
PYSIDE_SKIP_DIRS = {"designer", "qmltooling", "sqldrivers"}  # plugins 아래

PTH = "python312.zip\n.\nLib\\site-packages\n..\\src\nimport site\n"  # src 를 경로에 넣는다(-m easywinwork 용)

LAUNCHER = r"""@echo off
rem EasyWinWork 실행: 이 파일 하나만 더블클릭하면 됩니다(창 고르기·채팅·승인이 모두 한 프로그램 안에 있음).
cd /d "%~dp0app"
set "PYTHONIOENCODING=utf-8"
set "PYTHONDONTWRITEBYTECODE=1"
start "" "python\pythonw.exe" -m easywinwork gui %*
"""

LAUNCHER_SRC = ROOT / "scripts" / "launcher" / "EasyWinWork.cs"
CSC = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Microsoft.NET" / "Framework64" / "v4.0.30319" / "csc.exe"
BUILD_TMP = ROOT / ".tmp" / "launcher"


def build_launcher() -> bytes | None:
    """EasyWinWork.exe(런처)를 Windows 기본 컴파일러 csc.exe로 만든다. csc.exe가 없으면 None(그러면 .bat을 넣는다)."""
    if not CSC.is_file() or not LAUNCHER_SRC.is_file():
        return None
    BUILD_TMP.mkdir(parents=True, exist_ok=True)
    out = BUILD_TMP / "EasyWinWork.exe"
    ico = BUILD_TMP / "app.ico"
    args = [str(CSC), "/nologo", "/target:winexe", "/optimize+", "/platform:anycpu", "/r:System.Windows.Forms.dll",
            f"/out:{out}", str(LAUNCHER_SRC)]
    if make_icon(ico):
        args.insert(-1, f"/win32icon:{ico}")
    r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0 or not out.is_file():
        raise SystemExit("런처 빌드 실패:\n" + r.stdout + r.stderr)
    return out.read_bytes()


def make_icon(dst: Path) -> bool:
    """프로그램 아이콘(파란 둥근 사각형 + E)을 PNG 내장 .ico로 만든다. PySide6가 없으면 아이콘 없이 간다."""
    try:
        from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
        from PySide6.QtGui import QColor, QFont, QPainter, QPixmap
        from PySide6.QtWidgets import QApplication
    except Exception:  # noqa: BLE001
        return False
    # 같은 프로세스(자동 시험)에서 이어 쓰므로 창 부품까지 되는 QApplication을 만들고, 화면 없는 설정은 남기지 않는다.
    had = os.environ.get("QT_QPA_PLATFORM")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    try:
        app = QApplication.instance() or QApplication([])
    finally:
        if had is None:
            os.environ.pop("QT_QPA_PLATFORM", None)
    images = []
    for size in (256, 48, 32, 16):
        pm = QPixmap(size, size)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(QColor("#2f6fed"))
        p.setPen(Qt.PenStyle.NoPen)
        m = size * 4 / 64
        p.drawRoundedRect(m, m, size - 2 * m, size - 2 * m, size * 14 / 64, size * 14 / 64)
        p.setPen(QColor("white"))
        f = QFont("Malgun Gothic")
        f.setPixelSize(int(size * 0.5))
        f.setBold(True)
        p.setFont(f)
        p.drawText(pm.rect(), Qt.AlignmentFlag.AlignCenter, "E")
        p.end()
        ba = QByteArray()
        buf = QBuffer(ba)
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        pm.save(buf, "PNG")
        images.append((size, bytes(ba)))
    head = (0).to_bytes(2, "little") + (1).to_bytes(2, "little") + len(images).to_bytes(2, "little")
    offset = 6 + 16 * len(images)
    entries, blobs = b"", b""
    for size, data in images:
        entries += bytes([size % 256, size % 256, 0, 0]) + (1).to_bytes(2, "little") + (32).to_bytes(2, "little")
        entries += len(data).to_bytes(4, "little") + (offset + len(blobs)).to_bytes(4, "little")
        blobs += data
    dst.write_bytes(head + entries + blobs)
    del app
    return True


def compile_pyc(path: Path, rel: str) -> bytes:
    """소스 없이 쓰는 .pyc(검사 없는 해시 방식). 파일 이름은 상대 경로로 넣어 개발 PC 경로가 남지 않게 한다."""
    src = path.read_bytes()
    code = compile(src, rel, "exec", dont_inherit=True, optimize=0)
    flags = (0b01).to_bytes(4, "little")  # 해시 기반 + 원본 검사 안 함(UNCHECKED_HASH)
    return importlib.util.MAGIC_NUMBER + flags + importlib.util.source_hash(src) + marshal.dumps(code)


WEB_BAT = r"""@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PYTHONIOENCODING=utf-8"
echo 브라우저 확장이 AI 프로그램과 대화하도록 호스트를 등록합니다(현재 사용자만, 관리자 권한 불필요).
python\python.exe -m easywinwork.web.install --install
echo.
echo 이어서 브라우저에서 확장을 설치하세요: 문서\웹확장_설치안내.md 참고 (확장 폴더: %~dp0webext)
pause
"""

README = """EasyWinWork — 처음 읽어 보세요
==============================

AI가 업무 프로그램(Fiti 등)의 창을 대신 조작해 입력·조회를 도와 줍니다. 설치가 필요 없습니다.

1. 압축을 풉니다. 쓰기 권한이 있는 폴더(바탕화면·문서 등)에 푸세요. Program Files 같은 곳은 피하세요.
2. EasyWinWork.exe 를 더블클릭합니다. (이 파일 하나면 됩니다. 나머지는 app 폴더 안의 부품이니 지우거나 옮기지 마세요.)
   - Windows 보안 경고가 뜨면 "추가 정보 → 실행". 회사 보안 프로그램이 막으면 우회하지 말고 보안팀에 허용을 요청하세요(app\\문서\\보안팀_자료.md).
3. 처음 한 번: 설정 마법사가 뜹니다. 쓸 AI(Claude 또는 Gemini)를 고르고 "설치"를 누르면 연결 프로그램을 인터넷에서 받습니다(약 300MB, 한 번만).
   설치가 끝나면 "로그인"을 눌러 그 AI의 구독 계정으로 로그인합니다(브라우저가 열립니다). 나중에 바꾸려면 화면 왼쪽 아래 "설정".
4. 입력창 위의 "＋ 창 추가"(또는 입력창에서 @)로 AI가 쓸 창을 고르고(읽기만 하려면 "참조", 입력까지 맡기려면 "조작"), 채팅으로 요청합니다. 창은 여러 개를 동시에 쓸 수 있습니다.
   - 등록·저장·삭제 같은 되돌리기 어려운 동작은 항상 승인 카드가 먼저 나옵니다.
   - 긴급 중지: 화면의 중지 버튼, AI 작업 중 Esc(한 번은 확인 창, 빠르게 5번은 바로 중지), 또는 Ctrl+Alt+Q.
5. 대화에서 알려 준 칸 이름·용어는 AI가 저장을 제안하고, 승인하면 다음부터 기억합니다(설정에서 확인·삭제 가능).

저장되는 것: app\\data\\ (대화 기록·설정·규칙 사전·로그). 지우면 처음 상태가 됩니다. 키·비밀번호는 저장하지 않습니다.
문제가 있으면 app\\data\\logs\\ 의 파일(화면 글자가 들어 있을 수 있으니 확인 후)을 담당자에게 보내 주세요.
브라우저(크롬·엣지) 정밀 조작용 확장은 선택 사항입니다: app\\문서\\웹확장_설치안내.md
"""

SECURITY = ROOT / "doc" / "SECURITY_BRIEFING.md"
WEB_DOC = ROOT / "doc" / "WEB_EXTENSION.md"


def skip_site(rel: Path, slim: bool = True) -> bool:
    parts = rel.parts
    top = parts[0]
    if slim and top in SKIP_TOP_SLIM:
        return True
    if slim and top == "PySide6" and len(parts) >= 2:
        if parts[1].startswith(PYSIDE_SLIM_PREFIX):
            return True
        if len(parts) >= 5 and parts[1] == "qml" and parts[2:4] == ("QtQuick", "Controls") and parts[4] in PYSIDE_SLIM_QML_CONTROLS:
            return True
        if len(parts) >= 4 and parts[1] == "qml" and parts[2:4] == ("QtQuick", "NativeStyle"):
            return True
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


def collect(with_cli: bool, x86: Path | None, keep_source: bool = False) -> list[tuple[Path | bytes, str]]:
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
        items.append((p, f"{TOP}/app/python/{rel.as_posix()}"))
    items.append((PTH.encode("ascii"), f"{TOP}/app/python/python312._pth"))
    # 2) 라이브러리
    for p in sorted(SITE.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(SITE)
        if skip_site(rel, slim=not keep_source):
            continue
        if not with_cli and rel.parts[:2] == ("claude_agent_sdk", "_bundled"):
            continue
        items.append((p, f"{TOP}/app/python/Lib/site-packages/{rel.as_posix()}"))
    # 3) 프로그램 코드와 화면 지도
    pkg = ROOT / "src" / "easywinwork"
    for p in sorted(pkg.rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts and p.suffix not in (".pyc", ".pyo"):
            rel = p.relative_to(pkg).as_posix()
            if p.suffix == ".py" and not keep_source:  # 릴리즈: 소스 대신 컴파일본(.pyc)만
                items.append((compile_pyc(p, f"easywinwork/{rel}"), f"{TOP}/app/src/easywinwork/{rel}c"))
            else:
                items.append((p, f"{TOP}/app/src/easywinwork/{rel}"))
    for p in sorted((ROOT / "screenmaps").rglob("*")):
        rel = p.relative_to(ROOT / "screenmaps")
        if p.is_file() and "learned" not in rel.parts and "__pycache__" not in rel.parts:
            items.append((p, f"{TOP}/app/screenmaps/{rel.as_posix()}"))
    for p in sorted((ROOT / "webext").rglob("*")):  # 브라우저 확장(웹 어댑터)
        if p.is_file() and "__pycache__" not in p.parts:
            items.append((p, f"{TOP}/app/webext/{p.relative_to(ROOT / 'webext').as_posix()}"))
    # 4) 안내문·실행 파일
    exe = build_launcher()
    if exe is not None:
        items.append((exe, f"{TOP}/EasyWinWork.exe"))
    else:
        print("경고: csc.exe가 없어 EasyWinWork.bat으로 대신합니다.")
        items.append((crlf(LAUNCHER.encode("utf-8")), f"{TOP}/EasyWinWork.bat"))
    items.append((crlf(WEB_BAT.encode("utf-8")), f"{TOP}/app/웹확장_등록.bat"))
    items.append((crlf(README.encode("utf-8")), f"{TOP}/읽어보세요.txt"))
    if WEB_DOC.is_file():
        items.append((WEB_DOC, f"{TOP}/app/문서/웹확장_설치안내.md"))
    if SECURITY.is_file():
        items.append((SECURITY, f"{TOP}/app/문서/보안팀_자료.md"))
    # 5) 선택: 32bit 워커 Python
    if x86:
        if not (x86 / "python.exe").is_file():
            raise SystemExit(f"32bit Python이 없습니다: {x86}")
        for p in sorted(x86.rglob("*")):
            if p.is_file() and "__pycache__" not in p.parts:
                items.append((p, f"{TOP}/app/python32/{p.relative_to(x86).as_posix()}"))
    return items


def build(out_dir: Path, with_cli: bool = False, x86: Path | None = None, stamp: str | None = None,
          keep_source: bool = False) -> Path:
    items = collect(with_cli, x86, keep_source)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = stamp or dt.date.today().strftime("%Y%m%d")
    name = f"EasyWinWork_{stamp}{'_with_cli' if with_cli else ''}.zip"
    zp = out_dir / name
    if zp.exists():
        zp.unlink()
    manifest = []
    with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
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
        mi = zipfile.ZipInfo(f"{TOP}/app/파일목록_SHA256.txt", date_time=(2026, 1, 1, 0, 0, 0))
        mi.flag_bits |= 0x800
        z.writestr(mi, "\n".join(manifest).encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
    return zp


def make_tree(zp: Path, out_dir: Path) -> Path:
    """zip을 풀어 바로 실행해 볼 수 있는 폴더(release/EasyWinWork)를 만든다. 기존 폴더는 지우고 새로 만들되,
    사용자의 app/data(대화 기록·설정·설치한 CLI)는 남긴다. data를 옮길 수 없으면(앱 실행 중) 아무것도 지우지 않고 멈춘다."""
    import shutil

    tree = out_dir / TOP
    data, keep = tree / "app" / "data", out_dir / ".data_keep"
    if keep.exists():
        raise SystemExit(f"지난번에 옮겨 둔 사용자 데이터가 남아 있습니다. 확인한 뒤 옮기거나 지우세요: {keep}")
    if data.is_dir():
        try:
            data.rename(keep)
        except OSError as e:
            raise SystemExit(f"사용자 데이터를 옮길 수 없습니다. EasyWinWork를 닫고 다시 실행하세요: {data} ({e})") from e
    try:
        shutil.rmtree(tree, ignore_errors=True)
        with zipfile.ZipFile(zp) as z:
            z.extractall(out_dir)
    finally:
        if keep.is_dir():
            (tree / "app").mkdir(parents=True, exist_ok=True)
            keep.rename(tree / "app" / "data")
    return tree


def main() -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "release"))
    ap.add_argument("--no-tree", action="store_true", help="풀린 폴더는 만들지 않고 zip만")
    ap.add_argument("--with-cli", action="store_true", help="Claude CLI(약 295MB)를 함께 넣는다(기본은 첫 실행 때 내려받기)")
    ap.add_argument("--keep-source", action="store_true", help="소스(.py)를 그대로 넣고 Qt 부품도 줄이지 않는다(개발 확인용)")
    ap.add_argument("--x86-python", default=None, help="32bit 임베디드 Python 폴더(선택)")
    a = ap.parse_args()
    zp = build(Path(a.out), a.with_cli, Path(a.x86_python) if a.x86_python else None, keep_source=a.keep_source)
    mb = zp.stat().st_size / 1e6
    print(f"만들었습니다: {zp} ({mb:.0f} MB)")
    if not a.no_tree:
        print("실행 폴더:", make_tree(zp, Path(a.out)), "→ EasyWinWork.exe")
    return 0


if __name__ == "__main__":
    sys.exit(main())

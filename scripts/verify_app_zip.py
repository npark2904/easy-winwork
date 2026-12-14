"""build_app_zip.py가 만든 zip을 새 폴더에 풀어서 실제로 뜨는지 확인한다.

    uv run python scripts/verify_app_zip.py <zip> [--keep]

확인(풀어 낸 폴더의 임베디드 Python으로 실행, 개발 .venv는 쓰지 않는다):
  1. 필요한 라이브러리를 모두 불러올 수 있다(PySide6 Quick, pywin32, pywinauto, yaml, pydantic, SDK 등)
  2. GUI(QML 화면)가 오류 없이 뜨고 한 장 그려진다(offscreen, 창을 띄우지 않음)
  3. 워커가 따로 뜨고 ping에 답하며 종료된다
  4. (CLI를 넣은 zip만) 번들 Claude CLI가 --version에 답한다
  5. 코드·화면 지도에 개발 PC의 경로·학습 파일·데이터가 섞여 들어가지 않았다
끝나면 풀어 낸 폴더는 지운다(--keep이면 남김).
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

CHECK_IMPORTS = r"""
import importlib, sys
mods = ["easywinwork", "PySide6.QtCore", "PySide6.QtGui", "PySide6.QtWidgets", "PySide6.QtQml", "PySide6.QtQuick",
        "PySide6.QtQuickControls2", "win32api", "win32gui", "pywinauto", "comtypes", "yaml", "pydantic",
        "claude_agent_sdk", "openpyxl", "pypdf", "easywinwork.web.host", "easywinwork.web.install"]
bad = []
for m in mods:
    try:
        importlib.import_module(m)
    except Exception as e:
        bad.append("%s: %s: %s" % (m, type(e).__name__, e))
print("PYTHON", sys.version.split()[0], sys.maxsize > 2**32 and "64bit" or "32bit")
print("EXE", sys.executable)
import easywinwork
print("PKG", easywinwork.__file__)
if bad:
    print("IMPORT_FAIL"); print("\n".join(bad)); sys.exit(1)
print("IMPORT_OK")
"""

CHECK_GUI = r"""
import os, sys, tempfile, time
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QUICK_BACKEND"] = "software"
from pathlib import Path
from PySide6.QtCore import QCoreApplication
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtWidgets import QApplication
from easywinwork.agent.history import HistoryStore
from easywinwork.agent.settings import Settings
from easywinwork.app.controller import ChatController
from easywinwork.app.main import App
QQuickStyle.setStyle("Basic")
app = QApplication([])
tmp = Path(tempfile.mkdtemp(prefix="eww-verify-"))
ctl = ChatController(settings=Settings(), store=HistoryStore(tmp / "h.db"), settings_path=tmp / "s.json", rules_path=tmp / "r.json")
gui = App(controller=ctl, tray=False)
gui.window.resize(1100, 760)
ctl.loadDemo()
for _ in range(40):
    QCoreApplication.processEvents(); time.sleep(0.02)
img = gui.window.grabWindow()
bad = [w for w in gui.qml_warnings if any(b in w for b in ("TypeError", "ReferenceError", "unavailable", "is not a type", "Cannot ", "is not defined"))]
print("GUI", img.width(), img.height(), "warnings", len(bad))
for b in bad[:5]:
    print(b)
ctl.shutdown()
sys.stdout.flush()
os._exit(0 if (img.width() > 800 and not bad) else 1)
"""

CHECK_RUNPY = r"""
import os, sys, tempfile
from pathlib import Path
from openpyxl import Workbook
from easywinwork.agent.pyrun import PythonRunner
tmp = Path(tempfile.mkdtemp(prefix="eww-runpy-"))
wb = Workbook(); wb.active.append(["a", "b"]); wb.active.append([1, 2]); wb.save(tmp / "att1.xlsx")
r = PythonRunner(tmp)
res = r.run("import openpyxl\nws = openpyxl.load_workbook('att1.xlsx').active\nprint(ws['B2'].value)\nopen('out/x.txt','w').write('ok')", 60)
print("RUN", res.ok, repr(res.stdout.strip()), res.new_files, res.error, repr(res.stderr[-600:]))
bad = r.run("import ctypes", 30)
print("BLOCKED", (not bad.ok) and "ctypes" in bad.stderr)
sys.stdout.flush()
os._exit(0 if (res.ok and res.stdout.strip() == "2" and res.new_files and not bad.ok) else 1)
"""

CHECK_WORKER = r"""
import os, sys
from easywinwork.automation.client import launch_worker
c = launch_worker("normal", "mockapp", hotkey=False)
try:
    print("PING", c.request("ping"))
    st = c.request("status")
    print("STATUS", sorted(st.keys())[:6])
finally:
    c.close()
print("WORKER_OK")
sys.stdout.flush()
os._exit(0)
"""


def run(py: Path, code: str, root: Path, timeout=120, env_extra=None):
    import os
    env = dict(os.environ)
    for k in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "PYTHONSTARTUP"):
        env.pop(k, None)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.update(env_extra or {})
    return subprocess.run([str(py), "-c", code], cwd=str(root), capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout, stdin=subprocess.DEVNULL, env=env)


def check_launcher(top: Path, log=print) -> list[str]:
    """맨 위의 EasyWinWork.exe(없으면 .bat)를 실제로 실행해(화면 없이 offscreen) 프로세스가 뜨고 오류 로그가 비어 있는지 본다. 띄운 프로세스는 pid로만 끈다."""
    import os
    import time

    bat = top / "EasyWinWork.exe"
    if not bat.is_file():
        bat = top / "EasyWinWork.bat"
    top_files = sorted(p.name for p in top.iterdir())
    if not bat.is_file():
        return ["EasyWinWork.exe가 없다"]
    if len(top_files) != 3 or "app" not in top_files:
        return ["맨 위 폴더에는 EasyWinWork.exe·읽어보세요.txt·app 만 있어야 한다: %s" % top_files]
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
    cmd = [str(bat), "--demo"] if bat.suffix == ".exe" else ["cmd", "/c", str(bat), "--demo"]
    subprocess.run(cmd, env=env, cwd=str(top), stdin=subprocess.DEVNULL, timeout=30)
    pyw = str((top / "app" / "python" / "pythonw.exe")).lower()
    ps = ("Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -and $_.ExecutablePath.ToLower() -eq '%s' } "
          "| ForEach-Object { $_.ProcessId }" % pyw.replace("'", "''"))
    pids: list[int] = []
    for _ in range(12):  # 최대 약 12초 기다리며 프로세스 확인
        time.sleep(1)
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=30)
        pids = [int(x) for x in r.stdout.split() if x.strip().isdigit()]
        if pids and _ >= 5:
            break
    alive_after = []
    try:
        if pids:
            time.sleep(1)
            r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=30)
            alive_after = [int(x) for x in r.stdout.split() if x.strip().isdigit()]
    finally:
        for pid in pids:
            subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True)
    errlog = top / "app" / "data" / "logs" / "gui-stderr.txt"
    err = errlog.read_text(encoding="utf-8", errors="replace").strip() if errlog.is_file() else ""
    log("[6] 실행 파일(%s):" % bat.name, "프로세스 %d개 실행 중" % len(alive_after), "오류 로그 %d자" % len(err))
    out = []
    if not alive_after:
        out.append("%s을 실행했지만 프로그램이 떠 있지 않다. 오류 로그: " % bat.name + err[-800:])
    elif err:
        out.append("오류 로그에 내용이 있다: " + err[-800:])
    return out


def verify(zip_path: Path, keep: bool = False, log=print) -> list[str]:
    """실패한 항목 설명 목록(비어 있으면 모두 통과)."""
    fails: list[str] = []
    work = Path(tempfile.mkdtemp(prefix="eww-pkg-"))
    try:
        with zipfile.ZipFile(zip_path) as z:
            z.extractall(work)
        top = work / "EasyWinWork"
        root = top / "app"
        py = root / "python" / "python.exe"
        if not py.is_file():
            return ["python.exe가 없다"]
        has_cli = (root / "python" / "Lib" / "site-packages" / "claude_agent_sdk" / "_bundled" / "claude.exe").is_file()

        # 0) 섞여 들어가면 안 되는 것
        bad = []
        for p in root.rglob("*"):
            rel = p.relative_to(root).as_posix()
            if rel.startswith(("data/", "test_result/", "doc/", ".venv", "tests/", "mockapp/")) or "/learned/" in rel:
                bad.append(rel)
            if rel.startswith("src/") and p.suffix in (".py", ".pyc") and b"C:\\dev\\easy-winwork" in p.read_bytes():
                bad.append(rel + " (개발 PC 경로 포함)")
        py_src = [p.relative_to(root).as_posix() for p in (root / "src").rglob("*.py")]
        log("[0] 섞여 들어간 파일:", len(bad), "· src 안 .py 소스:", len(py_src))
        if bad:
            fails.append("들어가면 안 되는 파일:\n" + "\n".join(bad[:10]))

        r = run(py, CHECK_IMPORTS, root)
        log("[1] 라이브러리:", "IMPORT_OK" in r.stdout and "통과" or "실패")
        if "IMPORT_OK" not in r.stdout:
            fails.append("라이브러리 불러오기 실패:\n" + r.stdout[-1500:] + r.stderr[-1500:])
        elif "64bit" not in r.stdout or str(root).lower() not in r.stdout.lower():
            fails.append("풀어 낸 폴더의 Python이 아니다:\n" + r.stdout)

        r = run(py, CHECK_GUI, root, 180)
        log("[2] GUI:", (r.stdout.strip().splitlines() or ["?"])[-1])
        if r.returncode != 0 or "GUI " not in r.stdout:
            fails.append("GUI 실패:\n" + r.stdout[-1500:] + r.stderr[-1500:])

        r = run(py, CHECK_RUNPY, root, 120)
        log("[2b] 첨부 코드 실행기(run_python):", " ".join(r.stdout.strip().splitlines()[-2:]) or "?")
        if r.returncode != 0:
            fails.append("첨부 코드 실행기(run_python) 실패:\n" + r.stdout[-1500:] + r.stderr[-1500:])

        r = run(py, CHECK_WORKER, root, 90)
        log("[3] 워커:", (r.stdout.strip().splitlines() or ["?"])[-1])
        if "WORKER_OK" not in r.stdout:
            fails.append("워커 실패:\n" + r.stdout[-1500:] + r.stderr[-1500:])

        if has_cli:
            cli = root / "python" / "Lib" / "site-packages" / "claude_agent_sdk" / "_bundled" / "claude.exe"
            r = subprocess.run([str(cli), "--version"], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
            log("[4] Claude CLI:", r.stdout.strip() or r.stderr.strip()[:100])
            if r.returncode != 0:
                fails.append("번들 Claude CLI 실행 실패:\n" + r.stdout + r.stderr)
        else:
            # 앱이 내려받을 CLI 버전을 알 수 있어야 한다(번들을 빼도 SDK의 버전 기록은 남는다)
            r = run(py, "from easywinwork.agent.backends.claude_install import tested_version; print(tested_version())", root)
            log("[4] Claude CLI: 없음(첫 실행 때 받음, 버전 %s)" % (r.stdout.strip() or "?"))
            if r.returncode != 0 or not r.stdout.strip():
                fails.append("내려받을 CLI 버전을 알 수 없다:\n" + r.stdout[-800:] + r.stderr[-800:])

        fails += check_launcher(top)
    finally:
        if keep:
            log("풀어 낸 폴더:", work)
        else:
            import shutil
            shutil.rmtree(work, ignore_errors=True)
    return fails


def main() -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
    ap = argparse.ArgumentParser()
    ap.add_argument("zip")
    ap.add_argument("--keep", action="store_true")
    a = ap.parse_args()
    fails = verify(Path(a.zip), a.keep)
    if fails:
        print("\n실패:")
        for f in fails:
            print("-", f)
        return 1
    print("\n모두 통과")
    return 0


if __name__ == "__main__":
    sys.exit(main())

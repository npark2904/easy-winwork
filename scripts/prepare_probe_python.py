"""검사기의 임베디드 Python(doc/EasyWinProbe/python)에 GUI용 PySide6 축소본을 넣는다.

    uv run python scripts/prepare_probe_python.py

- 프로젝트 .venv에 설치된 PySide6-Essentials에서 QtCore/QtGui/QtWidgets와 Windows 플랫폼 플러그인만 복사한다
  (전체 213MB → 약 45MB). 버전은 .venv와 같다(cp312/abi3, 64bit).
- doc/EasyWinProbe/python 은 git에 넣지 않는 폴더라서, 새 PC에서는 HANDOFF 7장 → 이 스크립트 순서로 만든다.
- 다 넣은 뒤 임베디드 Python으로 창을 하나 띄웠다 닫아 동작을 확인한다.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EMB = ROOT / 'doc' / 'EasyWinProbe' / 'python'
DST = EMB / 'Lib' / 'site-packages'
SRC = ROOT / '.venv' / 'Lib' / 'site-packages'

KEEP = {
    'PySide6': [
        '__init__.py', '_config.py', '_git_pyside_version.py', 'py.typed',
        'QtCore.pyd', 'QtGui.pyd', 'QtWidgets.pyd', 'pyside6.abi3.dll',
        'Qt6Core.dll', 'Qt6Gui.dll', 'Qt6Widgets.dll',
        'msvcp140.dll', 'msvcp140_1.dll', 'msvcp140_2.dll', 'msvcp140_codecvt_ids.dll',
        'vcruntime140.dll', 'vcruntime140_1.dll', 'concrt140.dll',
        'plugins/platforms/qwindows.dll', 'plugins/styles/qmodernwindowsstyle.dll',
        'plugins/imageformats/qico.dll', 'plugins/imageformats/qpng.dll',
        'support/',
    ],
    'shiboken6': [
        '__init__.py', '_config.py', '_git_shiboken_module_version.py', 'py.typed',
        'Shiboken.pyd', 'shiboken6.abi3.dll',
        'msvcp140.dll', 'msvcp140_1.dll', 'msvcp140_2.dll', 'msvcp140_codecvt_ids.dll',
        'vcruntime140.dll', 'vcruntime140_1.dll', 'concrt140.dll',
    ],
}

CHECK = r'''
import sys
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QLabel
app = QApplication(sys.argv)
w = QLabel("검사기 GUI 확인"); w.show()
QTimer.singleShot(300, app.quit)
app.exec()
print("GUI_OK", app.style().name())
'''


def main() -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding='utf-8')
        except Exception:
            pass
    if not (EMB / 'python.exe').is_file():
        raise SystemExit(f'임베디드 Python이 없습니다: {EMB} (HANDOFF 7장 방법으로 먼저 만드세요)')
    if not (SRC / 'PySide6' / 'QtCore.pyd').is_file():
        raise SystemExit('.venv에 PySide6가 없습니다. 먼저 "uv sync"를 실행하세요.')
    total = 0
    for pkg, names in KEEP.items():
        out = DST / pkg
        shutil.rmtree(out, ignore_errors=True)
        for n in names:
            src = SRC / pkg / n
            if n.endswith('/'):
                if src.is_dir():
                    shutil.copytree(src, out / n, ignore=shutil.ignore_patterns('__pycache__', '*.pyi'))
                    total += sum(f.stat().st_size for f in (out / n).rglob('*') if f.is_file())
                continue
            if not src.is_file():
                continue  # 버전에 따라 없는 파일(qpng 등)은 건너뜀
            (out / n).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, out / n)
            total += src.stat().st_size
    print(f'PySide6 축소본 복사: {total / 1e6:.1f} MB → {DST}')
    r = subprocess.run([str(EMB / 'python.exe'), '-c', CHECK], capture_output=True, text=True,
                       encoding='utf-8', errors='replace', timeout=60)
    print(r.stdout.strip() or '(출력 없음)')
    if r.returncode != 0 or 'GUI_OK' not in r.stdout:
        print(r.stderr[-2000:])
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())

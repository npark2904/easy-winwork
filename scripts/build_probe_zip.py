"""사내 PC 배포용 검사기 v4 zip을 만든다.

    uv run python scripts/build_probe_zip.py [--out dist]

포함: 안내문, 검사_시작하기.bat(GUI), probe_gui.py, probe.py(읽기 검사 v3 기능), writetest.py(쓰기 테스트),
      고급_터미널용/(예전 방식 bat 2개), easywinwork/winpick/(창 고르기 부품, 저장소 src에서 복사),
      python/(임베디드 3.12.8 64bit + PySide6 축소본: scripts/prepare_probe_python.py로 먼저 준비)
제외: 검사결과/(이 PC에서 만든 결과), __pycache__, *.pyc

zip 안의 맨 위 폴더 이름은 EasyWinProbe_v4 이다. 한글 파일 이름은 UTF-8 표시(zip 규격 bit 11)로 저장되어
Windows 10 이상 탐색기의 "압축 풀기"에서 그대로 보인다.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'doc' / 'EasyWinProbe'
TOP = 'EasyWinProbe_v4'

FILES = [
    '0_먼저_읽어보세요.txt',
    '검사_시작하기.bat',
    'probe_gui.py',
    'probe.py',
    'writetest.py',
    '고급_터미널용/1_읽기검사.bat',
    '고급_터미널용/2_쓰기테스트.bat',
]
WINPICK = ROOT / 'src' / 'easywinwork' / 'winpick'
PKG_INIT = '"""검사기에 넣은 easywinwork 일부(창 고르기 부품만)."""\n'

SKIP_DIRS = {'__pycache__', '검사결과'}
SKIP_SUFFIX = {'.pyc', '.pyo'}


def crlf(data: bytes) -> bytes:
    return data.replace(b'\r\n', b'\n').replace(b'\n', b'\r\n')


def collect() -> list[tuple[Path, str]]:
    items = []
    for name in FILES:
        p = SRC / name
        if not p.is_file():
            raise SystemExit(f'빠진 파일: {p}')
        items.append((p, f'{TOP}/{name}'))
    for p in sorted(WINPICK.glob('*.py')):
        items.append((p, f'{TOP}/easywinwork/winpick/{p.name}'))
    py = SRC / 'python'
    if not (py / 'python.exe').is_file():
        raise SystemExit(f'임베디드 Python이 없습니다: {py} (HANDOFF 7장 방법으로 만드세요)')
    if not (py / 'Lib' / 'site-packages' / 'PySide6' / 'QtWidgets.pyd').is_file():
        raise SystemExit('검사기 Python에 PySide6가 없습니다. 먼저 "uv run python scripts/prepare_probe_python.py"')
    for p in sorted(py.rglob('*')):
        if not p.is_file():
            continue
        rel = p.relative_to(SRC)
        if SKIP_DIRS & set(rel.parts) or p.suffix in SKIP_SUFFIX:
            continue
        items.append((p, f'{TOP}/{rel.as_posix()}'))
    return items


def main(argv=None) -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding='utf-8')
        except Exception:
            pass
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default=str(ROOT / 'dist'))
    a = ap.parse_args(argv)
    out_dir = Path(a.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f'EasyWinProbe_v4_{dt.date.today():%Y%m%d}.zip'
    items = collect()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        z.writestr(f'{TOP}/easywinwork/__init__.py', PKG_INIT)
        for p, arc in items:
            data = p.read_bytes()
            if p.suffix in ('.txt', '.bat') and SRC in p.parents:
                data = crlf(data)  # 메모장·cmd용 줄바꿈
            z.writestr(arc, data)
    h = hashlib.sha256(out.read_bytes()).hexdigest()
    print(f'파일 {len(items) + 1}개 -> {out} ({out.stat().st_size / 1e6:.1f} MB)')
    print(f'SHA256 {h}')
    print(f'ZIP={out}')
    return 0


if __name__ == '__main__':
    sys.exit(main())

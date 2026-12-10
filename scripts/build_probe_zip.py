"""사내 PC 배포용 검사기 v4 zip을 만든다.

    uv run python scripts/build_probe_zip.py [--out dist]

포함: 안내문, 실행 bat 2개, probe.py(읽기 검사 v3 기능), writetest.py(쓰기 테스트), python/(임베디드 3.12.8 64bit)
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
    '1_검사_시작하기.bat',
    '2_쓰기_테스트하기.bat',
    'probe.py',
    'writetest.py',
]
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
    py = SRC / 'python'
    if not (py / 'python.exe').is_file():
        raise SystemExit(f'임베디드 Python이 없습니다: {py} (HANDOFF 7장 방법으로 만드세요)')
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
        for p, arc in items:
            data = p.read_bytes()
            if p.suffix in ('.txt', '.bat') and p.parent == SRC:
                data = crlf(data)  # 메모장·cmd용 줄바꿈
            z.writestr(arc, data)
    h = hashlib.sha256(out.read_bytes()).hexdigest()
    print(f'파일 {len(items)}개 -> {out} ({out.stat().st_size // 1024} KB)')
    print(f'SHA256 {h}')
    print(f'ZIP={out}')
    return 0


if __name__ == '__main__':
    sys.exit(main())

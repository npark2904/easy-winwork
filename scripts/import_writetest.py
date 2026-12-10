"""사내 PC에서 받은 검사기 v4 쓰기 테스트 결과 zip을 읽어 요약하고, 입력 방식 매트릭스의 "실제 Fiti" 열을 채운다.

    uv run python scripts/import_writetest.py <보낼파일_쓰기테스트_...zip> [더 많은 zip ...] [--write]

- 결과 zip은 test_result/ 에 둔다(커밋 금지 폴더). 이 스크립트는 zip 안의 json만 읽는다.
- 화면 글자(대화상자 문구 등)는 요약에만 출력하고 문서에는 옮기지 않는다. 문서에는 O/X와 개수만 쓴다.
- --write 없이 실행하면 문서는 바꾸지 않고 무엇을 쓸지만 보여 준다.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import zipfile
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / 'doc' / 'specs' / 'input_matrix.md'

# 쓰기 테스트 항목 종류 → 매트릭스 표의 "칸 종류" (같은 방식 이름끼리 맞춘다)
KIND_ROWS = {
    '입력칸': ['TextBox(일반)'],
    '목록': ['ComboBox'],
    '목록(연쇄)': ['ComboBox(연쇄)'],
    '날짜': ['DTPicker'],
    '체크': ['AfxWnd40 체크'],
    '탭': ['SSTab 탭 머리글'],
    '표': ['Spread 그리드 읽기'],
}


def load(path: Path) -> dict:
    with zipfile.ZipFile(path) as z:
        # 검사기 v4 GUI 결과(보낼파일_검사기v4_*.zip)는 쓰기테스트/ 폴더 안에 있다
        name = next(n for n in z.namelist() if n.endswith('쓰기테스트_결과.json'))
        return json.loads(z.read(name).decode('utf-8'))


def collect(results: list[dict]) -> dict[tuple[str, str], list[dict]]:
    """(매트릭스 칸 종류, 방식) → 측정 기록 목록"""
    out: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for data in results:
        tests = data.get('tests', [])
        # 어느 방식으로든 다른 목록을 따라 바꾼 콤보 = 연쇄 콤보. 같은 콤보의 모든 방식을 연쇄 행으로 보낸다.
        chained = {t['control'] for t in tests if t['kind'] == '목록' and (t.get('side_effects') or 0) > 0}
        for t in tests:
            kind = t['kind']
            if kind == '목록' and t['control'] in chained:
                kind = '목록(연쇄)'
                # 연쇄 콤보는 "내부 이벤트가 났는가"(다른 목록이 따라 바뀜)를 반영 기준으로 쓴다
                t = dict(t, screen=(t.get('side_effects') or 0) > 0)
            for row in KIND_ROWS.get(kind, []):
                out[(row, t['method'])].append(t)
    return out


def cell(recs: list[dict]) -> str:
    ok = sum(1 for r in recs if r.get('screen') is True)
    n = len(recs)
    mark = '✅' if ok == n else ('❌' if ok == 0 else '⚠️')
    s = f'{mark} {ok}/{n}'
    notes = {r['note'] for r in recs if r.get('note') and ('권한' in r['note'] or '응답 없음' in r['note'])}
    if any(r.get('restored') is False for r in recs):
        notes.add('복원 실패 있음')
    if notes:
        s += ' · ' + ', '.join(sorted(notes))
    return s


def summarize(paths: list[Path], results: list[dict]) -> None:
    for p, d in zip(paths, results):
        env = d.get('env', {})
        print(f'■ {p.name}')
        print(f"  버전 {d.get('version')} / 시각 {d.get('time')}")
        print(f"  대상 32bit={env.get('target_32bit')} 관리자={env.get('target_admin')} "
              f"검사기 관리자={env.get('probe_admin')} SendInput 동의={env.get('sendinput_consent')} 탭={env.get('tabs')}")
        if 'frame_owner_class' in env:
            print(f"  본 창 {env.get('frame_class')} / 주인 창 {env.get('frame_owner_class') or '없음'} "
                  f"(보임={env.get('frame_owner_visible')}) / 작업표시줄 스타일={env.get('frame_appwindow')}")
        sec = d.get('security', {})
        procs = sec.get('processes', [])
        print(f"  보안 프로그램 {len(procs)}개: " + ', '.join(x['exe'] for x in procs[:12]))
        self_si = d.get('self_sendinput')
        if self_si is not None:
            print(f'  검사기 자신에게 SendInput: {self_si}')
        lp = d.get('lookup_popup')
        if lp:
            print(f"  검색 팝업 구조: {lp.get('class')} {lp.get('children')}")
        print(f"  대화상자 {len(d.get('dialogs', []))}개, 복원 후 달라진 칸 {len(d.get('restore_diff') or [])}개, "
              f"오류 {len(d.get('errors', []))}개")
        for t in d.get('tests', []):
            mk = {True: 'O', False: 'X', None: '-'}
            print(f"    [{t['kind']}] {t['method']:<18} 반영={mk.get(t['screen'], t['screen'])} "
                  f"다른칸={t.get('side_effects')} 복원={mk.get(t.get('restored'), t.get('restored'))} {t.get('note', '')}")
        print()


def update_doc(cells: dict[tuple[str, str], str], stamp: str, write: bool, doc: Path = DOC) -> int:
    text = doc.read_text(encoding='utf-8')
    m = re.search(r'<!-- MATRIX_START -->\n(.*?)<!-- MATRIX_END -->', text, re.S)
    if not m:
        raise SystemExit('input_matrix.md에 MATRIX_START/END 표시가 없습니다.')
    lines = m.group(1).split('\n')
    used = set()
    for i, line in enumerate(lines):
        if not line.startswith('| ') or line.startswith('| 칸 종류') or line.startswith('|---'):
            continue
        cols = line.split(' | ')
        kind = cols[0][2:].strip()
        method = cols[1].strip().strip('`')
        key = (kind, method)
        if key in cells:
            cols[-1] = cells[key] + ' |'
            lines[i] = ' | '.join(cols)
            used.add(key)
    lines = [l for l in lines if not l.startswith('실제 Fiti 측정:')]
    while lines and lines[-1] == '':
        lines.pop()
    lines += [f'실제 Fiti 측정: 검사기 v4 쓰기 테스트, {stamp} (✅ 모두 반영, ⚠️ 일부, ❌ 반영 안 됨, 숫자 = 반영/시험한 칸 수. '
              '실제 Fiti는 내부 값을 직접 볼 수 없어 "다시 읽은 화면 값" 기준이고, 연쇄 콤보만 "다른 목록이 따라 바뀌었나"(=내부 이벤트) 기준)', '']
    extra = sorted(set(cells) - used)
    new = text[:m.start(1)] + '\n'.join(lines) + text[m.end(1):]
    print(f'문서 표에 채울 칸: {len(used)}개' + (f', 표에 없는 항목: {extra}' if extra else ''))
    if write:
        doc.write_text(new, encoding='utf-8')
        print(f'갱신함: {doc}')
    else:
        print('(--write 를 주면 문서를 갱신합니다)')
    return len(used)


def main(argv=None) -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding='utf-8')
        except Exception:
            pass
    ap = argparse.ArgumentParser()
    ap.add_argument('zips', nargs='+')
    ap.add_argument('--write', action='store_true')
    ap.add_argument('--doc', default=str(DOC), help='(시험용) 갱신할 문서 경로')
    a = ap.parse_args(argv)
    paths = [Path(p) for p in a.zips]
    results = [load(p) for p in paths]
    summarize(paths, results)
    groups = collect(results)
    cells = {k: cell(v) for k, v in groups.items()}
    for (kind, method), c in sorted(cells.items()):
        print(f'  {kind:<22} {method:<18} → {c}')
    stamp = max((d.get('time') or '') for d in results)[:16].replace('T', ' ')
    update_doc(cells, stamp, a.write, Path(a.doc))
    return 0


if __name__ == '__main__':
    sys.exit(main())

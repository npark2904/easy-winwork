"""값 참조(ref): AI가 값을 다시 쓰지 않고 작업 폴더 파일에서 도구가 직접 가져와 입력하게 한다.

`run_python`이 만든 out/ 파일(JSON·글 파일)의 값을 입력 도구(set_field 등)의 `ref`로 가리키면, 실행층이 파일에서
값을 읽어 `value`로 바꿔 워커에 넘긴다. 수백 개 값·긴 글을 AI가 옮겨 적다가 틀리는 일을 막고, 출처(파일·위치)를 기록해
승인 카드에서 화면 값과 원문을 대조한다.

ref 형식: {"file": "out/rows.json", "path": [3, "수량"]}  (path의 숫자는 0부터 시작하는 순번)
- .json: path를 따라 내려간다(리스트는 순번, 객체는 키). path가 비면 파일 전체(값 하나여야 함).
- .txt: path는 [줄 순번](0부터)이거나 비어 있으면 파일 전체 글(긴 문장 입력용).
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

MAX_REF_FILE = 20 * 1024 * 1024
MAX_VALUE_CHARS = 20_000
SUFFIXES = {".json", ".txt"}


class RefError(Exception):
    pass


def _label(file: str, path: list) -> str:
    return file + "".join("[%d]" % p if isinstance(p, int) else ".%s" % p for p in path)


def resolve_ref(root: Path, ref: Any) -> tuple[Any, str]:
    """(값, 출처 표시)를 돌려준다. 못 찾으면 RefError(AI가 고칠 수 있게 구체적으로)."""
    if not isinstance(ref, dict) or not isinstance(ref.get("file"), str):
        raise RefError('ref는 {"file": "out/파일이름.json", "path": [순번 또는 키, ...]} 형식이어야 합니다.')
    file = ref["file"].replace("\\", "/").lstrip("/")
    path = ref.get("path") or []
    if not isinstance(path, list) or not all(isinstance(p, (int, str)) and not isinstance(p, bool) for p in path):
        raise RefError("ref.path는 순번(숫자) 또는 키(글자)의 목록이어야 합니다.")
    root = Path(root).resolve()
    f = (root / file).resolve()
    if root != f and root not in f.parents:
        raise RefError("작업 폴더 밖의 파일은 가리킬 수 없습니다.")
    if f.suffix.lower() not in SUFFIXES:
        raise RefError("ref 파일은 .json 또는 .txt여야 합니다(run_python으로 out/ 아래에 만드세요).")
    if not f.is_file():
        raise RefError("파일이 없습니다: %s" % file)
    if f.stat().st_size > MAX_REF_FILE:
        raise RefError("파일이 너무 큽니다(20MB 초과).")
    label = _label(file, path)
    raw = f.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        raise RefError("%s: UTF-8로 저장해야 합니다." % file) from e
    if f.suffix.lower() == ".txt":
        if not path:
            val: Any = text
        else:
            lines = text.splitlines()
            i = path[0]
            if len(path) != 1 or not isinstance(i, int):
                raise RefError(".txt는 path에 [줄 순번] 하나만 쓸 수 있습니다.")
            if not 0 <= i < len(lines):
                raise RefError("%s: 줄 순번 %d이(가) 범위 밖입니다(0~%d)." % (file, i, len(lines) - 1))
            val = lines[i]
    else:
        try:
            val = json.loads(text)
        except ValueError as e:
            raise RefError("%s: JSON이 아닙니다(%s)." % (file, e)) from e
        for step in path:
            if isinstance(val, list):
                if not isinstance(step, int) or not -len(val) <= step < len(val):
                    raise RefError("%s: 목록에서 순번 %r을(를) 찾을 수 없습니다(길이 %d, 순번은 0부터)." % (label, step, len(val)))
            elif isinstance(val, dict):
                if not isinstance(step, str) or step not in val:
                    raise RefError("%s: 키 %r이(가) 없습니다(있는 키: %s)." % (label, step, ", ".join(map(str, list(val)[:12]))))
            else:
                raise RefError("%s: %r 앞에서 값이 끝났습니다." % (label, step))
            val = val[step]
    if val is None or (isinstance(val, str) and val == ""):
        raise RefError("%s: 값이 비어 있습니다. 빈 값을 넣으려면 ref 대신 value에 빈 글자를 직접 적으세요." % label)
    if isinstance(val, (list, dict)):
        raise RefError("%s: 값 하나가 아니라 %s입니다. path를 더 내려가세요." % (label, "목록" if isinstance(val, list) else "객체"))
    if isinstance(val, str) and len(val) > MAX_VALUE_CHARS:
        raise RefError("%s: 글이 너무 깁니다(%d자 초과)." % (label, MAX_VALUE_CHARS))
    return val, label

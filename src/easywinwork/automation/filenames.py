"""파일 이름 정리와 덮어쓰지 않는 새 이름(웹 받기·그림 가져오기와 일반 창의 저장 대화상자가 함께 쓴다).

이름은 서버·AI가 준 것이라 믿지 않는다: 폴더 구분·제어 글자·방향 바꿈 글자·예약 이름을 걷어 내고, 실행 파일·바로 가기·스크립트는 받지도
넣지도 않는다(AI가 읽을 자료가 아니고, 바로 가기는 열기 대화상자에서 작업 폴더 밖의 파일로 이어진다).
"""
from __future__ import annotations

import re
from pathlib import Path

# 받지도 열지도 않는 파일 종류: 실행 파일·바로 가기(셸이 링크로 따라가는 것 포함)·스크립트·실행되는 도움말·관리 도구.
# 매크로가 든 업무 문서(.xlsm·.docm)는 업무 자료라 막지 않는다(doc/specs/tools.md)
BLOCKED_EXT = {".exe", ".msi", ".bat", ".cmd", ".com", ".scr", ".ps1", ".psm1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh", ".hta",
               ".lnk", ".url", ".pif", ".appref-ms", ".website", ".settingcontent-ms", ".reg", ".cpl", ".scf", ".msc", ".jar", ".chm"}
SHORT_NAME = re.compile(r"~\d")  # 8.3 짧은 이름 꼴(LONGFI~1.CSV): 있는 긴 이름의 파일로 풀릴 수 있다


def clean_name(name: str, fallback: str = "download") -> str:
    """폴더 구분·제어 글자·방향 바꿈 글자·예약 이름을 걷어 낸 파일 이름. 확장자는 붙이지 않는다.
    80자를 넘으면 확장자를 지키고 앞부분을 자른다. 끝의 점·공백은 Windows가 조용히 떼므로 미리 뗀다. 남는 것이 없거나 예약 이름이면 fallback."""
    name = re.sub("[‪-‮⁦-⁩]", "", str(name))  # 글자 방향 바꿈(이름 'abc‮txt.exe'가 'abcexe.txt'처럼 보이게 하는 것)
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f\x7f]', "_", name.strip()).strip(". ")
    if len(name) > 80:
        ext = Path(name).suffix if len(Path(name).suffix) <= 12 else ""
        name = name[:80 - len(ext)].rstrip(". ") + ext
    name = name.strip(". ")
    if not name or re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d|conin\$|conout\$)\s*(\..*)?", name):
        name = fallback
    return name


def blocked(name: str) -> bool:
    """실행 파일·바로 가기·스크립트 이름인가(정리한 이름의 확장자로 본다)."""
    return bool(str(name).strip()) and Path(clean_name(str(name), "")).suffix.lower() in BLOCKED_EXT


def short_form(name: str) -> bool:
    """8.3 짧은 이름 꼴(~숫자)이 든 이름인가. 겹침 검사는 긴 이름만 보므로 이런 이름은 받지 않는다."""
    return bool(SHORT_NAME.search(str(name)))


def taken(folder: Path, name: str) -> bool:
    """그 이름이 이미 있거나, 프로그램이 확장자를 붙이면 있는 파일과 겹칠 수 있는가(이름 + '.' 로 시작하는 파일)."""
    low = name.lower()
    try:
        return any(f.name.lower() == low or f.name.lower().startswith(low + ".") for f in Path(folder).iterdir())
    except OSError:
        return (Path(folder) / name).exists()


def unique_name(folder: Path, name: str) -> str:
    """폴더에 없는 새 이름(같은 이름이 있으면 -2, -3 …을 붙인다. 덮어쓰지 않는다)."""
    stem, suffix = Path(name).stem, Path(name).suffix
    cand, n = name, 1
    while taken(folder, cand):
        n += 1
        cand = "%s-%d%s" % (stem, n, suffix)
    return cand

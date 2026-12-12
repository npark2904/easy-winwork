# 배포 패키지 만들기·확인하기 (P6, 2026-12-12)

> 결과물은 `release/` 폴더에 모인다(`release/EasyWinWork/` = 풀려 있는 실행 폴더, `release/EasyWinWork_<날짜>.zip` = 전달용). 사용자가 보는 것은 **`EasyWinWork.bat` 하나**(+ `읽어보세요.txt`)이고 나머지는 `app/` 안에 있다. 로그인·대상 선택·채팅·승인·설정이 모두 이 한 프로그램 안에 있다. 개발용 bat(MockApp 띄우기, 콘솔, 데모, 릴리스 만들기)는 저장소의 `dev/` 폴더에만 있고 배포물에는 들어가지 않는다. 시험은 `release/EasyWinWork/EasyWinWork.bat`을 실행해서 한다.

## 만들기 (개발 PC)
```
uv run python scripts/build_app_zip.py            # release/EasyWinWork_<날짜>.zip + release/EasyWinWork/ (Claude CLI 포함, 약 245MB). 또는 dev\릴리스_만들기.bat
uv run python scripts/build_app_zip.py --no-cli   # CLI 뺀 zip(약 90MB). 대상 PC에 claude CLI가 따로 있을 때
uv run python scripts/build_app_zip.py --x86-python <32bit 임베디드 Python 폴더>   # 32bit 워커용(선택)
```
사전 준비: `doc/EasyWinProbe/python`(임베디드 3.12.8 64bit, HANDOFF 7장)과 `.venv`(`uv sync`).
zip 안 `EasyWinWork/`: 맨 위 `EasyWinWork.bat`·`읽어보세요.txt`, 나머지는 `app/` 안 — `python/`(임베디드 Python + 라이브러리, 개발·시험 도구는 뺌), `src/easywinwork/`, `screenmaps/`(학습 폴더 `learned/` 제외), `dev\EasyWinWork_실행.bat`, `0_먼저_읽어보세요.txt`, `보안팀_자료.md`, `파일목록_SHA256.txt`(변조 확인용).
`data/`(대화 기록·설정·규칙·로그)와 API 키·로그인 정보는 넣지 않는다.

## 자동 확인
```
uv run python scripts/verify_app_zip.py release/EasyWinWork_<날짜>.zip
```
새 임시 폴더에 풀어, **풀어 낸 폴더의 Python**으로 ① 라이브러리 불러오기 ② GUI(QML) 렌더링·경고 0개 ③ 워커 기동·ping ④ 번들 Claude CLI `--version` ⑤ 섞여 들어가면 안 되는 파일(data·학습 파일·개발 경로)이 없는지 ⑥ 맨 위 `EasyWinWork.bat`을 실제로 실행(화면 없이)해 프로그램이 뜨고 오류 로그가 비어 있는지 확인한다. `tests/test_build_zip.py`가 `--no-cli` 판으로 같은 확인을 pytest로 돌린다.

## 알려진 사항
- 임베디드 Python은 `python312._pth`에 `..\src`를 넣어 `-m easywinwork`가 동작한다(`PYTHONPATH` 불필요).
- 32bit 워커: `python32\python.exe`가 있으면 `mode=x86`에서 쓴다(`automation/client.py`). 32bit용 라이브러리 설치는 사내 PC 상황을 본 뒤 한다(USER_CHECKLIST).
- 코드 서명이 없다 → 사내 허용 절차 필요(`SECURITY_BRIEFING.md` 6장).

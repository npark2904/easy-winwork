# 배포 패키지 만들기·확인하기 (P6, 2026-12-12)

> 결과물은 `release/` 폴더에 모인다(`release/EasyWinWork/` = 풀려 있는 실행 폴더, `release/EasyWinWork_<날짜>.zip` = 전달용). 사용자가 보는 것은 **`EasyWinWork.exe` 하나**(+ `읽어보세요.txt`)이고 나머지는 `app/` 안에 있다. 로그인·대상 선택·채팅·승인·설정이 모두 이 한 프로그램 안에 있다. 개발용 bat(MockApp 띄우기, 콘솔, 데모, 릴리스 만들기)는 저장소의 `dev/` 폴더에만 있고 배포물에는 들어가지 않는다. 시험은 `release/EasyWinWork/EasyWinWork.exe`를 실행해서 한다.

## 만들기 (개발 PC)
```
uv run python scripts/build_app_zip.py            # release/EasyWinWork_<날짜>.zip + release/EasyWinWork/ (Claude CLI 포함, 약 226MB). 또는 dev\릴리스_만들기.bat
uv run python scripts/build_app_zip.py --no-cli   # CLI 뺀 경량판 zip(약 70MB). 대상 PC에 claude CLI가 따로 있을 때
uv run python scripts/build_app_zip.py --keep-source   # 개발 확인용: .py 소스 포함·Qt 부품 줄이지 않음(릴리즈 아님)
uv run python scripts/build_app_zip.py --x86-python <32bit 임베디드 Python 폴더>   # 32bit 워커용(선택)
```
사전 준비: `doc/EasyWinProbe/python`(임베디드 3.12.8 64bit, HANDOFF 7장)과 `.venv`(`uv sync`).
zip 안 `EasyWinWork/`: 맨 위 `EasyWinWork.bat`·`읽어보세요.txt`, 나머지는 `app/` 안 — `python/`(임베디드 Python + 라이브러리, 개발·시험 도구는 뺌), `src/easywinwork/`, `screenmaps/`(학습 폴더 `learned/` 제외), `dev\EasyWinWork_실행.bat`, `0_먼저_읽어보세요.txt`, `보안팀_자료.md`, `파일목록_SHA256.txt`(변조 확인용).
`data/`(대화 기록·설정·규칙·로그)와 API 키·로그인 정보는 넣지 않는다.

## 자동 확인
```
uv run python scripts/verify_app_zip.py release/EasyWinWork_<날짜>.zip
```
새 임시 폴더에 풀어, **풀어 낸 폴더의 Python**으로 ① 라이브러리 불러오기 ② GUI(QML) 렌더링·경고 0개 ③ 워커 기동·ping ④ 번들 Claude CLI `--version` ⑤ 섞여 들어가면 안 되는 파일(data·학습 파일·개발 경로)이 없는지 ⑥ 맨 위 `EasyWinWork.exe`를 실제로 실행(화면 없이)해 프로그램이 뜨고 오류 로그가 비어 있는지 확인한다. `tests/test_build_zip.py`가 `--no-cli` 판으로 같은 확인을 pytest로 돌린다.

## 릴리즈 빌드의 크기 줄이기·소스 숨기기 (2026-12-12 결정)
- **소스 숨기기**: 릴리즈는 `src/easywinwork/`의 `.py`를 넣지 않고 컴파일된 `.pyc`만 넣는다(검사 없는 해시 방식, 파일 이름은 상대 경로라 개발 PC 경로가 남지 않음). 사람이 바로 읽을 수는 없지만 **전문 도구로 되살릴 수는 있다**(경계를 올리는 정도이지 완전한 보호가 아님). 더 강한 보호가 필요하면 Nuitka 컴파일(C 컴파일러·새 도구 설치 승인 필요)을 따로 시험한다. 화면(QML)·화면 지도(YAML)·브라우저 부품(JS)은 읽을 수 있는 채로 둔다(화면 지도·AI 지시문은 어차피 실행 중 AI에 전달되는 내용).
- **exe 런처**: 맨 위 `EasyWinWork.exe`(약 10KB)는 `scripts/launcher/EasyWinWork.cs`를 Windows에 기본 들어 있는 `csc.exe`로 컴파일해 만든다(설치 불필요). 하는 일은 `app\python\pythonw.exe`로 프로그램을 띄우는 것뿐. 한 파일로 합치는(onefile) 방식은 실행 때마다 임시 폴더에 풀어 느리고 **사내 보안 프로그램이 오탐하기 쉬워** 채택하지 않았다. 코드 서명이 있으면 오탐이 더 줄어든다(보안팀 협의).
- **용량 줄이기**: 화면은 Basic 스타일만 쓰므로 다른 Qt Quick 스타일(Fusion·Imagine·Material·Universal·Fluent·Windows)·Lottie·파티클·테스트용 부품·소프트웨어 OpenGL(`opengl32sw.dll`, 실제 렌더링은 D3D11)·안 쓰는 pyd·pywin32 부속(isapi·adodbapi)을 뺐다. 압축 수준 9. 경량판 90MB → 약 70MB. 전체 크기의 대부분은 번들 Claude CLI(압축 후 약 155MB)이며 줄일 수 없다 — 대상 PC에 이미 claude CLI가 있으면 경량판(`--no-cli`)을 쓴다.
- 새 부품을 쓰는 화면을 추가했는데 릴리즈에서 안 뜨면 `build_app_zip.py`의 `PYSIDE_SLIM_PREFIX`를 의심한다. `--keep-source`로 만들면 줄이지 않은 판으로 비교할 수 있다. 확인은 `verify_app_zip.py`(라이브러리·GUI·워커·실제 exe 실행).

## 알려진 사항
- 임베디드 Python은 `python312._pth`에 `..\src`를 넣어 `-m easywinwork`가 동작한다(`PYTHONPATH` 불필요).
- 32bit 워커: `python32\python.exe`가 있으면 `mode=x86`에서 쓴다(`automation/client.py`). 32bit용 라이브러리 설치는 사내 PC 상황을 본 뒤 한다(USER_CHECKLIST).
- 코드 서명이 없다 → 사내 허용 절차 필요(`SECURITY_BRIEFING.md` 6장).

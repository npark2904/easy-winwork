# 작업 기록 (WORKLOG)

> 최신 항목을 위에 추가합니다. 항목마다 **한 일 / 결과·발견 / 다음 할 일**을 짧게 적습니다.
> 계획 변경은 [PLAN.md](PLAN.md)에 반영하고, 여기에는 "왜 바뀌었는지"만 남깁니다.

---

## 2026-12-11 (3) — P0 프로젝트 기반 구성 완료

**한 일**
- uv 설치(사용자 승인, `winget install astral-sh.uv`), Python 3.12.16 64bit·32bit 설치(`uv python install`)
- `pyproject.toml`(src 레이아웃, pywinauto·pywin32·comtypes·PyYAML·pydantic·keyring, 개발용 pytest), `uv sync`
- git 저장소 초기화(`main`), `.gitattributes`(bat 파일은 CRLF 유지)
- 폴더 골격: `src/easywinwork/{app,agent,automation,knowledge,common}`, `mockapp/`, `screenmaps/`, `tests/`, `scripts/`
- `easywinwork` 명령 골격(`console`/`demo`/`worker`/`set-key`), API 키 저장(`common/secrets.py`, keyring)
- `scripts/run_probe.py`: 검사기를 대화형 입력 없이 실행(자동 비교용)

**결과·발견**
- `uv run pytest` 3개 통과. 검사기로 문자표 창을 검사해 zip 생성 확인(완료 기준 충족)
- 이 PC 화면: 2560x1440, **96 DPI(100%)** → 사내 PC(96 DPI)와 같아 좌표 변환 문제 없음. 배율이 다른 PC는 위험으로 기록
- Git Bash에서 Python 출력이 cp949로 깨짐 → 하위 프로세스에 `PYTHONIOENCODING=utf-8` 지정
- uv가 winget 설치 직후 현재 셸 PATH에 없음(새 셸부터 적용). bat 파일은 uv 경로를 직접 찾도록 작성할 것

**다음 할 일**
- P1: `doc/specs/mockapp.md` 작성 → MockApp 구현

---

## 2026-12-11 (2) — 모델 결정, 검사기 확보

**한 일**
- 사용자가 검사기를 `doc/EasyWinProbe/`에 추가함(probe.py 915줄 + 임베디드 Python 3.12.8 64bit, 24MB)
- 기본 모델을 **`claude-haiku-5-5` + effort `high`**로 결정(사용자). PLAN 3장에 토큰 절약 설계와 API 키 보관 설계 추가

**결과·발견**
- Haiku 5.5 가격: 입력 $0.10 / 출력 $0.50 per MTok(요청 입력이 10만 토큰 이하일 때). **10만 토큰을 넘으면 그 요청 전체가 $0.50 / $2.50** → "요청당 10만 토큰 이하"를 설계 규칙으로 채택
- Haiku 5.5는 effort 기본값이 medium이라 high를 명시해야 함. refusal 시 서버 측 fallback 없음. 새 토크나이저로 토큰 수 약 30% 증가
- 이 PC에는 `ant` CLI와 `ANTHROPIC_API_KEY`가 모두 없음 → 키는 P3 전까지 사용자가 준비
- 임베디드 python 폴더는 바이너리라 .gitignore에 추가

**다음 할 일**
- P0 환경 구성(uv, 3.12, git), 검사기가 이 PC에서 동작하는지 확인
- P1 `doc/specs/mockapp.md` 작성

---

## 2026-12-11 — 계획 재수립

**한 일**
- HANDOFF.md, 1번 화면 검사 로그, 화면 캡처 2장 검토
- 타당성 판단: 개발 가능(화면 지도 + 의미 단위 도구 + 사용자 확인 방식)
- 작업 방향 변경: 사내 PC에서 바로 개발하지 않고, **이 PC에 Fiti와 같은 접근 난이도의 모의 프로그램(MockApp)을 만들어 먼저 개발**
- PLAN.md 작성(P0~P7), CLAUDE.md 작업 지침 작성

**결과·발견**
- 화면 ②(접수_IL_GENERAL)를 보면 라벨은 화면에 보이지만 창이 아님(VB6 Label) → 화면 지도로 해결
- 1번 로그의 음수 좌표(-2745, -7409) 요소는 SSTab 비활성 탭 컨트롤 → 탭 단위로 지도 작성 필요
- 상단 메뉴(코드관리, 접수관리…)도 ActiveBar 영역(DockTop) 안에 있어 일반 Win32 메뉴가 아닐 가능성 높음
- 개발 PC Python은 Store판 3.13 → 대상 PC와 맞추기 위해 uv로 3.12 사용 예정
- 프로세스 분리 결정: GUI(64bit, 일반 권한) ↔ 워커(대상과 같은 권한, 필요하면 32bit). 이유는 PLAN 3장

**다음 할 일**
- P0: uv 설치, 3.12 환경, git 초기화, probe.py 가져오기(사용자 제공 필요)
- P1: `doc/specs/mockapp.md` 명세부터 작성

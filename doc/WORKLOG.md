# 작업 기록 (WORKLOG)

> 최신 항목을 위에 추가합니다. 항목마다 **한 일 / 결과·발견 / 다음 할 일**을 짧게 적습니다.
> 계획 변경은 [PLAN.md](PLAN.md)에 반영하고, 여기에는 "왜 바뀌었는지"만 남깁니다.

---

## 2026-12-11 (4) — P1 MockApp 완료

**한 일**
- `doc/specs/mockapp.md` 명세 작성 후 `mockapp/` 구현(표준 라이브러리만: ctypes + sqlite3, 64/32bit 공용)
  - MDI 프레임(`ThunderRT6MDIForm`) + ActiveBar 흉내(메뉴·툴바를 직접 그림, 자식 창 없음)
  - VB6 컨트롤: 표준 EDIT/COMBOBOX/BUTTON을 `ThunderRT6*` 이름으로 슈퍼클래싱(VB6와 같은 방식)
  - 직접 그리는 컨트롤: SSTab(비활성 탭 -5000px 이동), Spread 그리드(+실제 ScrollBar), DTPicker, AfxWnd40 체크
  - 라벨은 창이 아니라 컨테이너가 그림. 돋보기 → 모달 검색창, 메시지박스, 등록/조회/지움, SQLite 저장(내부 값)
  - 화면 ①은 실제 로그의 Win32 컨트롤 191개(클래스·ID·좌표·순서)를 그대로 재현(`general_layout.py`). 실제 고객사 이름이 들어간 필드 식별자는 비움
  - 화면 ②는 캡처 2번 좌표 × 1.16으로 배치, 내부 값 100여 개
  - 테스트 전용 훅: 등록 메시지 `EasyWinWork.MockApp.DumpState` → 내부 값·화면 값·컨트롤 목록을 JSON으로
- 워커용 저수준 모듈 `automation/win32.py`(SendMessageTimeout, AttachThreadInput 포커스, SendInput, 클립보드, PrintWindow)
- `tests/test_mockapp.py` 19개, `scripts/check_fidelity.py`·`compare_fidelity.py`(검사기 비교 자동화)

**결과·발견**
- 충실도: 검사기 판정·이름 읽힘 43%·직접 조작 100%·Win32 191개·음수 좌표 121개가 **실제 Fiti 로그와 같음**(표: mockapp.md 7장)
- 슈퍼클래싱한 컨트롤을 UIA가 Edit/ComboBox/Button/Group으로 인식함 → VB6 컨트롤이 UIA로 "직접 조작 100%"로 보이는 이유와 일치
- 비활성 탭 오프셋은 정확히 -5000px(= -75000 twips), 탭 안의 탭은 -10000px
- uv 가상환경의 python.exe는 실제 Python을 **자식 프로세스로** 띄움 → PID로 창을 찾으면 안 되고 창 제목 태그로 찾아야 함
- 테스트 32bit/64bit MockApp 모두 통과. 그리드 Ctrl+C는 메시지로는 실패(Ctrl 키 상태가 전달되지 않음), SendInput으로만 성공 → 실제 Fiti에서도 같을 가능성이 높아 P2.5에서 확인

**다음 할 일**
- P2: `doc/specs/screenmap.md`, `doc/specs/tools.md` 작성 → 워커·도구·입력 방식 매트릭스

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

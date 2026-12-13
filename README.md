# EasyWinWork

창을 고르고 채팅으로 요청하면, AI가 구형 Windows 업무 프로그램(VB6/MFC 등), 일반 Windows 프로그램, 웹 화면을 읽고 데이터를 입력·조회해 주는 Python 데스크톱 프로그램입니다. 등록·저장·삭제 같은 위험 동작은 항상 사용자 승인 뒤에만 실행합니다. 1호 대상은 Fiti 시험관리시스템이며, 개발 PC에서는 모의 프로그램(`mockapp/`)으로 시험합니다.

## 실행
- 개발 PC: `dev\EasyWinWork_실행.bat` (또는 `uv run python -m easywinwork gui`). 모의 프로그램은 `dev\MockApp_실행.bat`.
- 배포판: `release\EasyWinWork\EasyWinWork.exe` (만들기: `dev\릴리스_만들기.bat`, [doc/DEPLOY.md](doc/DEPLOY.md)).
- AI 연결: 설정 → AI 방식에서 Claude 구독 로그인 / Claude API 키 / Gemini API 키 중 선택.
- 시험: `uv run pytest -m "not mockapp"` (MockApp 포함 전체는 `uv run pytest`, 시험 중 PC를 만지지 마세요).

## 문서
| 문서 | 내용 |
|---|---|
| [doc/SYSTEM.md](doc/SYSTEM.md) | **지금 만들어져 있는 기능과 구조** |
| [doc/PLAN.md](doc/PLAN.md) | 목표, 기술 선택, 단계 현황·남은 일, 위험, 열린 질문 |
| [doc/USER_CHECKLIST.md](doc/USER_CHECKLIST.md) | 사람이 해야 하는 일 |
| [doc/WORKLOG.md](doc/WORKLOG.md) | 남겨야 할 결정·함정·실측 사실 |
| [doc/specs/](doc/specs/) | 세부 명세(에이전트, 채팅 화면, 도구, 첨부, 여러 창, 화면 지도, MockApp …) |
| [doc/HANDOFF.md](doc/HANDOFF.md) | 배경 조사, 대상 프로그램 분석, 사내 환경 제약 |
| [doc/DEPLOY.md](doc/DEPLOY.md), [doc/TESTING.md](doc/TESTING.md), [doc/SECURITY_BRIEFING.md](doc/SECURITY_BRIEFING.md) | 배포, 시험 방법, 보안팀 자료 |
| [CLAUDE.md](CLAUDE.md) | AI 작업 지침(아키텍처 경계, 개인정보·보안 규칙) |

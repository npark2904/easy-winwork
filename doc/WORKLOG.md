# 작업 기록 (WORKLOG)

> 최신 항목을 위에 추가합니다. 항목마다 **한 일 / 결과·발견 / 다음 할 일**을 짧게 적습니다.
> 계획 변경은 [PLAN.md](PLAN.md)에 반영하고, 여기에는 "왜 바뀌었는지"만 남깁니다.

---

## 2026-12-11 (10) — 프로그램 안에서 뜨는 여러 창(팝업·메시지박스·새 화면) 대응

**한 일**
- 사용자 요청: Fiti는 안에서 창을 여러 개 여는 구조. 조작 중 새 창이 열려도 잘 다루게. 다른 프로그램 창은 일단 제외. 검토한 것 중 부작용 없는 것은 모두 진행.
- 검토에서 찾은 문제 두 가지를 먼저 고침
  - **안전 구멍**: `answer_dialog`가 위험 여부를 보지 않고 버튼을 눌렀음 → 지도에 없는 팝업의 "저장"을 승인 없이 누를 수 있었음. 이제 버튼 글자에 위험 단어(등록·저장·삭제 등)가 있으면 승인 토큰 필요(`dialog:<창 제목>:<버튼>`).
  - **엉뚱한 화면 입력**: 도구가 매번 "그 순간 활성인 화면"을 대상으로 해서, 사용자가 Fiti 안에서 다른 화면을 누르면 거기에 입력될 수 있었음 → **작업 화면 고정**. 다른 화면이 활성이거나 작업 화면이 닫히면 `screen_changed`로 멈추고, `open_screen`으로 정한 뒤 계속. 도구 모음 버튼(등록 등)도 같은 검사를 거침.
- 동작 결과로 새 화면이 열리면(호출 도중 바뀌었고 사용자 입력이 없었을 때) 작업 화면을 옮기고 `screen_changed: {from, to, mapped}`로 알림. 지도에 없는 화면이면 `unknown_screen`에 열린 지도 화면 목록을 붙임.
- 호출 도중 새로 뜬 대화상자를 결과의 `new_dialogs`로 알림.
- **지도에 없는 팝업 다루기**: `read_dialog`가 칸을 위치 순서 번호로 돌려줌(종류, 값, 콤보 항목, Static 이름표가 있으면 이름). 새 도구 `set_dialog_field`(번호나 이름으로 입력 후 다시 읽어 검증), `screenshot(target="dialog")`. 비밀번호 칸은 읽지도 넣지도 않음. 팝업 위에 메시지박스가 뜨면 아래 팝업은 `blocked`, 직접 고르면 `dialog_blocked`.
- 최소화 상태에서 팝업이 화면에 보이는 문제 발견·수정: 주인 창을 펼치면 주인이 같은 팝업도 같이 나타나 **불투명하게 보였음**(측정: 호출마다 수십 번 보임). 이제 펼치기 전에 숨은 팝업을 먼저 투명하게 하고, 호출 중 새로 뜨는 것은 8ms 주기로 찾아 투명하게 함 → 처음 뜨는 순간 1번(10ms 안팎)만 보임.
- MockApp: 툴바 "QR" → 지도에 없는 모달 팝업 `QR 출력 설정`(그림 이름표, 숫자·콤보·AfxWnd40 체크·글자·비밀번호 칸, 저장=위험 버튼, 저장하면 팝업 위에 메시지박스). 툴바 "QR현황" → 지도에 없는 새 업무 화면. 덤프에 `qr_settings`.
- 디버그 콘솔: `대화상자`가 팝업 칸도 보여 줌, `팝업칸 <번호|이름> <값>` 추가.

**결과·발견**
- `tests/test_popups.py` 7개(이름표 짝짓기, 팝업 읽기·입력·위험 버튼 승인·겹친 창, 취소, 새 대화상자 알림, 새 화면 열림 후 복귀, 사용자가 화면을 바꿈, 작업 화면이 닫힘) + `test_background.py`에 팝업 시험 3개(가려짐·비활성·최소화) 추가. 전체 **74개 통과**.
- 시험 환경 문제 하나 고침: 사람이 최근 200초 안에 PC를 썼으면 Windows 전경 잠금이 켜져, 테스트가 끝날 때 맨 앞 자리가 상주 프로그램의 숨은 창으로 넘어간 뒤 다음 테스트가 시험용 창을 앞으로 못 가져옴(제품 문제 아님). 시험용 "사용자 창"을 모듈에서 하나만 만들어 같이 쓰게 바꿈. setup이 실패하면 MockApp을 닫도록 함(이전에는 남아 있었음).
- VB6 팝업은 이름표가 그림이라 칸 이름을 글자로 알 수 없음 → 지금은 칸 번호 + 팝업 캡처로 AI가 확인. 자주 쓰는 팝업은 화면 지도에 넣는 것이 정답.
- 같은 화면을 두 개 여는 경우는 MockApp이 재현하지 못함(같은 화면을 열면 기존 것을 앞으로 가져옴). 코드는 작업 화면 창 핸들로 구분하도록 했지만 시험은 못 함.

**다음 할 일**
- 사내 PC에서 업무 중 Fiti 안에서 실제로 뜨는 팝업·새 화면의 종류 확인(PLAN 열린 질문 6) → 자주 쓰는 것은 화면 지도에 추가.
- 다른 프로그램 창(리포트 뷰어, 엑셀 등)은 범위 밖으로 보류.
- 그대로 남은 것: 사내 PC v4 결과 대기, 클립보드(R9), pywinauto 정리.

---

## 2026-12-11 (9) — 대상 창이 가려짐·비활성·최소화여도 동작하게(사용자 화면 안 건드리기)

**한 일**
- 사용자 요구: 작업 중에도 PC를 계속 쓸 수 있어야 하고, 대상 창이 다른 창 뒤에 있거나 최소화돼 있어도(처음부터, 중간에) 잘 동작해야 함. 클립보드 문제(표 읽기)는 나중에 개선하기로 함.
- 먼저 실험(`MockApp --show noactivate|minimized` 옵션 추가)으로 기존 코드를 세 상태에서 돌려 봄
  - 가려짐·비활성: 모든 도구 성공. 다만 검색 팝업·메시지박스·포커스 이동 뒤 **MockApp이 맨 앞으로 튀어나옴**
  - 최소화: 체크 켜기 실패(캡처 불가), 스크린샷이 `140x0` 빈 그림인데 `ok`, 검색 칸은 LostFocus가 안 생겨 팝업으로 우회
- 고친 것(`automation/win32.py`, `inputs.py`, `tools.py`, `driver.py`, `worker.py`)
  - **최소화 창**: 도구 호출 동안만 투명(알파 1)·클릭 통과로 펼쳤다가 원래 배치로 다시 최소화(`restored_hidden`). 그 사이 사용자가 직접 열면 그대로 둠. 워커가 중간에 죽어 투명 상태가 남으면 다음 연결 때 되돌림
  - **호출 도중 최소화**: 다시 해도 되는 도구는 펼친 상태로 한 번 재시도(`retried: "minimized"`). 클릭·검색·대화상자 응답·화면 열기는 재시도하지 않음(두 번 실행 위험)
  - **맨 앞 창 지키기**: 호출 중 대상 프로그램이 맨 앞으로 나오면, 사용자가 그 사이 입력하지 않았을 때 원래 창을 되돌림(키 입력 없이, 현재 맨 앞 스레드에 잠깐 연결)
  - **실제 키 입력(SendInput)은 허용제**: 기본 금지 → `needs_foreground`. 허용(`set_allow_foreground`)해도 사용자가 0.7초 이상 입력을 멈출 때까지 기다리고, 입력 도중 맨 앞 창이 바뀌면 즉시 중단(`foreground_lost`), 끝나면 원래 창을 되돌림
  - **캡처**: 화면 복사(BitBlt) 대체 경로 삭제(가려진 창이면 위에 덮인 창이 찍히던 문제). 실패·최소화면 `capture_failed`
  - **표 복사의 Ctrl 상태**: 대상이 맨 앞이면 사용자가 입력을 멈출 때까지 대기
- 테스트 `tests/test_background.py` 7개: 가려짐/비활성/최소화 × 전체 흐름(입력·콤보·날짜·체크·검색·탭·표·캡처·등록 메시지박스), 호출 사이 최소화, 호출 도중 최소화 재시도, SendInput 허용 전후, 캡처 거부·투명 상태 복구

**결과·발견**
- 세 상태 모두 전체 흐름 성공, DB(내부 값)·숨은 코드 일치, 매 호출 뒤 맨 앞 창·최소화 상태 유지. 전체 테스트 64개 통과
- 맨 앞으로 튀어나온 원인: Windows는 사용자가 일정 시간(이 PC `ForegroundLockTimeout` 200초) 입력하지 않으면 어떤 프로그램이든 맨 앞으로 나오게 허용함. 이 PC는 실험 당시 약 10시간 입력이 없었음. 실제 Fiti의 MsgBox·팝업도 같은 일을 할 수 있어 워커에서 되돌리는 처리가 필요
- 최소화 창 펼치기 비용: 호출마다 약 0.2~0.3초 추가
- 남은 제약: 최소화 상태에서 뜨는 메시지박스·팝업은 (맨 앞은 아니지만) 화면에 잠깐 보일 수 있음. 표 읽기의 클립보드 사용(PLAN R9)
- 정리 필요: `pywinauto`가 의존성과 PLAN 4장에 있으나 코드에서 쓰지 않음(검사기 zip 크기 증가 원인은 PySide6이며 pywinauto 아님)

**다음 할 일**
- 사내 PC에서 같은 시험(가려짐·최소화 상태로 Fiti 조작) — 검사기 다음 판에 넣을지 결정
- pywinauto를 실제로 쓸지 정하고, 안 쓰면 의존성과 PLAN 4장에서 제거
- 클립보드 개선(R9)은 검사기 v4 결과(Fiti 표가 UIA로 셀 값을 주는지)를 보고 결정

---

## 2026-12-11 (8) — 검사기 창 목록에 Fiti가 안 나오던 문제 수정

**한 일**
- 사용자 제보: 지난번 사내 PC(v3)에서 Fiti 창이 목록에 없어 "5초 안에 클릭" 방식으로 골랐음.
- 원인(추정): VB6 프로그램의 창은 숨은 `ThunderRT6Main` 창이 주인(owner)이다. v3 목록은 "주인 있는 창 = 대화상자"로 보고 모두 뺐다. 새 GUI 목록도 비슷한 규칙이라 그대로 두면 또 빠질 수 있었음.
- 수정
  - `winpick.wininfo.is_pickable`: 주인 창이 **숨은 창**이면 본 창으로 보고 목록에 넣음(VB6·Delphi 방식)
  - `top_window_at`: 목록 규칙에 안 맞아도 사용자가 클릭한 큰 창은 고를 수 있게 함
  - `WindowPicker`: 클릭으로 고른 목록 밖 창을 목록에 추가
  - `probe.py`의 창 목록(터미널 방식): 같은 규칙으로 수정. 읽기 검사 로직은 그대로
- MockApp에 숨은 `ThunderRT6Main` 주인 창 재현(본 창은 `WS_EX_APPWINDOW`, `--no-appwindow` 옵션)
- 쓰기 테스트 결과에 본 창의 주인 창 클래스·보임 여부·작업 표시줄 스타일 기록 → 다음 사내 결과로 원인 확정

**결과·발견**
- 테스트 추가: 숨은 주인 창이 있는 MockApp(작업 표시줄 스타일 있음/없음 두 경우)이 새 목록과 probe.py 목록 양쪽에 나옴. 전체 테스트 통과
- 원인은 실제 로그에 주인 창 정보가 없어 아직 추정. v4 결과의 `frame_owner_class`로 확인

**다음 할 일**
- 사내 PC v4 결과에서 주인 창 정보 확인
- GitHub: 사용자가 만든 저장소(비공개로 전환 확인 후)에 push 완료(2026-12-11). 대상 프로그램 분석이 들어 있어 비공개 유지. 검사기 zip(dist/)은 저장소에 넣지 않고 사용자가 따로 공유

---

## 2026-12-11 (7) — 검사기 v4를 GUI로: 창 고르기 → 자동 검사 → 결과 zip 1개

**한 일** (사용자 요청: 사내 사용자가 터미널에 익숙하지 않음. 창 고르기는 GUI로, 나중에 재사용)
- 창 고르기 부품 `src/easywinwork/winpick/`(본 앱 P4에서 그대로 재사용, 표준 라이브러리·ctypes·PySide6만 사용)
  - `wininfo.py`: 작업 표시줄에 나오는 창 목록, 32비트·관리자 권한·응답 없음·최소화 표시, 좌표로 창 찾기, UAC로 관리자 실행
  - `picker.py`
    - `WindowPicker`: 목록, 찾기 칸, 2초마다 새로고침
    - `ThumbnailView`: DWM 실시간 미리보기. 캡처하지 않고 화면에만 비춤
    - `ClickPicker`: 화면 전체에 거의 투명한 덮개를 씌우고 빨간 테두리로 표시. 클릭이 대상 프로그램에 가지 않음
- `doc/EasyWinProbe/probe_gui.py` + `검사_시작하기.bat`(pythonw, 콘솔 없음): ① 창 고르기 → ② 체크 2개(새 접수 빈 화면 / 저장하지 않고 닫기 = 동의) → ③ 진행 → ④ 결과
  - 검사 중에는 검사기 창을 대상 창과 겹치지 않는 구석으로 옮기고, 둘 곳이 없으면 최소화한다. 실제 마우스 클릭 시험이 검사기를 누르지 않게 하려는 것
  - 대상이 관리자 권한이면 [검사 시작] → UAC → 관리자 권한 검사기가 새로 떠서 바로 이어서 검사. 거절하면 "다시 시도 / 관리자 없이 진행 / 취소"
  - 결과: `보낼파일_검사기v4_<프로그램>_<시각>.zip` 1개(`읽기검사/`, `쓰기테스트/`, `요약.json`, `진행기록.txt`). 따로 만든 zip은 지움
  - GUI 부품을 못 불러오면 오류 창 + `검사기_오류기록.txt`
- `probe.py --hwnd`(질문 없이 읽기 검사, 읽기 로직은 그대로), `writetest.py --auto`(질문 없이 쓰기 테스트)
- 탭 개수 자동 확인: 탭 머리글 줄을 16곳 메시지 클릭해 "보이는 컨트롤 묶음"이 몇 가지로 바뀌는지 셈 → 탭마다 실제 머리글 위치도 얻음(폭이 달라도 됨)
- 검색 창이 자동으로 안 닫히면 Enter 대신 사용자가 닫을 때까지 2분 기다림(GUI에 노란 안내)
- `scripts/prepare_probe_python.py`: 검사기 Python에 PySide6 축소본(QtCore/Gui/Widgets + Windows 플러그인, 44MB) 복사 후 창을 띄워 확인
- 배포 zip 구성 변경, 안내문 다시 씀, 터미널 bat는 `고급_터미널용/`으로, `import_writetest.py`는 새 zip도 읽음
- PySide6-Essentials 6.12.1을 프로젝트 의존성에 추가(PLAN 4장의 GUI 기술, 본 앱에서도 씀)

**결과·발견**
- MockApp 화면 ②(64bit), 화면 ①(32bit)에서 GUI 끝까지 자동 실행
  - 달라진 칸 0, 내부 값 변화 없음, 남은 팝업 없음
  - 탭 개수 자동 확인 2개/3개 정답
  - 약 26초
- 배포 zip(29MB)을 풀어서 `검사_시작하기.bat` → pythonw로 GUI 뜸. 풀어 둔 사본으로 끝까지 실행도 같은 결과
- 화면 캡처로 4단계 화면과 클릭 고르기 테두리를 확인. 고친 것: 테두리 창이 처음 표시될 때 Qt 기본 크기로 돌아가던 문제(먼저 표시한 뒤 위치 지정), 확인 화면 문구 잘림
- 기존 터미널 판의 문제를 발견해 고침: 일반 권한에서는 관리자 프로세스의 권한 정보를 못 읽어 "알 수 없음"이 나오는데, 이때 관리자로 다시 시작하자는 제안을 하지 않았음 → "알 수 없음"도 관리자일 가능성으로 처리
- pytest: winpick 4개 + GUI 끝까지 1개 추가, 관련 7개 통과
- 확인 못 한 것: 관리자 권한 MockApp으로 UAC 흐름(사용자가 "예"를 눌러야 함, TESTING.md 3-1의 7번)
- zip이 11MB → 29MB로 커짐. 사내 메일 용량 제한에 걸리면 나눠 보내는 방법 필요

**다음 할 일**
- 사용자: 이 PC에서 TESTING.md 3-1(관리자 흐름 포함) → 사내 PC에서 3-2 → 결과 zip 전달
- 결과를 받으면 `import_writetest.py --write`로 매트릭스 갱신

---

## 2026-12-11 (6) — P2.5 검사기 v4 쓰기 테스트 준비 완료 (사내 PC 실행 대기)

**한 일**
- `doc/EasyWinProbe/writetest.py`(검사기 v4 쓰기 테스트)와 `2_쓰기_테스트하기.bat`: 창 선택 → (대상이 관리자 권한이면 관리자로 다시 시작 제안) → "동의" 입력 → SendInput 시험 여부 → 탭 개수 → 시험.
  - 시험 항목: 보안 프로그램 이름, 검사기 자신에게 SendInput(기준), 빈 입력칸 2개(settext/settext_focus/chars/uia/sendinput), 목록 2개(setcursel/알림 포함/키/sendinput, 다른 목록이 따라 바뀌는지), 날짜, 체크(화면 픽셀 비교), 탭 전환, 표 Ctrl+C(post/attach/sendinput), 돋보기 → 팝업 구조 → 닫기
  - 안전: 등록·저장·삭제 같은 위험 글자 버튼과 툴바는 누르지 않음, 대화상자는 취소/아니요/확인만 누름, 항목마다 원래 값으로 복원, 마지막에 시작 시점과 비교한 "달라진 칸" 수 표시, 클립보드 글자 복원
  - 결과 파일에는 원래 값·표 내용을 적지 않고 길이·O/X·개수만 적음
- `probe.py`는 읽기 로직을 그대로 두고 버전 표시만 4.0으로 변경. `0_먼저_읽어보세요.txt`에 쓰기 테스트 안내 추가
- `scripts/build_probe_zip.py`: 배포 zip(`dist/EasyWinProbe_v4_<날짜>.zip`, 맨 위 폴더 `EasyWinProbe_v4`, 결과·캐시 제외, 안내문/bat는 CRLF)
- `scripts/import_writetest.py`: 받은 결과 zip 요약 + `--write`로 `input_matrix.md` "실제 Fiti" 열 채우기
- `tests/test_writetest.py`(2개), `doc/TESTING.md` 3장(이 PC → 사내 PC → 결과 받아 오기)

**결과·발견**
- MockApp 64bit 화면 ②, 32bit 화면 ①: 모든 항목 "복원=O", 달라진 칸 0개, MockApp 내부 값 변화 없음. pytest 2개 통과(32초)
- MockApp에서의 측정 결과는 P2 매트릭스와 같음: 날짜 settext ✗, 체크 bm_click ✗, 표 post ✗ / attach ✓, 연쇄 콤보는 setcursel만으로는 이벤트 없음
- 배포 zip을 풀어 그 사본으로 실행해도 같은 결과(SendInput 포함). 한글 파일 이름은 UTF-8 표시로 저장되어 정상
- v4 probe.py로 MockApp 화면 ① 읽기 통계를 다시 뽑아도 v3와 같음(차이 0~3%)
- 시험 중 고친 것: 날짜 복원이 키 처리와 경쟁해 엉뚱한 날짜가 됨 → 복원 전 0.3초 대기 / 체크 판정이 포커스 테두리 때문에 틀림 → 캡처 전에 포커스를 다른 칸으로 / 돋보기 선택이 맨 위 검색 줄을 고름 → 머리 줄은 뒤로 / 빈 표 복사를 실패로 봄 → 클립보드 변화로 판정
- 가져오기 스크립트는 연쇄 콤보를 "콤보 단위"로 판정해야 함(setcursel은 이벤트가 없어 일반 콤보로 잘못 분류되던 문제 수정)
- 이 PC에도 보안 프로그램(AhnLab Safe Transaction, INISAFE 등)이 떠 있지만 MockApp 입력은 막지 않음

**다음 할 일**
- 사용자: 이 PC에서 TESTING.md 1~3-1장 확인(관리자 권한 조합 포함) → 사내 PC에서 v4 실행 → 결과 zip 전달
- 결과를 받으면 `import_writetest.py --write`로 매트릭스 갱신, 다른 점은 MockApp 보정
- P3 에이전트 코어 시작(Claude API 코드 전에 claude-api 스킬 확인)

---

## 2026-12-11 (5) — P2 자동화 워커 완료

**한 일**
- 명세 먼저: `doc/specs/screenmap.md`(화면 지도 형식), `doc/specs/tools.md`(도구 API·오류 코드·IPC·콘솔 명령)
- 화면 지도: pydantic 로더(`automation/screenmap.py`), MockApp 지도 생성기(`scripts/gen_mock_screenmap.py`) → `screenmaps/mockapp/`(app.yaml + 화면 ② 125칸 + 화면 ① 146칸). 이름 → 별칭 → 정규화 순으로 찾고, 없으면 비슷한 후보를 돌려줌
- 워커: `driver.py`(창·폼·컨트롤 찾기, 탭·대화상자·툴바·메뉴), `inputs.py`(칸 종류별 입력·읽기 방식), `tools.py`(의미 단위 도구 17개), `safety.py`(승인 토큰·비상정지·동작 로그), `worker.py`/`client.py`(IPC 서버·클라이언트·일반/관리자/32bit 실행기), `console.py`(한글 명령), `demo.py`
- 입력 방식 매트릭스(`scripts/run_input_matrix.py` → `doc/specs/input_matrix.md`), 32bit 워커 환경(`.venv32`, `scripts/setup_x86.bat`)
- 더블클릭 파일 `MockApp_실행.bat`, `자동입력_데모.bat`, `도구_콘솔.bat` + `scripts/menu.py`, 안내 `doc/TESTING.md`
- 테스트 `tests/test_tools.py` 21개, `tests/test_screenmap.py` 5개 → 전체 48개 통과(60초)

**결과·발견**
- 완료 기준 통과: 화면 ② 32칸 + 시험항목 2건 입력 → 등록 → DB 내부 값 **100% 일치**. 데모 27/27 일치(64bit·32bit 워커)
- **64bit 워커로 32bit 대상 조작 가능**(메시지 방식만 쓰므로). 32bit 워커도 같은 테스트 통과 → 기본은 64bit 워커로 결정(PLAN 4장)
- 입력 방식 매트릭스 핵심(MockApp 64/32bit 같음):
  - 콤보 `CB_SETCURSEL`만 → 화면만 바뀌고 내부 값 빈 값. `+CBN_SELCHANGE` 통지 또는 키 메시지로 해결
  - 검색 연동 칸 `WM_SETTEXT`·UIA SetValue → 이름은 들어가도 **숨은 코드가 빈 값**(LostFocus 없음). 포커스 이동까지 해야 코드가 채워짐
  - **숫자 칸 `WM_SETTEXT`는 KeyPress 숫자 필터를 건너뜀**(`12a3`이 그대로 들어감) → 숫자 칸 기본 방식을 글자 메시지(`chars`)로 바꿈. 처음 계획(SETTEXT 우선)에서 바뀐 부분
  - DTPicker `WM_SETTEXT`, AfxWnd40 `BM_CLICK`은 무시됨 → 키 메시지 / 마우스 메시지
  - 툴바 엄격 모드(커서 위치 검사)에서는 메시지 클릭이 무시되고 SendInput 클릭만 됨
- **그리드 Ctrl+C를 전경 없이 성공**: 대상 스레드와 입력 상태를 공유(AttachThreadInput)한 채 Ctrl을 눌린 상태로 설정(SetKeyboardState)하고 C 키 메시지를 보내면 GetKeyState로 Ctrl을 확인하는 그리드도 복사함. P1 기록("SendInput으로만 성공")을 고침. 단, 연결 직후 키 상태가 초기화되는 경우가 있어 50ms 대기 + 1회 재시도. 실제 Spread에서도 되는지는 P2.5에서 확인
- 메시지박스 버튼 글자는 `예(&Y)` 형식 → 단축키 표시를 빼고 비교해야 함
- 권한 차이(일반 워커 → 관리자 대상)는 SendMessageTimeout이 ERROR_ACCESS_DENIED로 실패 → "응답 없음"과 구분해 `access_denied`로 알림. 연결할 때 대상이 관리자 권한이면 경고
- IPC는 처음에 multiprocessing 기본 전송(pickle)으로 만들었다가 **JSON 바이트 전송으로 바꿈**(명세의 JSON-RPC와 일치, 역직렬화 위험 제거)
- bat 파일: 한글 파일명 + `chcp 65001`에서 cmd가 한글 줄을 가끔 잘못 해석함(메뉴 한 줄이 명령으로 실행됨) → bat는 영문만 두고 메뉴·안내는 Python(`scripts/menu.py`)에서 출력하도록 바꿈. 상대 경로 `cmd /c 파일.bat`은 이 개발 셸에서만 실패(탐색기 더블클릭 방식인 전체 경로는 정상)
- 확인 못 한 것: **관리자 권한 조합**(관리자 MockApp ↔ 일반/관리자 워커). UAC 확인 창이 필요해 사용자 확인으로 남김(TESTING.md 2장)

**다음 할 일**
- P2.5: 검사기 v4 쓰기 테스트 모드 → 이 PC MockApp에서 검증 → 사내 PC 배포 zip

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

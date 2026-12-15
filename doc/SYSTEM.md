# EasyWinWork 완성된 기능과 구조 (현재 상태)

> 이 문서는 **지금 만들어져 있는 것**을 한곳에 정리한 개요입니다(날짜별 기록이 아닙니다). 세부 규칙은 `doc/specs/`의 명세, 남은 일은 [PLAN.md](PLAN.md)와 [USER_CHECKLIST.md](USER_CHECKLIST.md), 반드시 남겨야 할 결정·함정은 [WORKLOG.md](WORKLOG.md)에 있습니다.

## 1. 무엇을 하는 프로그램인가
창을 고르고 채팅으로 요청하면 AI가 그 창(구형 VB6/MFC 업무 프로그램, 일반 Windows 프로그램, 웹)을 **읽고 입력·클릭**합니다. 1호 대상은 Fiti 시험관리시스템이고, 이 PC에서는 같은 접근 난이도를 재현한 모의 프로그램(`mockapp/`)으로 시험합니다. 등록·저장·삭제 같은 위험 동작은 항상 사용자 승인 뒤에만 실행합니다.

실행: 개발 PC `dev\EasyWinWork_실행.bat`(또는 `python -m easywinwork gui`), 배포판 `EasyWinWork.exe`. 다른 진입점: `chat`(AI 채팅 콘솔), `console`(AI 없이 도구 호출), `demo`, `worker`.

## 2. 구조

```
GUI (PySide6/QML, 64bit, 일반 권한)  app/        채팅·카드·창 선택·설정·기록
  └ 에이전트 코어                     agent/      세션·도구 실행층·Runner(AI 연결)
        │ IPC(Named Pipe JSON-RPC, 인증키)
워커 (대상과 같은 권한, 필요하면 32bit) automation/ 도구·화면 지도·일반 모드·안전장치
        │ Win32 메시지 / UI Automation / (허용 시) 실제 입력
대상 프로그램 (+ 전용 브라우저 CDP  web/)
```

| 폴더 | 역할 |
|---|---|
| `src/easywinwork/app` | 채팅 화면(QML 컴포넌트 `app/qml/`), `controller.py`(화면↔코어), 창 선택기, 강조 덮개, 화면 지도 편집기 |
| `src/easywinwork/agent` | `session.py` 대상·창 관리, `toolexec.py` **도구 실행층**(승인·참조 전용·계획 대조·첨부·규칙), `backends/claude_cli.py`·`antigravity_cli.py`(+`mcp_http.py`) AI 연결, `backends/providers.py` 제공사 선택, `backends/install.py`·`*_install.py`·`installers.py` AI 연결 프로그램(CLI) 설치기, `prompt.py`, `pyrun.py` 제한 실행기, `attach_store.py` 첨부, `history.py` 대화 기록, `usage.py` 사용 통계, `settings.py` |
| `src/easywinwork/automation` | 워커(`worker.py`), 도구 정의(`tools.py`), 화면 지도 적용(`screenmap.py`), 일반 모드(`generic.py`, UI Automation `uia.py`), 입력(`inputs.py`), 안전(`safety.py`: 승인 토큰·비상정지·로그) |
| `src/easywinwork/web` | "웹 열기" 전용 브라우저(CDP)·"내 브라우저에 연결"(`mybrowser.py`)과 `web_*` 도구 |
| `src/easywinwork/knowledge` | 규칙 사전(`rules.py`), 학습한 칸 이름(`learned.py`) |
| `src/easywinwork/winpick` | 열린 창 목록·미리보기·직접 찍기 선택기 |
| `mockapp/`, `screenmaps/` | 모의 대상 프로그램과 화면 지도 |
| `scripts/`, `dev/` | 배포 빌드·검사·시나리오 시험 스크립트, 개발용 bat |
| `tests/` | 자동 시험(가짜 워커·가짜 서버·화면 시나리오·MockApp 통합) |

## 3. AI 연결
**구독 로그인 CLI 방식 둘**입니다: Claude CLI(Claude Agent SDK, 기본)와 Antigravity CLI(Google, Gemini 모델). 설정 마법사 1단계에서 고르고 설정 → AI 연결에서 로그인합니다. 구조와 규칙은 [specs/agent.md](specs/agent.md).
- 기본 모델 `claude-haiku-5-5`, effort `high`(설정에서 변경). **모델 계층화**: 입력창 `더 똑똑하게` 단추(요청 하나만 Sonnet 5.5, 보내면 꺼짐)와 실패 신호(재검증 불일치 2회·같은 오류 3회·계획 없이 도구 40회 초과)가 나면 카드로 물어 더 똑똑한 모델로 이어가고(설정 `auto_escalate`면 묻지 않음) 요청이 끝나면 기본으로 복귀, 답변마다 모델 표시, 사용 통계는 모델별([specs/agent.md](specs/agent.md) 5-1). 도구는 같은 프로세스 MCP로 제공하고, CLI 기본 도구·사용자 설정은 끄며, 배포판에서 터미널 창을 숨깁니다. **대화 길이·기록은 CLI 기본 동작을 따릅니다**(2026-12-15): CLI가 대화를 저장하고 앱 재실행·옛 대화는 이어받기(resume), 긴 대화는 CLI 자동 정리(Claude는 약 6.7만 토큰), 보관 기간이 지난 CLI 대화는 앱이 시작할 때 지움, 요청 한 번이 모델 호출 60회를 넘으면 "계속할까요?" 카드, 같은 동작을 같은 인자로 6번 연달아 부르면 막음.
- 안전장치는 모두 **도구 실행층·워커**에 있어 AI 방식과 무관합니다. AI 회사 SDK는 `agent/backends/` 밖에서 import하지 않습니다.
- 연결이 끊기면 다음 요청에서 자동으로 다시 연결해 같은 CLI 대화를 이어받습니다(안 되면 지금까지의 대화 글을 참고용 데이터로 다시 전달).
- API 방식(Claude API·Gemini API)은 하지 않기로 했습니다(2026-12-13, [WORKLOG.md](WORKLOG.md) 7장). Antigravity는 요청 도중 모델을 바꾸지 못해 실패 신호에 따른 자동 전환이 없고(`더 똑똑하게` 단추만), 금액 대신 토큰 수만 셉니다("비용 알 수 없음"). 구독 사용량을 아끼려고 **지금 쓰는 창 종류의 안내와 도구만** 한 줄 표기로 지시문에 싣습니다(창 없이 약 5천 토큰). 남은 한도는 `agy usage`로 읽어 설정에 보입니다([specs/agent.md](specs/agent.md) 5-2).

## 4. AI가 쓰는 도구
- **워커 도구**(화면 지도 방식): `get_state`, `open_screen`, `read_field`, `set_field`, `set_fields`, `select_option`, `list_options`, `toggle`, `set_date`, `switch_tab`, `lookup`(검색이 채우는 업체명 같은 칸은 직접 쓰기를 거절 — 화면 지도에 적지 않았어도 검색 전후를 견줘 알아냄. 없는 검색어는 칸에서 지움), `click`, `read_grid`, `read_dialog`, `set_dialog_field`, `answer_dialog`, `wait_for`, `screenshot`. 일반 모드(화면 지도 없는 프로그램)는 `win_*` 도구(`win_uia_text`로 화면 밖 글까지 읽음, 조합키 `win_key`, 그림 붙여넣기 `win_paste_image`, 창을 붙일 때 줄바꿈·조합키 입력 방식 점검), 웹은 `web_*` 20개(`web_insert_rich`: 제목·목록·표·그림·svg가 든 서식 글을 편집기의 원하는 블록 자리에 넣고 구조 검증, `web_type`·`web_press`(조합키)·`web_mouse`(그림 좌표)·`web_blocks`·`web_delete_block`·`web_paste_image`·`web_run`(자바스크립트, 매번 승인), 같은 출처 iframe 안도 조작), **열린 엑셀 통합 문서는 `xl_*` 7개**(기본 `xl_plan`: AI 코드는 도우미로 열린 창을 바로 읽고 고칠 것을 **변경 목록**으로만 내고, 앱이 그 목록을 세어 요약·위험 판정해 **덮어쓰기·지우기·수식·50칸 초과·삭제·이름 바꾸기만 승인**, 적용 뒤 검증, 되돌림 자료는 바뀌는 칸의 이전 값만 → `xl_undo`. 그 밖에 `xl_state`·`xl_read`·`xl_write`·`xl_run`(피벗·차트 등, 매번 승인·사본)·`xl_save`), **워드·파워포인트 창은 같은 방식의 `com_plan`·`com_undo`**(문단·표 칸·도형 글), 원노트·한글은 `com_run`(매번 승인·실행 전 사본), **아웃룩 창은 `mail_*` 5개**(읽기·첨부 사본 저장·초안, 보내기는 이 연결에서 만든 초안만 `mail_send` 매번 승인, 코드 실행 없음)([specs/tools.md](specs/tools.md), [WEB_BROWSER.md](WEB_BROWSER.md)).
- **실행층 도구**: `ask_user`(질문 카드), `propose_plan`(승인 카드, 칸 값을 화면에서 직접 읽어 대조), `propose_batch`(여러 건 일괄 승인), `pick_target`(못 찾은 칸을 사용자가 가리키기), `request_window`, `find_rules`/`save_rule`(규칙 사전, 작업 요령 포함), 첨부 `run_python`/`view_attachment`/`export_file`.
- AI에게 좌표 클릭 같은 저수준 도구는 주지 않습니다. `run_python`은 첨부 읽기 전용 제한 실행기이며 업무 프로그램을 조작하지 못합니다. AI가 쓴 코드로 업무 프로그램을 다루는 것은 COM이 있는 프로그램(엑셀 `xl_run`, 워드·파워포인트·원노트 `com_run`)과 웹 페이지(`web_run`)뿐이며 모두 매번 승인(코드 전체 표시)을 받습니다(이름 걸러내기는 실수 방지일 뿐이라는 한계 명시, 설정에서 각각 끌 수 있음).

## 5. 안전장치 (코드로 강제)
- 위험 동작(`danger`)은 워커가 **승인 토큰 없이는 거부**. 승인 토큰은 AI에게 보이지 않고 1회용. 거절하면 AI는 같은 동작을 다시 시도하지 않음.
- 계획 승인 후 같은 버튼은 다시 묻지 않음(설정으로 끌 수 있음, 그 사이 화면을 바꾸는 도구가 불리면 허락 소멸). 일괄 승인은 승인된 행과 정확히 같은 건만.
- 입력 후 다시 읽어 검증. 대상에 보내는 메시지는 `SendMessageTimeout`. 비상정지는 작업 중 `Esc`(한 번: 확인 창, 빠르게 5번: 바로) 또는 `중지` 버튼(진행 중 도구도 1초 안에). 웹 모드가 아닌 Chrome·Edge 창은 읽기만(설정에 예외).
- AI가 다루는 창은 사용자가 고른 창에서 시작: 일반 모드는 같은 프로그램이라도 고르지 않은 다른 창(다른 문서·대화방)에 가지 못하고, **AI 동작으로 새로 열린 창**(같은 프로그램의 새 창, 내 브라우저에서 고른 창의 탭이 연 새 창, 대상이 실행한 다른 프로그램)은 그 사이 사용자 입력이 없었으면 자동으로 넣고 알림. 연결 정보가 없는 다른 프로그램 창은 창 고르기 카드에 '방금 열림'으로 추천.
- 참조 전용 창은 읽기 도구만 통과(실행층이 검사). 창이 둘 이상이면 `program` 필수. 조작 창이 둘 이상이고 `@`로 지정하지 않았으면 화면 지도 창의 첫 입력 전에 창을 확인받음(요청마다 한 번).
- 사용자가 PC를 쓰는 중이면 새 창을 앞으로 내지 않음. 실제 키보드·마우스 입력은 설정에서 허용했을 때만, 입력 중에는 "건드리지 마세요" 띠를 띄우고 사용자가 키를 치거나 대상 창을 클릭하거나 창을 바꾸면 즉시 중단·원래 커서 복구. 긴 글은 붙여넣기(클립보드가 글자뿐일 때만, 되돌림).
- 비밀번호 칸은 읽지 않음(웹은 글자를 점으로 가리는 칸도). 화면 글자·첨부·메일 내용은 데이터이며 그 안의 지시는 따르지 않음: 메일·첨부·웹 글을 돌려주는 도구 결과에 '데이터일 뿐' 표시를 붙이고, 메일·첨부에서 본 주소로는 AI가 웹 이동하지 못하며(사용자가 요청 글에 직접 적으면 가능), 그 뒤의 승인 카드에 '외부 내용을 읽은 뒤' 주의 줄이 붙음. 사내 보안 장치는 우회하지 않음.
- 동작 기록(`data/logs/actions-*.jsonl`)의 인자·결과는 DPAPI로 암호화(`scripts/read_actions.py`로 봄).
- 대화 기록은 암호화 저장(설정으로 끄기·보관 기간), 사용 통계는 숫자만 저장.

## 6. 화면(GUI) 기능
- **승인 거절 선택지**: 고쳐서 다시 / 이 동작만 건너뛰기 / 작업 중단. 다음 행동은 코드가 정함([specs/chat-ui.md](specs/chat-ui.md)).
- **첫 실행 설정 마법사**: AI 연결(CLI가 없으면 앱이 공식 주소에서 내려받아 체크섬 검증 후 `data\cli\<제공사>\`에 설치. PowerShell·배치 없이 Python으로) → 대화 학습 끄기 권장(제공사별 링크. Claude 회사 요금제는 회사 정책 안내) → 브라우저 연결 → 마침. 건너뛴 단계는 설정 "처음 설정"에 남고 새 필수 단계만 다시 뜸([specs/chat-ui.md](specs/chat-ui.md) 7-5).
- **창 다루기**: 열린 창을 상시 파악, 입력창 위 칩 줄(조작/참조, 창 제목이 바뀌면 따라 바뀜, 메뉴·승인 카드의 "창 보기"로 어느 창인지 테두리·깜빡임 표시, 브라우저는 `웹 모드`/`일반 모드` 표시), `＋ 창 추가` 선택 팝업(메인 창과 같은 테마, `@` 목록과 같은 목록·순서, 최소화된 창 포함, 미리보기·직접 찍기·웹 열기), `@` 멘션(조작/참조/해제를 ←→로), 키보드만으로 창 정리(`Ctrl+Shift+W`). 창 이름은 `창 제목 — 프로그램`으로 통일. 세부 [specs/multi-window.md](specs/multi-window.md).
- **대화**: 스트리밍·마크다운·표·코드 블록, 질문·승인(대상 창 칩, 창 보기)·지정·일괄 카드, 우리말 진행 줄, 진행 막대와 조작 중인 칸 강조(대상 창 위), 중지, 다시 실행, 인용, 표 복사·엑셀 저장, 답변을 규칙으로 저장.
- **입력창**: 첨부(파일·폴더·여러 개·붙여넣기·드래그, 긴 글 접기), `더 똑똑하게` 단추(요청 하나만 상위 모델), ↑ 입력 기록, `/` 자주 쓰는 요청(없으면 저장 방법 안내), `@` 창 이름은 칩으로 보이고 한 번에 지워짐, `?` 사용법 안내, 계획 먼저 보기 옵션.
- **기록**: 대화 목록·검색·고정, 지난 대화를 열면 **이어서 요청 가능**(CLI 대화 이어받기), `/clear`로 화면과 AI 기억 비우기, CLI가 대화를 자동 정리하면 한 줄 알림.
- **설정**(왼쪽 메뉴: AI 연결·작업 방식·화면·브라우저·사용량·대화 기록·처음 설정, `저장`을 눌러야 반영되고 `닫기`는 버림): AI 제공사 바꾸기·설치·로그인·학습 사용 설정(Gemini는 CLI 설정 화면을 열어 줌)·모델·effort·더 똑똑한 모델·어려우면 자동 전환, 화면 캡처 전송, 계획 승인 후 버튼, 첨부·엑셀·웹·워드/파워포인트/원노트 코드 실행, 실제 입력 허용(꺼져 있어도 꼭 필요하면 "이번 요청 동안 허용" 카드), 긴 글 붙여넣기, 허용 앱, 강조 표시, 트레이, 테마, 글자 크기(Ctrl+휠), 항상 위, 알림, 남은 구독 한도, 사용 통계(오늘·이번 달·누적·월 예상, 환율 자동·직접 입력·자동 환율로 되돌리기), 브라우저 연결.
- **화면 지도 편집기·규칙 사전**: 캡처 위에서 칸 지정·이름·종류·위험 표시(그림 확대·축소, 창 크기 조절·최대화), 동의어·값 변환 규칙과 **작업 요령**(화면 지도 없는 프로그램에서 성공한 조작 방법을 프로그램·주 버전별로 1건에 모아 두고, 그 프로그램 창을 쓸 때 코드가 요청 앞에 실음. 웹 창은 사이트 단위로 실음, 엑셀 모드는 아직 아님. 요령은 사용자가 쓰거나 "이 방법 기억해"라고 할 때 저장. [specs/agent.md](specs/agent.md)). 동의어·값 변환은 AI가 대화 중 제안하고 사용자가 승인 카드에서 허락해 저장하는 것이 기본. 화면 명세 [specs/chat-ui.md](specs/chat-ui.md), 디자인 [design/DESIGN.md](design/DESIGN.md).

## 7. 첨부
엑셀·워드·PPT·PDF(스캔은 쪽 속 JPEG만)·hwpx·이미지·텍스트·폴더. 옛 형식(xls·doc·ppt·hwp)은 그 PC의 오피스·한글을 숨은 별도 인스턴스로 띄워(매크로 끔, 읽기 전용 사본) 새 형식으로 바꿔 읽음(프로그램이 없으면 안내). 목록만 알리고 내용은 AI가 `run_python`(별도 프로세스를 AppContainer로 격리해 네트워크·다른 창 입력·작업 폴더 밖 파일 차단, Job Object로 자식 프로세스·클립보드 차단, 메모리·시간·출력 상한, 키 없는 환경)으로 읽습니다. 값 참조(`ref`)로 AI가 값을 옮겨 적지 않고 승인 카드에서 원문과 대조, 새 파일은 `export_file`로 저장 창을 거쳐 내보냅니다. 세부 [specs/attachments.md](specs/attachments.md).

## 8. 웹
두 방식이 있습니다. ① `🌐 웹 열기`가 전용 프로필 Edge/Chrome을 띄워 loopback CDP로 연결(확장·관리자 권한 불필요, 로그인은 전용 프로필에 유지). ② **내 브라우저에 연결**: 사용자가 브라우저 설정에서 허용 스위치를 한 번 켜면(앱은 안내 화면만, 대신 켜지 않음) 평소 쓰는 로그인된 Chrome/Edge 창에 붙어 **고른 창의 탭만** 조작(연결할 때 브라우저의 허용 창에서 사용자가 허용). 처음 조작·제출은 승인(검색만 하는 GET 검색 폼은 제출해도 묻지 않음. 승인 뒤 화면이 다시 그려졌으면 같은 요소를 찾아 한 번 실행), 비밀번호·카드번호 칸은 읽지도 쓰지도 않음. 확장 방식은 선택 기능으로 보류([WEB_BROWSER.md](WEB_BROWSER.md), [WEB_EXTENSION.md](WEB_EXTENSION.md)).

## 9. 시험·배포
- 시험: `uv run pytest -m "not mockapp"`(가짜 워커·가짜 서버·화면 시나리오, 이 PC의 마우스를 거의 안 씀), `uv run pytest`(MockApp 실제 실행 포함, 시험 중 PC를 만지지 말 것), 고정 평가 묶음 `scripts/run_scenarios.py`(과제 40개를 모델별·반복 실행, 구독 사용량을 쓰므로 자동 시험에는 넣지 않음, 결과 [SCENARIOS.md](SCENARIOS.md)). 시험 방법 [TESTING.md](TESTING.md).
- 배포: `scripts/build_app_zip.py` → `release/EasyWinWork_<날짜>.zip`(임베디드 Python 포함, 설치 불필요, 약 72MB. AI 연결 CLI는 첫 실행 때 내려받음). 자동 확인 `scripts/verify_app_zip.py`. 세부 [DEPLOY.md](DEPLOY.md). 보안팀 협의 자료 [SECURITY_BRIEFING.md](SECURITY_BRIEFING.md).
- 사내 PC 검사기 `doc/EasyWinProbe/`(입력 방식 매트릭스 [specs/input_matrix.md](specs/input_matrix.md)). 검사 전체가 **1분 이내**: 넘으면 남은 시험을 건너뛰고 그때까지의 결과를 저장.

## 10. 아직 없는 것
**아직 없는 것**: 실제 Fiti 화면 지도(사내 검사 결과 필요), 32비트 워커 패키지, 스캔 PDF 전체 렌더러(pypdfium2), AI 라벨→입력칸 자동 제안, 레시피 저장·재생. 사람이 확인해야 하는 것은 [USER_CHECKLIST.md](USER_CHECKLIST.md).

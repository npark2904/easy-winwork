# 도구 API (워커의 의미 단위 도구)

> 에이전트(AI)는 이 도구만 호출한다. 좌표 클릭·메시지 같은 저수준 동작은 노출하지 않는다.
> 구현: `src/easywinwork/automation/tools.py`. IPC로 부를 때는 `call_tool(name, args)`.

## 1. 공통 규칙

- 칸·버튼·탭은 **화면 지도 이름**(또는 별칭)으로 부른다. 못 찾으면 비슷한 이름 후보를 돌려준다.
- 결과는 항상 JSON 객체:
  ```json
  {"ok": true, "field": "Style No", "value": "ST-001", "verified": true, "method": "settext_focus", "notes": []}
  {"ok": false, "error": {"code": "not_found", "message": "...", "candidates": ["Style No", "Po No"]}}
  ```
- **입력 후에는 반드시 다시 읽어 검증**한다(`verified`). 검증 실패면 다음 방식으로 재시도하고, 모두 실패하면 `ok:false`.
- 대상이 응답하지 않으면(`SendMessageTimeout` 초과) `error.code = "target_hung"`.
- 비상정지(Ctrl+Alt+Q 또는 IPC `stop`) 상태면 모든 도구가 `error.code = "stopped"`.
- 비밀번호 칸(ES_PASSWORD)은 읽지 않는다(`value: "(비밀번호 칸)"`).
- 모든 호출은 동작 로그(`data/logs/actions-YYYYMMDD.jsonl`)에 남는다(마스킹 옵션).

### 오류 코드
| code | 뜻 |
|---|---|
| `not_attached` | 대상 창이 없음(프로그램이 꺼짐/창 못 찾음) |
| `not_found` | 지도에 그런 이름이 없음 |
| `control_missing` | 지도에는 있으나 화면에서 창을 못 찾음(화면이 다름) |
| `disabled` | 비활성 칸 |
| `invalid_value` | 콤보에 없는 값, 날짜 형식 오류 등 |
| `verify_failed` | 입력했지만 다시 읽은 값이 다름 |
| `needs_approval` | danger 동작에 승인 토큰이 없거나 틀림 |
| `ambiguous` | 검색 결과가 여러 개(후보 목록 포함) |
| `dialog_open` | 메시지박스/팝업이 떠 있어 먼저 처리해야 함 |
| `access_denied` | 권한 차이(대상이 관리자 권한, 워커는 일반 권한) → 관리자 워커 필요 |
| `no_screen`, `unknown_screen` | 열린 업무 화면이 없음 / 화면 지도에 없는 화면 |
| `no_result` | 검색 팝업 결과 없음 |
| `tab_failed`, `lookup_failed`, `open_failed`, `menu_failed` | 탭 전환·검색 팝업·화면 열기·메뉴 조작 실패 |
| `target_hung`, `stopped`, `unsupported`, `bad_args`, `internal` | 위 설명 참고 / 인자 오류 / 예상 못 한 오류 |

## 2. 도구 목록

| 도구 | 인자 | 결과 | 설명 |
|---|---|---|---|
| `get_state` | `all_tabs?: bool` | `text`, `screen`, `tabs`, `fields`, `dialogs` | 현재 화면 요약(압축 텍스트). 기본은 **지금 보이는 탭의 칸만**. 값이 긴 칸은 잘라서 |
| `open_screen` | `screen` | `screen` | 메뉴로 화면을 연다(이미 열려 있으면 앞으로) |
| `read_field` | `field` | `value` | 칸 값 읽기(체크는 화면 캡처 판별) |
| `set_field` | `field, value` | `value, verified, method` | 칸 종류에 맞는 방식으로 입력 후 검증. 콤보·날짜·체크도 받음 |
| `set_fields` | `items: [{field, value}]` | `results[]` | 여러 칸 일괄 입력(탭 전환 포함). 하나가 실패해도 나머지는 진행, 실패 목록 반환 |
| `select_option` | `field, option` | `value` | 콤보 선택(정확 → 정규화 일치) |
| `list_options` | `field` | `options[]` | 콤보 항목 |
| `toggle` | `field, on: bool` | `value` | 체크 켜기/끄기(이미 그 상태면 그대로) |
| `set_date` | `field, date: YYYY-MM-DD` | `value` | 날짜 입력 |
| `switch_tab` | `tab` | `tabs` | 탭 전환(안쪽 탭이면 바깥 탭부터) |
| `lookup` | `field, keyword, choose?: int\|str` | `value, code, candidates?` | 돋보기 검색 팝업으로 선택. 결과가 여럿이고 `choose`가 없으면 `ambiguous` + 후보 |
| `click` | `button, approval?: str` | `clicked` | 버튼/툴바 클릭. danger면 승인 토큰 필요 |
| `read_grid` | `grid, max_rows?` | `rows[][]` | 그리드 읽기(Ctrl+C → 클립보드, 원래 클립보드 복원). 막히면 `unsupported` + 캡처 권장 |
| `read_dialog` | — | `dialogs[]` (`title, text, buttons`) | 떠 있는 메시지박스/팝업 |
| `answer_dialog` | `button` | `closed` | 메시지박스 버튼 누르기("예", "확인" 등) |
| `wait_for` | `what: dialog\|no_dialog\|field_value, field?, value?, timeout?` | `ok` | 조건이 될 때까지 대기 |
| `screenshot` | `target?: form\|<칸 이름>, margin?, max_side?` | `png_base64, w, h` | 필요한 영역만 캡처(토큰 절약). 기본 긴 변 800px |

### 승인(안전)
- 승인 토큰은 **에이전트 도구가 아니다**. GUI/콘솔이 사용자 승인 후 워커의 특권 메서드 `issue_approval(action)`으로 받는다.
- 토큰은 `action`(예: `click:등록`)과 화면에 묶이고, 한 번만 쓸 수 있으며 120초 뒤 만료된다.
- 워커 코드가 검사하므로 AI가 토큰을 지어내도 실행되지 않는다.

## 3. IPC (Named Pipe JSON-RPC)

- 주소: `\\.\pipe\easywinwork-<랜덤>`, `multiprocessing.connection`(authkey 인증). authkey는 사용자만 읽을 수 있는 임시 파일로 전달하고 워커가 읽은 뒤 지운다.
- 요청: `{"jsonrpc": "2.0", "id": 1, "method": "call_tool", "params": {"name": "set_field", "args": {...}}}`
- 메서드: `ping`, `status`(연결·권한·비트수), `attach{title_contains?, hwnd?, screenmap?}`(대상이 관리자 권한이면 `warning`), `call_tool{name, args}`, `list_tools`(에이전트용 정의: 이름·설명·입력 스키마), `field_names`(콘솔용), `issue_approval{action}`, `stop`, `resume`, `shutdown`
- 구현: `automation/worker.py`(서버), `automation/client.py`(`WorkerClient`, `launch_worker(mode)`)
- 워커 실행기(`launcher.py`): 일반 권한 / 관리자 권한(ShellExecuteEx `runas`) / 32bit Python 선택

## 4. 디버그 콘솔 (`도구_콘솔.bat`)

AI 없이 도구를 한글 명령으로 직접 부른다.

| 명령 | 도구 |
|---|---|
| `상태` / `상태 전체` | get_state |
| `읽기 <칸>` | read_field |
| `입력 <칸> <값>` | set_field |
| `선택 <칸> <항목>` | select_option |
| `목록 <칸>` | list_options |
| `체크 <칸> 켜기\|끄기` | toggle |
| `날짜 <칸> 2026-12-31` | set_date |
| `탭 <탭>` | switch_tab |
| `검색 <칸> <검색어> [번호]` | lookup |
| `클릭 <버튼>` | click (danger면 콘솔이 y/n 승인 후 토큰 발급) |
| `그리드 <이름>` | read_grid |
| `대화상자` / `응답 <버튼>` | read_dialog / answer_dialog |
| `화면 [칸]` | screenshot (파일로 저장) |
| `칸목록` | 화면 지도의 칸 이름 |
| `도움말`, `끝` | |

칸 이름에 공백이 있어도 된다(가장 긴 이름부터 맞춰 봄): `입력 Protocol / Standard MS 0850`.

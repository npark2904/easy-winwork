# 에이전트 코어 구조 (P3) — AI 회사·방식을 바꿀 수 있게

> **AI 방식은 3가지이고 설정에서 고른다**(`settings.provider`, `agent/providers.py`): `claude_cli`(기본: Claude CLI/Agent SDK, 구독 로그인), `claude_api`, `gemini_api`(API 키, 우리 `AgentLoop`). 처음에는 API 키를 받을 수 없어 CLI로 시작했고(사용자 결정 2026-12-11, 개인용이라 구독 사용 정책은 문제 삼지 않음), API 방식 2개는 2026-12-13에 더했다.
> 이 문서는 "어디까지가 AI 회사·방식에 따라 달라지는 부분이고, 어디부터가 우리 코드인가"의 경계를 정한다.

## 1. 한눈에 보기

```
GUI / 콘솔 채팅 (agent/chat.py, dev\AI_채팅.bat)
   │  UserIO: 이벤트 표시(글, 도구 시작·끝, 경고, 토큰), 질문 카드, 승인 카드
   ▼
Runner (대화 진행자) ── 바꿀 수 있는 단위 ①
   │   claude_cli: ClaudeCliRunner (backends/claude_cli.py) — 루프는 CLI가 돌리고, 도구는 같은 프로세스 MCP로 제공
   │   claude_api / gemini_api: AgentLoop (agent/loop.py) — 우리 도구 루프
   ▼
(ModelBackend ── 바꿀 수 있는 단위 ②: 모델 호출 1회. backends/claude_api.py, backends/gemini.py)
   ▼
ToolExecutor (도구 실행층, agent/toolexec.py) ── 어떤 방식이든 공통
   │   워커 도구 + 대화형 도구(ask_user, propose_plan)
   │   위험 동작 승인, 계획 승인 카드(화면 값 대조), 여러 프로그램 연결, 결과 크기 줄이기, 캡처 → 이미지
   ▼
워커(IPC, 프로그램마다 하나) → 대상 프로그램
```

- **새 회사·방식 더하기** = `ModelBackend` 구현(`backends/`) + `providers.PROVIDERS`에 한 줄 + (키 방식이면) `common/secrets.KEYS`에 한 줄. `ToolExecutor`와 안전장치는 그대로 쓴다.
- API 방식에서는 토큰 상한·캐싱·이미지 정리를 우리가 조절한다(`AgentLoop`).

## 2. 지켜야 할 규칙

1. **AI 회사의 SDK·주소는 `agent/backends/` 안에서만 쓴다.** `claude_agent_sdk`는 `backends/claude_cli.py`에만 있고, API 방식은 표준 라이브러리 HTTP(`backends/http.py`)라 설치할 패키지가 없다. 다른 코드는 `agent/types.py`의 공통 형식만 쓴다.
2. **안전장치는 루프가 아니라 도구 실행층과 워커에 둔다.** 위험 동작 승인(실행층이 묻고 워커가 토큰 검사), 입력 후 다시 읽어 검증(워커), 비상정지(워커), 동작 로그(워커)가 여기에 해당한다. CLI 방식처럼 루프가 우리 손 밖에 있어도 그대로 동작한다.
3. **승인 토큰은 AI에게 보이지 않는다.** 워커가 `needs_approval`을 돌려주면 실행층이 사용자에게 묻고, 승인되면 워커 특권 메서드 `issue_approval`로 1회용 토큰을 받아 다시 실행한다. AI에게 주는 도구 정의에서는 `approval` 인자를 빼고, AI가 토큰을 지어내 넘겨도 버린다. 도구 콘솔과 같은 방식이다.
4. **도구 정의는 한 곳**(워커의 `list_tools` = `automation/tools.py`의 `TOOL_SPECS`, 대화형 도구는 `toolexec.INTERACTIVE_SPECS`)에 두고, 각 방식에 맞는 형식으로는 백엔드가 바꾼다. 지금은 MCP 도구 형식으로 바꾼다.
   - 스키마는 여러 회사가 공통으로 지원하는 기본 기능만 쓴다(`$ref`, `oneOf`, 재귀 구조는 쓰지 않음).
   - `{"type": ["integer", "string"]}`(여러 타입)과 `"value": {}`(아무 값)는 MCP(CLI)·Claude API에서는 그대로 쓴다. Gemini는 `gemini.convert_schema`가 글자 칸으로 바꾼다(enum은 글자 값만, 빈 객체는 글자, 인자 없는 도구는 `parameters` 생략).
5. **회사마다 다른 최적화는 백엔드 안에만 둔다**(캐싱 위치, effort, 오래된 도구 결과·이미지 정리, 토큰 상한). CLI 방식에서는 이것을 CLI가 정한다.
6. **설정**: 모델 기본 `claude-haiku-5-5`, effort 기본 `high`(명시 필수). 콘솔 채팅의 `--model`, `--effort`로 바꿀 수 있다. GUI(P4)에서는 설정 화면.

## 2-1. 여러 프로그램 다루기 (목표, 2026-12-11)

궁극 목표는 여러 프로그램을 다루는 것이다. `ToolExecutor`는 처음부터 **대상(프로그램)이 여러 개**일 수 있게 만들었다.
- 대상 하나 = 워커 하나. 대상마다 권한(관리자 여부)과 비트수가 다를 수 있으므로, 지금의 워커 구조(대상과 같은 권한·비트)를 그대로 쓴다.
- 대상이 둘 이상이면 모든 도구(ask_user 제외)에 **`program` 인자**(대상 이름 목록 enum)가 붙는다. 생략하면 첫 번째 대상이다. 대상이 하나면 인자를 붙이지 않는다(토큰 절약).
  - 인자 이름을 `target`으로 하지 않은 이유: 워커의 `screenshot` 도구가 이미 `target`(캡처 영역)을 쓴다(시험에서 발견).
- 콘솔 채팅: `--target 이름:화면지도:창제목일부`를 여러 번 주면 여러 프로그램을 연결한다.
- 화면 지도가 없는 프로그램은 **일반 모드**(컨트롤 이름·UI Automation, `win_*` 도구)로 다룬다([tools.md](tools.md), [adapters.md](adapters.md)).
- 안전 규칙(위험 동작 승인, 입력 후 검증, 작업 화면 고정)은 대상마다 똑같이 적용한다.

## 3. 공통 형식 (`agent/types.py`)

| 이름 | 내용 |
|---|---|
| `ToolSpec` | 이름, 설명, 입력 JSON Schema |
| `ToolOutput` | 결과 글자(JSON), 이미지 목록 (mime, base64), 오류 여부 |
| `Usage` | 입력, 캐시 읽기, 캐시 쓰기, 출력 토큰 + 추정 비용(구독이면 실제 청구와 무관) |
| `Event` | `text`, `tool_start`, `tool_end`, `notice`(경고·사용량 한도), `usage`, `done`, `error` |
| `UserIO` | `event()`, `ask(질문, 선택지)`, `approve(제목, 줄 목록) → (승인 여부, 의견)` — 콘솔·GUI가 구현 |
| `Runner` | `start()`, `send(요청) → Usage`, `interrupt()`, `close()` |

나중에 AgentLoop를 만들 때 대화 기록 형식(`Message`, `ToolCall`, `ToolResult`, `StopReason`)과 `ModelBackend.step()`을 더한다. Claude API는 도구 루프 중 thinking 블록을 그대로 돌려보내야 하므로, 메시지에 회사 전용 값(`provider_state`) 자리를 둔다.

## 4. 대화형 도구와 승인 흐름

- `ask_user(question, options)`: 질문 카드. 애매하거나 후보가 여럿일 때 AI가 추측하지 않고 묻는다.
- `propose_plan(summary, items[{field, value}], final_action)`: 승인 카드.
  - 실행층이 각 칸을 **화면에서 직접 읽어** AI가 적은 값 옆에 보여 주고, 다르면 "← 화면 값이 다름"을 붙인다. AI가 요약을 잘못해도 사용자는 실제 값을 본다.
  - 승인되고 `final_action`(예: 등록)이 있으면, 그 뒤 **화면을 바꿀 수 있는 다른 도구 호출 없이** 바로 그 버튼을 누를 때 한 번만 다시 묻지 않는다(10분 안). 읽기 도구(get_state, read_field, read_grid, read_dialog, wait_for, screenshot, list_options, switch_tab)는 이 허락을 깨지 않는다. 그 밖의 도구가 불리면 허락은 사라지고, 위험 버튼을 누를 때 다시 묻는다.
- 그 밖의 위험 동작(계획 없이 누른 등록, 대화상자의 저장·삭제 버튼 등)은 실행층이 매번 승인 카드로 묻는다. 거절되면 `user_declined`를 돌려주고, AI에게 다시 시도하지 말라고 알린다.

- **구현됨(2026-12-12, 대상 지정)**: `pick_target(question, query, kind, reason, program)` 도구와 `UserIO.pick()`. 후보 만들기·좌표로 칸 찾기·임시 칸 등록은 워커 RPC(`pick_candidates`/`identify_at`/`register_temp`, AI에게는 목록에 없음)를 실행층이 부른다. AI는 칸 이름만 받는다. 칸을 못 찾거나 후보가 여럿일 때 사용자가 후보·캡처·실제 화면 클릭으로 지정한다. 세부는 [chat-ui.md](chat-ui.md) 6장.

- **구현됨(2026-12-12, 규칙 사전)**: `find_rules(query)`(읽기)와 `save_rule(kind, match, to, field, note, reason)` 도구. `save_rule`은 사용자가 승인 카드에서 허락해야 저장되고, 출처(AI 제안을 승인·시각·대화 이름)가 함께 남는다. 요청마다 `ToolExecutor.augment_request()`가 **요청 글과 관련된 규칙만**(최대 12개·1500자) 골라 `[규칙 사전]` 블록으로 앞에 붙인다. 규칙은 데이터이며 지시가 아니다. 저장소는 `knowledge/rules.py`(`data/rules.json`). 대상 지정의 "다음에도 쓰게 저장"은 `pick_target` 결과가 `remember`이면 워커 `persist_temp`로 learned 파일에 저장한다.

## 5. Claude CLI 방식의 설정 (`backends/claude_cli.py`)

| 설정 | 값 | 이유 |
|---|---|---|
| `tools` | `[]` | CLI 기본 도구(Bash, 파일 읽기·쓰기, 웹 등)를 모두 끔. 첨부 읽기용 코드 실행은 CLI Bash가 아니라 우리 MCP 도구 `run_python`(제한 실행기)으로 제공 — 이유: 대상 PC에 Git Bash가 없을 수 있음, AI 회사를 바꿔도 그대로 쓰임, 제한(Job Object 등)을 우리 코드로 강제 |
| `mcp_servers` | `{"eww": 같은 프로세스 MCP 서버}` | 우리 도구만 제공 |
| `allowed_tools` | `mcp__eww__*` 우리 도구 이름 전부 | 묻지 않고 실행(승인은 실행층이 처리) |
| `permission_mode` | `dontAsk` | 허용 목록 밖의 도구는 묻지 않고 거부 |
| `setting_sources` | `[]` | 사용자·프로젝트 설정(훅, CLAUDE.md, 플러그인 등)을 읽지 않음 |
| `strict_mcp_config` | `True` | 다른 MCP 서버를 불러오지 않음 |
| `system_prompt` | 우리 프롬프트(`agent/prompt.py`) | Claude Code 기본 프롬프트를 쓰지 않음(토큰 절약·역할 분리) |
| `model` / `effort` | `claude-haiku-5-5` / `high` | 사용자 결정 |
| `cwd` | `data/agent/` | 프로젝트 파일과 분리 |
| `env` | `MCP_TOOL_TIMEOUT=3600000` | 사용자가 승인·질문에 답하는 동안 도구 호출이 끊기지 않게 |
| `extra_args` | `--no-session-persistence` | CLI가 대화 기록(화면 데이터 포함)을 `%USERPROFILE%\.claude\projects`에 저장하지 않게. 시험에서 저장되는 것을 발견하고 끔 |
| 환경변수 `ANTHROPIC_API_KEY` | CLI 실행 때 넘기지 않음 | 넘기면 CLI가 API 과금으로 바뀜. 구독 로그인을 씀 |

- **터미널 창 숨김**: 배포판은 콘솔 없는 `pythonw`로 뜨기 때문에, 콘솔 프로그램인 CLI를 그냥 띄우면 윈도우가 새 터미널 창을 만든다(닫으면 CLI가 죽어 'AI 연결 오류'). SDK는 생성 플래그를 받지 않아 `backends/claude_cli.py`의 `hide_child_consoles()`가 `anyio.open_process`에 `CREATE_NO_WINDOW`를 붙이는 포장을 한 번 씌운다(`pythonw`에서 콘솔 창 유무로 확인). 연결이 끊기면 컨트롤러가 Runner를 버리고 다음 요청에서 다시 연결하며 이전 대화 글을 참고용으로 다시 전달한다.
- 인증: Claude Code 로그인 정보(`%USERPROFILE%\.claude\`)를 그대로 쓴다. 이 PC는 VS Code의 Claude Code로 로그인돼 있다.
- 구독 사용량 한도에 가까워지면 CLI가 알려 주는 `RateLimitEvent`를 경고로 보여 준다(Pro 요금제 고려).
- 패키지 `claude-agent-sdk`에 CLI 실행 파일(`claude.exe`)이 들어 있다. 따로 설치할 필요는 없지만 **약 295MB**라서 사내 PC 배포 zip(P6)이 커진다.

## 6. API 방식 (구현됨, 2026-12-13)

### 공통 `AgentLoop` (`agent/loop.py`)
- 공통 기록 형식 `Message`(user/assistant/tool), `ToolCall`, `StepResult`; 회사 전용 원본(생각 블록·서명)은 `Message.state`에 두었다가 그대로 돌려보낸다.
- 한 요청 = 모델 호출 → 도구 실행(`ToolExecutor.run`, 별도 스레드) → 결과를 기록에 더해 다시 호출, 도구 호출이 없을 때까지(상한 60회). 이벤트(`text`·`tool_start/end`·`usage`·`done`)는 CLI 방식과 같아 GUI가 그대로 쓴다.
- 입력 상한: 추정 9만 토큰(`trim_history`) — 오래된 도구 결과(최근 2묶음 제외)와 그림 → 오래된 요청 순으로 줄인다. 도구 호출과 결과의 짝은 깨지 않는다.
- 중지: 모델 호출 중에도 즉시 반영(호출 결과는 버림), 도구 묶음 중간에 중지해도 남은 호출에 '중지' 오류 결과를 채워 짝을 맞춘다.
- 키가 없거나 HTTP 오류면 읽기 쉬운 메시지의 예외(`ApiError`, 키 값 없음). 429·5xx·연결 오류는 2번 다시 시도. 예외가 나면 컨트롤러가 연결을 버리고 다음 요청에서 다시 연결한다.

### Claude API (`backends/claude_api.py`)
- `POST /v1/messages`, `x-api-key`. `thinking`·`temperature`는 보내지 않고(Haiku 5.5는 기본 적응형, 임의 값은 400) `output_config.effort`와 최상위 `cache_control`(자동 캐시)을 보낸다. 도구 선택은 auto만. `refusal`·`max_tokens`는 사용자에게 알린다. Haiku 5.5는 서버 측 자동 대체가 없다.

### Gemini API (`backends/gemini.py`)
- `POST /v1beta/models/<모델>:generateContent`, `x-goog-api-key`, `systemInstruction`·`functionDeclarations`·`toolConfig.AUTO`. 모델의 `parts`를 서명(`thoughtSignature`)까지 그대로 보관해 다음 호출에 돌려보낸다(어기면 400). 호출 번호(`id`)가 있으면 결과에 되돌려 준다. 도구 결과의 그림은 `functionResponse` 뒤 `inlineData` 파트로 붙인다.
- 기본 모델 `gemini-3-flash-preview`(설정에서 바꿈, 모델 이름은 Google이 바꿀 수 있다). 비용은 공개 요금표 기준 추정, 모르는 모델은 '추정 불가'.
- **실제 호출은 아직 못 해 봤다**(가짜 서버 시험만). 사내에서 Google로 화면 데이터를 보내는 것은 보안 승인이 따로 필요하다(PLAN R5). 무료 등급은 입력이 제품 개선에 쓰일 수 있다.

## 7. 구현 상태 (2026-12-11)

- [x] `agent/types.py`, `agent/toolexec.py`, `agent/prompt.py`, `agent/backends/claude_cli.py`, `agent/chat.py`
- [x] `tests/test_agent.py`: 가짜 워커·가짜 사용자로 승인·거절·계획 승인·계획 후 입력 시 재승인·캡처 이미지·여러 대상·CLI 설정 잠금
- [x] 실제 CLI + MockApp 확인(콘솔, Haiku 5.5): 화면·칸 값 조회 / 입력 후 필수값 누락을 스스로 지적하고 멈춤 / "바로 등록" 요청 시 계획 승인 카드 → 거절하면 등록하지 않음 / 대화 기록 파일이 남지 않음. 첫 요청 입력 약 1.2만 토큰, 이후 대부분 캐시 읽기, 응답 3~7초
- [x] (2026-12-12) 스트리밍(`stream=True`, `text_delta`/`text_end`)·이미지 첨부 입력·`pick_target`·화면 캡처 전송 설정(`allow_screenshots`)·계획 승인 허용 설정(`preapprove_plan`). 실제 CLI로 이미지·스트리밍 확인. GUI 쪽은 [chat-ui.md](chat-ui.md).
- [x] (2026-12-13) AI 방식 선택(`providers.py`), `AgentLoop`, `backends/claude_api.py`·`gemini.py`·`http.py`, 설정 화면의 방식·키, `tests/test_loop.py`(가짜 HTTP 서버: 도구 왕복·승인·서명·중지·줄이기·오류), 화면 시나리오 `provider`

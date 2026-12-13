# 다음 개발 명세 (N6~N7)

> 이 문서는 **아직 만들지 않은 것의 설계**입니다. 항목을 구현하면 내용을 해당 명세(`tools.md`, `chat-ui.md`, `agent.md`, `WEB_BROWSER.md` 등)와 [SYSTEM.md](../SYSTEM.md)로 옮기고 여기서는 지웁니다.
> "미확인"이라고 적힌 것은 사실로 믿지 말고 **구현 전에 실험으로 먼저 확인**합니다. 실험 결과가 설계와 다르면 설계를 고치고 이유를 WORKLOG에 남깁니다.

## 목표

여러 종류의 프로그램을 다루는 최종 목표를 위해 지금 가장 약한 세 곳을 메웁니다.
1. **웹**: 평소 쓰는(로그인된) 브라우저를 그대로 조작하고, Jira·네이버 블로그 같은 서식 편집기에 글을 쓴다.
2. **엑셀**: 열려 있는 통합 문서를 화면 클릭이 아니라 엑셀의 자동화 통로(COM)로 정확하고 빠르게 읽고 고친다.
3. **모델**: 기본은 Haiku로 두고, 어려운 일만 상위 모델로 올린다. 기준은 측정으로 다듬는다.

남은 것은 N6·N7입니다(N7 AI 연결 설치기는 N6의 CLI 설치 문제도 풀므로 N6 실험 전에 만들면 좋음)(N0 설정 마법사는 [chat-ui.md](chat-ui.md) 7-5, N1 내 브라우저에 연결은 [WEB_BROWSER.md](../WEB_BROWSER.md), N2 엑셀 COM은 [tools.md](tools.md) 엑셀 도구, N3 모델 계층화는 [agent.md](agent.md) 5-1, N4 웹 서식 글쓰기는 [WEB_BROWSER.md](../WEB_BROWSER.md), N5 고정 평가 묶음은 [SCENARIOS.md](../SCENARIOS.md)에 구현 완료. N6은 실험 결과에 따라 구현 여부가 갈립니다). 각 항목은 자동 시험 통과 후 따로 커밋합니다.

공통 규칙(모든 항목):
- 안전 판단은 도구 실행층·워커 코드에 둔다. 되돌릴 수 없는 동작(게시·제출·저장·삭제)은 승인 토큰이 있어야 실행된다.
- 새 의존성을 설치하지 않는다(pywin32·comtypes는 이미 있음). 꼭 필요하면 멈추고 사용자에게 묻는다.
- 사용자의 실제 브라우저·엑셀 문서·계정으로 시험하지 않는다. 시험은 임시 프로필·시험이 직접 띄운 프로그램·가상 데이터로만 하고, 띄운 프로세스는 pid로만 정리한다.
- 요청 1회 입력 10만 토큰 이하, 도구 결과 3만 자 상한을 지킨다.

---

## N6. Antigravity CLI 방식 (Google 구독 로그인으로 쓰는 두 번째 AI 연결)

### 결정 (2026-12-13 사용자)
계획에서 뺀 것은 **API 방식**(Claude API·Gemini API)이다. 구독 로그인으로 쓰는 CLI 방식은 Claude CLI와 **Antigravity CLI(Google, 명령 `agy`)** 둘 다 지원 대상이다. 설정 마법사 1단계에서 둘 중 고른다.

### 조사·실험으로 아는 것 (2026-12-13, 개발 PC, agy 1.5.30, 가상 데이터)
개인 Google AI Pro·Ultra 로그인은 2026-06부터 Gemini CLI가 아니라 Antigravity CLI에서만 된다. Antigravity SDK(Python)는 구독 로그인을 지원하지 않아, **CLI를 자식 프로세스로 띄우고 우리 도구를 MCP 서버로 주는 방식**이어야 한다.

| # | 확인할 것 | 결과 |
|---|---|---|
| 1 | 기본 도구를 모두 끄고 우리 도구만 주기 | **됨.** 사용자 정의 에이전트(`tools: []`, `enable_mcp_tools: true`)를 `--agent`로 지정하면 파일·셸·브라우저·하위 에이전트 도구가 선언되지 않는다. 남는 것은 `call_mcp_tool`·`list_resources`·`read_resource`·`manage_task`. 없는 에이전트 이름이면 기본 에이전트로 넘어가지 않고 오류로 끝난다. 둘째 방어선인 `permissions.deny`(read/write_file, command, read/execute/download_url)도 실제로 차단한다. 기본 에이전트의 `init.tools` 60개는 전체 등록 목록이라 감사에 쓸 수 없다 |
| 2 | 대화 이어 가기, 디스크에 남기지 않기 | 한 프로세스에 `stream-json` 입력으로 여러 차례 가능. 중지 뒤에는 `--conversation <id>`로 이어진다. **저장을 끄는 방법은 없다**: 대화·기록이 설정 폴더의 `brain/`·`conversations/`에 남는다 |
| 3 | 스트리밍, 도구 호출, 사용량 | 됨. `step_update`의 `text_delta`(약 0.1초 간격), 도구 호출·결과, 단계별·누적 토큰. 에이전트를 제한하면 입력 토큰 약 2~6천(기본 에이전트는 약 3만) |
| 4 | 1초 안 중지 | 됨. 프로세스를 끄면 0.06초, 남는 자식 프로세스 없음. 입력 통로로 중지를 보내는 방법은 없다(종료 후 이어 붙이기) |
| 5 | 모델·생각 깊이, 이미지, 결과 크기 | 모델 이름에 생각 깊이가 붙는다(`agy models`, `--model`/`--effort`). **도구 결과의 이미지는 보인다.** 사용자 메시지의 `content`는 글자 블록만 받는다(이미지를 넣으면 세션 오류). **도구 결과 글자가 약 1만~1.2만 바이트를 넘으면 파일로 떼어져 AI가 못 읽는다**(1만 자 영문은 통과, 한글 4천 자는 떼어짐) |
| 6 | 창, 로그인 | `CREATE_NO_WINDOW`로 띄우면 새 창 없음. `agy login --status`(로그인 0/아님 1, 출력에 이메일이 있어 가려야 함), 로그인 시작은 `agy login`(브라우저 열림, 미시험). 시작 약 4초 |
| 7 | 약관 | [FAQ](https://antigravity.google/docs/faq/)·[추가 약관](https://antigravity.google/terms) 6항: **수정하지 않은 CLI를 헤드리스로 띄우고 MCP·맞춤 에이전트를 붙이는 것은 허용.** OAuth 토큰을 직접 쓰는 것, 모델 중계, **여러 사용자가 한 계정을 함께 쓰는 것은 금지**. 개인 계정의 대화는 끄지 않으면 학습에 쓰일 수 있다(설정 화면에서 끄기) |
| 8 | 평가 묶음 비교 | **아직 안 함**(Runner 구현 후) |

### 실험이 정해 준 설계
- **설정 분리**: CLI를 띄울 때 `USERPROFILE`·`HOME`을 앱 데이터 폴더 안의 전용 홈으로 바꾼다. 로그인은 그대로 유지되고 사용자의 `~/.gemini`는 건드리지 않는다. 전용 홈에 `antigravity-cli/settings.json`(`agentMode: ""`, deny 규칙, `allow: mcp(eww/*)`), `config/agents/eww/agent.md`(도구 제한), `config/mcp_config.json`을 앱이 쓴다. 띄우기 전에 `agy agents`에 `eww`가 있는지 확인하고 없으면 실패시킨다.
- **도구 통로**: 별도 프로세스 없이 앱 안의 로컬 HTTP MCP 서버(127.0.0.1, 임의 포트, 연결마다 새 `Authorization: Bearer` 값). 표준 라이브러리로 충분했다(`server/discover`는 "없는 방법" 오류로 답하면 `initialize`로 넘어간다).
- **큰 결과**: 이 방식에서는 도구 결과를 **8천 바이트 이하**로 나눠 보내고 다음 쪽을 읽는 방법을 준다.
- **사용자가 붙인 그림·스캔 PDF**: 메시지에 넣지 못하므로 도구 결과(이미지)로 준다.
- **대화 기록**: 앱이 대화를 닫거나 시작할 때 전용 홈의 `brain/`·`conversations/`·로그를 지운다.
- **버전**: `AGY_CLI_DISABLE_AUTO_UPDATE=true`(`1`은 먹지 않음)로 자체 업데이트를 끈다.
- **중지**: 프로세스를 끄고, 다음 요청에서 `--conversation`으로 이어 붙인다.

### 구조
- `agent/backends/antigravity_cli.py`에 Runner를 하나 더 둔다. 도구 실행층(`ToolExecutor`)·워커·승인 토큰·검증은 그대로 쓴다. Google 쪽 코드는 `agent/backends/` 밖에서 import하지 않는다.
- CLI는 배포 zip에 넣지 않고 N7 설치기가 받는다.
- 설정 `ai_provider`(`claude_cli` | `antigravity_cli`), 제공사별 기본 모델. 모델 계층화(N3)의 "정밀" 모델도 제공사별로 둔다.
- 학습 사용 끄기 안내(N0 2단계)는 고른 제공사의 것을 보인다.

### 완료 기준
위 실험 1~8의 결과가 WORKLOG 7장에 있고, 통과했다면: 가짜 CLI로 하는 Runner 자동 시험, 실제 로그인으로 평가 묶음의 접수 화면·첨부 과제 통과, 두 방식 전환 시 대화가 깨지지 않음(새 대화부터 적용). 통과하지 못했다면 마법사에는 Claude 하나만 남기고 이유를 기록한다.

---

## N7. AI 연결 설치기 (CLI를 zip에 넣지 않고 앱이 직접 내려받기)

### 목적과 제약
- CLI(Claude 약 300MB, Antigravity 등 앞으로 늘어날 것)를 zip에 모두 넣으면 배포 용량이 제공사 수만큼 커진다. 기본 zip은 CLI를 뺀 경량판(약 70MB)으로 하고, 사용자가 고른 제공사의 CLI를 **앱이 설치**한다. 폐쇄망·다운로드가 막힌 PC용으로 CLI 포함판 zip도 계속 만든다.
- **PowerShell을 쓰지 않는다**(사내 PC에서 차단된 적이 있음, HANDOFF 6장). 공식 `install.ps1`을 실행하는 방식은 쓰지 않는다. 공식 `install.cmd`(curl·certutil 사용)도 배치 실행이 막힌 PC가 있어 믿지 않는다. 앱 안의 Python(`urllib`·`hashlib`)이 같은 절차를 직접 한다. 사내 보안 장치는 우회하지 않는다: 막히면 안내와 수동 설치(아래)로 넘긴다.

### 설치 절차 (2026-12-13 공식 `install.cmd`와 매니페스트를 읽어 확인. 실제 설치는 안 해 봄)
| 단계 | Claude | Antigravity |
|---|---|---|
| 버전 | `https://downloads.claude.ai/claude-code-releases/latest`(글자 `2.1.346`처럼). 매니페스트·실행 파일 주소에 버전이 들어 있어 **우리가 시험한 버전을 지정할 수 있다** | 매니페스트가 최신 하나뿐(`.../manifests/windows_amd64.json`). 고정 버전 주소는 확인 못 함 |
| 매니페스트 | `.../<버전>/manifest.json`: `platforms.win32-x64`의 `checksum`(SHA-256)·`size`, `sdkCompat` | `version`, `url`, `sha512` |
| 실행 파일 | `.../<버전>/win32-x64/claude.exe`(약 309MB) | 매니페스트의 `url`(`storage.googleapis.com/antigravity-public/...`) |
| 검증 | SHA-256 불일치면 지우고 중단 | SHA-512 불일치면 지우고 중단 |

- 사용자가 설치 단추를 누를 때만 받는다. 받는 주소를 화면에 보인다. 진행률·취소·이어받기(받다 만 파일은 지우고 처음부터라도 좋음)·디스크 공간 확인을 한다.
- 설치 위치는 **앱 폴더 또는 앱 데이터 폴더 안**(`data/cli/<제공사>/`)이다. 사내 실행 통제가 앱 폴더만 허용했을 수 있어, 사용자 폴더(`%LOCALAPPDATA%`)나 PATH 변경에 의존하지 않는다. 공식 설치기가 하는 `claude install`(셸 통합·자동 업데이트 설정)은 하지 않는다.
- 찾는 순서: 번들 → 앱이 설치한 것 → PATH의 `.exe` → 공식 설치 위치(`~/.local/bin/claude.exe`, `%LOCALAPPDATA%\agy\bin\agy.exe`). `cli_exe()`가 이 순서를 한곳에서 정하고 SDK에는 `cli_path`로 넘긴다(구현됨).
- 제공사마다 `ProviderInstaller`(감지·최신/고정 버전 확인·다운로드·검증·`--version` 확인)를 둔다. 제공사 주소·매니페스트 형식은 `agent/backends/<제공사>_install.py`에만 둔다. 새 CLI는 이 부품 하나를 더하면 된다.
- 설정 마법사 1단계의 제공사 선택이 "설치됨/설치 필요"를 보이고 설치를 시작한다. 실패 때는 원인(연결 불가·체크섬 불일치·디스크 부족·실행 차단)과 수동 설치 방법(파일을 `data/cli/<제공사>/`에 넣기)을 안내한다.

### 버전 관리
- Claude: SDK(`claude_agent_sdk`)와 CLI의 호환은 우리가 시험한 짝으로만 보증한다. 설치기는 **시험한 버전을 고정해서** 받고(번들과 같은 버전), 그 CLI가 스스로 업데이트하지 않게 끌 수 있는지 먼저 확인한다. 매니페스트의 `sdkCompat`은 번호 체계(`0.3.xxx`)가 우리 SDK(0.2.xxx)와 같은지 알 수 없어 근거로 쓰지 않는다.
- Antigravity: SDK가 아니라 CLI·MCP로 붙으므로 버전 영향이 작지만, 고정 주소가 없으면 설치 후 `--version`을 기록해 두고 N6 시험 통과 버전을 문서에 적는다.

### 구현 상태
- **구현됨(자동 시험 통과)**: 공통 부품 `agent/backends/install.py`(받기·SHA 검증·크기 검사·디스크 공간·취소·중간 끊김·`.part` 정리·기존 설치본은 검증 뒤에만 교체·`--version` 실행 확인·받는 주소의 호스트 검사), 제공사 부품 `claude_install.py`(SDK에 번들된 CLI 버전으로 고정)·`antigravity_install.py`(`storage.googleapis.com`만 허용), 제공사 표 `installers.py`(`locate()`: 경로와 출처), 설정 마법사 1단계의 설치 상자(진행률·취소·실패 원인과 수동 설치 안내). 시험: `tests/test_cli_install.py`(가짜 로컬 HTTP 서버), `tests/ui_scenarios.py` `wizard_cli`.
- **남은 것**: 실험 2·3(사내 PC에서만 확인 가능, USER_CHECKLIST D10), 기본 zip을 CLI 없는 경량판으로 바꿀지 결정(`build_app_zip.py` 기본값과 DEPLOY.md). 사내망에서 내려받기가 되는지 모르므로 그 전까지 기본 zip은 CLI 포함판 그대로다. 이것이 끝나면 이 장을 `agent.md`·`chat-ui.md`로 옮기고 지운다.

### 실험 (1·4는 2026-12-13 개발 PC에서 확인, 2·3은 사내 PC에서 확인 필요)
1. **통과**: 우리 설치기로 Claude 2.1.345(293MB, 14초)를 `data/cli/claude_cli/`에 받았다. 번들 파일과 SHA-256이 같다. `claude install` 없이 `cli_path`로 SDK 대화와 우리 MCP 도구 호출이 됐고, 로그인 상태(`~/.claude`의 기존 로그인)도 그대로 인식됐다. 실행 전후로 실행 파일·`~/.local/bin`·`~/.claude/downloads`가 바뀌지 않아 자체 업데이트 흔적은 없었다. 그래도 버전 고정을 확실히 하려고 실행 환경에 `DISABLE_AUTOUPDATER=1`을 준다. Antigravity 1.5.30(286MB, 13초)도 SHA-512 검증과 `--version` 확인을 통과했다(로그인·대화는 N6 실험에서).
2. 사내처럼 프록시가 있는 환경에서 `urllib`가 시스템 프록시 설정으로 받아지는지(인증 프록시 포함). 허용해야 할 주소 목록(`downloads.claude.ai`, Antigravity 매니페스트 주소, `storage.googleapis.com`)을 보안팀 협의 자료에 넣는다.
3. 큰 파일(약 300MB) 중단·실패 처리, 같은 파일을 받는 중 앱 종료, 백신이 받은 파일을 검사·격리하는 경우.
4. **통과**: Python으로 받은 파일에는 웹 다운로드 표시(Zone.Identifier)가 붙지 않았다. 있으면 지우는 처리도 남겨 둔다.

### 완료 기준
가짜 서버(로컬 HTTP)로 하는 자동 시험: 체크섬 일치·불일치·중간 끊김·디스크 부족·취소, 찾는 순서. 실제 내려받기는 시험 환경에서 Claude 고정 버전 1회(사용자 승인 후)와 Antigravity 1회로 확인하고 결과를 WORKLOG에 적는다. 사내 PC 확인은 USER_CHECKLIST에 둔다.

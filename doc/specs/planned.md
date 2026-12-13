# 다음 개발 명세 (N7)

> 이 문서는 **아직 만들지 않은 것의 설계**입니다. 항목을 구현하면 내용을 해당 명세(`tools.md`, `chat-ui.md`, `agent.md`, `WEB_BROWSER.md` 등)와 [SYSTEM.md](../SYSTEM.md)로 옮기고 여기서는 지웁니다.
> "미확인"이라고 적힌 것은 사실로 믿지 말고 **구현 전에 실험으로 먼저 확인**합니다. 실험 결과가 설계와 다르면 설계를 고치고 이유를 WORKLOG에 남깁니다.

## 목표

여러 종류의 프로그램을 다루는 최종 목표를 위해 지금 가장 약한 세 곳을 메웁니다.
1. **웹**: 평소 쓰는(로그인된) 브라우저를 그대로 조작하고, Jira·네이버 블로그 같은 서식 편집기에 글을 쓴다.
2. **엑셀**: 열려 있는 통합 문서를 화면 클릭이 아니라 엑셀의 자동화 통로(COM)로 정확하고 빠르게 읽고 고친다.
3. **모델**: 기본은 Haiku로 두고, 어려운 일만 상위 모델로 올린다. 기준은 측정으로 다듬는다.

남은 것은 N7의 사내망 확인과 그 뒤의 결정입니다(N0 설정 마법사는 [chat-ui.md](chat-ui.md) 7-5, N1 내 브라우저에 연결은 [WEB_BROWSER.md](../WEB_BROWSER.md), N2 엑셀 COM은 [tools.md](tools.md) 엑셀 도구, N3 모델 계층화는 [agent.md](agent.md) 5-1, N4 웹 서식 글쓰기는 [WEB_BROWSER.md](../WEB_BROWSER.md), N5 고정 평가 묶음은 [SCENARIOS.md](../SCENARIOS.md), N6 Antigravity CLI 방식은 [agent.md](agent.md) 5-2에 구현 완료). 각 항목은 자동 시험 통과 후 따로 커밋합니다.

공통 규칙(모든 항목):
- 안전 판단은 도구 실행층·워커 코드에 둔다. 되돌릴 수 없는 동작(게시·제출·저장·삭제)은 승인 토큰이 있어야 실행된다.
- 새 의존성을 설치하지 않는다(pywin32·comtypes는 이미 있음). 꼭 필요하면 멈추고 사용자에게 묻는다.
- 사용자의 실제 브라우저·엑셀 문서·계정으로 시험하지 않는다. 시험은 임시 프로필·시험이 직접 띄운 프로그램·가상 데이터로만 하고, 띄운 프로세스는 pid로만 정리한다.
- 요청 1회 입력 10만 토큰 이하, 도구 결과 3만 자 상한을 지킨다.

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
1. **통과**: 우리 설치기로 Claude 2.1.345(293MB, 14초)를 `data/cli/claude_cli/`에 받았다. 번들 파일과 SHA-256이 같다. `claude install` 없이 `cli_path`로 SDK 대화와 우리 MCP 도구 호출이 됐고, 로그인 상태(`~/.claude`의 기존 로그인)도 그대로 인식됐다. 실행 전후로 실행 파일·`~/.local/bin`·`~/.claude/downloads`가 바뀌지 않아 자체 업데이트 흔적은 없었다. 그래도 버전 고정을 확실히 하려고 실행 환경에 `DISABLE_AUTOUPDATER=1`을 준다. Antigravity 1.5.30(286MB, 13초)도 SHA-512 검증과 `--version` 확인을 통과했다(로그인·대화는 [agent.md](agent.md) 5-2).
2. 사내처럼 프록시가 있는 환경에서 `urllib`가 시스템 프록시 설정으로 받아지는지(인증 프록시 포함). 허용해야 할 주소 목록(`downloads.claude.ai`, Antigravity 매니페스트 주소, `storage.googleapis.com`)을 보안팀 협의 자료에 넣는다.
3. 큰 파일(약 300MB) 중단·실패 처리, 같은 파일을 받는 중 앱 종료, 백신이 받은 파일을 검사·격리하는 경우.
4. **통과**: Python으로 받은 파일에는 웹 다운로드 표시(Zone.Identifier)가 붙지 않았다. 있으면 지우는 처리도 남겨 둔다.

### 완료 기준
가짜 서버(로컬 HTTP)로 하는 자동 시험: 체크섬 일치·불일치·중간 끊김·디스크 부족·취소, 찾는 순서. 실제 내려받기는 시험 환경에서 Claude 고정 버전 1회(사용자 승인 후)와 Antigravity 1회로 확인하고 결과를 WORKLOG에 적는다. 사내 PC 확인은 USER_CHECKLIST에 둔다.

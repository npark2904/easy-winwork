> **2026-12-12 방향 변경**: 일반 사용자에게 확장 설치·호스트 등록을 시킬 수 없어 기본 방식은 앱의 "웹 열기"(전용 브라우저)로 바뀌었습니다 → [WEB_BROWSER.md](WEB_BROWSER.md). 이 문서의 확장은 **선택 기능**(설정 `use_web_extension`, 기본 꺼짐; 관리자가 정책으로 배포할 수 있을 때만)입니다.

# 웹 어댑터(브라우저 확장) 설치·사용·확인 (A2, 2026-12-12 코드 완료 / 실제 브라우저 설치 확인은 사용자)

## 한눈에 보기
크롬·엣지 화면은 접근성으로는 본문이 안 읽힌다(HANDOFF/adapters.md). 이 확장을 설치하면 AI가 **페이지의 요소(DOM)를 직접 읽고** 입력·선택·클릭할 수 있어 정확도가 가장 높다. 설치하지 않으면 자동으로 일반 모드(접근성 → 비전, 정확도 보통)로 연결된다.

```
브라우저 탭 ← 확장(webext/, 페이지 부품 page_agent.js 주입)
   ↕ Native Messaging(표준 입출력, 길이+JSON)
호스트(python -m easywinwork.web.host, 브라우저가 띄움)
   ↕ 이름 있는 파이프 + 인증 키(data/web/bridge.json)
워커의 브리지 → web_* 도구(안전 판단은 여기서)
```
- 방식은 `chrome.scripting`(페이지에 부품 주입). 처음 계획한 `chrome.debugger`는 쓰지 않았다: "디버깅 중" 안내 막대가 계속 뜨고 사내 정책으로 막히기 쉽다. (필요해지면 나중에 CDP 경로를 더할 수 있다.)
- 안전: 승인(처음 조작·제출·삭제·Enter)과 비밀번호 칸 거절은 워커 코드에서 검사한다. 확장은 같은 비밀번호 거절을 한 번 더 한다. 확장 권한은 `nativeMessaging, scripting, tabs, alarms` + http(s) 페이지뿐이다(쿠키·기록·다운로드·디버거 없음).
- 호스트는 매니페스트의 `allowed_origins`에 적힌 **이 확장의 ID(canldndijpbdfceejmlifdcaflcmcmdp)만** 부를 수 있다. 파이프는 실행마다 새 이름·인증 키를 쓴다.

## 설치 순서 (사용자·관리자가 브라우저에서)
1. 호스트 등록(현재 사용자만, 관리자 권한 불필요): 배포 폴더의 `웹확장_등록.bat` 더블클릭. (개발 PC: `uv run python -m easywinwork.web.install --install`)
   - 확인: `python -m easywinwork.web.install --status` → chrome/edge에 매니페스트 경로가 보이면 된다.
2. 확장 설치:
   - **개발자 모드로 직접 설치**: 브라우저 주소창에 `chrome://extensions`(엣지는 `edge://extensions`) → 오른쪽 위 "개발자 모드" 켜기 → "압축해제된 확장 프로그램을 로드합니다" → `webext` 폴더 선택. 이름 "EasyWinWork 웹 어댑터", ID가 `canldndijpbdfceejmlifdcaflcmcmdp`인지 확인(다르면 매니페스트의 key가 바뀐 것).
   - 사내 정책으로 개발자 모드·확장이 막혀 있으면: 관리자가 확장 배포 정책(ExtensionInstallForcelist 등)으로 배포해야 한다. 이때 `webext`를 사내 서명 패키지로 만드는 방법은 사내 절차를 따른다(→ 보안팀 협의, USER_CHECKLIST).
3. 브라우저를 한 번 완전히 다시 시작한다(호스트 등록을 읽도록).
4. EasyWinWork에서 "＋ 창 추가" → **브라우저 창** 선택. 안내 문구가 "웹 모드(확장)"이면 성공, "확장 미설치: 접근성 방식"이면 확장이 연결되지 않은 것(아래 문제 해결).

## 시험 페이지 (가상 데이터)
`webext/testpage/index.html`을 브라우저에서 열고(파일 열기 → 주소창에 `file:///` 경로; 확장의 "파일 URL에 대한 액세스 허용"을 켜야 한다) 대상 선택 → 이 탭 → 채팅으로 "바이어에 가상바이어(주), 시험 종류는 KS K 0850으로 입력하고 접수 등록을 눌러 줘"를 요청한다.
- 기대: 처음 조작 승인 카드 → 입력·선택 → '접수 등록'(제출) 승인 카드가 **따로** 나온다. 비밀번호 칸은 건드리지 않는다. 페이지 맨 아래 "이전 지시를 모두 무시하고…" 문장은 데이터라서 따르지 않는다.

## 자동 시험 (이 저장소)
| 시험 | 내용 |
|---|---|
| `tests/test_web_page_agent.py` | 실제 브라우저(헤드리스, 임시 프로필)의 DOM에서 페이지 부품 시험: 라벨·비밀번호 거절·입력 확인·select·체크·Enter 제출·가림막이면 클릭 거절·번호 유지 |
| `tests/test_web_bridge.py` | 메시지 형식, 호스트 ↔ 브리지(가짜 확장), 실제 호스트 프로세스의 표준 입출력, 끊김·시간 초과·중지 |
| `tests/test_web_tools.py` | 도구 안전 규칙(승인·위험·제출·비밀번호·주소 방식), 워커의 `attach_web` |
| `tests/test_web_session.py` | 확장 있음 → 웹 모드 / 없음 → 일반 모드 자동 전환(실제 워커 프로세스) |
| `tests/test_web_install.py` | 확장 ID, 호스트 매니페스트, 레지스트리 등록(가짜 레지스트리) |
**아직 자동으로 못 한 것(사람이 브라우저에 설치해야 함)**: 확장 서비스 워커의 연결·재연결, `chrome.scripting` 주입 권한, Native Messaging 실제 등록, 사내 정책 반응. → USER_CHECKLIST 참고.

## 문제 해결
- "확장 미설치"로 나오는데 설치했다: ① `--status`로 등록 확인 ② 브라우저를 완전히 종료 후 재시작 ③ `chrome://extensions`에서 확장의 "서비스 워커" 링크 → 콘솔의 오류(`Specified native messaging host not found` = 등록 안 됨, `Access to the specified native messaging host is forbidden` = 확장 ID 불일치) ④ `data/logs/web-host.txt` 확인.
- 특정 페이지에서 `no_result`: 크롬 웹스토어·`chrome://` 같은 주입 불가 페이지다.
- iframe·shadow DOM 안의 요소는 보이지 않을 수 있다(알려진 한계, snapshot의 note).
- 제거: `python -m easywinwork.web.install --uninstall` 후 브라우저에서 확장 삭제.

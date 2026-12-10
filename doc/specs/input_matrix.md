# 입력 방식 매트릭스

> 칸 종류마다 **어떤 입력 방식이 화면 값뿐 아니라 프로그램 내부 값까지 바꾸는지** 정리한 표.
> VB6 프로그램은 화면 글자와 내부 변수가 따로 놀 수 있다. 화면에 보이는 값만 바뀌고 내부 값은 그대로이면, 등록할 때 엉뚱한 값(또는 빈 값)이 저장된다.

## 방식 이름

| 방식 | 하는 일 | 포커스·전경 필요 |
|---|---|---|
| `settext` | WM_SETTEXT로 글자만 바꿈 | 아니요 |
| `settext_focus` | 칸에 포커스 → WM_SETTEXT → 포커스를 폼으로(LostFocus 발생) | 포커스만(AttachThreadInput) |
| `chars` | 포커스 → 전체 선택 → WM_CHAR(글자 메시지) → 포커스 이동 | 포커스만 |
| `sendinput` | 대상 창을 맨 앞으로 → 실제 키보드 입력(SendInput) | **전경 필요**(사용자 입력과 섞일 수 있음) |
| `uia` | UI Automation ValuePattern.SetValue | 아니요 |
| `setcursel` | CB_SETCURSEL로 콤보 선택만 바꿈 | 아니요 |
| `setcursel_notify` | CB_SETCURSEL + 부모에게 CBN_SELCHANGE 통지(VB6 Click 이벤트) | 아니요 |
| `keys` | 포커스 → Home/Down 또는 숫자 키를 메시지(WM_KEYDOWN/WM_CHAR)로 | 포커스만 |
| `bm_click` | BM_CLICK 메시지 | 아니요 |
| `msg_click` | 마우스 메시지(WM_LBUTTONDOWN/UP)를 창 좌표로 | 아니요 |
| `space` | 포커스 → 스페이스 키 메시지 | 포커스만 |
| `sendinput_click` | 실제 마우스 클릭(SendInput) | **전경 필요** |
| `ctrl_c_post` | 그리드에 C 키 메시지만(Ctrl 상태 없음) | 포커스만 |
| `ctrl_c_attach` | 대상 스레드와 입력 상태를 공유하고 Ctrl을 눌린 상태로 바꾼 뒤 C 키 메시지 | 포커스만 |
| `ctrl_c_sendinput` | 실제 Ctrl+C(SendInput) | **전경 필요** |

## 측정 결과

`scripts/run_input_matrix.py`가 MockApp을 사례마다 새로 띄워 측정하고 아래 표를 다시 쓴다.
"실제 Fiti" 열은 검사기 v4 쓰기 테스트 결과(사내 PC)로 채운다 — MockApp은 Fiti의 특성을 흉내 낸 것이므로 실제와 다르면 실제를 따른다.

<!-- MATRIX_START -->
| 칸 종류 | 방식 | 화면 반영 | 내부 값 반영 | 읽은 값 / 내부 값 · 비고 | 실제 Fiti |
|---|---|---|---|---|---|
| TextBox(일반) | `settext` | ✅ | ✅ | ST-9 / ST-9 |  |
| TextBox(일반) | `settext_focus` | ✅ | ✅ | ST-9 / ST-9 |  |
| TextBox(일반) | `chars` | ✅ | ✅ | ST-9 / ST-9 |  |
| TextBox(일반) | `sendinput` | ✅ | ✅ | ST-9 / ST-9 |  |
| TextBox(일반) | `uia` | ✅ | ✅ | ST-9 / ST-9 |  |
| TextBox(숫자 칸에 '12a3') | `settext` | ❌ | ❌ | 12a3 / 12a3 · 필터 우회(12a3) |  |
| TextBox(숫자 칸에 '12a3') | `settext_focus` | ❌ | ❌ | 12a3 / 12a3 · 필터 우회(12a3) |  |
| TextBox(숫자 칸에 '12a3') | `chars` | ✅ | ✅ | 123 / 123 · 숫자 필터 통과 |  |
| TextBox(숫자 칸에 '12a3') | `sendinput` | ✅ | ✅ | 123 / 123 · 숫자 필터 통과 |  |
| TextBox(검색 연동, 숨은 코드) | `settext` | ✅ | ❌ | NORTHSTAR OUTDOOR / (빈 값) · 내부 이름=NORTHSTAR OUTDOOR |  |
| TextBox(검색 연동, 숨은 코드) | `settext_focus` | ✅ | ✅ | NORTHSTAR OUTDOOR / B0003 · 내부 이름=NORTHSTAR OUTDOOR |  |
| TextBox(검색 연동, 숨은 코드) | `chars` | ✅ | ✅ | NORTHSTAR OUTDOOR / B0003 · 내부 이름=NORTHSTAR OUTDOOR |  |
| TextBox(검색 연동, 숨은 코드) | `uia` | ✅ | ❌ | NORTHSTAR OUTDOOR / (빈 값) · 내부 이름=NORTHSTAR OUTDOOR |  |
| ComboBox | `setcursel` | ✅ | ❌ | 의류 /  |  |
| ComboBox | `setcursel_notify` | ✅ | ✅ | 의류 / 의류 |  |
| ComboBox | `keys` | ✅ | ✅ | 의류 / 의류 |  |
| ComboBox | `sendinput` | ✅ | ✅ | 의류 / 의류 |  |
| ComboBox(연쇄) | `setcursel` | ✅ | ❌ | 화학분야 / 섬유분야 · 중분류 3개 |  |
| ComboBox(연쇄) | `setcursel_notify` | ✅ | ✅ | 화학분야 / 화학분야 · 중분류 2개 |  |
| ComboBox(연쇄) | `keys` | ✅ | ✅ | 화학분야 / 화학분야 · 중분류 2개 |  |
| DTPicker | `settext` | ❌ | ❌ | 2026-12-11 / 2026-12-11 |  |
| DTPicker | `keys` | ✅ | ✅ | 2030-01-15 / 2030-01-15 |  |
| DTPicker | `sendinput` | ✅ | ✅ | 2030-01-15 / 2030-01-15 |  |
| AfxWnd40 체크 | `bm_click` | ❌ | ❌ | False / False · 화면 값=캡처 판별 |  |
| AfxWnd40 체크 | `msg_click` | ✅ | ✅ | True / True · 화면 값=캡처 판별 |  |
| AfxWnd40 체크 | `space` | ✅ | ✅ | True / True · 화면 값=캡처 판별 |  |
| AfxWnd40 체크 | `sendinput` | ✅ | ✅ | True / True · 화면 값=캡처 판별 |  |
| SSTab 탭 머리글 | `msg_click` | ✅ | ✅ | 입력항목2 / 입력항목2 |  |
| SSTab 탭 머리글 | `sendinput_click` | ✅ | ✅ | 입력항목2 / 입력항목2 |  |
| ActiveBar 툴바 | `msg_click` | ✅ | ✅ | 반응 / 실행됨 |  |
| ActiveBar 툴바(strict) | `msg_click` | ❌ | ❌ | 무반응 / 실행 안 됨 · strict 모드 |  |
| ActiveBar 툴바(strict) | `sendinput_click` | ✅ | ✅ | 반응 / 실행됨 · strict 모드 |  |
| Spread 그리드 읽기 | `ctrl_c_post` | ❌ | — | 읽지 못함 / - |  |
| Spread 그리드 읽기 | `ctrl_c_attach` | ✅ | — | 1행 읽음 / - |  |
| Spread 그리드 읽기 | `ctrl_c_sendinput` | ✅ | — | 1행 읽음 / - |  |
| CommandButton | `bm_click` | ✅ | ✅ | Click 발생 / 시료 1행 |  |
| CommandButton | `msg_click` | ✅ | ✅ | Click 발생 / 시료 1행 |  |

측정: MockApp(64bit), 2026-12-11 03:01
<!-- MATRIX_END -->

## 도구의 기본 방식 (`src/easywinwork/automation/inputs.py` DEFAULT)

| 칸 종류 | 기본 → 검증 실패 시 다음 | 이유 |
|---|---|---|
| TextBox(일반) | `settext_focus` → `chars` | 전경 없이 Change·LostFocus 이벤트가 모두 남 |
| TextBox(숫자) | `chars`만 | `settext`는 KeyPress 숫자 필터를 건너뛰어 `12a3` 같은 잘못된 값이 들어감. `chars`는 필터를 거치므로 잘못된 값이면 검증 실패로 알려 줌 |
| TextBox(검색 연동) | `settext_focus` → 코드가 비면 **검색 팝업** | LostFocus가 있어야 숨은 코드가 채워짐(`settext`·`uia`만으로는 코드가 빈 값). 이름이 모호하면 팝업에서 후보 선택 |
| ComboBox | `setcursel_notify` → `keys` | `setcursel`만으로는 내부 값이 안 바뀜(VB6 Click 이벤트 없음) |
| DTPicker | `keys` → `sendinput` | WM_SETTEXT는 무시됨 |
| AfxWnd40 체크 | `msg_click` → `space` | BM_CLICK 무시. 상태 읽기는 화면 캡처 |
| SSTab | `msg_click` | |
| 툴바(ActiveBar) | `msg_click` (막히면 지도에서 `sendinput`) | 커서 위치로 판정하는 경우 메시지 클릭이 무시됨 |
| Spread 읽기 | `ctrl_c_attach` → `ctrl_c_sendinput` | Ctrl 상태를 GetKeyState로 확인하는 그리드 |

실제 Fiti에서 다르게 동작하는 칸은 화면 지도의 `input: {method: ...}`로 칸마다 바꾼다.

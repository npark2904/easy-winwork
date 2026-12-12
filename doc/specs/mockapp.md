# MockApp 명세 — "Fiti처럼 보이고 Fiti처럼 안 읽히는 프로그램"

> 목적: 실제 대상(Fiti 시험관리시스템, VB6)의 **접근 난이도**를 이 PC에서 재현해, 자동화 코드를 먼저 개발·검증한다.
> 예쁘게 만드는 것은 목적이 아니다. 화면에 쓰는 회사·바이어·사람·규격은 **모두 가상**이다.
> 근거 자료: 1번 화면 검사 로그(검사기 v3), 1번·2번 화면 캡처(`test_result/`, 저장소 제외).

---

## 1. 실행 방법

```
python -m mockapp [--screen general|il_general|none] [--db 경로] [--no-grid-copy]
                  [--strict-hittest] [--state-file 경로] [--title-suffix 글자]
                  [--show normal|noactivate|minimized]
```

| 옵션 | 기본값 | 설명 |
|---|---|---|
| `--screen` | `il_general` | 시작할 때 열 화면. `none`이면 메뉴로 연다 |
| `--db` | `data/mockapp.sqlite` | 등록 결과를 저장하는 SQLite 파일 |
| `--no-grid-copy` | (복사 켜짐) | Spread 그리드의 Ctrl+C(TSV 복사)를 끈다. 실제 Fiti에서 복사가 막힌 경우를 재현 |
| `--strict-hittest` | 꺼짐 | ActiveBar 툴바가 **실제 마우스 커서 위치**로 버튼을 판정. 메시지 클릭(PostMessage)이 실패하는 경우를 재현 |
| `--state-file` | `%TEMP%\mockapp_state_<pid>.json` | 테스트 전용 내부 상태 덤프 파일 |
| `--show` | `normal` | 시작 창 상태(시험용). `noactivate`: 맨 앞으로 나오지 않음, `minimized`: 화면을 연 뒤 최소화. 가려짐·비활성·최소화 상태 동작 시험(`tests/test_background.py`)에 씀 |

- 표준 라이브러리(ctypes, sqlite3)만 쓴다 → **32bit Python으로도 실행**된다(`dev\MockApp_실행.bat`에서 선택).
- DPI 인식을 켜지 않는다(VB6 프로그램과 같은 DPI-unaware).
- "관리자 권한으로 실행"은 bat에서 선택한다(UIPI 재현).

## 2. 재현하는 특성과 구현 방법

| 특성 (실제 Fiti) | MockApp 구현 |
|---|---|
| 창 클래스 `ThunderRT6MDIForm`, `MDIClient`, `ThunderRT6FormDC` | 실제 MDI 프레임/클라이언트/자식 창 |
| `ThunderRT6TextBox`/`ThunderRT6ComboBox`/`ThunderRT6CommandButton`/`ThunderRT6Frame` | 표준 EDIT/COMBOBOX/BUTTON을 같은 이름으로 **슈퍼클래싱**(VB6와 같은 방식). UIA가 Edit/ComboBox/Button/Group으로 인식 |
| 라벨이 창이 아님 | 컨테이너(폼·프레임·탭)의 WM_PAINT에서 글자를 직접 그림 → Win32/UIA로 안 읽힘 |
| SSTab (`SSTabCtlWndClass`): 비활성 탭 컨트롤을 x축 -5000px로 이동 | 탭 전환 때 소속 컨트롤과 라벨을 ±5000px 이동. 탭 안의 탭은 -10000px까지 감 |
| FarPoint Spread (`SPR32X60_SpreadSheet`) | 직접 그리는 그리드 + 실제 `ScrollBar` 자식 창. UIA 패턴 없음(Pane). 화살표 이동, 셀 입력, Ctrl+C(옵션) |
| ActiveBar (`ABSActiveBarDockWnd` DockTop/Bottom/Left/Right, `ABSDynaBarCls`) | 메뉴(코드관리, 접수관리…)와 툴바(등록/수정/삭제/조회/엑셀/인쇄/지움/특수문자/일일실적/종료)를 직접 그림. 자식 창 없음 |
| DTPicker (`DTPicker20WndClass`, 자식 없음, 창 글자 = 날짜) | 직접 그리는 날짜 칸. 키 입력(숫자·화살표)과 드롭다운 달력. **WM_SETTEXT는 무시** |
| AfxWnd40 체크박스 (Toggle 패턴 없음) | 직접 그리는 체크 컨트롤. 마우스 클릭/Space로만 바뀜. BM_CLICK·BM_SETCHECK 무시 |
| 돋보기 버튼(글자 없는 `Button`) → 검색 팝업 | 오너드로 BUTTON(이름 없음) → 모달 검색창(검색어 TextBox + 검색 버튼 + Spread 결과 + 선택/닫기) |
| 메시지박스 | 실제 `MessageBoxW`(`#32770`) |
| 32bit, 관리자 권한 | 32bit Python 실행, bat에서 관리자 실행 선택 |

### 2.1 VB6 이벤트 특성 (핵심)

MockApp은 화면 값과 별도로 **내부 값(모델)**을 가진다. 등록할 때는 **내부 값**을 저장한다. 내부 값은 이벤트로만 바뀐다.

| 칸 종류 | 내부 값이 바뀌는 경우 | 바뀌지 않는 경우(화면에는 보임) |
|---|---|---|
| TextBox (일반) | Change 이벤트(EN_CHANGE). **WM_SETTEXT도 EN_CHANGE를 일으키므로 반영됨** | — |
| TextBox (검색 연동: 접수바이어, 신청업체, Protocol 등) | 이름 칸 Change → **숨은 코드 칸이 지워짐**. LostFocus(포커스가 나갈 때) 정확히 일치하는 항목이 하나면 코드 자동 채움. 돋보기 검색 팝업에서 선택하면 항상 채움 | WM_SETTEXT만 하고 포커스 이동이 없으면 코드가 비어 등록 실패 |
| ComboBox | Click 이벤트(CBN_SELCHANGE): 마우스/키보드 선택, 또는 부모에게 CBN_SELCHANGE 통지 | `CB_SETCURSEL`/`CB_SELECTSTRING`만 보냄 |
| 연쇄 콤보 (품목분류 → 중분류 → 소분류) | 상위 Click 이벤트 때 하위 목록을 다시 채움 | 상위를 CB_SETCURSEL로만 바꾸면 하위 목록이 그대로 |
| DTPicker | 키 입력, 달력 선택 | WM_SETTEXT (무시됨) |
| AfxWnd40 체크 | 마우스 클릭(메시지 포함), Space | BM_CLICK, BM_SETCHECK |
| Spread 셀 | 셀 편집 후 Enter/이동 | — |
| 숫자 칸 (환율, 할인율 등) | KeyPress에서 숫자 외 글자를 거부(타이핑일 때만). LostFocus에서 형식 정리(`1320` → `1320.00`) | WM_SETTEXT로 넣은 글자는 검증 없이 들어감 → 등록 시 검증 실패 메시지 |

### 2.2 등록 흐름 (툴바 "등록")
1. `MessageBox` 예/아니오: "등록하시겠습니까?"
2. 내부 값으로 필수값 검사 → 누락이면 `MessageBox` "○○을(를) 입력하세요." 후 해당 칸에 포커스
3. 통과하면 SQLite에 저장(내부 값 전체 JSON), 접수번호 칸을 채우고 "등록되었습니다. 접수번호: H-26-00001"
- "조회": 접수번호 칸(일련번호)으로 DB에서 불러와 화면과 내부 값을 채움
- "지움": 화면을 처음 상태로
- "수정"/"삭제": 회색(비활성). 눌러도 동작 없음

### 2.2.1 프로그램 안의 여러 창 (툴바 "QR", "QR현황", 2026-12-11)
실제 Fiti에서 동작 중에 뜨는 **화면 지도에 없는 창**을 재현한다(내용은 가상).
- **"QR" → `QR 출력 설정` 모달 팝업**(최상위 `ThunderRT6FormDC`, 주인 = 프레임). 이름표는 VB6처럼 창 없이 그린다(글자로 못 읽음).
  - 칸(위치 순서): 출력 매수(숫자 TextBox), 용지(콤보: A4 / 라벨 40x20 / 라벨 60x40), 미리보기(AfxWnd40 체크), 머리글(TextBox), 관리 암호(ES_PASSWORD TextBox)
  - 버튼: 기본값, **저장(위험 단어)**, 취소. 저장하면 이 팝업이 주인인 메시지박스 "저장되었습니다."가 팝업 위에 뜨고(팝업은 비활성), 확인하면 팝업이 닫힌다.
  - 저장한 값은 덤프 JSON의 `qr_settings`(`copies, paper, preview, header, password_set, saves`)로 확인한다. 암호 글자는 덤프하지 않는다.
- **"QR현황" → `QR현황` 업무 화면**(MDI 자식, 지도에 없음): 동작 결과로 새 화면이 열려 활성 화면이 바뀌는 경우.

### 2.3 테스트 전용 훅 (실제 Fiti에는 없음)
- 등록 메시지 `EasyWinWork.MockApp.DumpState`를 프레임 창에 보내면 활성 폼의 **내부 값 + 화면 값**을 `--state-file`에 JSON으로 쓴다.
- JSON 항목: `qr_settings`(QR 출력 설정 팝업에 저장된 값), `model`(내부 값), `screen_values`(화면 값), `tabs`(활성 탭), `controls`(컨트롤 목록: key, 라벨, 종류, 클래스, ID, 폼 기준 위치, 탭 경로, 검색 연동, danger, 콤보 항목, SSTab 탭 이름, 그리드 열 이름, 숫자 칸 여부), `required`(필수 내부 값), `forms`, `bars`(툴바·메뉴 위치), `db`.
- 워커와 에이전트는 이 훅을 쓰지 않는다. 테스트, 입력 방식 매트릭스 측정, MockApp 화면 지도 생성(`scripts/gen_mock_screenmap.py`)에만 쓴다.

## 3. 프레임(ThunderRT6MDIForm)

- 제목: `MOCK시험연구원 시험관리시스템 - [ 홍길동(MOCK0001), 테스트팀(000000), 본원(H) ] - Host Name : mock-was1 - Version : 8.46` (가상)
- 주인(owner) 창: 숨은 `ThunderRT6Main`(제목 `MockFiti`). VB6 프로그램은 모든 폼이 이 숨은 창을 주인으로 가진다. 본 창은 작업 표시줄용 `WS_EX_APPWINDOW`를 가진다(`--no-appwindow`로 끌 수 있음). 검사기 v3은 주인 있는 창을 목록에서 빼서 실제 Fiti가 목록에 안 나왔다(5초 클릭 방식으로 우회) — 2026-12-11 재현·수정. 실제 Fiti의 주인 창 정보는 검사기 v4 쓰기 테스트 결과(`env.frame_owner_*`)로 확인 예정
- DockTop(높이 87): 메뉴줄 `코드관리 Pool관리 접수관리 시험실 수납관리 성적서관리 통계관리 미수금관리 Tool Help` + 툴바 `등록 수정 삭제 조회 | 엑셀 인쇄 지움 | 특수문자 일일실적 종료 | QR QR2 QR현황`
- 메뉴 "접수관리" → 팝업: `접수_일반검사`, `접수_IL_GENERAL`
- DockBottom(높이 48): 열린 화면 탭 + 상태줄(Ready / Insert / Caps Lock / Num Lock / 날짜)
- DockLeft/DockRight: 폭 0, `ABSDynaBarCls`(0x0) 안에 숨은 `Edit`(id=500)

## 4. 화면 ① 접수_일반검사

검사 로그의 Win32 컨트롤 191개(클래스, 컨트롤 ID, 보임 여부, 좌표, 생성 순서)를 **그대로 재현**한다(`mockapp/screens/general_layout.py`). 부모 관계는 좌표 포함 관계로 복원하고, 탭 소속은 좌표 오프셋(-5000/-10000)으로 정한다. 라벨 글자는 캡처 1번과 화면 ②를 참고해 붙인 것이다.

- 상단(프레임 id=112): 접수일자(DTPicker), 접수번호(H / 지점 / 연도 26 / 일련번호 + 돋보기), 접수구분 콤보(id=118), 복사등록(CommandButton id=113), **품목분류 연쇄 콤보**(id=117 → 116 → 115)
- 바깥 탭(SSTab): `기본내역<최초 접수자`(0) / `시료내역`(1) / `시험항목`(2, 시작 시 활성 — 로그와 같은 상태)
  - 기본내역: 신청업체·납품업체·계산업체 프레임(코드+돋보기+이름+콤보 2개…), 접수바이어(이름+돋보기+코드, 체크 2개), 계산바이어, 통화(KRW)/부가세 콤보, 진행 조건 콤보 9개, 안쪽 탭(공통/바이어A/바이어B)
  - 시험항목: 시험항목 코드 입력+확인 → 시험항목 그리드에 행 추가, 기본항목/세부항목/달러항목(비활성)/바이어항목, 시료명 그리드, 패키지 그리드+패키지 할인 체크, 수수료 그리드, 할인율/지급율/커미션, 수수료 합계 칸 5개
- 필수: 접수바이어(코드), 신청업체(코드), 시험항목 1개 이상

## 5. 화면 ② 접수_IL_GENERAL (자동 입력의 주 대상)

배치는 캡처 2번 좌표 × 1.16(캡처 축소 비율 보정). 라벨은 모두 그려진 글자.

**상단:** 환율(숫자, 1320.00), 접수일자(DTPicker), 접수번호(H/지점/26/일련+돋보기), 접수구분 콤보, 복사등록
**바깥 탭:** `기본내역`(0, 시작 활성) / `시험항목`(1)

기본내역 탭:
| 영역 | 칸 |
|---|---|
| 바이어 | 접수바이어(검색 연동) + 숨은 코드, Min, Buyer할인율(%), 업체할인율(%), 협력업체할인(체크), 바이어코드 표시, 바이어 담당자 |
| 계산바이어 | 계산바이어(검색 연동) + 숨은 코드, 계산바이어 비고 |
| Buyer Mail Contents | 2줄 |
| 신청업체 프레임 | 코드(검색 연동, LostFocus 조회) + 돋보기 + 계산업체동일, 업체명, 업종 콤보+보조칸, 지역 콤보+보조칸, 대표자, 주소 |
| 계산업체 프레임 | 신청업체와 같은 구성(계산업체동일 버튼으로 복사) |
| 담당 | Agent(검색 연동), 담당자명, 내선, E-MAIL, 별도명칭, E-MAIL(2) |
| 오른쪽 | 가접수번호+돋보기, 재접수일(DTPicker), 계산구분/발급구분/확정발급구분/발급업체 콤보, 발급예정일(DTPicker), 해외접수구분 콤보 |
| 안쪽 탭 `입력항목1` | Protocol / Standard(검색 연동), Test Protocol Code/Name, **Sample Type 콤보**, Mill, Supplier, Country of Origin(검색), Test Type(검색), Item No/Article No/Fabric Code, Age, Merch Org(검색), Care Instruction(여러 줄)+돋보기+제시Care등록(비활성), Remark, 시편반납/시료반납/샘플사진(체크), Product Type 콤보, In-House Date, ex C.O. Date, Fabric Report No, Contact Person, Brand Name(검색), Style No, Po No, Related Po No/Order No, Previous Report No, End Use(검색), Sample Description |
| 안쪽 탭 `입력항목2` | Color, Fiber Composition, Weight, Width, Finish, Season 콤보, Gender 콤보, Retailer, Department, Order Qty, 선적예정일(DTPicker), 긴급(체크) |
| 안쪽 탭 `시료내역` | 시료명, 수량, 추가 버튼, 시료 그리드(Spread: 번호/시료명/수량/비고) |
| 하단 | Mail Remark, 접수증출력 |

시험항목 탭: 시험항목 코드+확인, 시험항목 그리드(코드/시험항목/수수료/수량), 수수료 합계.

필수값(내부 값 기준): 접수바이어 코드, 신청업체 코드, Protocol 코드, Sample Type, 접수일자, (숫자 칸) 환율·할인율 형식.

## 6. 가상 기준 데이터 (`mockapp/data.py`)

- 바이어: `B0001 ACME APPAREL`, `B0002 BLUEWAVE TEXTILE`, `B0003 NORTHSTAR OUTDOOR`, `B0004 ACME KIDS`, `B0005 한빛어패럴`, `B0006 가람패션`, `B0007 SUNRISE SPORTS`, `B0008 MAPLE HOME`
- 업체: `C1001 (주)가나섬유` … `C1006 하늘텍스타일` (대표자·주소 모두 가상)
- 규격(Protocol): `MS 0850 섬유 기본 물성(가상)`, `MS 1010 염색 견뢰도(가상)` …
- 시험항목: `T001 치수변화율` … (수수료 포함)
- 품목분류: 섬유분야/화학분야/환경분야 → 중분류 → 소분류

## 7. 충실도 검증 (검사기 v3 비교)

P1 완료 기준: 검사기로 MockApp 화면 ①을 검사한 통계가 실제 로그와 비슷할 것.
비교 결과는 아래 표에 기록한다(`scripts/compare_fidelity.py`로 생성).

<!-- FIDELITY_TABLE -->
| 항목 | 실제 Fiti (화면 ①) | MockApp (화면 ①) | 차이 |
|---|---|---|---|
| 검사기 판정 | 노랑 (가능하나 보완 필요) | 노랑 (가능하나 보완 필요) | 같음 |
| 비트 | 32비트 | 32비트 | 같음 |
| UIA 요소 전체 | 267 | 269 | +1% |
| 조작 요소(보이는 것) | 185 | 186 | +1% |
| 이름 읽힘 % | 43 | 43 | +0% |
| 직접 조작 가능 % | 100 | 100 | +0% |
| 입력칸(Edit) / 값 입력 가능 | 76 / 76 | 76 / 76 | 같음 |
| Win32 컨트롤 | 191 | 191 | +0% |
| 화면 밖 좌표(x<-1000) Win32 컨트롤 | 121 | 121 | +0% |
| 이중 비활성 탭(x<-6000) 컨트롤 | 25 | 25 | +0% |
| Spread 안의 셀/행 요소 | 0 | 0 | 같음 |
| ActiveBar 자식 요소 | 0 | 0 | 같음 |
| DTPicker 자식 요소 | 0 | 0 | 같음 |
| AfxWnd40 Toggle 패턴 | 0 | 0 | 같음 |
| Win32 `ThunderRT6TextBox` | 85 | 85 | +0% |
| Win32 `Button` | 27 | 27 | +0% |
| Win32 `ThunderRT6ComboBox` | 25 | 25 | +0% |
| Win32 `ScrollBar` | 14 | 14 | +0% |
| Win32 `ThunderRT6Frame` | 11 | 11 | +0% |
| Win32 `AfxWnd40` | 7 | 7 | +0% |
| Win32 `SPR32X60_SpreadSheet` | 7 | 7 | +0% |
| Win32 `DTPicker20WndClass` | 4 | 4 | +0% |
| Win32 `ABSActiveBarDockWnd` | 4 | 4 | +0% |
| Win32 `SSTabCtlWndClass` | 2 | 2 | +0% |
| Win32 `ThunderRT6FormDC` | 1 | 1 | +0% |
| Win32 `ABSDynaBarCls` | 1 | 1 | +0% |
| Win32 `MDIClient` | 1 | 1 | +0% |
| Win32 `ThunderRT6CommandButton` | 1 | 1 | +0% |
| Win32 `Edit` | 1 | 1 | +0% |
| UIA 종류 Button | 89 | 91 | +2% |
| UIA 종류 Edit | 76 | 76 | +0% |
| UIA 종류 Text | 22 | 22 | +0% |
| UIA 종류 ComboBox | 22 | 22 | +0% |
| UIA 종류 Pane | 20 | 20 | +0% |
| UIA 종류 ScrollBar | 14 | 14 | +0% |
| UIA 종류 Group | 11 | 11 | +0% |
| UIA 종류 Thumb | 5 | 5 | +0% |
| UIA 종류 MenuBar | 2 | 2 | +0% |
| UIA 종류 TitleBar | 2 | 2 | +0% |
| UIA 종류 Window | 2 | 2 | +0% |
| UIA 종류 MenuItem | 2 | 2 | +0% |
| UIA 패턴 Value | 112 | 112 | +0% |
| UIA 패턴 Invoke | 89 | 92 | +3% |
| UIA 패턴 Expand | 24 | 24 | +0% |
| UIA 패턴 Range | 14 | 14 | +0% |
| UIA 패턴 Scroll | 9 | 9 | +0% |
| 이름 없는 조작요소 `ThunderRT6TextBox` | 75 | 76 | +1% |
| 이름 없는 조작요소 `ThunderRT6ComboBox` | 22 | 22 | +0% |
| 이름 없는 조작요소 `Button` | 8 | 8 | +0% |
<!-- /FIDELITY_TABLE -->

**판정 (2026-12-11, 32bit MockApp, `scripts/check_fidelity.py`)**: P1 완료 기준 충족.
- 이름 읽힘 43% = 43%, 직접 조작 100% = 100%, Win32 컨트롤 191 = 191(클래스별 개수 모두 같음)
- 화면 밖 음수 좌표 컨트롤 121 = 121, 탭 안의 탭(-10000px) 25 = 25
- Spread·ActiveBar·DTPicker 내부 요소 0 = 0 (UIA로 안 읽힘), AfxWnd40 Toggle 패턴 0 = 0
- 남은 작은 차이: UIA Button +2 / Invoke +3 (스크롤바 페이지 버튼 수가 스크롤 범위에 따라 달라짐),
  이름 없는 TextBox 76 vs 75 (실제 Fiti는 메모 칸 하나가 앞 프레임 글자 "신청업체"를 이름으로 얻음. UIA의 이름 추정 규칙 차이로 보이며 자동화에는 영향 없음)

### 7.1 VB6 이벤트 특성 테스트 (`tests/test_mockapp.py`, 19개 통과 — 64bit·32bit MockApp 모두)

| 테스트 | 확인 내용 |
|---|---|
| `test_textbox_settext_fires_change` | WM_SETTEXT → Change → 내부 값 반영 |
| `test_combo_setcursel_does_not_update_model` | CB_SETCURSEL만: 화면 "원단", 내부 값 "" |
| `test_combo_setcursel_plus_notify_updates_model` | + 부모에게 CBN_SELCHANGE 통지 → 내부 값 반영 |
| `test_chained_combo_needs_click_event` | 품목분류 연쇄: 이벤트 없으면 하위 목록 그대로 |
| `test_lookup_settext_only_leaves_code_empty` | 검색 연동 칸 WM_SETTEXT만 → 숨은 코드 빈 값 |
| `test_lookup_lostfocus_fills_code` / `test_company_code_lostfocus_fills_details` | 포커스 이동(LostFocus) → 코드·업체 정보 자동 채움 |
| `test_lookup_ambiguous_name_needs_search` | 후보가 2개면 자동 결정 안 됨 → 검색 팝업 필요 |
| `test_dtpicker_settext_ignored_keys_work` | DTPicker WM_SETTEXT 무시, 키 입력은 반영 |
| `test_afxcheck_ignores_bm_click_but_message_click_works` | AfxWnd40: BM_CLICK 무시, 마우스 메시지 클릭 반영 |
| `test_number_field_keypress_filter_vs_settext` | 숫자 칸: 타이핑은 숫자만, WM_SETTEXT는 검사 없이 들어감 |
| `test_sstab_message_click_switches_tab` | SSTab 머리글 메시지 클릭으로 탭 전환, 컨트롤 ±5000px 이동 |
| `test_register_saves_internal_values` | 등록 시 **내부 값** 저장(화면엔 '아동'이었던 콤보가 빈 값으로 저장됨) |
| `test_register_rejects_missing_buyer_code` | 이름만 넣고 코드가 없으면 "접수바이어을(를) 입력하세요." |
| `test_search_popup_selects_buyer` | 돋보기 → 모달 검색창 → 선택 → 코드 채움 |
| `test_strict_hittest_blocks_message_click` | `--strict-hittest`: 커서가 없으면 툴바 메시지 클릭 무시 |
| `tests/test_popups.py` | 지도에 없는 팝업 읽기·입력·위험 버튼 승인·겹친 메시지박스, 새 화면 열림, 사용자가 화면을 바꾸거나 닫으면 멈춤 |
| `test_grid_ctrl_c_needs_real_keyboard` (desktop) | 그리드 Ctrl+C: 메시지로는 Ctrl 상태가 안 전해져 실패, SendInput은 성공 |

## 8. 알려진 차이 (재현하지 않는 것)

- 프로세스가 `python.exe`라서 검사기의 "추정 기술"은 MFC가 아니라 Python으로 나온다(로드된 DLL이 다름).
- 실제 Fiti의 일부 TextBox는 Win32 글자(`JD_LOT_NO` 등)와 UIA 값이 다르게 읽혔다. 원인 불명이라 재현하지 않음(글자를 비워 둠).
- ActiveBar/Spread/DTPicker의 실제 내부 동작(메시지 클릭 허용 여부, Ctrl+C 지원 여부, DTM_* 메시지 지원)은 모른다 → 옵션으로 양쪽을 재현하고, P2.5 검사기 v4로 실제 값을 확인해 보정한다.

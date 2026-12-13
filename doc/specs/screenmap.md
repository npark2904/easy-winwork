# 화면 지도(Screen Map) 형식

> 화면 지도는 "이름 없는 칸"에 사람이 읽는 이름을 붙여 두는 파일이다. 워커는 이 파일만 보고 칸을 찾는다.
> 한 번 만들어 두면 계속 재사용한다. AI에게는 좌표가 아니라 **이름**만 보인다.

- 위치: `screenmaps/<앱>/app.yaml`(앱 공통: 대상 창 식별, 툴바, 메뉴) + `screenmaps/<앱>/<화면>.yaml`(화면마다)
- MockApp용: `screenmaps/mockapp/` — `scripts/gen_mock_screenmap.py`로 MockApp을 띄워 만든다(아래 5장)
- 실제 Fiti용: `screenmaps/fiti/` — P5(화면 학습)·P6에서 작성. MockApp 지도에서 시작해 보정
- 인코딩 UTF-8. 이름은 화면에 보이는 라벨 글자를 그대로 쓴다(사용자와 AI가 같은 말을 쓰도록)

## 1. 앱 파일 `app.yaml`

```yaml
app: mockapp                     # 앱 식별자
title: MockApp (모의 Fiti)
match:                           # 대상 최상위 창 찾기 (모두 만족)
  class: ThunderRT6MDIForm
  title_contains: 시험관리시스템
toolbar:                         # 자식 창이 없는 도구 모음(ActiveBar)
  window: {class: ABSActiveBarDockWnd, text: DockTop}
  buttons:                       # 이름: 도구 모음 창 클라이언트 좌표(버튼 가운데)
    등록: {x: 37, y: 54, danger: true}
    조회: {x: 211, y: 54}
    지움: {x: 399, y: 54, danger: true}   # 입력 내용이 사라지므로 승인 필요
menus:
  window: {class: ABSActiveBarDockWnd, text: DockTop}
  items:                         # 메뉴 머리글 위치와 하위 항목(팝업 메뉴 글자)
    접수관리: {x: 166, y: 10, items: [접수_일반검사, 접수_IL_GENERAL]}
lookup_popup:                    # 돋보기 검색 팝업(앱 공통 구조)
  match: {class: ThunderRT6FormDC, title_contains: 검색}
  keyword: {id: 1, class: ThunderRT6TextBox}
  search: {id: 2, class: ThunderRT6CommandButton}
  select: {id: 3, class: ThunderRT6CommandButton}
  close: {id: 4, class: ThunderRT6CommandButton}
  grid: {class: SPR32X60_SpreadSheet}
  header_h: 20                   # 결과 그리드 머리글 높이·행 높이(행 선택 클릭 위치)
  row_h: 18
dialog_title: 시험관리시스템      # 메시지박스 제목
screens: [il_general, general]   # 화면 파일 이름
```

## 2. 화면 파일 `<화면>.yaml`

```yaml
screen: il_general
title: 접수_IL_GENERAL
match: {class: ThunderRT6FormDC, title: 접수_IL_GENERAL}   # MDI 자식 폼
open: {menu: [접수관리, 접수_IL_GENERAL]}                  # 화면 여는 방법
size: [1012, 612]                                           # 폼 클라이언트 크기(참고)

tabsets:                         # SSTab(탭 묶음). 안쪽 탭은 parent로 연결
  outer:
    locate: {class: SSTabCtlWndClass, x: 5, y: 34, w: 1005, h: 572}
    tabs: [기본내역, 시험항목]
    header_h: 20
  inner:
    locate: {class: SSTabCtlWndClass, x: 12, y: 293, w: 988, h: 283}
    parent: {tabset: outer, tab: 기본내역}
    tabs: [입력항목1, 입력항목2, 시료내역]
    header_h: 20

fields:
  - name: 접수바이어              # 화면 라벨 글자(유일해야 함)
    kind: lookup                  # text|number|combo|date|check|lookup|code|button|grid
    locate: {id: 121, class: ThunderRT6TextBox}
    tab: {outer: 기본내역}        # 이 칸이 보이려면 필요한 탭(바깥 → 안쪽)
    required: true
    lookup: {button: 접수바이어 검색, code: 접수바이어 숨은코드, fills: [바이어 담당자]}   # fills: 검색이 채우는 칸(2.4)
    aliases: [바이어, buyer]
    description: 바이어 이름. 검색 팝업으로 선택해야 숨은 코드가 채워진다
    test_key: buyer_name          # MockApp 내부 값 이름(테스트 비교용, 실제 Fiti 지도에는 없음)
    # 그 밖의 선택 항목: hidden(숨은 칸), options(콤보 항목), columns(그리드 열), input: {method: chars}
  - name: 접수바이어 숨은코드
    kind: code                    # 숨은 칸(창은 있으나 안 보임). 읽기 전용으로 검증에 사용
    locate: {id: 122, class: ThunderRT6TextBox}
  - name: 접수바이어 검색
    kind: button
    locate: {class: Button, x: 324, y: 66, w: 22, h: 20}   # ID 없는 버튼: 클래스 + 폼 기준 위치
    tab: {outer: 기본내역}
  - name: 복사등록
    kind: button
    locate: {id: 120, class: ThunderRT6CommandButton}
    danger: true                  # 승인 토큰 없이는 워커가 누르지 않음
```

### 2.1 칸 종류(kind)

| kind | 뜻 | 읽기 | 쓰기(기본 방식, 입력 방식 매트릭스 결과) |
|---|---|---|---|
| `text` | 일반 입력칸 | WM_GETTEXT | WM_SETTEXT + 포커스 이동(LostFocus) |
| `number` | 숫자 칸 | WM_GETTEXT | 포커스 + 글자 메시지(WM_CHAR, KeyPress 숫자 필터를 거침) + 포커스 이동 |
| `lookup` | 검색 연동 칸(숨은 코드 칸과 짝) | WM_GETTEXT | 정확한 이름이면 SETTEXT+포커스 이동 → 코드가 비면 검색 팝업 |
| `code` | 숨은 코드 칸 | WM_GETTEXT | 쓰지 않음 |
| `combo` | 드롭다운 목록 | CB_GETCURSEL/CB_GETLBTEXT | CB_SETCURSEL + 부모에게 CBN_SELCHANGE 통지 |
| `date` | DTPicker | 창 글자 | 포커스 + 키 입력(메시지) |
| `check` | AfxWnd40 체크 | **화면 캡처 픽셀**(메시지로 읽을 수 없음) | 마우스 메시지 클릭(상태가 다를 때만) |
| `button` | 버튼 | — | BM_CLICK(Post) |
| `grid` | Spread 그리드 | Ctrl+C(입력 상태 공유 + Ctrl 상태 설정 + C 키 메시지, 안 되면 실제 키 입력) → 클립보드 | (도구 없음: 시험항목은 코드 칸 + 확인 버튼으로 추가) |

필드별로 `input: {method: ...}`를 주면 기본 방식 대신 그 방식을 쓴다(실제 Fiti에서 다르게 동작할 때 보정용).

### 2.2 위치 지정(locate)

1. `id`(+`class`)가 있으면 폼의 모든 자식 중 **컨트롤 ID와 클래스가 같은 창**(VB6 컨트롤 ID는 폼 안에서 유일).
2. `id`가 0인 컨트롤(일반 Button, DTPicker, AfxWnd40, Spread, SSTab)은 `class` + 폼 클라이언트 기준 `x, y, w, h`.
   - 좌표는 **탭이 활성일 때** 기준이다. 비활성 탭 컨트롤은 x가 -5000(탭 안의 탭은 -10000)만큼 밀려 있으므로 워커가 0/+5000/+10000을 더해 맞춰 본다.
   - 크기는 같아야 하고 위치는 ±4px 안에서 가장 가까운 것을 고른다.
3. `text`가 있으면 창 글자도 같아야 한다(예: 버튼 "확인").

### 2.3 탭(tab)
`tab: {outer: 기본내역, inner: 입력항목2}` — 이 칸을 쓰기 전에 워커가 바깥 탭부터 차례로 전환한다.
탭 전환은 SSTab 머리글을 메시지 클릭(머리글 폭 = SSTab 폭 / 탭 수). 전환 확인은 그 탭 칸이 화면 안 좌표로 들어왔는지로 판단한다.

### 2.4 검색이 채우는 칸(`lookup.fills`)
검색으로 고르면 프로그램이 함께 채우는 칸(업체명·업종·지역·대표자·주소, 바이어 담당자 등)을 검색 칸의 `lookup.fills`에 이름으로 적는다.
- 워커는 이 칸에 **직접 쓰기를 거절한다**(`auto_filled`). 덮어쓰면 숨은 코드와 보이는 이름이 어긋난 채 저장될 수 있다(MockApp에서 확인). 이미 같은 값이 들어 있으면 `method: unchanged`로 성공이다.
- `get_state`에는 `(자동)` 표시가 붙는다. 지도에 없는 이름을 적으면 불러올 때 오류다.
- **실제 프로그램 지도를 만들 때 사람이 확인한다**: 검색 뒤에 손으로 고치는 것이 정상인 칸(예: 담당자)은 `fills`에 넣지 않는다.

## 3. 이름 규칙
- `name`은 화면 안에서 유일. 같은 라벨이 둘이면 앞에 영역을 붙인다(예: `신청업체 코드`, `계산업체 코드`).
- `aliases`: 사용자가 부를 수 있는 다른 이름. 도구는 이름 → 별칭 → 정규화(공백·대소문자·기호 제거) 순서로 찾는다.
- 숨은 코드 칸은 `<칸 이름> 숨은코드`, 검색 버튼은 `<칸 이름> 검색`(칸 이름 끝의 " 코드"와 괄호 부분은 뺌: `신청업체 코드` → `신청업체 검색`, `신청업체 숨은코드`).

## 4. 안전 표시
- `danger: true` 칸(버튼·툴바·메뉴)은 워커가 **승인 토큰** 없이는 실행하지 않는다(프롬프트가 아니라 코드에서 검사).
- 기본 danger: 등록·수정·삭제·저장·복사등록·지움·전송·확정·종료 글자가 들어간 버튼과 툴바.

## 4-1. 학습한 이름(`learned/`, 2026-12-12)
사용자가 대화 중 "다음에도 쓰게 저장"을 켜고 칸을 지정하거나 화면 지도 편집기에서 이름을 붙이면, 원래 지도 파일은 **건드리지 않고** `screenmaps/<앱>/learned/<화면>.yaml`(도구 모음 버튼은 `learned/_app.yaml`)에 따로 쌓는다.
- 불러올 때 원래 지도 뒤에 합친다. **원래 지도의 이름이 우선**이고, 겹치는 학습 이름·깨진 파일은 무시한다.
- 비밀번호 칸은 저장하지 않는다. 버튼은 위험 표시를 사용자가 정한다(기본은 이름 글자로 판정한 값). 위험 버튼은 학습한 뒤에도 승인 토큰이 필요하다.
- `learned/`는 사람 PC마다 다르므로 `.gitignore` 대상이다(공유하려면 사용자가 골라 원래 지도에 옮긴다).
- 코드: `knowledge/learned.py`(저장·삭제·목록), 워커 RPC `persist_temp`/`forget_learned`/`list_learned`(AI 도구 아님).

## 5. MockApp 지도 만들기
```
uv run python scripts/gen_mock_screenmap.py      # MockApp을 띄워 컨트롤 목록을 읽고 screenmaps/mockapp/*.yaml 생성
```
MockApp의 테스트 훅(컨트롤 목록)을 쓰므로 실제 Fiti에는 쓸 수 없다. 실제 Fiti 지도는 P5의 화면 학습(캡처 + 사용자 확인)으로 만든다.

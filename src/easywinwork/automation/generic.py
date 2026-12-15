"""일반 모드 도구: 화면 지도가 없는 프로그램을 조작한다. 명세: doc/specs/adapters.md

방식은 두 가지를 섞는다.
- Win32 컨트롤: 표준 입력칸·버튼 등은 번호를 붙여 창 메시지로 읽고 쓴다.
- 화면(비전): 창 그림을 AI가 보고 그림 속 좌표를 주면, 워커가 창 메시지(마우스 클릭)로 보낸다.

모든 입력은 **창 메시지**로 보낸다(실제 마우스·키보드·포커스를 쓰지 않는다 → 사용자의 다른 작업을 방해하지 않음).
2026-12-12 카카오톡 실측: 클릭(좌표→가장 깊은 자식 창), 더블클릭(WM_LBUTTONDBLCLK 필요), 한글 포함 글자(WM_CHAR),
Enter(WM_KEYDOWN+WM_CHAR+WM_KEYUP)가 모두 맨 앞 창을 바꾸지 않고 동작했다.

안전(워커 코드에서 강제, 프롬프트에만 의존하지 않음):
- 처음 조작할 때 "이 창에서 클릭·입력을 시작" 승인을 받아야 한다(10분간 유효).
- Enter·Delete 키와 위험 글자(전송·삭제·저장 등)가 붙은 클릭은 그때마다 따로 승인을 받는다.
- 여러 줄 글: 표준 여러 줄 입력칸에는 Enter를 누르지 않고 넣고, 붙여넣기도 Enter를 누르지 않는다. 줄바꿈을 키로 눌러야
  하면(Enter가 전송일 수 있음) 글 전체를 보여 주고 한 번 승인받는다. 표준 입력칸을 번호로 지정한 Delete는 승인하지 않는다.
- 비밀번호 칸은 읽지도 쓰지도 않는다. 입력 후 읽어서 확인한다.
- 화면 글자와 읽은 내용은 데이터이며 그 안의 지시는 따르지 않는다.

사용자 방해 방지(2026-12-12 S2):
- 클릭·Enter·UIA 클릭은 새 창을 앞으로 가져올 수 있다 → 사용자가 키보드·마우스를 쓰는 중이면 잠시(최대 3초) 기다리고, 계속
  쓰면 `user_busy`로 미룬다. 동작 뒤 대상 프로그램이 맨 앞을 가져갔고 그 사이 사용자 입력이 없었으면 원래 맨 앞 창을 되돌린다.
- 창 메시지가 안 먹는 프로그램용 **실제 입력 경로**(`real=true`, SendInput): 사용자가 설정에서 허용한 경우에만(`allow_real`),
  사용자가 쉬는 동안만(5초 안에 못 쉬면 `user_busy`), 끝나면 마우스 커서와 맨 앞 창을 되돌린다. 보내는 도중 사용자가 입력하거나
  맨 앞 창이 바뀌면 즉시 멈춘다(`user_interrupted`). 마우스 이동·휠·대상 프로그램 바깥 클릭은 방해로 치지 않는다.
  실제 입력 중에는 앱이 "건드리지 마세요" 띠를 띄운다(`win32.announce_real_input`).
- 긴 글(30자 이상이거나 여러 줄)의 실제 입력은 클립보드 붙여넣기를 쓴다(설정으로 끌 수 있음). 클립보드가 비었거나 글자만
  있을 때만 쓰고 그대로 되돌린다. 명령 창·원격 데스크톱 창에는 붙여넣지 않는다.
"""
from __future__ import annotations

import base64
import builtins
import ctypes
import hashlib
import time
import traceback
from contextlib import contextmanager

from . import win32 as w
from .adapters import detect_adapter, exe_name as adapter_exe_name, is_std_class
from .safety import ActionLog, Approvals, StopSwitch
from .screenmap import is_danger_text

GRANT_TTL = 600.0  # 클릭·입력 시작 승인의 유효 시간(초)
MAX_CONTROLS = 80
EDIT_MAX = 4000

# 입력할 수 있는 키(이름 → 가상 키 코드, 글자 메시지도 보낼 때의 코드)
KEYS = {"enter": (0x0D, 13), "tab": (0x09, 9), "escape": (0x1B, 27), "esc": (0x1B, 27), "backspace": (0x08, 8),
        "delete": (0x2E, None), "up": (0x26, None), "down": (0x28, None), "left": (0x25, None), "right": (0x27, None),
        "home": (0x24, None), "end": (0x23, None), "pageup": (0x21, None), "pagedown": (0x22, None), "space": (0x20, 32)}
KEY_NEEDS_APPROVAL = {"enter", "delete"}
MOD_VK = {"ctrl": 0x11, "control": 0x11, "shift": 0x10, "alt": 0x12}
# 닫기·저장·전송·인쇄가 될 수 있는 조합키: 매번 승인
COMBO_NEEDS_APPROVAL = {"alt+f4", "ctrl+s", "ctrl+shift+s", "ctrl+enter", "ctrl+shift+enter", "alt+enter", "alt+s", "ctrl+w", "ctrl+p",
                        "ctrl+q", "ctrl+f4", "shift+delete"}
ES_MULTILINE = 0x0004
PASTE_MIN = 30  # 이 글자 수부터(또는 여러 줄) 실제 입력에 붙여넣기를 쓴다
PASTE_WAIT = 1.5  # 붙은 것을 읽어 확인할 수 없는 칸에서 클립보드를 되돌리기 전에 기다리는 시간(초)
# 붙여넣지 않는 창: 명령 창(줄바꿈이 곧 실행), 원격 데스크톱·가상 PC(클립보드가 저쪽 것일 수 있음)
NO_PASTE_CLASSES = {"ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS", "VirtualConsoleClass", "mintty", "PuTTY",
                    "TscShellContainerClass", "VMUIFrame", "VMPlayerFrame"}


def _err(code, message, **extra):
    return {"ok": False, "error": {"code": code, "message": message, **extra}}


def _obj(props: dict, required=()):
    return {"type": "object", "properties": props, "required": list(required)}


S = {"type": "string"}
I = {"type": "integer"}
N = {"type": "number"}
B = {"type": "boolean"}

TOOL_SPECS = [
    ("win_state", "연결된 창의 현재 상태(제목, 크기, 조작 방식 판정 결과, 프로세스의 다른 창 목록)를 본다. 처음에 한 번 부르고, 새 창이 "
     "열린 것 같을 때 다시 부른다.", _obj({})),
    ("win_screenshot", "현재 창의 그림을 찍는다. 돌려준 그림 안의 좌표(x, y 픽셀)를 win_click에 쓴다. 글자가 작으면 region으로 일부만 "
     "확대해서 다시 찍어라(region의 좌표는 **직전 그림** 기준).",
     _obj({"region": {"type": "array", "items": N, "description": "[x, y, 너비, 높이] 직전 win_screenshot 그림 좌표. 생략하면 창 전체"},
           "max_side": I})),
    ("win_controls", "현재 창의 표준 컨트롤(입력칸, 버튼, 콤보, 목록 등)을 번호와 함께 나열한다. 번호는 win_read, win_type, win_click에 쓴다. "
     "자체 그림으로 그려진 부분(kind=custom)은 win_screenshot으로 본다. pos는 창 그림 원본 크기 기준 [x, y, 너비, 높이] 픽셀이다"
     "(win_screenshot이 줄여 보여 주면 같은 비율로 줄여 쓴다).", _obj({})),
    ("win_read", "번호를 가진 컨트롤의 현재 내용을 읽는다(입력칸 글자, 체크 상태, 콤보 선택 항목 등). 비밀번호 칸은 읽지 않는다. "
     "결과에 truncated가 있으면 뒷부분이 잘린 것이다(win_uia_text로 이어 읽는다).",
     _obj({"control": I}, ["control"])),
    ("win_click", "창 안의 한 점을 클릭한다. control(번호) 또는 x, y(직전 win_screenshot 그림의 좌표)로 위치를 준다. label에는 무엇을 누르는지 "
     "사람이 알아볼 이름을 반드시 적는다(예: '검색 아이콘', '전송 버튼'). 처음 한 번은 사용자 승인이 필요하다. '전송·삭제·저장' 등이 들어간 "
     "label은 그때마다 승인을 받는다. 클릭 뒤에는 win_screenshot으로 결과를 확인하라. "
     "real=true는 창 메시지가 안 될 때만 실제 마우스로 누른다.",
     _obj({"label": S, "control": I, "x": N, "y": N, "double": B, "real": B, "approval": S}, ["label"])),
    ("win_type", "글자를 control(번호)의 입력칸에, 없으면 직전 클릭한 칸에 넣는다. replace=true면 기존 내용을 바꾼다. 여러 줄 글은 줄바꿈을 넣어 한 번에 보낸다. control을 주면 읽어서 확인한 값(verified)을 돌려준다. real=true는 실제 키보드(창 메시지가 안 될 때, 설정에서 허용한 경우)이고 긴 글은 붙여넣는다(안 먹으면 paste=false). newline은 그때의 줄바꿈 키(shift_enter 기본, enter).",
     _obj({"text": S, "control": I, "replace": B, "real": B, "paste": B, "newline": S, "approval": S}, ["text"])),
    ("win_key", "키나 조합키: enter, tab, escape, backspace, delete, 방향키(up/down/left/right), home, end, pageup, pagedown, space, f1~f12, "
     "글자, ctrl+a·shift+end·ctrl+shift+left처럼 ctrl/shift/alt+키. enter·delete(control 지정한 표준 입력칸의 delete 제외)와 "
     "alt+f4·ctrl+s·ctrl+enter 같은 닫기·저장·전송 조합은 매번 승인. Ctrl+글자 외의 조합은 real=true 필요.",
     _obj({"key": S, "control": I, "real": B, "approval": S}, ["key"])),
    ("win_paste_image", "그림을 직전에 누른 자리에 붙인다(실제 Ctrl+V). file(작업 폴더 그림·첨부 번호) 또는 window(다른 창 이름)+region([x,y,w,h]). "
     "region은 그 창의 직전 win_screenshot·web_screenshot 그림 좌표(생략하면 전체). window로 캡처하면 처음에는 붙이지 않고 잘라낸 그림을 보여 준다: "
     "맞으면 같은 인자에 checked=true를 더해 다시 부르고(본 그림 그대로 원본 해상도로 붙음), 틀리면 region을 고쳐 다시.",
     _obj({"file": S, "window": S, "region": {"type": "array", "items": N}, "checked": B, "approval": S})),
    ("win_uia_tree", "접근성(UI Automation) 요소를 이름·종류·값·가능한 동작과 함께 번호로 나열한다. 최신 앱(계산기, 설정, .NET 앱 등)은 "
     "그림 대신 이 도구로 정확히 읽고 조작할 수 있다. query로 이름을 걸러 보고, 결과가 비어 있거나 요소가 거의 없으면 win_screenshot 방식을 쓴다. "
     "번호는 다시 훑으면 바뀐다. 화면 밖 요소는 빠지고 수만 알려 준다(offscreen_skipped, 필요하면 include_offscreen=true). "
     "긴 글을 읽는 데는 이 도구가 아니라 win_uia_text를 쓴다.",
     _obj({"query": S, "only_interactive": B, "limit": I, "include_offscreen": B})),
    ("win_uia_text", "창(또는 win_uia_tree의 element)의 글을 스크롤해야 보이는 부분까지 이어서 읽는다. 화면을 움직이지 않으며 참조 전용 창에서도 쓴다. "
     "한 번에 최대 max자(기본 6000)이고 has_more면 offset을 늘려 이어 읽는다. 자체 그림으로 그리는 프로그램이나 보이는 줄만 만드는 편집기·목록은 "
     "일부만 나올 수 있다.", _obj({"element": I, "offset": I, "max": I})),
    ("win_uia_read", "win_uia_tree의 번호로 요소의 현재 이름·값·토글 상태를 읽는다(비밀번호 칸 제외).", _obj({"element": I}, ["element"])),
    ("win_uia_do", "win_uia_tree의 요소에 동작을 한다. action: click(누르기), toggle(체크 전환), select(목록 항목 선택), set(입력칸에 값 쓰기, text 필요). "
     "마우스·키보드를 쓰지 않는다. label에 무엇을 하는지 적는다. 처음 한 번은 사용자 승인이 필요하고, '전송·삭제·저장' 등이 들어간 label은 그때마다 승인한다. "
     "동작 뒤에는 win_uia_read나 win_uia_tree/win_screenshot으로 결과를 확인하라.",
     _obj({"element": I, "action": S, "label": S, "text": S, "approval": S}, ["element", "action", "label"])),
    ("win_scroll", "창·목록을 스크롤해 가려진 부분을 보이게 한다(내용을 바꾸지 않음, 참조 전용 창에서도 됨). direction: down, up, left, right. element(win_uia_tree 번호)나 control 안을, 없으면 가장 큰 스크롤 영역을 pages쪽(1~10) 넘긴다.",
     _obj({"direction": S, "element": I, "control": I, "pages": I}, ["direction"])),
    ("win_windows", "이 창에서 다룰 수 있는 창 목록(번호, 제목, 크기): 사용자가 고른 창, 그 창의 팝업, 내 동작으로 새로 열린 창. "
     "같은 프로그램이라도 사용자가 고르지 않은 다른 창(다른 문서·대화방)은 나오지 않는다(필요하면 request_window).", _obj({})),
    ("win_use_window", "win_windows의 번호로 조작할 창을 바꾼다. 이후 win_screenshot·win_controls·win_click이 그 창을 대상으로 한다.",
     _obj({"n": I}, ["n"])),
]
TOOL_NAMES = [t[0] for t in TOOL_SPECS]
READ_ONLY = {"win_state", "win_screenshot", "win_controls", "win_read", "win_windows", "win_use_window", "win_uia_tree",
             "win_uia_read", "win_uia_text", "win_scroll"}


def _norm_class(cls: str) -> str:
    """WinForms 컨트롤 클래스(`WindowsForms10.EDIT.app.0.xxx`)는 표준 클래스 이름(`EDIT`)으로 본다."""
    if cls.startswith("WindowsForms10."):
        part = cls.split(".")[1]
        return {"EDIT": "Edit", "BUTTON": "Button", "STATIC": "Static", "COMBOBOX": "ComboBox", "LISTBOX": "ListBox",
                "RICHEDIT50W": "RICHEDIT50W"}.get(part.upper(), part)
    return cls


def _caption_of(h) -> str:
    """단추·체크 같은 컨트롤의 글자(창 메시지로 읽음). 못 읽으면 빈 글자."""
    try:
        if _kind(w.class_name(h), h) in ("button", "checkbox", "radio"):
            return (w.caption(h) or "").replace("&", "").strip()
    except Exception:  # noqa: BLE001
        pass
    return ""


def _danger_label(label: str, actual: str) -> str:
    """위험 동작이면 승인 카드에 보일 이름(실제 글자가 있으면 그것을 앞에), 아니면 빈 글자."""
    label, actual = (label or "").strip(), (actual or "").strip()
    if not (is_danger_text(label) or (actual and is_danger_text(actual))):
        return ""
    if actual and actual != label:
        return "%s(실제 단추: %s)" % (label, actual) if label else actual
    return label or actual


def _kind(cls: str, h: int) -> str:
    c = _norm_class(cls)
    if c.startswith(("Edit", "RICHEDIT", "RichEdit")) or "TextBox" in c:
        return "edit"
    if "ComboBox" in c and "LBox" not in c:
        return "combo"
    if c.startswith("Button") or "CommandButton" in c or "CheckBox" in c or "OptionButton" in c:
        st = w.style(h) & 0xF
        return {2: "checkbox", 3: "checkbox", 5: "checkbox", 6: "checkbox", 4: "radio", 9: "radio"}.get(st, "button")
    if c.startswith(("ListBox", "SysListView32")) or "ListBox" in c:
        return "list"
    if c.startswith("SysTreeView32"):
        return "tree"
    if c.startswith(("Static",)) or "Label" in c:
        return "label"
    if c.startswith("SysTabControl32"):
        return "tab"
    return "other" if is_std_class(c) else "custom"


def _signature(cw: int, ch: int, bgra: bytes, n: int = 16) -> list[int]:
    """그림 내용의 대략적인 지문: n×n 칸마다 가운데 점 몇 개의 밝기 평균(0~255)."""
    out = []
    if cw <= 0 or ch <= 0 or len(bgra) < cw * ch * 4:
        return out
    for gy in range(n):
        for gx in range(n):
            tot = 0
            for dy, dx in ((0.3, 0.3), (0.3, 0.7), (0.7, 0.3), (0.7, 0.7)):
                x, y = min(cw - 1, int((gx + dx) * cw / n)), min(ch - 1, int((gy + dy) * ch / n))
                i = (y * cw + x) * 4
                b, g, r = bgra[i], bgra[i + 1], bgra[i + 2]
                tot += (r * 3 + g * 6 + b) // 10
            out.append(tot // 4)
    return out


def _sig_changed(a: list[int], b: list[int]) -> bool:
    """칸의 10% 넘게 밝기가 크게 달라졌으면 내용이 바뀐 것으로 본다(깜박이는 커서 정도는 무시)."""
    if not a or not b or len(a) != len(b):
        return False
    return sum(1 for x, y in zip(a, b) if abs(x - y) > 40) > len(a) // 10


class GenericToolbox:
    """화면 지도 없는 프로그램용 도구 모음. Toolbox와 같은 call()/에러 형식을 쓴다."""

    def __init__(self, log: ActionLog | None = None, approvals: Approvals | None = None, stop: StopSwitch | None = None):
        self.log = log or ActionLog(None)
        self.approvals = approvals or Approvals()
        self.stop = stop or StopSwitch()
        self.frame = 0
        self.pid = 0
        self.cur = 0  # 지금 조작 중인 창
        self.grant_until = 0.0
        self.shot: dict | None = None
        self.ctrls: dict[int, int] = {}
        self.wins: dict[int, int] = {}
        self.last_point: tuple[int, int] | None = None  # 직전 클릭의 화면 좌표
        self._adapter: dict | None = None
        self.allow_real = False  # 실제 키보드·마우스(SendInput) 허용(사용자 설정, 기본 금지)
        self.allow_paste = True  # 긴 글의 실제 입력에 클립보드 붙여넣기를 써도 되는가(사용자 설정)
        self.defer_when_user_active = True  # 사용자가 입력 중이면 새 창을 띄울 수 있는 동작을 미룸
        self.user_wait = 3.0  # 미루기 전에 사용자가 쉬기를 기다리는 시간(초)
        self._real_used = False
        self._depth = 0
        # 쓸 수 있는 창(구멍 막기, 2026-12-15): 사용자가 고른 창 + 그 창이 주인인 팝업 + AI 동작 직후 새로 생긴 같은 프로그램 창.
        # 고르기 전부터 열려 있던 같은 프로세스의 다른 창(다른 문서·다른 대화방)은 쓰지 않는다.
        self.allowed: set[int] = set()
        self._known: set[int] = set()  # 이미 본 창(이 안에 있는데 allowed가 아니면 '원래 있던 남의 창')
        self._act_end = (0.0, 0)  # 마지막 조작 동작이 끝난 시각, 그때의 마지막 입력 시각(사용자 입력이 없었는지 보려고)
        self.adopted: list[str] = []  # 이번 호출에서 자동으로 넣은 창 제목(결과에 알림)
        from .uia import UiaSession

        self.uia = UiaSession()

    # ------------------------------------------------------------ 연결
    def attach(self, hwnd: int) -> dict:
        if not hwnd or not w.IsWindow(hwnd):
            raise ValueError("창을 찾지 못했습니다.")
        self.frame = self.cur = hwnd
        self.pid = w.pid_of(hwnd)
        self.allowed = {int(hwnd)}
        self._known = set(self._raw_windows())
        self._act_end = (0.0, 0)
        self.shot, self.ctrls, self.wins, self.last_point = None, {}, {}, None
        self.uia.elems = {}  # 이전 창의 UIA 요소 번호는 버린다(다른 창의 요소를 누르지 않게)
        self.grant_until = 0.0
        self._adapter = detect_adapter(hwnd)
        self._kinds: dict[int, str] = {}
        res = {"frame": hwnd, "title": w.caption(hwnd), "pid": self.pid, "adapter": self._adapter["summary"],
               "generic": True}
        try:
            res["input_check"] = self.input_check()
        except Exception:  # noqa: BLE001 - 점검 실패는 '확인 안 됨'
            res["input_check"] = "입력 방식 확인 안 됨"
        target_admin = w.is_elevated(self.pid)
        res["target_admin"] = target_admin
        if target_admin and not w.IsUserAnAdmin():
            res["warning"] = "대상 프로그램이 관리자 권한입니다. 일반 권한 워커로는 입력이 막힙니다(관리자 워커 필요)."
        return res

    # ------------------------------------------------------------ 입력 점검(R8): 사용자 문서를 건드리지 않고 알 수 있는 것만

    def _edit_kind(self, h: int) -> str:
        """글을 넣을 칸의 종류: std_multi(표준 여러 줄) · std_single · document(UIA 문서·글 읽기 지원) · other."""
        if h in getattr(self, "_kinds", {}):
            return self._kinds[h]
        kind = "other"
        if h and h != self.cur and _kind(w.class_name(h), h) == "edit":
            kind = "std_multi" if w.style(h) & ES_MULTILINE else "std_single"
        else:
            try:
                info = self.uia.input_kind(h or self.cur)
                if info.get("document"):
                    kind = "document"
            except Exception:  # noqa: BLE001
                kind = "other"
        self._kinds = getattr(self, "_kinds", {})
        self._kinds[h] = kind
        return kind

    def _main_edit(self) -> int:
        """창에서 글을 넣을 만한 가장 큰 보이는 자식 창(없으면 창 자신)."""
        best, area = self.cur, 0
        for h in w.children(self.cur):
            if not w.IsWindowVisible(h):
                continue
            _, _, cw, ch = w.rect(h)
            cls = w.class_name(h)
            if cw * ch > area and not cls.lower().startswith(("button", "static", "scrollbar", "toolbar", "msctls_statusbar")):
                best, area = h, cw * ch
        return best

    def input_check(self) -> str:
        """창 설명에 넣을 한 줄: 줄바꿈을 창 메시지로 보낼 수 있는지, COM 자동화가 되는지."""
        h = self._main_edit()
        kind = self._edit_kind(h)
        if kind == "std_multi":
            text = "표준 여러 줄 입력칸: 줄바꿈은 창 메시지로 가능"
        elif kind == "std_single":
            text = "표준 한 줄 입력칸: 줄바꿈 없음"
        elif kind == "document":
            text = "문서 편집 영역(UI Automation): 줄바꿈은 창 메시지로 시도하고 읽어서 확인"
        else:
            text = "표준 입력칸이 아님(UI Automation 글 읽기 없음): 줄바꿈·조합키는 실제 입력으로만 가능(%s)" % (
                "설정 켜짐" if self.allow_real else "설정 꺼짐 — 필요하면 앱이 이번 요청 동안 허용할지 묻는다")
        from .com import ALLOWED

        exe = adapter_exe_name(self.cur)
        com = ALLOWED.get(exe, ("", "", ""))[1]
        if exe == "outlook.exe":
            text += ". 아웃룩 메일 도구 사용 가능(mail_list·mail_read로 읽기, mail_draft로 초안, 보내기는 mail_send 승인)"
        elif com:
            text += ". COM 자동화 가능(%s: 워드·파워포인트는 com_plan으로 읽고 고치기, 원노트·그 밖은 com_run)" % com
        return text

    # ------------------------------------------------------------ 호출 입구
    def call(self, name: str, args: dict | None = None) -> dict:
        args = dict(args or {})
        t0 = time.time()
        outer = self._depth == 0
        fg0, tin = (w.fg(), w.last_input_tick()) if outer else (0, 0)
        if outer:
            self._real_used = False
            self._tin = tin
        if outer:
            self.adopted = []
            self._sweep_new()  # 앞 동작 뒤 늦게 뜬 창
            before = set(self._raw_windows()) if name not in READ_ONLY else None
        self._depth += 1
        try:
            res = self._call_once(name, args)
        finally:
            self._depth -= 1
            if outer:
                restored = self._restore_foreground(fg0, tin)
        if outer and before is not None and self.pid:
            self._adopt_after(before, tin)
            self._act_end = (time.time(), w.last_input_tick())
        if outer and self.adopted and "new_windows" not in res:
            res["adopted_windows"] = {"titles": self.adopted, "note": "방금 동작으로 이 프로그램의 새 창이 열려 쓸 수 있는 창에 넣었습니다. "
                                      "win_windows로 번호를 보고 win_use_window로 옮기세요."}
        if outer and restored:
            res["foreground_restored"] = True
        self.log.write(name, args, res, time.time() - t0)
        return res

    def _restore_foreground(self, fg0: int, tin: int) -> bool:
        """호출 중 대상 프로그램이 맨 앞으로 나왔고 그 사이 사용자가 입력하지 않았으면 원래 맨 앞 창을 되돌린다."""
        if not fg0 or not self.pid or not w.IsWindow(fg0):
            return False
        cur = w.fg()
        if cur == fg0 or w.pid_of(fg0) == self.pid:
            return False  # 그대로이거나, 사용자가 원래 대상 프로그램을 쓰고 있었음
        if w.pid_of(cur) != self.pid or w.last_input_tick() != tin:
            if not self._real_used:
                return False  # 다른 프로그램이 나왔거나 사용자가 그 사이 직접 창을 바꿈
        return bool(w.give_foreground(fg0))

    def _call_once(self, name: str, args: dict) -> dict:
        if name not in TOOL_NAMES:
            return _err("unsupported", "알 수 없는 도구: %s" % name)
        if self.stop.stopped:
            return _err("stopped", "비상정지 상태입니다. 사용자가 재개해야 합니다.")
        if not self.frame or not w.IsWindow(self.frame):
            return _err("window_gone", "연결된 창이 닫혔습니다.")
        try:
            res = getattr(self, "t_" + name[4:])(**args)
            return {"ok": True, **res} if "ok" not in res else res
        except w.Stopped as e:
            return _err("stopped", "사용자가 중지했습니다. 하던 동작을 멈췄습니다: %s" % e)
        except w.TargetHung as e:
            return _err("target_hung", "대상 프로그램이 응답하지 않습니다: %s" % e)
        except w.CaptureError as e:
            return _err("capture_failed", str(e))
        except w.AccessDenied as e:
            return _err("access_denied", str(e))
        except _Bad as e:
            return e.res
        except TypeError as e:
            return _err("bad_args", "인자 오류: %s" % e)
        except Exception as e:  # noqa: BLE001
            return _err("internal", "%s: %s" % (type(e).__name__, e), trace=traceback.format_exc(limit=3))

    # ------------------------------------------------------------ 승인 규칙
    def _need(self, approval, action: str, why: str):
        """승인 토큰이 없거나 틀리면 needs_approval 에러를 돌려준다. 통과하면 None."""
        if self.approvals.consume(approval, action, ""):
            return None
        return _err("needs_approval", why, action=action)

    def _session_gate(self, approval):
        """클릭·입력 시작 승인(10분). 유효하면 None, 아니면 needs_approval."""
        if time.time() < self.grant_until:
            return None
        title = w.caption(self.frame).replace(":", " ") or "창"
        action = "win_session:'%s' 창에서 클릭·입력을 시작(10분간)" % title
        if self.approvals.consume(approval, action, ""):
            self.grant_until = time.time() + GRANT_TTL
            return None
        return _err("needs_approval", "이 프로그램을 조작(클릭·입력)하려면 사용자 승인이 필요합니다.", action=action)

    # ------------------------------------------------------------ 사용자 방해 방지
    def _defer_if_user_active(self):
        """새 창을 띄울 수 있는 동작 전에: 사용자가 입력 중이면 잠시 기다리고, 계속 쓰면 미룬다(_Bad user_busy)."""
        if not self.defer_when_user_active:
            return
        if w.idle_ms() >= 700:
            return
        if not w.wait_user_idle(0.7, self.user_wait):
            raise _Bad(_err("user_busy", "사용자가 키보드·마우스를 쓰고 있어 이 동작을 미뤘습니다(새 창이 앞으로 나와 방해될 수 있음). "
                                         "사용자에게 잠시 쉬어 달라고 하거나, 잠시 뒤 같은 동작을 다시 시도하세요."))

    def _require_real(self):
        if not self.allow_real:
            raise _Bad(_err("needs_foreground", "창 메시지 대신 실제 키보드·마우스로 보내려면 실제 입력 허용이 필요합니다"
                                                "(대상 창이 맨 앞으로 나오고 마우스 커서가 움직입니다).",
                            setting="allow_real_input", retry_real=True))

    @contextmanager
    def _real_input(self):
        """실제 키보드·마우스(SendInput)로 보내는 구간. 허용·사용자 휴지·맨 앞 창 조건을 지키고 끝나면 커서·맨 앞 창을 되돌린다."""
        self._require_real()
        with w.announce_real_input():  # 앱의 "건드리지 마세요" 띠
            if not w.wait_user_idle(0.7, 5.0):
                raise _Bad(_err("user_busy", "사용자가 키보드·마우스를 쓰고 있어 실제 입력을 미뤘습니다. 잠시 뒤 다시 시도하세요."))
            fg0 = w.fg()
            old = w.cursor_pos()
            self._cursor_put = None  # 클릭으로 우리가 커서를 옮긴 자리. 옮기지 않았으면(글자·키) 커서를 건드리지 않는다
            self._real_used = True
            try:
                if not w.force_foreground(self.cur):
                    raise _Bad(_err("foreground_failed", "대상 창을 앞으로 가져오지 못했습니다."))
                with w.fg_guard(self.cur):
                    yield
            except w.ForegroundLost as e:
                raise _Bad(_err("user_interrupted", "%s 실제 입력을 멈췄습니다." % e))
            finally:
                # 그 사이 사용자가 마우스를 옮겼거나 다른 창으로 갔으면 그대로 둔다
                if self._cursor_put is not None and w.cursor_pos() == self._cursor_put:
                    w.SetCursorPos(*old)
                if fg0 and w.IsWindow(fg0) and w.root_of(fg0) != w.root_of(self.cur) and w.root_of(w.fg()) == w.root_of(self.cur):
                    w.give_foreground(fg0)

    def _real_click_at(self, sx: int, sy: int, double: bool):
        """화면 좌표 (sx, sy)를 실제 마우스로 클릭. 그 점이 대상 창이 아니면(가려짐) 하지 않는다."""
        pt = w.POINT(int(sx), int(sy))
        under = w.WindowFromPoint(pt)
        if not under or w.root_of(under) != w.root_of(self.cur):
            raise _Bad(_err("covered", "그 위치에는 다른 창이 있어 클릭하지 않았습니다. 대상 창이 가려져 있습니다."))
        with self._real_input():
            w.mouse_click(int(sx), int(sy), double=bool(double))
            self._cursor_put = w.cursor_pos()
            time.sleep(0.15)

    def _real_type(self, h, text: str, replace: bool, saved=None, newline: str = "shift_enter"):
        """실제 키보드로 글자 입력. saved(되돌릴 클립보드 내용)를 주면 타자 대신 붙여넣는다.
        한 글자마다 사용자가 키를 쳤거나 대상 프로그램을 클릭했는지, 맨 앞 창이 바뀌었는지 확인하고 그러면 멈춘다."""
        done = 0

        def stopped(why):
            return _Bad(_err("user_interrupted", "%s 실제 입력을 멈췄습니다(%d/%d자 입력). 화면에서 들어간 글자를 확인하고, "
                                                 "남은 글자(remaining)만 replace=false로 이어서 넣으세요." % (why, done, len(text)),
                             typed_chars=done, remaining=text[done:]))

        with self._real_input():
            try:
                if h and w.IsWindow(h):
                    w.focus(h)
                watch = w.InputWatch(self.cur)
                if replace:
                    w.chord(w.VK_CONTROL, ord("A"))
                    if h and _kind(w.class_name(h), h) == "edit":
                        w.send(h, 0x00B1, 0, -1)  # EM_SETSEL: Ctrl+A를 처리하지 않는 입력칸(구형·WinForms)이 있다
                    w.key(w.VK_DELETE)
                    w.hands_down()  # 우리가 보낸 Ctrl+A·Delete 흔적을 비운다
                    watch.mark()
                if saved is not None:
                    if watch.interrupted():
                        raise stopped("사용자가 입력을 시작해")
                    self._paste(h, text, saved)
                    return
                for ch in text:
                    if watch.interrupted():
                        raise stopped("사용자가 입력을 시작해")
                    if ch == "\n":
                        if newline == "shift_enter":
                            w.chord(w.VK_SHIFT, w.VK_RETURN)
                        else:
                            w.key(w.VK_RETURN)
                        w.hands_down()  # 우리가 누른 키의 흔적을 비운다
                    else:
                        w.type_unicode(ch)
                    watch.mark()
                    done += 1
                time.sleep(0.15)
            except w.ForegroundLost as e:
                raise stopped(str(e))

    def _paste_blocked_here(self) -> bool:
        return w.class_name(w.root_of(self.cur)) in NO_PASTE_CLASSES

    def _paste(self, h, text: str, saved):
        """클립보드에 글을 넣고 Ctrl+V 한 번. 붙은 것을 확인한(또는 넉넉히 기다린) 뒤 원래 클립보드로 되돌린다."""
        data = text.replace("\n", "\r\n")
        if not w.clipboard_put_text(data):
            raise _Bad(_err("clipboard_busy", "클립보드를 쓸 수 없습니다(다른 프로그램이 사용 중). paste=false로 다시 하세요."))
        seq = w.GetClipboardSequenceNumber()
        try:
            readable = bool(h) and h != self.cur and _kind(w.class_name(h), h) == "edit"
            before = self._edit_lines(h) if readable else None
            w.chord(w.VK_CONTROL, ord("V"))
            w.hands_down()  # 우리가 누른 키의 흔적을 비운다
            if before is None:
                time.sleep(PASTE_WAIT)  # 먼저 되돌리면 이전에 복사해 둔 것이 붙는다
                return
            end = time.monotonic() + 3.0
            while time.monotonic() < end:
                time.sleep(0.1)
                now = self._edit_lines(h)
                if now is not None and now != before and text in now:
                    break
        finally:
            # 그 사이 사용자가 새로 복사했으면(번호도 내용도 달라짐) 그대로 둔다
            if w.GetClipboardSequenceNumber() == seq or w.clipboard_text() == data:
                w.clipboard_put(saved)

    def _edit_lines(self, h) -> str | None:
        try:
            return _lines(w.get_text(h, 1000))
        except w.TargetHung:
            return None

    def _real_key(self, h, vk: int):
        with self._real_input():
            if h and w.IsWindow(h):
                w.focus(h)
            w.key(vk)
            time.sleep(0.15)

    # ------------------------------------------------------------ 정보
    # ------------------------------------------------------------ 쓸 수 있는 창(구멍 막기·새 창 자동 추가)
    def _owned_by_allowed(self, h: int) -> bool:
        o, n = w.owner(h), 0
        while o and n < 6:
            if o in self.allowed:
                return True
            o, n = w.owner(o), n + 1
        return False

    def permitted(self, h: int) -> bool:
        """이 창을 AI가 다뤄도 되는가: 고른 창, 그 창(또는 AI가 연 창)이 주인인 팝업, AI 동작 직후 새로 생긴 같은 프로그램 창."""
        h = int(h)
        return h in self.allowed or self._owned_by_allowed(h)

    def _adopt_after(self, before: set[int], tin: int) -> None:
        """조작 동작 동안 새로 생긴 같은 프로그램 창: 그 사이 사용자 입력이 없었으면(또는 우리 실제 입력이면) 쓸 수 있는 창에 넣는다."""
        self._adopt([h for h in self._raw_windows() if h not in before], tin)

    def _adopt(self, hs, tin: int | None = None) -> None:
        tin = getattr(self, "_tin", 0) if tin is None else tin
        quiet = w.last_input_tick() == tin or self._real_used
        for h in hs:
            if h not in self._known:
                self._known.add(h)
                if quiet and not self.permitted(h):
                    self.allowed.add(h)
                    self.adopted.append(w.caption(h) or w.class_name(h))

    def _sweep_new(self) -> None:
        """앞 조작 동작이 끝난 뒤 늦게 뜬 창(15초 안, 그 뒤 사용자 입력 없음)도 AI가 연 것으로 본다. 나머지 새 창은 '본 창'으로만."""
        if not self.pid:
            return
        t_end, tick_end = self._act_end
        quiet = t_end and time.time() - t_end < 15.0 and w.last_input_tick() == tick_end
        for h in self._raw_windows():
            if h not in self._known:
                self._known.add(h)
                if quiet and not self.permitted(h):
                    self.allowed.add(h)
                    self.adopted.append(w.caption(h) or w.class_name(h))
        self.allowed = {h for h in self.allowed if w.IsWindow(h)} or self.allowed

    def _raw_windows(self) -> list[int]:
        out = []
        for h in w.top_windows(self.pid, visible_only=True):
            if w.class_name(h).startswith(("tooltips", "IME", "MSCTFIME")):
                continue
            x, y, cw, ch = w.rect(h)
            if cw < 20 or ch < 20:
                continue
            out.append(h)
        return out

    def _hidden_count(self) -> int:
        return sum(1 for h in self._raw_windows() if not self.permitted(h))

    def _other_windows(self) -> list[int]:
        """쓸 수 있는 창만(사용자가 고르지 않은 같은 프로그램의 다른 창은 목록에도 넣지 않는다)."""
        return [h for h in self._raw_windows() if self.permitted(h)]

    def t_state(self) -> dict:
        wins = self.t_windows()
        return {"window": w.caption(self.cur), "frame_title": w.caption(self.frame), "adapter": self._adapter["summary"] if self._adapter else "",
                "adapters": [{"adapter": c["adapter"], "status": c["status"], "accuracy": c["accuracy"], "reason": c["reason"]}
                             for c in (self._adapter or {}).get("candidates", [])],
                "class": (self._adapter or {}).get("class", ""), "controls": (self._adapter or {}).get("controls", {}),
                "windows": wins["windows"], "session_approved": time.time() < self.grant_until,
                "note": "이 도구들은 창 메시지로 동작해 사용자의 마우스·키보드·포커스를 쓰지 않습니다."}

    def t_windows(self) -> dict:
        self.wins = {}
        out = []
        for i, h in enumerate(self._other_windows(), 1):
            self.wins[i] = h
            x, y, cw, ch = w.rect(h)
            out.append({"n": i, "title": w.caption(h), "size": [cw, ch], "current": h == self.cur})
        res = {"windows": out}
        hidden = self._hidden_count()
        if hidden:
            res["other_windows"] = ("이 프로그램에는 사용자가 고르지 않은 창이 %d개 더 있습니다(다른 문서·대화방 등). 그 창이 필요하면 "
                                    "request_window로 사용자에게 고르게 하세요." % hidden)
        return res

    def t_use_window(self, n: int) -> dict:
        self.t_windows()
        h = self.wins.get(int(n))
        if not h:
            return _err("not_found", "그 번호의 창이 없습니다. win_windows로 다시 확인하세요.")
        self.cur = h
        self.shot, self.ctrls, self.last_point = None, {}, None
        self.uia.elems = {}  # 이전 창의 UIA 요소 번호는 버린다
        return {"window": w.caption(h)}

    # ------------------------------------------------------------ 화면
    def t_screenshot(self, region=None, max_side: int = 1000, keep_shot: bool = False, original: bool = False) -> dict:
        """keep_shot: 다른 곳에 붙일 그림을 찍을 때. AI가 좌표를 잡은 직전 그림(self.shot)을 덮지 않고,
        그 그림을 찍은 뒤 창 내용이 크게 바뀌었으면(스크롤 등) screen_changed로 거절한다. original: 줄이지 않은 원본 해상도."""
        W, H, img = w.capture(self.cur)
        ox = oy = 0
        cw, ch, part = W, H, img
        s = self.shot
        if keep_shot and s and s["hwnd"] == self.cur and s.get("sig"):
            _, _, now = w.crop(W, H, img, s["ox"], s["oy"], s["src_w"], s["src_h"])
            if (W, H) != s.get("cap", (W, H)) or _sig_changed(s["sig"], _signature(s["src_w"], s["src_h"], now)):
                return _err("screen_changed", "AI가 보고 좌표를 잡은 뒤 창 내용이 바뀌었습니다(스크롤·창 크기 변경 등). "
                            "win_screenshot으로 다시 찍고 그 그림의 좌표로 다시 하세요.")
        if region:
            rx, ry, rw, rh = [float(v) for v in region]
            if not s or s["hwnd"] != self.cur:
                return _err("need_screenshot", "region은 직전 win_screenshot 그림의 좌표입니다. 먼저 전체 그림을 찍으세요.")
            k = s["src_w"] / s["shown_w"]  # 직전 그림 → 창 픽셀
            ox, oy = int(s["ox"] + rx * k), int(s["oy"] + ry * k)
            cw, ch = max(1, int(rw * k)), max(1, int(rh * k))
            cw, ch, part = w.crop(W, H, img, ox, oy, cw, ch)
            if cw <= 0 or ch <= 0:
                return _err("bad_args", "region이 창 밖입니다.")
        if original:
            max_side = min(max(cw, ch), 4000)
        else:
            max_side = max(200, min(int(max_side or 1000), 1600))
        png = w.png_bytes(cw, ch, part, max_side)
        scale = min(1.0, max_side / max(cw, ch))
        shown_w, shown_h = max(1, round(cw * scale)), max(1, round(ch * scale))
        if not keep_shot:
            self.shot = {"hwnd": self.cur, "src_w": cw, "src_h": ch, "shown_w": shown_w, "shown_h": shown_h, "ox": ox, "oy": oy,
                         "win": tuple(w.rect(self.cur)), "cap": (W, H), "sig": _signature(cw, ch, part)}
        return {"png_base64": base64.b64encode(png).decode("ascii"), "w": shown_w, "h": shown_h, "bytes": len(png),
                "title": w.caption(self.cur)}

    # ------------------------------------------------------------ 컨트롤
    def t_controls(self) -> dict:
        self.ctrls = {}
        out = []
        wx, wy, _, _ = w.rect(self.cur)
        n = 0
        for h in w.children(self.cur):
            if not w.IsWindowVisible(h):
                continue
            sx, sy, cw, ch = w.rect(h)
            x, y = sx - wx, sy - wy  # 창 그림(win_screenshot 원본) 기준 좌표. 제목 표시줄·테두리 포함
            if cw < 4 or ch < 4:
                continue
            cls = w.class_name(h)
            kind = _kind(cls, h)
            if kind == "custom" and w.children(h):
                continue  # 자체 그림 컨테이너(안에 또 창이 있음)는 소음
            if kind in ("custom", "other") and not w.caption(h):
                kind = "custom"
            n += 1
            if n > MAX_CONTROLS:
                break
            self.ctrls[n] = h
            text = ""
            if kind in ("edit", "combo", "button", "checkbox", "radio", "label", "tab") and not w.is_password(h):
                try:
                    text = w.get_text(h, 500)
                except w.TargetHung:
                    text = w.caption(h)
            elif kind == "custom":
                text = w.caption(h)
            item = {"n": n, "kind": kind, "pos": [x, y, cw, ch]}
            if not w.IsWindowEnabled(h):
                item["enabled"] = False
            if kind in ("custom", "other"):
                item["class"] = cls  # 종류를 모를 때만 클래스 이름이 도움이 된다
            if w.is_password(h):
                item["secret"] = True
            elif text:
                item["text"] = text[:120]
            out.append(item)
        return {"controls": out, "truncated": n > MAX_CONTROLS}

    def _ctl(self, n):
        h = self.ctrls.get(int(n)) if n is not None else None
        if not h or not w.IsWindow(h):
            raise _Bad(_err("not_found", "그 번호의 컨트롤이 없습니다. win_controls로 다시 확인하세요(창이 바뀌면 번호가 달라집니다)."))
        return h

    def t_read(self, control: int) -> dict:
        h = self._ctl(control)
        if w.is_password(h):
            return _err("secret", "비밀번호 칸은 읽지 않습니다.")
        cls = w.class_name(h)
        kind = _kind(cls, h)
        res: dict = {"kind": kind}
        if kind in ("checkbox", "radio"):
            res["checked"] = w.send(h, 0x00F0, 0, 0) == 1  # BM_GETCHECK
            res["text"] = w.caption(h)
        elif kind == "combo":
            res["text"] = w.get_text(h)
            res["selected"] = w.combo_index(h)
        else:
            text = w.get_text(h)
            res["text"] = text[:EDIT_MAX]
            if len(text) > EDIT_MAX:
                res["truncated"], res["total_chars"] = True, len(text)
        return res

    # ------------------------------------------------------------ 입력(창 메시지)
    def _point_target(self, sx: int, sy: int) -> tuple[int, int, int]:
        """화면 좌표 → (가장 깊은 자식 창, 그 창의 클라이언트 x, y)."""
        import ctypes
        import ctypes.wintypes as wt

        u = ctypes.windll.user32
        hwnd = self.cur
        for _ in range(12):
            pt = wt.POINT(sx, sy)
            u.ScreenToClient(hwnd, ctypes.byref(pt))
            c = u.ChildWindowFromPointEx(hwnd, pt, 0x0001 | 0x0004)  # 숨김·투명 창 건너뜀
            if not c or int(c) == hwnd:
                break
            hwnd = int(c)
        pt = wt.POINT(sx, sy)
        u.ScreenToClient(hwnd, ctypes.byref(pt))
        return hwnd, pt.x, pt.y

    def _resolve_point(self, control, x, y):
        """control 또는 직전 그림 좌표 → 화면 좌표."""
        if control is not None:
            h = self._ctl(control)
            sx, sy, cw, ch = w.rect(h)
            return sx + cw // 2, sy + ch // 2, None
        if x is None or y is None:
            raise _Bad(_err("bad_args", "control(번호) 또는 x, y(직전 그림 좌표)를 주세요."))
        s = self.shot
        if not s or s["hwnd"] != self.cur:
            raise _Bad(_err("need_screenshot", "좌표를 쓰려면 먼저 win_screenshot으로 그림을 찍으세요."))
        wx, wy, rw, rh = w.rect(self.cur)
        if (wx, wy, rw, rh) != tuple(s["win"]):
            raise _Bad(_err("window_moved", "창 위치·크기가 그림을 찍은 뒤 바뀌었습니다. win_screenshot을 다시 찍으세요."))
        if not (0 <= float(x) <= s["shown_w"] and 0 <= float(y) <= s["shown_h"]):
            raise _Bad(_err("bad_args", "좌표가 그림 밖입니다(그림 크기 %d x %d)." % (s["shown_w"], s["shown_h"])))
        k = s["src_w"] / s["shown_w"]
        px, py = s["ox"] + float(x) * k, s["oy"] + float(y) * k
        return int(wx + px), int(wy + py), None

    def t_click(self, label: str, control=None, x=None, y=None, double: bool = False, real: bool = False,
                approval=None) -> dict:
        label = (label or "").strip()
        if not label:
            return _err("bad_args", "label(무엇을 누르는지)을 적어 주세요.")
        sx, sy, _ = self._resolve_point(control, x, y)
        gate = self._session_gate(approval)
        if gate:
            return gate
        h, cx, cy = self._point_target(sx, sy)
        shown = _danger_label(label, _caption_of(h))  # AI가 적은 이름이 아니라 실제 컨트롤 글자도 본다
        if shown:
            action = "win_click:'%s' 클릭" % shown.replace(":", " ")
            need = self._need(approval, action, "'%s'은(는) 되돌릴 수 없는 동작일 수 있어 그때마다 승인이 필요합니다." % shown)
            if need:
                return need
        before = set(self._raw_windows())
        if real:
            self._real_click_at(sx, sy, double)  # 허용·휴지 확인은 안에서(사용자가 쉴 때까지 기다림)
        else:
            self._defer_if_user_active()
            w.post_click(h, cx, cy, double=bool(double))
        self.last_point = (sx, sy)
        time.sleep(0.4)
        res = {"clicked": label, "target_class": w.class_name(h)}
        if real:
            res["real"] = True
        new = [h2 for h2 in self._raw_windows() if h2 not in before]
        self._adopt(new)
        new = [h2 for h2 in new if self.permitted(h2)]
        if new:
            self.t_windows()
            res["new_windows"] = [{"n": n, "title": w.caption(h2)} for n, h2 in self.wins.items() if h2 in new]
            res["hint"] = "새 창이 열렸습니다. win_use_window로 바꿔서 조작하세요."
        return res

    def _typing_target(self, control) -> tuple[int, bool]:
        if control is not None:
            return self._ctl(control), True
        if self.last_point:
            h, _, _ = self._point_target(*self.last_point)
            return h, False
        return self.cur, False

    def t_type(self, text: str, control=None, replace: bool = False, real: bool = False, paste: bool = True,
               newline: str = "shift_enter", approval=None) -> dict:
        text = _lines(text if isinstance(text, str) else str(text))
        multi = "\n" in text
        if newline not in ("enter", "shift_enter"):
            return _err("bad_args", "newline은 shift_enter나 enter입니다.")
        h, explicit = self._typing_target(control)
        if w.is_password(h):
            return _err("secret", "비밀번호 칸에는 입력하지 않습니다. 사용자가 직접 입력해야 합니다.")
        std_edit = h != self.cur and _kind(w.class_name(h), h) == "edit"
        if multi and std_edit and not w.style(h) & ES_MULTILINE:
            return _err("bad_args", "한 줄짜리 입력칸이라 줄바꿈을 넣을 수 없습니다.")
        doc = multi and not std_edit and self._edit_kind(h) == "document"  # UI Automation으로 여러 줄 문서임이 확인됨
        if multi and not std_edit and not doc and not real:
            # 표준 입력칸도 문서 영역도 아닌 칸: 창 메시지 Enter는 무시되기 쉽다(실측: 원노트·가상 메모장). 글자를 넣기 전에 알린다
            if not self.allow_real:
                return _err("needs_foreground", "이 칸은 표준 입력칸이 아니어서 창 메시지로 보낸 줄바꿈(Enter)이 무시됩니다. 줄바꿈에는 실제 키보드 입력이 "
                                                "필요합니다.", setting="allow_real_input", retry_real=True)
            real = True
        if real:
            self._require_real()
        gate = self._session_gate(approval)
        if gate:
            return gate
        saved = None
        if real and paste and self.allow_paste and (multi or len(text) >= PASTE_MIN) and not self._paste_blocked_here():
            saved = w.clipboard_snapshot()  # 그림·파일 등이 있으면 None → 타자로
        if multi and saved is None and (real or not std_edit) and not doc:
            need = self._need_multiline(approval, h, text, newline if real else "enter")
            if need:
                return need
        if real:
            self._real_type(h, text, bool(replace), saved, newline)
        elif multi and std_edit:
            if replace:
                w.send(h, 0x00B1, 0, -1)
            w.replace_sel(h, text.replace("\n", "\r\n"))  # Enter 키를 누르지 않는다
        else:
            if replace:
                if text == "":
                    w.set_text(h, "")
                else:
                    w.send(h, 0x00B1, 0, -1)  # EM_SETSEL(0, -1): 전체 선택 후 첫 글자가 덮어씀
            for ch in text:
                if ch == "\n":
                    self._post_key(h, 0x0D, 13)
                    time.sleep(0.05)
                    continue
                for unit in _utf16(ch):
                    w.post(h, 0x0102, unit, 1)  # WM_CHAR
        time.sleep(0.3 + (0 if saved is not None else 0.01 * len(text)))
        res: dict = {"typed": len(text), "target_class": w.class_name(h)}
        if real:
            res["real"] = True
        if saved is not None:
            res["pasted"] = True
        if explicit or _kind(w.class_name(h), h) == "edit":
            got = self._edit_lines(h)
            if got is not None:
                res["value"] = got[:EDIT_MAX]
                res["verified"] = (got == text) if replace else (text in got)
                if not res["verified"]:
                    res["warning"] = "입력 뒤 읽은 값이 기대와 다릅니다. win_screenshot으로 확인하세요."
                    if saved is not None:
                        res["warning"] += " 붙여넣기를 받지 않는 칸일 수 있습니다. 칸의 내용을 확인한 뒤 paste=false로 다시 하세요."
        else:
            res["verified"] = None
            png = self._around_point()
            if png:
                res["png_base64"] = png
                res["hint"] = "입력칸을 읽을 수 없어 누른 자리 둘레의 그림을 붙입니다. 그림으로 들어간 글자를 확인하세요."
            else:
                res["hint"] = "입력칸을 읽을 수 없는 대상이라 확인하지 못했습니다. win_screenshot으로 확인하세요."
        return res

    def _need_multiline(self, approval, h: int, text: str, newline: str):
        """줄바꿈을 키로 눌러야 할 때: 글 전체를 보여 주고 한 번 승인받는다(글·칸·키가 바뀌면 다시)."""
        digest = hashlib.sha1(("%d|%s|%s" % (h, newline, text)).encode("utf-8")).hexdigest()[:8]
        lines = text.split("\n")
        action = "win_text#%s:여러 줄 글 입력(%d줄)" % (digest, len(lines))
        need = self._need(approval, action, "줄바꿈을 키로 눌러야 해서 승인이 필요합니다.")
        if need:
            key = "Shift+Enter" if newline == "shift_enter" else "Enter"
            need["error"]["detail"] = (["넣을 글:"] + ["  " + x for x in lines]
                                       + ["줄바꿈 %d번은 %s로 누릅니다. Enter가 '보내기'인 프로그램이면 줄마다 전송될 수 있습니다."
                                          % (len(lines) - 1, key)])
        return need

    def _post_key(self, h, vk: int, ch):
        scan = w.MapVirtualKeyW(vk, 0)
        w.post(h, 0x0100, vk, 1 | (scan << 16))
        if ch is not None:
            w.post(h, 0x0102, ch, 1 | (scan << 16))
        w.post(h, 0x0101, vk, 1 | (scan << 16) | (0xC0 << 24))

    def _around_point(self, width: int = 520, height: int = 180) -> str | None:
        """직전에 누른 자리 둘레만 잘라낸 그림(전체 화면을 다시 찍는 것보다 사용량이 훨씬 적다)."""
        if not self.last_point:
            return None
        try:
            W, H, img = w.capture(self.cur)
            wx, wy, _, _ = w.rect(self.cur)
            x = max(0, min(self.last_point[0] - wx - width // 2, W - width))
            y = max(0, min(self.last_point[1] - wy - height // 2, H - height))
            cw, ch, part = w.crop(W, H, img, x, y, min(width, W), min(height, H))
            if cw <= 0 or ch <= 0:
                return None
            return base64.b64encode(w.png_bytes(cw, ch, part, max(cw, ch))).decode("ascii")
        except (w.CaptureError, OSError):
            return None

    @staticmethod
    def _parse_key(key: str):
        """'ctrl+shift+left' → (조합 이름, [조합 가상 키], 기본 키 이름, 가상 키, 글자 코드). 모르는 키면 None."""
        parts = [x for x in (key or "").strip().lower().replace(" ", "").split("+") if x]
        mods = [m for m in ("ctrl", "shift", "alt") if m in parts or (m == "ctrl" and "control" in parts)]
        rest = [x for x in parts if x not in MOD_VK]
        if len(rest) != 1:
            return None
        b = rest[0]
        if b in KEYS:
            vk, ch = KEYS[b]
        elif len(b) == 1 and b.isalnum():
            vk, ch = ord(b.upper()), ord(b)
        elif b.startswith("f") and b[1:].isdigit() and 1 <= int(b[1:]) <= 12:
            vk, ch = 0x6F + int(b[1:]), None
        else:
            return None
        return "+".join(mods + [b]), [MOD_VK[m] for m in mods], b, vk, ch

    def t_key(self, key: str, control=None, real: bool = False, approval=None) -> dict:
        parsed = self._parse_key(key)
        if parsed is None:
            return _err("bad_args", "지원하지 않는 키입니다: %s (가능: %s, f1~f12, 글자, ctrl/shift/alt+키)" % (key, ", ".join(sorted(KEYS))))
        combo, mods, k, vk, ch = parsed
        if mods:
            return self._key_combo(combo, mods, k, vk, control, real, approval)
        if k not in KEYS:  # 글자·기능 키 하나
            KEYS_EXTRA = (vk, ch)
        else:
            KEYS_EXTRA = None
        h, _ = self._typing_target(control)
        gate = self._session_gate(approval)
        if gate:
            return gate
        # 번호로 지정한 표준 입력칸의 Delete는 글자를 지울 뿐이다(목록·좌표·실제 키 입력은 그대로 승인)
        edit_delete = k == "delete" and control is not None and not real and _kind(w.class_name(h), h) == "edit"
        pressed = _danger_label("", _caption_of(h)) if k == "space" else ""  # 포커스된 단추를 Space로 누르는 경우
        if pressed:
            action = "win_key:SPACE '%s' 누르기" % pressed.replace(":", " ")
            need = self._need(approval, action, "Space 키가 '%s' 단추를 누릅니다. 되돌릴 수 없는 동작일 수 있어 승인이 필요합니다." % pressed)
            if need:
                return need
        if k in KEY_NEEDS_APPROVAL and not edit_delete:
            action = "win_key:%s 키 입력" % k.upper()
            need = self._need(approval, action, "%s 키는 전송·확정·삭제가 될 수 있어 그때마다 승인이 필요합니다." % k.upper())
            if need:
                return need
        vk, ch = KEYS_EXTRA or KEYS[k]
        if k == "enter" and not real and h != self.cur and h == self._main_edit() and self._edit_kind(h) == "other":
            # 표준 입력칸도 문서 영역도 아닌 편집 영역(원노트류): 창 메시지 Enter는 무시되고 성공처럼 보인다(재측정에서 확인) → 실제 입력으로
            if not self.allow_real:
                return _err("needs_foreground", "이 편집 영역은 창 메시지로 보낸 Enter를 무시합니다. 줄바꿈에는 실제 키보드 입력이 필요합니다.",
                            setting="allow_real_input", retry_real=True)
            real = True
        before = set(self._raw_windows())
        if real:
            self._real_key(h, vk)
        else:
            if k in ("enter", "space"):
                self._defer_if_user_active()
            self._post_key(h, vk, ch)
        time.sleep(0.5)
        res = {"key": k, "target_class": w.class_name(h)}
        if real:
            res["real"] = True
        self._adopt(set(self._raw_windows()) - before)
        if set(self._other_windows()) - before:
            res["hint"] = "새 창이 열렸을 수 있습니다. win_windows로 확인하세요."
        return res


    def _key_combo(self, combo: str, mods: list[int], k: str, vk: int, control, real: bool, approval) -> dict:
        h, _ = self._typing_target(control)
        if w.is_password(h):
            return _err("secret", "비밀번호 칸에는 키를 보내지 않습니다.")
        gate = self._session_gate(approval)
        if gate:
            return gate
        if combo in COMBO_NEEDS_APPROVAL or (k in KEY_NEEDS_APPROVAL and combo != "shift+enter"):
            need = self._need(approval, "win_key:%s 키 입력" % combo.upper(),
                              "%s 키는 닫기·저장·전송·삭제가 될 수 있어 그때마다 승인이 필요합니다." % combo.upper())
            if need:
                return need
        before = set(self._raw_windows())
        res: dict = {"key": combo, "target_class": w.class_name(h)}
        ctrl_letter = mods == [MOD_VK["ctrl"]] and len(k) == 1 and k.isalpha()
        if not real and combo == "ctrl+a" and h != self.cur and _kind(w.class_name(h), h) == "edit":
            w.send(h, 0x00B1, 0, -1)  # 표준 입력칸: EM_SETSEL로 전체 선택(확실함)
            res["method"] = "select_all"
        elif not real and ctrl_letter:
            # 창 메시지로는 Ctrl 상태를 전할 수 없다 → 키 + 제어 글자(Ctrl+A=1, Ctrl+Z=26 …)를 보낸다. 받는 프로그램도 있고 아닌 것도 있다
            self._post_key(h, vk, ord(k) - 96)
            res["note"] = "창 메시지로 보냈습니다(Ctrl 상태는 전해지지 않음). 반응이 없으면 real=true(실제 입력)로 다시 하세요."
        else:
            if not real and not self.allow_real:
                return _err("needs_foreground", "%s 조합키는 창 메시지로 보낼 수 없어 실제 키보드 입력이 필요합니다." % combo.upper(),
                            setting="allow_real_input", retry_real=True)
            with self._real_input():
                if h and w.IsWindow(h):
                    w.focus(h)
                w.chord(*mods, vk)
                w.hands_down()
                time.sleep(0.15)
            res["real"] = True
        time.sleep(0.3)
        self._adopt(set(self._raw_windows()) - before)
        if set(self._other_windows()) - before:
            res["hint"] = "새 창이 열렸을 수 있습니다. win_windows로 확인하세요."
        return res

    def t_paste_image(self, png_base64=None, mime="image/png", approval=None, **_ignored) -> dict:
        """그림을 클립보드에 넣고 실제 Ctrl+V 한 번. 클립보드가 비었거나 글자뿐일 때만 쓰고 끝나면 되돌린다(글자 붙여넣기 규칙과 같음)."""
        if not png_base64:
            return _err("bad_args", "그림(file 또는 window+region)을 주세요.")
        if not self.allow_paste:
            return _err("paste_off", "설정에서 클립보드 붙여넣기가 꺼져 있습니다.")
        if self._paste_blocked_here():
            return _err("paste_blocked", "명령 창·원격 창에는 붙여넣지 않습니다.")
        h, _ = self._typing_target(None)
        if w.is_password(h):
            return _err("secret", "비밀번호 칸입니다.")
        if not self.allow_real:
            return _err("needs_foreground", "그림 붙여넣기(Ctrl+V)는 실제 키보드 입력이 필요합니다.", setting="allow_real_input", retry_real=True)
        gate = self._session_gate(approval)
        if gate:
            return gate
        saved = w.clipboard_snapshot()
        if saved is None:
            return _err("clipboard_in_use", "클립보드에 그림·파일 등 사용자 것이 있어 쓰지 않았습니다. 사용자에게 알려 주세요.")
        data = base64.b64decode(png_base64)
        try:
            with self._real_input():
                if h and w.IsWindow(h):
                    w.focus(h)
                if not w.clipboard_put_image(data, str(mime)):
                    raise _Bad(_err("clipboard_busy", "클립보드를 쓸 수 없습니다(다른 프로그램이 사용 중이거나 그림 형식이 맞지 않음)."))
                w.chord(w.VK_CONTROL, ord("V"))
                w.hands_down()
                time.sleep(PASTE_WAIT)
        finally:
            w.clipboard_put(saved)  # 사용자 클립보드를 되돌린다
        return {"pasted": True, "real": True, "bytes": len(data),
                "hint": "붙은 그림은 win_screenshot으로 확인하세요(프로그램에 따라 그림을 받지 않을 수 있음)."}

    # ------------------------------------------------------------ 스크롤
    def t_scroll(self, direction: str = "down", element=None, control=None, pages: int = 1) -> dict:
        from .uia import UiaError

        if direction not in ("up", "down", "left", "right"):
            return _err("bad_args", "direction은 down, up, left, right 중 하나입니다.")
        pages = builtins.max(1, min(int(pages or 1), 10))
        vertical = direction in ("up", "down")
        res = None
        if control is None:
            try:
                res = self.uia.scroll(self.cur, element=element, direction=direction, pages=pages)
            except UiaError as e:
                return _err("uia", str(e))
        if res is None:  # 접근성 스크롤이 없으면 스크롤 막대 메시지
            h = self._ctl(control) if control is not None else self._scrollbar_window(vertical)
            if not h:
                return _err("not_scrollable", "스크롤할 수 있는 곳을 찾지 못했습니다. 이 창은 스크롤 막대 방식을 지원하지 않을 수 있습니다.")
            for _ in range(pages):
                w.send(h, 0x0115 if vertical else 0x0114, 2 if direction in ("up", "left") else 3, 0)  # WM_V/HSCROLL 한 쪽
            res = {"scrolled": direction, "by": "scrollbar"}
        time.sleep(0.3)
        self.shot, self.last_point = None, None  # 옛 그림 좌표로 누르지 않게
        res["hint"] = "화면이 바뀌었으니 필요하면 win_screenshot·win_controls·win_uia_tree로 다시 확인하세요."
        return res

    def _scrollbar_window(self, vertical: bool) -> int:
        """스크롤 막대가 있는 가장 큰 창(자식 포함)."""
        bit = 0x00200000 if vertical else 0x00100000  # WS_VSCROLL / WS_HSCROLL
        best, area = 0, 0
        for h in [self.cur, *w.children(self.cur)]:
            if w.IsWindowVisible(h) and w.style(h) & bit:
                _, _, cw, ch = w.rect(h)
                if cw * ch > area:
                    best, area = h, cw * ch
        return best

    # ------------------------------------------------------------ UI Automation
    def t_uia_tree(self, query=None, only_interactive: bool = False, limit: int = 150, include_offscreen: bool = False) -> dict:
        return self.uia.tree(self.cur, query=query, limit=max(10, min(int(limit or 150), 400)), only_interactive=bool(only_interactive),
                             include_offscreen=bool(include_offscreen))

    def t_uia_text(self, element=None, offset: int = 0, max: int = 6000) -> dict:  # noqa: A002
        from .uia import UiaError

        try:
            return self.uia.text(self.cur, element=element, offset=offset, max_chars=min(12000, builtins.max(500, int(max or 6000))))
        except UiaError as e:
            return _err("uia", str(e))

    def t_uia_read(self, element: int) -> dict:
        from .uia import UiaError

        try:
            return self.uia.read(element)
        except UiaError as e:
            return _err("uia", str(e))

    def t_uia_do(self, element: int, action: str, label: str, text=None, approval=None) -> dict:
        from .uia import UiaError

        label = (label or "").strip()
        if not label:
            return _err("bad_args", "label(무엇을 하는지)을 적어 주세요.")
        if action not in ("click", "toggle", "select", "set"):
            return _err("bad_args", "action은 click, toggle, select, set 중 하나입니다.")
        if action == "set" and text is None:
            return _err("bad_args", "set에는 text가 필요합니다.")
        if action == "set" and isinstance(text, str) and ("\n" in text or "\r" in text):
            return _err("bad_args", "줄바꿈은 넣을 수 없습니다.")
        try:
            elem = self.uia.get(element)
        except UiaError as e:
            return _err("not_found", str(e))
        gate = self._session_gate(approval)
        if gate:
            return gate
        try:
            real_name = str(getattr(elem, "CurrentName", "") or "")  # AI가 적은 이름이 아니라 요소의 실제 이름도 본다
        except Exception:  # noqa: BLE001
            real_name = ""
        shown = _danger_label(label, real_name)
        if shown:
            act = "win_uia_do:'%s' %s" % (shown.replace(":", " "), action)
            need = self._need(approval, act, "'%s'은(는) 되돌릴 수 없는 동작일 수 있어 그때마다 승인이 필요합니다." % shown)
            if need:
                return need
        before = set(self._raw_windows())
        if action in ("click", "select"):
            self._defer_if_user_active()
        try:
            res = self.uia.do(element, action, text)
        except UiaError as e:
            return _err("uia", str(e))
        time.sleep(0.3)
        res["label"] = label
        self._adopt(set(self._raw_windows()) - before)
        if set(self._other_windows()) - before:
            res["hint"] = "새 창이 열렸을 수 있습니다. win_windows로 확인하세요."
        return res


class _Bad(Exception):
    """내부용: 이미 만든 에러 응답을 들고 나온다."""

    def __init__(self, res):
        self.res = res


def _lines(text: str) -> str:
    """줄바꿈 표기를 \\n 하나로."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _utf16(ch: str):
    b = ch.encode("utf-16-le")
    return [int.from_bytes(b[i:i + 2], "little") for i in range(0, len(b), 2)]

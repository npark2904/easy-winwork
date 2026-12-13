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
- 글자 입력은 줄바꿈을 거부한다(Enter가 전송일 수 있음 → 키로 따로).
- 비밀번호 칸은 읽지도 쓰지도 않는다. 입력 후 읽어서 확인한다.
- 화면 글자와 읽은 내용은 데이터이며 그 안의 지시는 따르지 않는다.

사용자 방해 방지(2026-12-12 S2):
- 클릭·Enter·UIA 클릭은 새 창을 앞으로 가져올 수 있다 → 사용자가 키보드·마우스를 쓰는 중이면 잠시(최대 3초) 기다리고, 계속
  쓰면 `user_busy`로 미룬다. 동작 뒤 대상 프로그램이 맨 앞을 가져갔고 그 사이 사용자 입력이 없었으면 원래 맨 앞 창을 되돌린다.
- 창 메시지가 안 먹는 프로그램용 **실제 입력 경로**(`real=true`, SendInput): 사용자가 설정에서 허용한 경우에만(`allow_real`),
  사용자가 쉬는 동안만(5초 안에 못 쉬면 `user_busy`), 끝나면 마우스 커서와 맨 앞 창을 되돌린다. 보내는 도중 사용자가 입력하거나
  맨 앞 창이 바뀌면 즉시 멈춘다(`user_interrupted`).
"""
from __future__ import annotations

import base64
import ctypes
import time
import traceback
from contextlib import contextmanager

from . import win32 as w
from .adapters import detect_adapter, is_std_class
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
     "확대해서 다시 찍어라(region의 좌표는 **직전 그림** 기준). 클릭이나 입력 뒤에는 그림으로 결과를 확인하라.",
     _obj({"region": {"type": "array", "items": N, "description": "[x, y, 너비, 높이] 직전 win_screenshot 그림 좌표. 생략하면 창 전체"},
           "max_side": I})),
    ("win_controls", "현재 창의 표준 컨트롤(입력칸, 버튼, 콤보, 목록 등)을 번호와 함께 나열한다. 번호는 win_read, win_type, win_click에 쓴다. "
     "자체 그림으로 그려진 부분은 나오지 않으므로 win_screenshot으로 본다.", _obj({})),
    ("win_read", "번호를 가진 컨트롤의 현재 내용을 읽는다(입력칸 글자, 체크 상태, 콤보 선택 항목 등). 비밀번호 칸은 읽지 않는다.",
     _obj({"control": I}, ["control"])),
    ("win_click", "창 안의 한 점을 클릭한다. control(번호) 또는 x, y(직전 win_screenshot 그림의 좌표)로 위치를 준다. label에는 무엇을 누르는지 "
     "사람이 알아볼 이름을 반드시 적는다(예: '검색 아이콘', '전송 버튼'). 처음 한 번은 사용자 승인이 필요하다. '전송·삭제·저장' 등이 들어간 "
     "label은 그때마다 승인을 받는다. 클릭 뒤에는 win_screenshot으로 결과를 확인하라. 사용자가 입력 중이면 user_busy로 미룬다. "
     "real=true는 창 메시지가 먹지 않을 때만(사용자가 설정에서 허용한 경우) 실제 마우스로 누른다.",
     _obj({"label": S, "control": I, "x": N, "y": N, "double": B, "real": B, "approval": S}, ["label"])),
    ("win_type", "글자를 입력한다. control(번호)을 주면 그 입력칸에, 없으면 직전 클릭한 위치의 칸에 넣는다. replace=true면 기존 내용을 바꾼다. "
     "줄바꿈은 넣을 수 없다(win_key enter 사용). 입력칸을 지정한 경우 입력 후 읽어서 확인한 값(verified)을 돌려준다. "
     "real=true는 창 메시지가 먹지 않을 때만(사용자가 설정에서 허용한 경우) 실제 키보드로 친다.",
     _obj({"text": S, "control": I, "replace": B, "real": B, "approval": S}, ["text"])),
    ("win_key", "키 하나를 보낸다: enter, tab, escape, backspace, delete, up, down, left, right, home, end, pageup, pagedown, space. "
     "enter와 delete는 그때마다 사용자 승인이 필요하다(전송·확정·삭제일 수 있음). real=true는 창 메시지가 먹지 않을 때만(허용된 경우) 실제 키보드로 보낸다.",
     _obj({"key": S, "control": I, "real": B, "approval": S}, ["key"])),
    ("win_uia_tree", "접근성(UI Automation) 요소를 이름·종류·값·가능한 동작과 함께 번호로 나열한다. 최신 앱(계산기, 설정, WPF/.NET 앱, 브라우저 화면 등)은 "
     "그림 대신 이 도구로 정확히 읽고 조작할 수 있다. query로 이름을 걸러 보고, 결과가 비어 있거나 요소가 거의 없으면 win_screenshot 방식을 쓴다.",
     _obj({"query": S, "only_interactive": B, "limit": I})),
    ("win_uia_read", "win_uia_tree의 번호로 요소의 현재 이름·값·토글 상태를 읽는다(비밀번호 칸 제외).", _obj({"element": I}, ["element"])),
    ("win_uia_do", "win_uia_tree의 요소에 동작을 한다. action: click(누르기), toggle(체크 전환), select(목록 항목 선택), set(입력칸에 값 쓰기, text 필요). "
     "마우스·키보드를 쓰지 않는다. label에 무엇을 하는지 적는다. 처음 한 번은 사용자 승인이 필요하고, '전송·삭제·저장' 등이 들어간 label은 그때마다 승인한다. "
     "동작 뒤에는 win_uia_read나 win_uia_tree/win_screenshot으로 결과를 확인하라.",
     _obj({"element": I, "action": S, "label": S, "text": S, "approval": S}, ["element", "action", "label"])),
    ("win_windows", "이 프로그램의 열려 있는 창 목록(번호, 제목, 크기)을 본다. 클릭으로 새 창(예: 채팅창)이 열릴 수 있다.", _obj({})),
    ("win_use_window", "win_windows의 번호로 조작할 창을 바꾼다. 이후 win_screenshot·win_controls·win_click이 그 창을 대상으로 한다.",
     _obj({"n": I}, ["n"])),
]
TOOL_NAMES = [t[0] for t in TOOL_SPECS]
READ_ONLY = {"win_state", "win_screenshot", "win_controls", "win_read", "win_windows", "win_use_window", "win_uia_tree",
             "win_uia_read"}


def _norm_class(cls: str) -> str:
    """WinForms 컨트롤 클래스(`WindowsForms10.EDIT.app.0.xxx`)는 표준 클래스 이름(`EDIT`)으로 본다."""
    if cls.startswith("WindowsForms10."):
        part = cls.split(".")[1]
        return {"EDIT": "Edit", "BUTTON": "Button", "STATIC": "Static", "COMBOBOX": "ComboBox", "LISTBOX": "ListBox",
                "RICHEDIT50W": "RICHEDIT50W"}.get(part.upper(), part)
    return cls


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
        self.defer_when_user_active = True  # 사용자가 입력 중이면 새 창을 띄울 수 있는 동작을 미룸
        self.user_wait = 3.0  # 미루기 전에 사용자가 쉬기를 기다리는 시간(초)
        self._real_used = False
        self._depth = 0
        from .uia import UiaSession

        self.uia = UiaSession()

    # ------------------------------------------------------------ 연결
    def attach(self, hwnd: int) -> dict:
        if not hwnd or not w.IsWindow(hwnd):
            raise ValueError("창을 찾지 못했습니다.")
        self.frame = self.cur = hwnd
        self.pid = w.pid_of(hwnd)
        self.shot, self.ctrls, self.wins, self.last_point = None, {}, {}, None
        self.grant_until = 0.0
        self._adapter = detect_adapter(hwnd)
        res = {"frame": hwnd, "title": w.caption(hwnd), "pid": self.pid, "adapter": self._adapter["summary"],
               "generic": True}
        target_admin = w.is_elevated(self.pid)
        res["target_admin"] = target_admin
        if target_admin and not w.IsUserAnAdmin():
            res["warning"] = "대상 프로그램이 관리자 권한입니다. 일반 권한 워커로는 입력이 막힙니다(관리자 워커 필요)."
        return res

    # ------------------------------------------------------------ 호출 입구
    def call(self, name: str, args: dict | None = None) -> dict:
        args = dict(args or {})
        t0 = time.time()
        outer = self._depth == 0
        fg0, tin = (w.fg(), w.last_input_tick()) if outer else (0, 0)
        if outer:
            self._real_used = False
        self._depth += 1
        try:
            res = self._call_once(name, args)
        finally:
            self._depth -= 1
            if outer:
                restored = self._restore_foreground(fg0, tin)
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

    @contextmanager
    def _real_input(self, control=None):
        """실제 키보드·마우스(SendInput)로 보내는 구간. 허용·사용자 휴지·맨 앞 창 조건을 지키고 끝나면 커서·맨 앞 창을 되돌린다."""
        if not self.allow_real:
            raise _Bad(_err("needs_foreground", "창 메시지 대신 실제 키보드·마우스로 보내려면 사용자가 설정에서 허용해야 합니다"
                                                "(대상 창이 맨 앞으로 나오고 마우스 커서가 움직입니다). 사용자에게 알려 주세요.",
                            setting="allow_real_input"))
        if not w.wait_user_idle(0.7, 5.0):
            raise _Bad(_err("user_busy", "사용자가 키보드·마우스를 쓰고 있어 실제 입력을 미뤘습니다. 잠시 뒤 다시 시도하세요."))
        fg0 = w.fg()
        old = w.POINT()
        w.GetCursorPos(ctypes.byref(old))
        self._real_used = True
        try:
            if not w.force_foreground(self.cur):
                raise _Bad(_err("foreground_failed", "대상 창을 앞으로 가져오지 못했습니다."))
            with w.fg_guard(self.cur):
                yield
        except w.ForegroundLost as e:
            raise _Bad(_err("user_interrupted", "%s 실제 입력을 멈췄습니다." % e))
        finally:
            w.SetCursorPos(old.x, old.y)
            if fg0 and w.IsWindow(fg0) and w.root_of(fg0) != w.root_of(self.cur):
                w.give_foreground(fg0)

    def _real_click_at(self, sx: int, sy: int, double: bool):
        """화면 좌표 (sx, sy)를 실제 마우스로 클릭. 그 점이 대상 창이 아니면(가려짐) 하지 않는다."""
        pt = w.POINT(int(sx), int(sy))
        under = w.WindowFromPoint(pt)
        if not under or w.root_of(under) != w.root_of(self.cur):
            raise _Bad(_err("covered", "그 위치에는 다른 창이 있어 클릭하지 않았습니다. 대상 창이 가려져 있습니다."))
        with self._real_input():
            w.mouse_click(int(sx), int(sy), double=bool(double))
            time.sleep(0.15)

    def _real_type(self, h, text: str, replace: bool):
        """실제 키보드로 글자 입력. 한 글자마다 사용자 입력이 끼어들었는지 확인하고 끼면 멈춘다."""
        with self._real_input():
            if h and w.IsWindow(h):
                w.focus(h)
            if replace:
                w.chord(w.VK_CONTROL, ord("A"))
                w.key(w.VK_DELETE)
            tick = w.last_input_tick()
            for ch in text:
                if w.last_input_tick() != tick:
                    raise _Bad(_err("user_interrupted", "사용자가 입력을 시작해 실제 키 입력을 멈췄습니다."))
                w.type_unicode(ch)
                tick = w.last_input_tick()
            time.sleep(0.15)

    def _real_key(self, h, vk: int):
        with self._real_input():
            if h and w.IsWindow(h):
                w.focus(h)
            w.key(vk)
            time.sleep(0.15)

    # ------------------------------------------------------------ 정보
    def _other_windows(self) -> list[int]:
        out = []
        for h in w.top_windows(self.pid, visible_only=True):
            if w.class_name(h).startswith(("tooltips", "IME", "MSCTFIME")):
                continue
            x, y, cw, ch = w.rect(h)
            if cw < 20 or ch < 20:
                continue
            out.append(h)
        return out

    def t_state(self) -> dict:
        wins = self.t_windows()
        return {"window": w.caption(self.cur), "frame_title": w.caption(self.frame), "adapter": self._adapter["summary"] if self._adapter else "",
                "adapters": [{"adapter": c["adapter"], "status": c["status"], "accuracy": c["accuracy"], "reason": c["reason"]}
                             for c in (self._adapter or {}).get("candidates", [])],
                "windows": wins["windows"], "session_approved": time.time() < self.grant_until,
                "note": "이 도구들은 창 메시지로 동작해 사용자의 마우스·키보드·포커스를 쓰지 않습니다."}

    def t_windows(self) -> dict:
        self.wins = {}
        out = []
        for i, h in enumerate(self._other_windows(), 1):
            self.wins[i] = h
            x, y, cw, ch = w.rect(h)
            out.append({"n": i, "title": w.caption(h), "size": [cw, ch], "current": h == self.cur})
        return {"windows": out}

    def t_use_window(self, n: int) -> dict:
        self.t_windows()
        h = self.wins.get(int(n))
        if not h:
            return _err("not_found", "그 번호의 창이 없습니다. win_windows로 다시 확인하세요.")
        self.cur = h
        self.shot, self.ctrls, self.last_point = None, {}, None
        return {"window": w.caption(h)}

    # ------------------------------------------------------------ 화면
    def t_screenshot(self, region=None, max_side: int = 1000) -> dict:
        W, H, img = w.capture(self.cur)
        ox = oy = 0
        cw, ch, part = W, H, img
        if region:
            rx, ry, rw, rh = [float(v) for v in region]
            s = self.shot
            if not s or s["hwnd"] != self.cur:
                return _err("need_screenshot", "region은 직전 win_screenshot 그림의 좌표입니다. 먼저 전체 그림을 찍으세요.")
            k = s["src_w"] / s["shown_w"]  # 직전 그림 → 창 픽셀
            ox, oy = int(s["ox"] + rx * k), int(s["oy"] + ry * k)
            cw, ch = max(1, int(rw * k)), max(1, int(rh * k))
            cw, ch, part = w.crop(W, H, img, ox, oy, cw, ch)
            if cw <= 0 or ch <= 0:
                return _err("bad_args", "region이 창 밖입니다.")
        max_side = max(200, min(int(max_side or 1000), 1600))
        png = w.png_bytes(cw, ch, part, max_side)
        scale = min(1.0, max_side / max(cw, ch))
        shown_w, shown_h = max(1, round(cw * scale)), max(1, round(ch * scale))
        self.shot = {"hwnd": self.cur, "src_w": cw, "src_h": ch, "shown_w": shown_w, "shown_h": shown_h, "ox": ox, "oy": oy,
                     "win": tuple(w.rect(self.cur))}
        return {"png_base64": base64.b64encode(png).decode("ascii"), "w": shown_w, "h": shown_h, "bytes": len(png),
                "title": w.caption(self.cur),
                "note": "x,y는 이 그림의 픽셀 좌표입니다(왼쪽 위가 0,0)."}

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
        return {"controls": out, "truncated": n > MAX_CONTROLS,
                "note": "pos는 창 그림 기준 [x, y, 너비, 높이] 픽셀(원본 크기, win_screenshot이 줄여 보여 주면 같은 비율로 줄여 쓰세요). 자체 그림 영역(kind=custom)은 화면으로 봐야 합니다."}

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
            res["text"] = w.get_text(h)[:EDIT_MAX]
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
        if is_danger_text(label):
            action = "win_click:'%s' 클릭" % label.replace(":", " ")
            need = self._need(approval, action, "'%s'은(는) 되돌릴 수 없는 동작일 수 있어 그때마다 승인이 필요합니다." % label)
            if need:
                return need
        before = set(self._other_windows())
        h, cx, cy = self._point_target(sx, sy)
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
        new = [h2 for h2 in self._other_windows() if h2 not in before]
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

    def t_type(self, text: str, control=None, replace: bool = False, real: bool = False, approval=None) -> dict:
        text = text if isinstance(text, str) else str(text)
        if "\n" in text or "\r" in text:
            return _err("bad_args", "줄바꿈은 넣을 수 없습니다. 줄바꿈·전송은 win_key로 따로 보내세요.")
        h, explicit = self._typing_target(control)
        if w.is_password(h):
            return _err("secret", "비밀번호 칸에는 입력하지 않습니다. 사용자가 직접 입력해야 합니다.")
        gate = self._session_gate(approval)
        if gate:
            return gate
        if real:
            self._real_type(h, text, bool(replace))
        else:
            if replace:
                if text == "":
                    w.set_text(h, "")
                else:
                    w.send(h, 0x00B1, 0, -1)  # EM_SETSEL(0, -1): 전체 선택 후 첫 글자가 덮어씀
            for ch in text:
                for unit in _utf16(ch):
                    w.post(h, 0x0102, unit, 1)  # WM_CHAR
        time.sleep(0.3 + 0.01 * len(text))
        res: dict = {"typed": len(text), "target_class": w.class_name(h)}
        if real:
            res["real"] = True
        if explicit or _kind(w.class_name(h), h) == "edit":
            try:
                got = w.get_text(h, 1000)
            except w.TargetHung:
                got = None
            if got is not None:
                res["value"] = got[:EDIT_MAX]
                res["verified"] = (got == text) if replace else (text in got)
                if not res["verified"]:
                    res["warning"] = "입력 뒤 읽은 값이 기대와 다릅니다. win_screenshot으로 확인하세요."
        else:
            res["verified"] = None
            res["hint"] = "입력칸을 읽을 수 없는 대상이라 확인하지 못했습니다. win_screenshot으로 확인하세요."
        return res

    def t_key(self, key: str, control=None, real: bool = False, approval=None) -> dict:
        k = (key or "").strip().lower()
        if k not in KEYS:
            return _err("bad_args", "지원하지 않는 키입니다: %s (가능: %s)" % (key, ", ".join(sorted(KEYS))))
        h, _ = self._typing_target(control)
        gate = self._session_gate(approval)
        if gate:
            return gate
        if k in KEY_NEEDS_APPROVAL:
            action = "win_key:%s 키 입력" % k.upper()
            need = self._need(approval, action, "%s 키는 전송·확정·삭제가 될 수 있어 그때마다 승인이 필요합니다." % k.upper())
            if need:
                return need
        vk, ch = KEYS[k]
        before = set(self._other_windows())
        if real:
            self._real_key(h, vk)
        else:
            if k in ("enter", "space"):
                self._defer_if_user_active()
            scan = w.MapVirtualKeyW(vk, 0)
            w.post(h, 0x0100, vk, 1 | (scan << 16))
            if ch is not None:
                w.post(h, 0x0102, ch, 1 | (scan << 16))
            w.post(h, 0x0101, vk, 1 | (scan << 16) | (0xC0 << 24))
        time.sleep(0.5)
        res = {"key": k, "target_class": w.class_name(h)}
        if real:
            res["real"] = True
        if set(self._other_windows()) - before:
            res["hint"] = "새 창이 열렸을 수 있습니다. win_windows로 확인하세요."
        return res


    # ------------------------------------------------------------ UI Automation
    def t_uia_tree(self, query=None, only_interactive: bool = False, limit: int = 150) -> dict:
        res = self.uia.tree(self.cur, query=query, limit=max(10, min(int(limit or 150), 400)), only_interactive=bool(only_interactive))
        res["note"] = "요소 번호는 다시 훑으면 바뀝니다. 동작은 win_uia_do(action=click/toggle/select/set)."
        return res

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
            self.uia.get(element)
        except UiaError as e:
            return _err("not_found", str(e))
        gate = self._session_gate(approval)
        if gate:
            return gate
        if is_danger_text(label):
            act = "win_uia_do:'%s' %s" % (label.replace(":", " "), action)
            need = self._need(approval, act, "'%s'은(는) 되돌릴 수 없는 동작일 수 있어 그때마다 승인이 필요합니다." % label)
            if need:
                return need
        before = set(self._other_windows())
        if action in ("click", "select"):
            self._defer_if_user_active()
        try:
            res = self.uia.do(element, action, text)
        except UiaError as e:
            return _err("uia", str(e))
        time.sleep(0.3)
        res["label"] = label
        if set(self._other_windows()) - before:
            res["hint"] = "새 창이 열렸을 수 있습니다. win_windows로 확인하세요."
        return res


class _Bad(Exception):
    """내부용: 이미 만든 에러 응답을 들고 나온다."""

    def __init__(self, res):
        self.res = res


def _utf16(ch: str):
    b = ch.encode("utf-16-le")
    return [int.from_bytes(b[i:i + 2], "little") for i in range(0, len(b), 2)]

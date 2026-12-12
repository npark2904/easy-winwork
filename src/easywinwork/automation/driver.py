"""대상 프로그램 연결과 컨트롤 찾기(화면 지도 → 창 핸들), 탭·대화상자·툴바·메뉴 조작.

의미 단위 도구(tools.py)가 이 모듈을 쓴다. AI에 직접 노출하지 않는다.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass

from . import inputs
from . import win32 as w
from .screenmap import AppMap, Field, Locate, Screen, WindowMatch, is_danger_text, norm

SHIFTS = (0, -5000, -10000)  # SSTab 비활성 탭 이동량(바깥, 안쪽)
POS_TOL = 4


def button_label(text: str) -> str:
    """'예(&Y)' → '예', '&OK' → 'OK'."""
    t = re.sub(r"\s*\(&?[A-Za-z0-9]\)$", "", text or "")
    return t.replace("&", "").strip()


class DriverError(RuntimeError):
    code = "error"

    def __init__(self, message, code=None, **extra):
        super().__init__(message)
        if code:
            self.code = code
        self.extra = extra


def matches(h, m: WindowMatch | None) -> bool:
    if m is None:
        return True
    if m.cls and w.class_name(h) != m.cls:
        return False
    t = w.caption(h)
    if m.text is not None and t != m.text:
        return False
    if m.title is not None and t != m.title:
        return False
    if m.title_contains and m.title_contains not in t:
        return False
    return True


@dataclass
class Ctl:
    hwnd: int
    cls: str
    cid: int
    x: int
    y: int
    w: int
    h: int


class FormIndex:
    """폼 아래 모든 자식 창의 (클래스, ID, 폼 기준 위치) 목록. 탭 전환 후에는 새로 만든다."""

    def __init__(self, form: int):
        self.form = form
        self.ctls: list[Ctl] = []
        for h in w.children(form):
            x, y, cw, ch = w.rect_in(h, form)
            self.ctls.append(Ctl(h, w.class_name(h), w.GetDlgCtrlID(h), x, y, cw, ch))

    def find(self, loc: Locate) -> int:
        cands = [c for c in self.ctls if (loc.cls is None or c.cls == loc.cls)]
        if loc.id:
            hits = [c for c in cands if c.cid == loc.id]
            return hits[0].hwnd if hits else 0
        if loc.nth is not None:  # 사용자가 지정한 임시 칸: 같은 클래스 중 n번째
            return cands[loc.nth].hwnd if 0 <= loc.nth < len(cands) else 0
        if loc.text is not None:
            cands = [c for c in cands if w.caption(c.hwnd) == loc.text]
        if loc.w is not None:
            cands = [c for c in cands if abs(c.w - loc.w) <= 2 and abs(c.h - (loc.h or c.h)) <= 2]
        if loc.x is None:
            return cands[0].hwnd if cands else 0
        best, bd = 0, 10 ** 9
        for c in cands:
            for s in SHIFTS:
                d = abs(c.x - (loc.x + s)) + abs(c.y - loc.y)
                if abs(c.x - (loc.x + s)) <= POS_TOL and abs(c.y - loc.y) <= POS_TOL and d < bd:
                    best, bd = c.hwnd, d
        return best


# ---------------------------------------------------------------- 지도에 없는 대화상자 훑기
_DATE_CLS = ("DTPicker20WndClass", "SysDateTimePick32")
_CONTAINER_FIELD = ("combo", "date", "grid")


def control_kind(h: int) -> str | None:
    """창 클래스·스타일로 컨트롤 종류 추정: text|combo|date|check|radio|afxcheck|button|static|grid|None."""
    cls = w.class_name(h)
    up = cls.upper()
    if cls == "Static":
        return "static"
    if cls in _DATE_CLS:
        return "date"
    if "COMBOBOX" in up:
        return "combo"
    if "TEXTBOX" in up or up == "EDIT" or up.startswith("RICHEDIT") or ".EDIT." in up:
        return "text"
    if cls == "ThunderRT6CheckBox":
        return "check"
    if cls == "ThunderRT6OptionButton":
        return "radio"
    if cls == "ThunderRT6CommandButton":
        return "button"
    if cls == "Button" or ".BUTTON." in up:
        t = w.style(h) & 0xF
        if t in (2, 3, 5, 6):
            return "check"
        if t in (4, 9):
            return "radio"
        if t in (0, 1, 0xB):
            return "button"
        return None  # 그룹 상자 등
    if cls == "AfxWnd40" and w.caption(h):
        _, _, _, ch = w.rect(h)
        return "afxcheck" if ch <= 30 else None
    if cls.startswith("SPR32") or "FLEXGRID" in up:
        return "grid"
    return None


@dataclass
class DlgField:
    no: int
    hwnd: int
    kind: str  # text|combo|date|check|radio|afxcheck|grid
    label: str
    x: int
    y: int
    w: int
    h: int

    @property
    def password(self) -> bool:
        return self.kind == "text" and w.is_password(self.hwnd)

    def describe(self, ctx: inputs.Ctx) -> dict:
        d: dict = {"no": self.no, "kind": "check" if self.kind == "afxcheck" else self.kind}
        if self.label:
            d["label"] = self.label
        if not w.IsWindowEnabled(self.hwnd):
            d["disabled"] = True
        if self.password:
            d["password"] = True  # 비밀번호 칸은 읽지도 넣지도 않는다
            return d
        try:
            d["value"] = self.read(ctx)
        except (w.CaptureError, inputs.InputError):
            d["value"] = None
        if self.kind == "combo":
            d["options"] = [x for x in w.combo_items(self.hwnd)][:30]
        return d

    def read(self, ctx: inputs.Ctx):
        k = self.kind
        if self.password:
            raise inputs.InputError("비밀번호 칸은 읽지 않습니다.")
        if k == "text":
            v = inputs.read_text(self.hwnd)
            return v if len(v) <= 300 else v[:300] + "…"
        if k == "combo":
            return inputs.read_combo(self.hwnd)
        if k == "date":
            return inputs.read_date(self.hwnd)
        if k in ("check", "radio"):
            return w.send(self.hwnd, w.BM_GETCHECK) == 1
        if k == "afxcheck":
            return inputs.check_state(self.hwnd, ctx)
        return None


@dataclass
class DlgButton:
    hwnd: int
    label: str


@dataclass
class DlgScan:
    statics: list[str]
    fields: list[DlgField]
    buttons: list[DlgButton]


def _row_sorted(items, key_rect):
    """위→아래, 같은 줄(세로 중심 차 8px 이내)은 왼쪽→오른쪽."""
    items = sorted(items, key=lambda it: (key_rect(it)[1] + key_rect(it)[3] / 2, key_rect(it)[0]))
    rows, row_cy = [], None
    for it in items:
        _, y, _, ch = key_rect(it)
        cy = y + ch / 2
        if row_cy is None or cy - row_cy > 8:
            rows.append([])
            row_cy = cy
        rows[-1].append(it)
    return [it for r in rows for it in sorted(r, key=lambda it: key_rect(it)[0])]


def pair_labels(fields: list[tuple[int, int, int, int]], statics: list[tuple[str, int, int, int, int]]) -> list[str]:
    """칸 사각형마다 이름표(Static) 찾기: 같은 줄 왼쪽에서 가장 가까운 것, 없으면 바로 위."""
    out = []
    for fx, fy, fw, fh in fields:
        fcy = fy + fh / 2
        best, bd = "", 10 ** 9
        for t, sx, sy, sw, sh in statics:
            if not t.strip():
                continue
            scy = sy + sh / 2
            gap = fx - (sx + sw)
            if -4 <= gap <= 160 and abs(scy - fcy) <= max(fh, sh) / 2 + 2 and gap < bd:
                best, bd = t, gap
        if not best:
            for t, sx, sy, sw, sh in statics:
                gap = fy - (sy + sh)
                if t.strip() and 0 <= gap <= 20 and sx < fx + fw and sx + sw > fx and gap < bd:
                    best, bd = t, gap
        out.append(button_label(best.strip().rstrip(":：").strip()))
    return out


def scan_dialog(h: int) -> DlgScan:
    """대화상자의 보이는 컨트롤을 종류별로 모은다. 칸 번호는 화면 위치 순서(위→아래, 왼→오)."""
    statics, raw_fields, buttons = [], [], []
    for c in w.children(h):
        if not w.IsWindowVisible(c):
            continue
        k = control_kind(c)
        if k is None:
            continue
        parent = w.hv(w.GetParent(c))
        if parent != h and control_kind(parent) in _CONTAINER_FIELD:
            continue  # 콤보 안의 Edit 등
        x, y, cw, ch = w.rect_in(c, h)
        if k == "static":
            t = w.caption(c)
            if t:
                statics.append((t, x, y, cw, ch))
        elif k == "button":
            t = button_label(w.caption(c))
            if t:
                buttons.append((DlgButton(c, t), (x, y, cw, ch)))
        else:
            raw_fields.append((c, k, (x, y, cw, ch)))
    raw_fields = _row_sorted(raw_fields, lambda it: it[2])
    pairable = [i for i, (_, k, _) in enumerate(raw_fields) if k in ("text", "combo", "date")]
    labels = pair_labels([raw_fields[i][2] for i in pairable], statics)
    label_of = dict(zip(pairable, labels))
    fields = []
    for i, (c, k, r) in enumerate(raw_fields):
        lab = label_of.get(i, "") if k in ("text", "combo", "date") else button_label(w.caption(c))
        fields.append(DlgField(i + 1, c, k, lab, *r))
    ordered_statics = [s[0] for s in _row_sorted(statics, lambda s: s[1:])]
    return DlgScan(ordered_statics, fields, [b for b, _ in _row_sorted(buttons, lambda b: b[1])])


class Session:
    """대상 프로그램 하나에 연결된 상태."""

    def __init__(self, appmap: AppMap, timeout_ms=2000):
        self.map = appmap
        self.frame = 0
        self.pid = 0
        self.timeout_ms = timeout_ms
        self._index: FormIndex | None = None
        self.fg = inputs.ForegroundPolicy()  # 실제 키 입력(맨 앞으로 가져오기) 허용 여부
        self.bound = 0  # 작업 중인 업무 화면(MDI 자식 창). 다른 화면이 활성이 되면 입력을 멈춘다.
        self.bound_title = ""

    # ------------------------------------------------------------ 연결
    def attach(self, hwnd: int | None = None, title_contains: str | None = None) -> int:
        if hwnd:
            self.frame = hwnd
        else:
            hits = [h for h in w.top_windows() if matches(h, self.map.match)
                    and (not title_contains or title_contains in w.caption(h))]
            if not hits:
                raise DriverError("대상 프로그램 창을 찾지 못했습니다(%s)." % (title_contains or self.map.title),
                                  "not_attached")
            self.frame = hits[0]
        self.pid = w.pid_of(self.frame)
        self._index = None
        self.bind(0)
        # 이전 워커가 투명 복원 중에 끝나 버린 경우: 메인 창과 그 팝업을 보이게 되돌린다
        for h in [self.frame] + [x for x in w.top_windows(self.pid, visible_only=False) if w.owned_by(x, self.frame)]:
            if w.is_ghost(h):
                w.unghost(h)
        return self.frame

    def ensure(self):
        if not self.frame or not w.IsWindow(self.frame):
            raise DriverError("대상 프로그램 창이 없습니다. 프로그램을 실행하고 다시 연결하세요.", "not_attached")

    # ------------------------------------------------------------ 화면(폼)
    def mdi_client(self) -> int:
        for h in w.direct_children(self.frame):
            if w.class_name(h) == "MDIClient":
                return h
        return 0

    def active_form(self) -> int:
        self.ensure()
        mc = self.mdi_client()
        if mc:
            h = w.send(mc, w.WM_MDIGETACTIVE, 0, 0, self.timeout_ms)
            if h and w.IsWindow(h):
                return h
        return 0

    def forms(self) -> list[int]:
        mc = self.mdi_client()
        return [h for h in w.direct_children(mc)] if mc else []

    # ------------------------------------------------------------ 작업 화면 고정
    def bind(self, f: int):
        """작업 화면을 f로 정한다(0이면 해제: 다음 도구 호출 때 그때 활성인 화면으로 정함)."""
        self.bound = f or 0
        self.bound_title = w.caption(f) if f else ""
        self._index = None

    def check_bound(self) -> int:
        """지금 활성 화면이 작업 화면과 같은지 확인하고 활성 화면을 돌려준다.

        사용자가 대상 프로그램 안에서 다른 화면을 눌렀거나, 같은 화면을 두 개 열어 둔 경우 엉뚱한 화면에
        입력하지 않도록 멈춘다(screen_changed). 도구 호출 도중 프로그램이 스스로 화면을 바꾼 경우는
        Toolbox가 호출 끝에 작업 화면을 옮겨 준다.
        """
        f = self.active_form()
        b = self.bound
        if b and f != b:
            now = w.caption(f) if f else ""
            back = self.bound_title
            alive = bool(w.IsWindow(b))
            hint = []
            if alive and self.map.screen_by_title(back):
                hint.append("원래 화면으로 돌아가려면 open_screen('%s')" % back)
            if now and self.map.screen_by_title(now):
                hint.append("지금 화면에서 하려면 open_screen('%s')" % now)
            msg = ("작업하던 화면 '%s' 대신 '%s' 화면이 활성입니다." % (back, now or "없음")) if alive else \
                ("작업하던 화면 '%s'이 닫혔습니다. 지금 활성 화면: %s." % (back, now or "없음"))
            raise DriverError(msg + " 사용자가 바꿨을 수 있으니 확인한 뒤 계속하세요. " + ", ".join(hint),
                              "screen_changed", working=back, working_open=alive, active=now)
        if f and not b:
            self.bind(f)
        return f

    def current(self) -> tuple[int, Screen]:
        f = self.check_bound()
        if not f:
            raise DriverError("열려 있는 업무 화면이 없습니다. open_screen으로 화면을 여세요.", "no_screen")
        sc = self.map.screen_by_title(w.caption(f))
        if sc is None:
            known = [w.caption(h) for h in self.forms() if self.map.screen_by_title(w.caption(h))]
            raise DriverError("화면 지도에 없는 화면입니다: %s." % w.caption(f) +
                              (" 지도에 있는 열린 화면: %s (open_screen으로 이동)" % ", ".join(known) if known else ""),
                              "unknown_screen", open_screens=known)
        if self._index is None or self._index.form != f:
            self._index = FormIndex(f)
        return f, sc

    def refresh(self):
        self._index = None

    def ctx(self, form: int) -> inputs.Ctx:
        return inputs.Ctx(form=form, frame=self.frame, fg=self.fg)

    def workable(self):
        """최소화돼 있으면 도구 호출 동안 투명하게 잠깐 펼친다(w.restored_hidden)."""
        return w.restored_hidden(self.frame)

    def locate(self, field: Field) -> int:
        f, _ = self.current()
        h = self._index.find(field.locate)
        if not h or not w.IsWindow(h):
            self._index = FormIndex(f)
            h = self._index.find(field.locate)
        if not h:
            raise DriverError("화면에서 '%s' 칸을 찾지 못했습니다(화면 지도와 실제 화면이 다름)." % field.name,
                              "control_missing")
        return h

    def on_screen(self, h: int) -> bool:
        """비활성 탭으로 밀려나지 않았는지."""
        f, _ = self.current()
        x, y, _, _ = w.rect_in(h, f)
        return x > -1000 and bool(w.IsWindowVisible(h))

    # ------------------------------------------------------------ 탭
    def tabset_hwnd(self, sc: Screen, name: str) -> int:
        ts = sc.tabsets[name]
        h = self._index.find(ts.locate)
        if not h:
            self.refresh()
            self.current()
            h = self._index.find(ts.locate)
        if not h:
            raise DriverError("탭 묶음 '%s'을 찾지 못했습니다." % name, "control_missing")
        return h

    def tab_active(self, sc: Screen, tabset: str) -> str | None:
        """활성 탭 추정: 그 탭에 속한 칸이 화면 안에 있는지로 판단."""
        for f in sc.fields:
            if f.tab.get(tabset) and not f.hidden and list(f.tab)[-1] == tabset:
                h = self._index.find(f.locate)
                if h:
                    f_, _ = self.current()
                    x, _, _, _ = w.rect_in(h, f_)
                    if x > -1000:
                        return f.tab[tabset]
        return None

    def switch_tab(self, tabset: str, tab: str, method="msg_click"):
        f, sc = self.current()
        for ts_name, tab_name in sc.tab_path(tabset, tab):
            ts = sc.tabsets[ts_name]
            h = self.tabset_hwnd(sc, ts_name)
            i = ts.tabs.index(tab_name)
            cw, _ = w.client_size(h)
            n = len(ts.tabs)
            x = cw * i // n + cw // n // 2
            y = ts.header_h // 2
            click = inputs.click_sendinput if method == "sendinput" else inputs.click_msg
            click(h, x, y, self.ctx(f))
            time.sleep(0.15)
            self.refresh()
            self.current()

    def ensure_tab(self, field: Field):
        """칸이 보이도록 필요한 탭으로 전환."""
        if not field.tab:
            return
        h = self.locate(field)
        if self.on_screen(h):
            return
        ts, tab = list(field.tab.items())[-1]
        self.switch_tab(ts, tab)
        h = self.locate(field)
        if not self.on_screen(h):
            raise DriverError("'%s' 탭으로 전환하지 못했습니다." % tab, "tab_failed")

    def active_tabs(self) -> dict[str, str]:
        _, sc = self.current()
        out = {}
        for name in sc.tabsets:
            t = self.tab_active(sc, name)
            if t:
                out[name] = t
        return out

    # ------------------------------------------------------------ 대화상자·팝업
    def dialogs(self) -> list[int]:
        """대상 프로세스의 보이는 최상위 창 중 메인 창이 아닌 것(메시지박스, 검색 팝업)."""
        self.ensure()
        return [h for h in w.top_windows(self.pid) if h != self.frame and w.class_name(h) != "#32768"]

    def pick_dialog(self, which=None) -> int:
        """대상 대화상자 고르기. which: None(입력을 받는 맨 위 창, 메시지박스 우선) | 번호(1부터) | 제목 일부."""
        ds = self.dialogs()
        if not ds:
            raise DriverError("떠 있는 대화상자가 없습니다.", "no_dialog")
        if which is None or which == "":
            live = [d for d in ds if w.IsWindowEnabled(d)] or ds  # 위에 다른 창이 떠 있으면 비활성
            for d in live:
                if w.class_name(d) == "#32770":
                    return d
            return live[0]
        if isinstance(which, int) or (isinstance(which, str) and which.strip().isdigit()):
            i = int(which) - 1
            if 0 <= i < len(ds):
                return ds[i]
        else:
            hits = [d for d in ds if norm(str(which)) in norm(w.caption(d))]
            if len(hits) == 1:
                return hits[0]
        raise DriverError("대화상자 '%s'을 찾지 못했습니다." % which, "not_found",
                          candidates=["%d. %s" % (i + 1, w.caption(d)) for i, d in enumerate(ds)])

    def dialog_info(self, h: int, detail: bool = False, no: int | None = None) -> dict:
        """대화상자 요약. detail=True면 입력 칸(번호·종류·이름·값)까지."""
        sc = scan_dialog(h)
        kind = "message" if w.class_name(h) == "#32770" else "popup"
        out = {"title": w.caption(h), "kind": kind, "text": "\n".join(sc.statics),
               "buttons": [b.label for b in sc.buttons]}
        if no is not None:
            out["no"] = no
        if not w.IsWindowEnabled(h):
            out["blocked"] = True  # 이 창 위에 다른 대화상자가 떠 있음
        danger = [b.label for b in sc.buttons if is_danger_text(b.label)]
        if danger:
            out["danger_buttons"] = danger
        if detail and sc.fields:
            ctx = inputs.Ctx(form=h, frame=h, fg=self.fg)
            out["fields"] = [f.describe(ctx) for f in sc.fields]
            if not sc.statics and any(not f.label for f in sc.fields):
                out["note"] = ("칸 이름이 창 안에 그림으로만 있어 글자로 읽을 수 없습니다. "
                               "screenshot(target='dialog')로 보고 칸 번호로 입력하세요.")
        return out

    def dialog_field(self, h: int, which) -> "DlgField":
        fields = scan_dialog(h).fields
        if isinstance(which, int) or (isinstance(which, str) and which.strip().lstrip("#").isdigit()):
            n = int(str(which).strip().lstrip("#"))
            for f in fields:
                if f.no == n:
                    return f
        else:
            key = norm(str(which))
            hits = [f for f in fields if f.label and norm(f.label) == key] or \
                   [f for f in fields if f.label and key and key in norm(f.label)]
            if len(hits) == 1:
                return hits[0]
        raise DriverError("대화상자에 '%s' 칸이 없습니다." % which, "not_found",
                          candidates=["%d(%s%s)" % (f.no, f.kind, ":" + f.label if f.label else "") for f in fields])

    def press_dialog_button(self, h: int, label: str) -> bool:
        for b in scan_dialog(h).buttons:
            if norm(b.label) == norm(button_label(label)):
                w.post(b.hwnd, w.BM_CLICK)
                return True
        return False

    def wait_dialog(self, timeout=3.0, cls=None, match: WindowMatch | None = None) -> int:
        def find():
            for h in self.dialogs():
                if (cls is None or w.class_name(h) == cls) and matches(h, match):
                    return h
            return 0

        return w.wait(find, timeout)

    # ------------------------------------------------------------ 툴바·메뉴
    def bar_window(self, m: WindowMatch) -> int:
        for h in w.children(self.frame):
            if matches(h, m):
                return h
        raise DriverError("도구 모음 창을 찾지 못했습니다.", "control_missing")

    def click_toolbar(self, name: str, method="msg_click"):
        tb = self.map.toolbar
        if not tb or name not in tb.buttons:
            raise DriverError("도구 모음에 '%s' 버튼이 없습니다." % name, "not_found",
                              candidates=list(tb.buttons) if tb else [])
        b = tb.buttons[name]
        h = self.bar_window(tb.window)
        click = inputs.click_sendinput if method == "sendinput" else inputs.click_msg
        click(h, b.x, b.y, self.ctx(self.frame))

    def open_menu(self, path: list[str]):
        menus = self.map.menus
        head = menus.items.get(path[0]) if menus else None
        if head is None:
            raise DriverError("메뉴 '%s'이 없습니다." % path[0], "not_found")
        bar = self.bar_window(menus.window)
        w.post_click(bar, head.x, head.y)

        def popup_menu():
            for h in w.top_windows(self.pid):
                if w.class_name(h) == "#32768":
                    return h
            return 0

        pm = w.wait(popup_menu, 3.0)
        if not pm:
            raise DriverError("메뉴가 열리지 않았습니다.", "menu_failed")
        hmenu = w.send(pm, w.MN_GETHMENU)
        items = w.menu_items(hmenu)
        target = path[-1]
        idx = None
        n = 0
        for text, sep in items:
            if sep:
                continue
            if norm(text.replace("&", "")) == norm(target):
                idx = n
                break
            n += 1
        if idx is None:
            w.post_key(pm, w.VK_ESCAPE)
            raise DriverError("메뉴 항목 '%s'이 없습니다." % target, "not_found",
                              candidates=[t for t, s in items if not s])
        for _ in range(idx + 1):
            w.post_key(pm, w.VK_DOWN)
        w.post_key(pm, w.VK_RETURN)
        w.wait(lambda: not w.IsWindow(pm), 2.0)

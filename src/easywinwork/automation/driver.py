"""대상 프로그램 연결과 컨트롤 찾기(화면 지도 → 창 핸들), 탭·대화상자·툴바·메뉴 조작.

의미 단위 도구(tools.py)가 이 모듈을 쓴다. AI에 직접 노출하지 않는다.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass

from . import inputs
from . import win32 as w
from .screenmap import AppMap, Field, Locate, Screen, WindowMatch, norm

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


class Session:
    """대상 프로그램 하나에 연결된 상태."""

    def __init__(self, appmap: AppMap, timeout_ms=2000):
        self.map = appmap
        self.frame = 0
        self.pid = 0
        self.timeout_ms = timeout_ms
        self._index: FormIndex | None = None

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

    def current(self) -> tuple[int, Screen]:
        f = self.active_form()
        if not f:
            raise DriverError("열려 있는 업무 화면이 없습니다. open_screen으로 화면을 여세요.", "no_screen")
        sc = self.map.screen_by_title(w.caption(f))
        if sc is None:
            raise DriverError("화면 지도에 없는 화면입니다: %s" % w.caption(f), "unknown_screen")
        if self._index is None or self._index.form != f:
            self._index = FormIndex(f)
        return f, sc

    def refresh(self):
        self._index = None

    def ctx(self, form: int) -> inputs.Ctx:
        return inputs.Ctx(form=form, frame=self.frame)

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

    def dialog_info(self, h: int) -> dict:
        text, buttons, fields = [], [], []
        for c in w.children(h):
            cls = w.class_name(c)
            if not w.IsWindowVisible(c):
                continue
            if cls == "Static":
                t = w.caption(c)
                if t:
                    text.append(t)
            elif cls in ("Button", "ThunderRT6CommandButton"):
                t = button_label(w.caption(c))
                if t:
                    buttons.append(t)
        kind = "message" if w.class_name(h) == "#32770" else "popup"
        return {"title": w.caption(h), "kind": kind, "text": "\n".join(text), "buttons": buttons}

    def press_dialog_button(self, h: int, label: str) -> bool:
        for c in w.children(h):
            if w.class_name(c) in ("Button", "ThunderRT6CommandButton") and \
                    norm(button_label(w.caption(c))) == norm(button_label(label)):
                w.post(c, w.BM_CLICK)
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

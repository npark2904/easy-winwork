"""폼 틀: 컨트롤 배치 도구, VB6식 이벤트 처리(내부 값 모델), 검색 팝업, 등록/조회/지움."""
from __future__ import annotations

import contextlib
import ctypes

from . import core, data
from . import win32 as w
from .core import CommandButton, ComboBox, Frame, Label, TextBox
from .widgets import AfxCheck, DTPicker, Spread, SSTab


def _class_name(h):
    b = ctypes.create_unicode_buffer(128)
    ctypes.windll.user32.GetClassNameW(w.HWND(h), b, 128)
    return b.value


def text_width(s: str) -> int:
    return core.measure(s) + 4


class FormBase(core.Container):
    """컨트롤 배치와 이벤트 연결을 담당하는 공통 부분(MDI 폼, 검색 팝업)."""

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.form = None
        self.fields: dict[str, core.Win] = {}
        self.ctrls: list[core.Win] = []
        self.building = True
        self.suppress = 0
        self.next_id = 1  # VB6처럼 ThunderRT6* 컨트롤에 순서대로 ID 부여

    # ------------------------------------------------------------ 배치 도구 (좌표는 폼 클라이언트 기준, 활성 상태)
    def _mk(self, obj, cls, text, style, x, y, cx, cy, parent, cid=0, tab=None, ex=0, visible=True, enabled=True):
        parent = parent or self
        if cid == 0 and cls.startswith("ThunderRT6"):
            cid = self.next_id
            self.next_id += 1
        elif cid:
            self.next_id = max(self.next_id, cid + 1)
        px, py = parent.abs
        rx, ry = x - px, y - py
        dx = parent.offset_for(tab) if isinstance(parent, SSTab) else 0
        style |= w.WS_CHILD | w.WS_CLIPSIBLINGS | (w.WS_VISIBLE if visible else 0) | (0 if enabled else w.WS_DISABLED)
        core.create(obj, cls, text, style, rx + dx, ry, cx, cy, parent.hwnd, cid, ex)
        if isinstance(parent, SSTab):
            parent.add_member(obj, tab if tab is not None else parent.active, rx, ry)
        obj.form = self
        obj.parent_obj = parent
        obj.tab = tab
        if isinstance(obj, core.Container):
            obj.abs = (x, y)
        parent.children.append(obj)
        self.ctrls.append(obj)
        if obj.key:
            self.fields[obj.key] = obj
        return obj

    def text(self, parent, x, y, cx, cy=20, key=None, label="", cid=0, tab=None, visible=True, enabled=True,
             number=False, decimals=None, multiline=False, vscroll=False, value="", lookup=None, right=False,
             password=False):
        style = w.WS_TABSTOP | (w.ES_PASSWORD if password else 0)
        if multiline:
            style |= w.ES_MULTILINE | w.ES_AUTOVSCROLL | w.ES_WANTRETURN
        else:
            style |= w.ES_AUTOHSCROLL
        if vscroll:
            style |= w.WS_VSCROLL
        if right:
            style |= w.ES_RIGHT
        obj = TextBox(key, label, number, decimals, lookup, multiline)
        return self._mk(obj, "ThunderRT6TextBox", value, style, x, y, cx, cy, parent, cid, tab,
                        w.WS_EX_CLIENTEDGE, visible, enabled)

    def combo(self, parent, x, y, cx, key=None, label="", options=(), default="", cid=0, tab=None,
              visible=True, enabled=True):
        obj = ComboBox(key, label, options, default)
        self._mk(obj, "ThunderRT6ComboBox", "", w.WS_TABSTOP | w.CBS_DROPDOWNLIST | w.WS_VSCROLL,
                 x, y, cx, 220, parent, cid, tab, 0, visible, enabled)
        obj.send(w.CB_SETITEMHEIGHT, 2 ** (8 * ctypes.sizeof(ctypes.c_size_t)) - 1, 14)
        obj.fill(options, default)
        return obj

    def button(self, parent, x, y, cx, cy, label="", cid=0, tab=None, on_click=None, search=False,
               cls="Button", visible=True, enabled=True, danger=False):
        obj = CommandButton(label, on_click, search, danger)
        style = w.WS_TABSTOP | (w.BS_OWNERDRAW if search else w.BS_PUSHBUTTON)
        return self._mk(obj, cls, "" if search else label, style, x, y, cx, cy, parent, cid, tab, 0, visible, enabled)

    def frame(self, parent, x, y, cx, cy, text="", cid=0, tab=None, visible=True):
        obj = Frame(text)
        return self._mk(obj, "ThunderRT6Frame", text, w.BS_GROUPBOX | w.WS_CLIPCHILDREN, x, y, cx, cy,
                        parent, cid, tab, w.WS_EX_CONTROLPARENT, visible)

    def sstab(self, parent, x, y, cx, cy, tabs, active=0, cid=0, tab=None, visible=True):
        obj = SSTab(tabs, active)
        return self._mk(obj, "SSTabCtlWndClass", "", w.WS_CLIPCHILDREN, x, y, cx, cy, parent, cid, tab,
                        w.WS_EX_CONTROLPARENT, visible)

    def grid(self, parent, x, y, cx, cy, key=None, label="", columns=(), rows=None, tab=None, visible=True,
             hsb=False, vsb=True, sb_rows=None, rowhdr=24, header_h=20, on_activate=None, on_change=None):
        obj = Spread(key, label, columns, rows, rowhdr, header_h, on_activate, on_change, self.app)
        self._mk(obj, "SPR32X60_SpreadSheet", "", w.WS_TABSTOP | w.WS_CLIPCHILDREN, x, y, cx, cy, parent, 0, tab,
                 0, visible)
        obj.abs = (x, y)
        if sb_rows is None:
            sb_rows = [(0, hsb, 0, cy - 17, cx - 16, 17), (1, vsb, cx - 17, 0, 17, cy - 16)]
        for cid, vis, sx, sy, sw, sh in sb_rows:
            sb = core.ScrollBarWin()
            core.create(sb, "ScrollBar", "", w.WS_CHILD | (w.WS_VISIBLE if vis else 0) | (w.SBS_VERT if cid else w.SBS_HORZ),
                        sx, sy, sw, sh, obj.hwnd, cid)
            if cid == 1:
                obj.vscroll = sb
        obj.update_scroll()
        return obj

    def date(self, parent, x, y, cx, cy=20, key=None, label="", value=None, tab=None, visible=True, enabled=True):
        obj = DTPicker(key, label, value)
        self._mk(obj, "DTPicker20WndClass", obj.fmt(), w.WS_TABSTOP, x, y, cx, cy, parent, 0, tab, 0, visible, enabled)
        return obj

    def check(self, parent, x, y, cx, cy, label, key=None, tab=None, checked=False, enabled=True, visible=True):
        obj = AfxCheck(key, label, checked)
        return self._mk(obj, "AfxWnd40", label, w.WS_TABSTOP, x, y, cx, cy, parent, 0, tab, 0, visible, enabled)

    def label(self, container, x, y, text, cx=None, cy=14, align="left", tab=None):
        container = container or self
        px, py = container.abs
        lb = Label(text, x - px, y - py, cx or text_width(text), cy, align, tab)
        container.labels.append(lb)
        if isinstance(container, SSTab):
            container.add_member(lb, tab if tab is not None else container.active, 0, 0)
            lb.dx = container.offset_for(lb.tab if tab is not None else container.active)
        return lb

    def label_for(self, ctrl_xy, text, container=None, tab=None, gap=4, cy=20):
        x, y = ctrl_xy
        tw = text_width(text)
        return self.label(container, x - gap - tw, y + (cy - 14) // 2, text, tw, 14, "right", tab)

    # ------------------------------------------------------------ 이벤트 (자식 → 컨테이너 → 폼)
    @contextlib.contextmanager
    def quiet(self):
        self.suppress += 1
        try:
            yield
        finally:
            self.suppress -= 1

    def on_command(self, ctrl, code):
        if self.building:
            return
        k = ctrl.kind
        if k == "text":
            if code == w.EN_CHANGE:
                self.on_text_change(ctrl)
            elif code == w.EN_KILLFOCUS:
                self.on_lost_focus(ctrl)
        elif k == "combo":
            if code == w.CBN_SELCHANGE:
                self.on_combo_click(ctrl)
            elif code == w.CBN_KILLFOCUS:
                self.on_lost_focus(ctrl)
        elif k == "button" and code == w.BN_CLICKED:
            if ctrl.on_click:
                ctrl.on_click()

    def on_text_change(self, ctrl):
        pass

    def on_combo_click(self, ctrl):
        pass

    def on_custom_change(self, ctrl):
        pass

    def on_lost_focus(self, ctrl):
        pass

    def on_enter(self, ctrl):
        pass

    def on_tab_change(self, tab, index):
        pass

    def tab_order(self):
        return [c for c in self.ctrls if c.kind in ("text", "combo", "date", "check", "button", "grid")]

    def is_reachable(self, ctrl) -> bool:
        if not (w.IsWindowVisible(ctrl.hwnd) and w.IsWindowEnabled(ctrl.hwnd)):
            return False
        x, y, cx, cy = w.window_rect(ctrl.hwnd)
        fx, fy, fcx, fcy = w.window_rect(self.hwnd)
        return cx > 0 and cy > 0 and fx - 2 <= x <= fx + fcx and fy - 2 <= y <= fy + fcy


class SearchPopup(FormBase):
    """돋보기 버튼으로 여는 모달 검색창(VB6 모달 폼: 최상위 ThunderRT6FormDC)."""

    def __init__(self, app, source, keyword=""):
        super().__init__(app)
        self.source = source
        self.keyword = keyword
        self.result = None
        self.done = False

    def run(self):
        title, rows, cols = data.LOOKUPS[self.source]
        owner = self.app.frame.hwnd
        fx, fy, fcx, fcy = w.window_rect(owner)
        cw, ch = 480, 330
        r = w.RECT(0, 0, cw, ch)
        style = w.WS_POPUP | w.WS_CAPTION | w.WS_SYSMENU | w.WS_CLIPCHILDREN
        w.AdjustWindowRectEx(ctypes.byref(r), style, False, w.WS_EX_DLGMODALFRAME)
        ww, wh = r.right - r.left, r.bottom - r.top
        core.create(self, "ThunderRT6FormDC", title, style, fx + (fcx - ww) // 2, fy + (fcy - wh) // 2, ww, wh,
                    owner, 0, w.WS_EX_DLGMODALFRAME | w.WS_EX_CONTROLPARENT)
        self.label(self, 10, 13, "검색어")
        self.kw = self.text(self, 60, 10, 260, 20, key="keyword", value=self.keyword)
        self.btn_search = self.button(self, 330, 9, 70, 22, "검색", cid=2, on_click=self.search,
                                      cls="ThunderRT6CommandButton")
        colw = max(80, (cw - 20 - 24 - 17) // len(cols))
        widths = [70] + [colw + (colw - 70) // max(1, len(cols) - 1)] * (len(cols) - 1)
        self.grid_res = self.grid(self, 10, 40, cw - 20, 240, key="results",
                                  columns=[(c, wd, False) for c, wd in zip(cols, widths)],
                                  on_activate=lambda g, r: self.choose(r))
        self.button(self, cw - 170, 290, 75, 26, "선택", cid=3, on_click=lambda: self.choose(self.grid_res.cur[0]),
                    cls="ThunderRT6CommandButton")
        self.button(self, cw - 85, 290, 75, 26, "닫기", cid=4, on_click=self.cancel, cls="ThunderRT6CommandButton")
        self.building = False
        self.search()
        w.EnableWindow(owner, False)
        w.ShowWindow(self.hwnd, w.SW_SHOW)
        w.SetFocus(self.kw.hwnd)
        try:
            self.app.loop(lambda: self.done)
        finally:
            w.EnableWindow(owner, True)
            w.SetForegroundWindow(owner)
            if self.hwnd and w.IsWindow(self.hwnd):
                w.DestroyWindow(self.hwnd)
        return self.result

    def search(self):
        rows = data.search(self.source, self.kw.text())
        self.grid_res.cur = [0, 0]
        self.grid_res.set_rows(rows)

    def on_enter(self, ctrl):
        if ctrl is self.kw:
            self.search()
            if len(self.grid_res.rows) == 1:
                w.SetFocus(self.grid_res.hwnd)

    def choose(self, row):
        if 0 <= row < len(self.grid_res.rows):
            self.result = tuple(self.grid_res.rows[row])
            self.done = True

    def cancel(self):
        self.done = True

    def wndproc(self, msg, wp, lp):
        if msg == w.WM_CLOSE:
            self.cancel()
            return 0
        if msg == w.WM_PAINT:
            with w.Paint(self.hwnd) as (hdc, ps):
                self.draw_labels(hdc)
            return 0
        return self.forward(msg, wp, lp)


class SettingsPopup(FormBase):
    """화면 지도에 없는 모달 설정 창(툴바 'QR'). 라벨은 VB6처럼 창 없이 그린다.

    저장을 누르면 '저장되었습니다.' 메시지박스(이 창이 주인)가 뜨고, 확인하면 닫힌다.
    """

    TITLE = "QR 출력 설정"
    PAPERS = ["A4", "라벨 40x20", "라벨 60x40"]

    def __init__(self, app):
        super().__init__(app)
        self.done = False

    def run(self):
        st = self.app.qr_settings
        owner = self.app.frame.hwnd
        fx, fy, fcx, fcy = w.window_rect(owner)
        cw, ch = 380, 230
        r = w.RECT(0, 0, cw, ch)
        style = w.WS_POPUP | w.WS_CAPTION | w.WS_SYSMENU | w.WS_CLIPCHILDREN
        w.AdjustWindowRectEx(ctypes.byref(r), style, False, w.WS_EX_DLGMODALFRAME)
        ww, wh = r.right - r.left, r.bottom - r.top
        core.create(self, "ThunderRT6FormDC", self.TITLE, style, fx + (fcx - ww) // 2, fy + (fcy - wh) // 2, ww, wh,
                    owner, 0, w.WS_EX_DLGMODALFRAME | w.WS_EX_CONTROLPARENT)
        self.label(self, 10, 13, "출력 매수")
        self.copies = self.text(self, 90, 10, 60, key="copies", number=True, value=st["copies"])
        self.label(self, 10, 43, "용지")
        self.paper = self.combo(self, 90, 40, 170, key="paper", options=self.PAPERS, default=st["paper"])
        self.preview = self.check(self, 90, 70, 120, 20, "미리보기", key="preview", checked=st["preview"])
        self.label(self, 10, 103, "머리글")
        self.header = self.text(self, 90, 100, 270, key="header", value=st["header"])
        self.label(self, 10, 133, "관리 암호")
        self.pw = self.text(self, 90, 130, 120, key="password", password=True)
        cls = "ThunderRT6CommandButton"
        self.button(self, 10, 190, 75, 26, "기본값", on_click=self.reset, cls=cls)
        self.button(self, cw - 170, 190, 75, 26, "저장", on_click=self.save, cls=cls, danger=True)
        self.button(self, cw - 85, 190, 75, 26, "취소", on_click=self.cancel, cls=cls)
        self.building = False
        w.EnableWindow(owner, False)
        w.ShowWindow(self.hwnd, w.SW_SHOW)
        w.SetFocus(self.copies.hwnd)
        try:
            self.app.loop(lambda: self.done)
        finally:
            w.EnableWindow(owner, True)
            w.SetForegroundWindow(owner)
            if self.hwnd and w.IsWindow(self.hwnd):
                w.DestroyWindow(self.hwnd)

    def reset(self):
        w.SetWindowTextW(self.copies.hwnd, "1")
        self.paper.select_text("A4")
        self.preview.set_checked(False)
        w.SetWindowTextW(self.header.hwnd, "")

    def save(self):
        self.app.qr_settings = {"copies": self.copies.text(), "paper": self.paper.current(),
                                "preview": self.preview.checked, "header": self.header.text(),
                                "password_set": bool(self.pw.text()), "saves": self.app.qr_settings["saves"] + 1}
        w.MessageBoxW(self.hwnd, "저장되었습니다.", self.TITLE, w.MB_OK | w.MB_ICONINFORMATION)
        self.done = True

    def cancel(self):
        self.done = True

    def wndproc(self, msg, wp, lp):
        if msg == w.WM_CLOSE:
            self.cancel()
            return 0
        if msg == w.WM_PAINT:
            with w.Paint(self.hwnd) as (hdc, ps):
                self.draw_labels(hdc)
            return 0
        return self.forward(msg, wp, lp)


class Form(FormBase):
    """MDI 자식 폼(ThunderRT6FormDC). 내부 값(model)은 VB6처럼 이벤트로만 바뀐다."""

    screen = ""
    title = ""
    size = (1000, 620)
    required: list[tuple[str, str]] = []

    def __init__(self, app):
        super().__init__(app)
        self.model: dict = {}
        self.defaults: dict = {}

    def default(self, msg, wp, lp):
        return w.DefMDIChildProcW(self.hwnd, msg, wp, lp)

    def open(self, x=None, y=None):
        cw, ch = self.size
        style = w.WS_CHILD | w.WS_VISIBLE | w.WS_OVERLAPPEDWINDOW | w.WS_CLIPCHILDREN | w.WS_CLIPSIBLINGS
        r = w.RECT(0, 0, cw, ch)
        w.AdjustWindowRectEx(ctypes.byref(r), style, False, w.WS_EX_MDICHILD | w.WS_EX_WINDOWEDGE)
        ww, wh = r.right - r.left, r.bottom - r.top
        mx, my = self.app.mdi_pos(ww, wh) if x is None else (x, y)
        core.create(self, "ThunderRT6FormDC", self.title, style, mx, my, ww, wh, self.app.mdiclient, 0,
                    w.WS_EX_MDICHILD | w.WS_EX_CONTROLPARENT)
        self.build()
        self.building = False
        self.model = self.read_all_values()
        self.defaults = dict(self.model)
        self.after_build()
        w.InvalidateRect(self.hwnd, None, True)
        return self

    def build(self):
        raise NotImplementedError

    def after_build(self):
        pass

    # ------------------------------------------------------------ 값 읽기/쓰기
    def screen_value(self, ctrl):
        k = ctrl.kind
        if k == "text":
            return ctrl.text()
        if k == "combo":
            return ctrl.current()
        if k == "date":
            return ctrl.fmt()
        if k == "check":
            return ctrl.checked
        if k == "grid":
            return [list(r) for r in ctrl.rows]
        return None

    def read_all_values(self):
        return {k: self.screen_value(c) for k, c in self.fields.items()}

    def set_value(self, key, value):
        """프로그램 코드에서 값을 넣는다(화면과 내부 값을 함께 바꿈)."""
        c = self.fields[key]
        with self.quiet():
            if c.kind == "text":
                c.set("" if value is None else str(value))
            elif c.kind == "combo":
                if value not in c.options and value:
                    c.fill(c.options + [value], value)
                else:
                    c.select_text(value or "")
            elif c.kind == "date":
                import datetime as dt

                c.set_date(dt.date.fromisoformat(value), notify=False)
            elif c.kind == "check":
                c.set_checked(bool(value))
            elif c.kind == "grid":
                c.set_rows(value or [])
        self.model[key] = self.screen_value(c)

    # ------------------------------------------------------------ VB6 이벤트
    def on_text_change(self, ctrl):  # Change
        if self.suppress or not ctrl.key:
            return
        self.model[ctrl.key] = ctrl.text()
        lk = ctrl.lookup
        if lk and lk.get("code_key"):
            # 이름(또는 코드)을 손으로 바꾸면 검색으로 정해진 코드는 무효가 된다
            self.set_value(lk["code_key"], "")
        self.after_change(ctrl.key)

    def on_combo_click(self, ctrl):  # Click
        if self.suppress or not ctrl.key:
            return
        self.model[ctrl.key] = ctrl.current()
        self.after_change(ctrl.key)

    def on_custom_change(self, ctrl):
        if self.suppress or not ctrl.key:
            return
        self.model[ctrl.key] = self.screen_value(ctrl)
        self.after_change(ctrl.key)

    def on_lost_focus(self, ctrl):  # LostFocus
        if self.suppress or self.building:
            return
        lk = getattr(ctrl, "lookup", None)
        if lk and lk.get("code_key") and not self.model.get(lk["code_key"]) and ctrl.text().strip():
            hits = data.exact(lk["source"], ctrl.text())
            if len(hits) == 1:
                self.apply_lookup(ctrl, hits[0])
        if getattr(ctrl, "number", False) and ctrl.decimals is not None and ctrl.text().strip():
            try:
                v = float(ctrl.text().replace(",", ""))
                txt = ("%." + str(ctrl.decimals) + "f") % v
                if txt != ctrl.text():
                    ctrl.set(txt)  # Change 이벤트로 내부 값 갱신
            except ValueError:
                pass
        self.after_lost_focus(ctrl)

    def after_change(self, key):
        pass

    def after_lost_focus(self, ctrl):
        pass

    def on_tab_change(self, tab, index):
        pass

    # ------------------------------------------------------------ 검색 연동
    def open_lookup(self, field_key):
        ctrl = self.fields[field_key]
        rec = SearchPopup(self.app, ctrl.lookup["source"], ctrl.text()).run()
        if rec:
            self.apply_lookup(ctrl, rec)
        if w.IsWindow(ctrl.hwnd):
            w.SetFocus(ctrl.hwnd)

    def apply_lookup(self, ctrl, rec):
        lk = ctrl.lookup
        shown = rec[lk.get("show", 1)]
        self.set_value(ctrl.key, shown)
        if lk.get("code_key"):
            self.set_value(lk["code_key"], rec[0])
        for key, idx in lk.get("also", {}).items():
            self.set_value(key, rec[idx])
        fill = lk.get("fill")
        if fill:
            fill(rec)
        self.after_change(ctrl.key)

    def lookup_button(self, field_key):
        return lambda: self.open_lookup(field_key)

    # ------------------------------------------------------------ 툴바 동작
    def msg(self, text, flags=w.MB_OK | w.MB_ICONINFORMATION):
        return w.MessageBoxW(self.app.frame.hwnd, text, "시험관리시스템", flags)

    def validate(self) -> list[tuple[str, str]]:
        errs = []
        for key, name in self.required:
            v = self.model.get(key)
            if v in (None, "", [], False):
                errs.append((key, "%s을(를) 입력하세요." % name))
        return errs + self.extra_validate()

    def extra_validate(self) -> list[tuple[str, str]]:
        return []

    def focus_field(self, key):
        c = self.fields.get(key)
        if c is not None and self.is_reachable(c):
            w.SetFocus(c.hwnd)

    def register(self):
        if self.msg("등록하시겠습니까?", w.MB_YESNO | w.MB_ICONQUESTION) != w.IDYES:
            return
        errs = self.validate()
        if errs:
            key, text = errs[0]
            self.msg(text, w.MB_OK | w.MB_ICONEXCLAMATION)
            self.focus_field(key)
            return
        prefix = self.model.get("receipt_no_prefix") or "H"
        year = self.model.get("receipt_no_year") or None
        no, serial = self.app.db.next_no(prefix, year)
        saved = dict(self.model)
        saved["receipt_no"] = no
        self.app.db.insert(no, self.screen, saved)
        if "receipt_no_serial" in self.fields:
            self.set_value("receipt_no_serial", serial)
        self.msg("등록되었습니다.\n접수번호: " + no)

    def query(self):
        serial = (self.model.get("receipt_no_serial") or "").strip()
        if not serial:
            self.msg("조회할 접수번호(일련번호)를 입력하세요.", w.MB_OK | w.MB_ICONEXCLAMATION)
            return
        rec = self.app.db.find(serial)
        if not rec:
            self.msg("해당 접수번호가 없습니다.", w.MB_OK | w.MB_ICONEXCLAMATION)
            return
        for k, v in rec["data"].items():
            if k in self.fields:
                self.set_value(k, v)

    def clear(self):
        for k, v in self.defaults.items():
            self.set_value(k, v)

    def dump(self):
        tabs = {}
        for c in self.ctrls:
            if isinstance(c, SSTab):
                tabs[c.label or str(len(tabs))] = c.tabs[c.active]
        return {"screen": self.screen, "title": self.title, "model": dict(self.model),
                "screen_values": self.read_all_values(), "tabs": tabs, "controls": self.describe_controls(),
                "required": [k for k, _ in self.required]}

    def tab_path(self, ctrl):
        """[(SSTab 라벨, 탭 이름), ...] 바깥 → 안쪽."""
        path = []
        c = ctrl
        while c is not None and c is not self:
            p = getattr(c, "parent_obj", None)
            if isinstance(p, SSTab):
                path.append((p.label, p.tabs[c.tab if c.tab is not None else p.active]))
            c = p
        return list(reversed(path))

    def describe_controls(self):
        out = []
        fx, fy = 0, 0
        for c in self.ctrls:
            x, y, cx, cy = w.rect_in_parent(c.hwnd)
            pt = w.POINT(0, 0)
            w.MapWindowPoints(c.hwnd, self.hwnd, ctypes.byref(pt), 1)
            out.append({"key": c.key, "label": c.label, "kind": c.kind, "cls": type(c).__name__,
                        "win_class": _class_name(c.hwnd), "id": w.GetDlgCtrlID(c.hwnd), "hwnd": c.hwnd,
                        "text": c.text() if c.kind in ("button", "frame", "check") else "",
                        "visible": bool(w.IsWindowVisible(c.hwnd)), "enabled": bool(w.IsWindowEnabled(c.hwnd)),
                        "x": pt.x, "y": pt.y, "w": cx, "h": cy, "tabs": self.tab_path(c),
                        "search": bool(getattr(c, "search", False)), "danger": bool(getattr(c, "danger", False)),
                        "lookup": (c.lookup or {}).get("source") if getattr(c, "lookup", None) else None,
                        "code_key": (c.lookup or {}).get("code_key") if getattr(c, "lookup", None) else None,
                        "fill_keys": list((getattr(c, "lookup", None) or {}).get("also", {}))
                                     + list(getattr((getattr(c, "lookup", None) or {}).get("fill"), "keys", [])),
                        "options": list(getattr(c, "options", []) or []),
                        "tab_names": list(c.tabs) if isinstance(c, SSTab) else None,
                        "columns": [col[0] for col in c.columns] if hasattr(c, "columns") else None,
                        "number": bool(getattr(c, "number", False))})
        return out

    def wndproc(self, msg, wp, lp):
        if msg == w.WM_PAINT:
            with w.Paint(self.hwnd) as (hdc, ps):
                self.draw_labels(hdc)
            return 0
        if msg == w.WM_MDIACTIVATE:
            self.app.refresh_bars()
            return None
        if msg == w.WM_DESTROY:
            self.app.on_form_closed(self)
            return None
        r = self.forward(msg, wp, lp)
        return r


class QrStatusForm(Form):
    """툴바 'QR현황'이 여는 업무 화면(화면 지도에 없음): 동작 결과로 새 MDI 화면이 열리는 경우를 재현."""

    screen = "qr_status"
    title = "QR현황"
    size = (520, 200)

    def build(self):
        self.label(None, 10, 13, "QR 발행 현황(모의)")
        self.label(None, 10, 43, "검색어")
        self.text(None, 90, 40, 200, key="keyword")

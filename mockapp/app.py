"""MockApp 본체: MDI 프레임(ThunderRT6MDIForm), 도킹 바, 메시지 루프, 테스트 훅."""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import sys
import tempfile
from dataclasses import dataclass

from . import core
from . import win32 as w
from .activebar import DockBar
from .db import ReceiptDB

TITLE = ("MOCK시험연구원 시험관리시스템 - [ 홍길동(MOCK0001),   테스트팀(000000),   본원(H) ]"
         "    - Host Name : mock-was1 - Version : 8.46")
DUMP_MSG_NAME = "EasyWinWork.MockApp.DumpState"
TOP_H, BOTTOM_H = 87, 48


@dataclass
class Options:
    screen: str = "il_general"
    db: str = ""
    grid_copy: bool = True
    strict_hittest: bool = False
    state_file: str = ""
    title_suffix: str = ""
    owner_appwindow: bool = True  # False: 본 창에 WS_EX_APPWINDOW도 없음(목록 규칙 시험용)
    show: str = "normal"  # normal | noactivate(앞으로 나오지 않음) | minimized(화면을 연 뒤 최소화)


class MDIFrame(core.Win):
    kind = "frame_window"

    def __init__(self, app):
        self.app = app

    def default(self, msg, wp, lp):
        return w.DefFrameProcW(self.hwnd, self.app.mdiclient or None, msg, wp, lp)

    def wndproc(self, msg, wp, lp):
        if msg == w.WM_SIZE:
            self.app.layout()
            return 0
        if msg == self.app.dump_msg and self.app.dump_msg:
            return self.app.dump_state()
        if msg == w.WM_CLOSE:
            w.DestroyWindow(self.hwnd)
            return 0
        if msg == w.WM_DESTROY:
            w.PostQuitMessage(0)
            return 0
        return None


class Plain(core.Win):
    """특별한 동작이 없는 창(ABSDynaBarCls 등)."""


class App:
    def __init__(self, options: Options):
        self.options = options
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.db = ReceiptDB(options.db or os.path.join(root, "data", "mockapp.sqlite"))
        self.state_file = options.state_file or os.path.join(tempfile.gettempdir(),
                                                             "mockapp_state_%d.json" % os.getpid())
        self.forms = []
        self.mdiclient = 0
        self.frame = None
        self.bars = {}
        self.dump_msg = 0
        self._next_pos = 0
        self.qr_settings = {"copies": "1", "paper": "A4", "preview": False, "header": "", "password_set": False,
                            "saves": 0}

    # ------------------------------------------------------------ 시작
    def run(self):
        core.register_all()
        core.register_custom("ThunderRT6Main")
        core.register_custom("ThunderRT6MDIForm", bg=w.COLOR_APPWORKSPACE + 1)
        core.register_custom("ThunderRT6FormDC")
        core.register_custom("SSTabCtlWndClass")
        core.register_custom("SPR32X60_SpreadSheet")
        core.register_custom("DTPicker20WndClass")
        core.register_custom("AfxWnd40")
        core.register_custom("ABSActiveBarDockWnd")
        core.register_custom("ABSDynaBarCls")
        self.dump_msg = w.RegisterWindowMessageW(DUMP_MSG_NAME)

        self.frame = MDIFrame(self)
        title = TITLE + (" " + self.options.title_suffix if self.options.title_suffix else "")
        # VB6처럼 숨은 ThunderRT6Main 창이 모든 폼의 주인(owner). 본 창은 작업 표시줄용 WS_EX_APPWINDOW를 가짐.
        # (실제 Fiti가 검사기 v3 창 목록에 안 나온 원인 재현: 주인 있는 창을 목록에서 빼던 규칙)
        self.owner = Plain()
        core.create(self.owner, "ThunderRT6Main", "MockFiti", w.WS_POPUP | w.WS_CLIPSIBLINGS, 0, 0, 0, 0, 0)
        core.create(self.frame, "ThunderRT6MDIForm", title,
                    w.WS_OVERLAPPEDWINDOW | w.WS_CLIPCHILDREN, 40, 20, 1500, 1000, self.owner.hwnd,
                    ex=0x40000 if self.options.owner_appwindow else 0)
        fh = self.frame.hwnd
        # ActiveBar 도킹 창 4개 + DynaBar(0x0) 안의 숨은 Edit
        dyn = Plain()
        core.create(dyn, "ABSDynaBarCls", "", w.WS_CHILD | w.WS_VISIBLE, 0, 23, 0, 0, fh)
        e = Plain()
        core.create(e, "Edit", "", w.WS_CHILD, 0, 0, 0, 0, dyn.hwnd, 500)
        for name in ("DockTop", "DockBottom", "DockLeft", "DockRight"):
            b = DockBar(self, name)
            core.create(b, "ABSActiveBarDockWnd", name, w.WS_CHILD | w.WS_VISIBLE | w.WS_CLIPSIBLINGS,
                        0, 0, 10, 10, fh)
            self.bars[name] = b
        ccs = w.CLIENTCREATESTRUCT(None, 32768)
        self.mdiclient = w.hv(w.CreateWindowExW(w.WS_EX_CLIENTEDGE, "MDICLIENT", None,
                                                w.WS_CHILD | w.WS_VISIBLE | w.WS_CLIPCHILDREN | w.WS_VSCROLL | w.WS_HSCROLL,
                                                0, 0, 10, 10, fh, ctypes.c_void_p(3244), core.HINST,
                                                ctypes.addressof(ccs)))
        self.layout()
        show = self.options.show
        w.ShowWindow(fh, w.SW_SHOWNORMAL if show == "normal" else 4)  # 4 = SW_SHOWNOACTIVATE
        w.UpdateWindow(fh)
        if self.options.screen and self.options.screen != "none":
            self.open_screen(self.options.screen)
        if show == "minimized":  # 사용자가 화면을 열어 둔 채 최소화한 상태
            w.ShowWindow(fh, 7)  # SW_SHOWMINNOACTIVE: 다른 창의 활성 상태를 건드리지 않음
        self.loop(lambda: False)
        return 0

    def layout(self):
        if not self.frame or not self.bars:
            return
        cx, cy = w.client_size(self.frame.hwnd)
        w.MoveWindow(self.bars["DockTop"].hwnd, 0, 23 - 23, cx, TOP_H, True)
        w.MoveWindow(self.bars["DockBottom"].hwnd, 0, cy - BOTTOM_H, cx, BOTTOM_H, True)
        w.MoveWindow(self.bars["DockLeft"].hwnd, 0, TOP_H, 0, cy - TOP_H - BOTTOM_H, True)
        w.MoveWindow(self.bars["DockRight"].hwnd, cx, TOP_H, 0, cy - TOP_H - BOTTOM_H, True)
        if self.mdiclient:
            w.MoveWindow(self.mdiclient, 0, TOP_H, cx, cy - TOP_H - BOTTOM_H, True)

    # ------------------------------------------------------------ 화면
    def mdi_pos(self, ww, wh):
        p = 20 + 30 * (self._next_pos % 5)
        self._next_pos += 1
        return p, p

    def open_screen(self, name):
        from .screens import SCREENS

        cls = SCREENS[name]
        for f in self.forms:
            if isinstance(f, cls):
                self.activate_form(f)
                return f
        f = cls(self)
        self.forms.append(f)
        f.open()
        self.activate_form(f)
        self.refresh_bars()
        return f

    def activate_form(self, f):
        w.SendMessageW(self.mdiclient, w.WM_MDIACTIVATE, f.hwnd, 0)
        self.refresh_bars()

    def active_form(self):
        h = w.hv(w.SendMessageW(self.mdiclient, w.WM_MDIGETACTIVE, 0, 0)) if self.mdiclient else 0
        for f in self.forms:
            if f.hwnd == h:
                return f
        return None

    def on_form_closed(self, f):
        if f in self.forms:
            self.forms.remove(f)
        self.refresh_bars()

    def refresh_bars(self):
        b = self.bars.get("DockBottom")
        if b and b.hwnd:
            b.invalidate()

    # ------------------------------------------------------------ 툴바
    def on_tool(self, label):
        f = self.active_form()
        if label == "종료":
            w.PostMessageW(self.frame.hwnd, w.WM_CLOSE, 0, 0)
            return
        if f is None:
            w.MessageBoxW(self.frame.hwnd, "열린 화면이 없습니다.", "시험관리시스템", w.MB_OK | w.MB_ICONEXCLAMATION)
            return
        if label == "등록":
            f.register()
        elif label == "조회":
            f.query()
        elif label == "지움":
            f.clear()
        elif label == "QR":  # 화면 지도에 없는 모달 설정 창
            from .form import SettingsPopup

            SettingsPopup(self).run()
        elif label == "QR현황":  # 동작 결과로 새 업무 화면(지도에 없음)이 열림
            from .form import QrStatusForm

            g = next((x for x in self.forms if isinstance(x, QrStatusForm)), None)
            if g is None:
                g = QrStatusForm(self)
                self.forms.append(g)
                g.open()
            self.activate_form(g)
        else:
            w.MessageBoxW(self.frame.hwnd, "'%s' 기능은 모의 프로그램에서 지원하지 않습니다." % label, "시험관리시스템",
                          w.MB_OK | w.MB_ICONINFORMATION)

    # ------------------------------------------------------------ 테스트 훅
    def dump_state(self):
        f = self.active_form()
        st = f.dump() if f else {"screen": None}
        st["forms"] = [x.screen for x in self.forms]
        st["bars"] = {n: [list(it[1:7]) for it in b.items] for n, b in self.bars.items()}
        st["qr_settings"] = dict(self.qr_settings)
        st["db"] = self.db.path
        tmp = self.state_file + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fp:
            json.dump(st, fp, ensure_ascii=False, indent=1)
        os.replace(tmp, self.state_file)
        return 1

    # ------------------------------------------------------------ 메시지 루프
    def owner_form(self, hwnd):
        h = w.hv(hwnd)
        while h:
            obj = core.WINDOWS.get(h)
            from .form import FormBase

            if isinstance(obj, FormBase):
                return obj
            h = w.hv(w.GetParent(h))
        return None

    def pre_translate(self, msg) -> bool:
        if msg.message == w.WM_KEYDOWN and msg.wParam in (w.VK_TAB, w.VK_ESCAPE):
            form = self.owner_form(msg.hwnd)
            if form is None:
                return False
            if msg.wParam == w.VK_ESCAPE:
                from .form import SearchPopup

                from .form import SettingsPopup

                if isinstance(form, (SearchPopup, SettingsPopup)):
                    form.cancel()
                    return True
                return False
            order = [c for c in form.tab_order() if form.is_reachable(c)]
            if not order:
                return True
            cur = w.hv(msg.hwnd)
            idx = next((i for i, c in enumerate(order) if c.hwnd == cur or w.IsChild(c.hwnd, cur)), -1)
            back = w.GetKeyState(w.VK_SHIFT) < 0
            nxt = order[(idx + (-1 if back else 1)) % len(order)]
            w.SetFocus(nxt.hwnd)
            if nxt.kind == "text":
                w.SendMessageW(nxt.hwnd, w.EM_SETSEL, 0, -1)
            return True
        return False

    def loop(self, until):
        msg = w.MSG()
        while not until():
            r = w.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if r == 0:
                w.PostQuitMessage(msg.wParam)
                return
            if r == -1:
                return
            if self.mdiclient and w.TranslateMDISysAccel(self.mdiclient, ctypes.byref(msg)):
                continue
            try:
                if self.pre_translate(msg):
                    continue
            except Exception:
                core.log_exc()
            w.TranslateMessage(ctypes.byref(msg))
            w.DispatchMessageW(ctypes.byref(msg))


def parse_args(argv=None) -> Options:
    p = argparse.ArgumentParser(prog="mockapp", description="Fiti 접근 난이도를 재현한 모의 업무 프로그램")
    p.add_argument("--screen", default="il_general", choices=["general", "il_general", "none"])
    p.add_argument("--db", default="")
    p.add_argument("--no-grid-copy", action="store_true")
    p.add_argument("--strict-hittest", action="store_true")
    p.add_argument("--state-file", default="")
    p.add_argument("--title-suffix", default="")
    p.add_argument("--no-appwindow", action="store_true", help="본 창에 WS_EX_APPWINDOW를 주지 않음(시험용)")
    p.add_argument("--show", default="normal", choices=["normal", "noactivate", "minimized"],
                   help="시작 창 상태(시험용): 보통 / 앞으로 나오지 않음 / 화면을 연 뒤 최소화")
    a = p.parse_args(argv)
    return Options(a.screen, a.db, not a.no_grid_copy, a.strict_hittest, a.state_file, a.title_suffix,
                   not a.no_appwindow, a.show)


def main(argv=None):
    opts = parse_args(argv)
    return App(opts).run()


if __name__ == "__main__":
    sys.exit(main())

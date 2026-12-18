"""자동화 워커: Named Pipe JSON-RPC 서버.

GUI(일반 권한)와 분리된 프로세스로, 대상 프로그램과 같은 권한·비트수로 실행한다.
요청:  {"jsonrpc": "2.0", "id": 1, "method": "call_tool", "params": {"name": ..., "args": {...}}}
응답:  {"jsonrpc": "2.0", "id": 1, "result": {...}}  또는  {"jsonrpc": "2.0", "id": 1, "error": {"code":..., "message":...}}
메서드: ping, status, attach, attach_generic(화면 지도 없는 일반 모드), detect_adapter, call_tool, list_tools, issue_approval, stop, resume, shutdown,
        pick_candidates, identify_at, register_temp, clear_temp (대상 지정용, GUI만 부름. 도구 목록에는 없음)
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import threading
from multiprocessing.connection import Client, Listener
from pathlib import Path

from . import win32 as w
from .clipcopy import ClipKeeper
from .picking import Picker
from .safety import ActionLog, Approvals, StopSwitch
from .generic import GenericToolbox, TOOL_SPECS as GENERIC_SPECS
from .screenmap import load_app
from .tools import TOOL_SPECS, Toolbox
from ..web.tools import TOOL_SPECS as WEB_SPECS
from .excel import TOOL_SPECS as XL_SPECS
from .com import TOOL_SPECS as COM_SPECS
from .outlook import TOOL_SPECS as MAIL_SPECS


class Worker:
    def __init__(self, app="mockapp", log_dir="default", hotkey=True):
        log = ActionLog() if log_dir == "default" else ActionLog(Path(log_dir) if log_dir else None)
        self.stop = StopSwitch()
        w.set_stop_event(self.stop.event)  # 긴 대기가 중지 신호에 바로 반응하게
        self.tools = Toolbox(load_app("mockapp" if app == "generic" else app), log=log, approvals=Approvals(), stop=self.stop)
        self.picker = Picker(self.tools)
        self.generic = GenericToolbox(log=log, approvals=self.tools.approvals, stop=self.stop)
        self.mode = "mapped"  # attach_generic을 부르면 "generic"(화면 지도 없는 일반 모드), attach_web이면 "web"(브라우저 확장)
        self.web_bridge = None
        self.web = None
        self.browser_root = None  # 내 브라우저 연결 (port, path, Cdp): 허용 창은 연결할 때만 뜨므로 창들이 함께 쓴다
        self.browser_webs = {}  # 내 브라우저의 창(hwnd) → WebToolbox
        self.use_hotkey = bool(hotkey)
        self.xl = None  # 엑셀 COM 도구 모음(attach_excel)
        self.allow_excel_code = True  # 설정 allow_excel_code(GUI가 set_excel_options로 바꿈)
        self.xl_auto_cells = 50  # 설정 xl_auto_cells: xl_plan이 승인 없이 바로 쓰는 빈 칸 수 상한
        self.allow_web_code = True  # 설정 allow_web_code(web_run)
        self.allow_com_code = True  # 설정 allow_com_code(com_run)
        self.com = None  # 워드·파워포인트·원노트 COM 코드 실행(일반 모드 창이 그 프로그램일 때)
        self.clip = ClipKeeper()  # 프로그램 사이 복사(win_paste_from)에서 이 워커가 원본일 때 맡아 두는 사용자 클립보드(워커 안에서만)
        self.lock = threading.Lock()
        self.hotkey = self.stop.start_hotkey() if hotkey else False
        self.running = True

    # ------------------------------------------------------------ 메서드
    def m_ping(self):
        return {"pong": True}

    def m_status(self):
        if self.mode == "web":
            b = self.web_bridge
            return {"attached": bool(b and b.connected), "mode": "web", "extension": b.info() if b else {}, "tab": self.web.tab,
                    "stopped": self.stop.stopped, "hotkey": self.hotkey, "admin": bool(w.IsUserAnAdmin()),
                    "bits": 64 if sys.maxsize > 2 ** 32 else 32, "python": platform.python_version(), "worker_pid": os.getpid()}
        if self.mode == "excel":
            hw = self.xl.hwnd if self.xl else 0
            return {"attached": bool(hw and w.IsWindow(hw)), "mode": "excel", "frame": hw, "title": w.caption(hw) if hw else "",
                    "stopped": self.stop.stopped, "hotkey": self.hotkey, "admin": bool(w.IsUserAnAdmin()),
                    "bits": 64 if sys.maxsize > 2 ** 32 else 32, "python": platform.python_version(), "worker_pid": os.getpid()}
        if self.mode == "generic":
            g = self.generic
            return {"attached": bool(g.frame and w.IsWindow(g.frame)), "frame": g.frame, "pid": g.pid,
                    "title": w.caption(g.frame) if g.frame else "", "stopped": self.stop.stopped, "mode": "generic",
                    "hotkey": self.hotkey, "admin": bool(w.IsUserAnAdmin()), "bits": 64 if sys.maxsize > 2 ** 32 else 32,
                    "python": platform.python_version(), "worker_pid": os.getpid(), "allow_foreground": g.allow_real}
        s = self.tools.s
        return {"attached": bool(s.frame and w.IsWindow(s.frame)), "frame": s.frame, "pid": s.pid,
                "title": w.caption(s.frame) if s.frame else "", "stopped": self.stop.stopped,
                "hotkey": self.hotkey, "admin": bool(w.IsUserAnAdmin()), "bits": 64 if sys.maxsize > 2 ** 32 else 32,
                "python": platform.python_version(), "worker_pid": os.getpid(),
                "allow_foreground": self.tools.allow_foreground}

    def m_attach(self, hwnd=None, title_contains=None, screenmap=None):
        if screenmap:
            self.tools.map = load_app(screenmap)
            self.tools.s.map = self.tools.map
        frame = self.tools.s.attach(hwnd, title_contains)
        self.tools.map.clear_temp()  # 새로 연결하면 사용자가 지정해 둔 임시 칸은 버린다
        res = {"frame": frame, "title": w.caption(frame), "pid": self.tools.s.pid}
        target_admin = w.is_elevated(self.tools.s.pid)
        res["target_admin"] = target_admin
        if target_admin and not w.IsUserAnAdmin():
            res["warning"] = "대상 프로그램이 관리자 권한입니다. 일반 권한 워커로는 입력이 막힙니다(관리자 워커 필요)."
        return res

    def m_attach_generic(self, hwnd, backup_dir=None):
        """화면 지도가 없는 창을 일반 모드로 연결한다(명세: doc/specs/adapters.md).
        워드·파워포인트·원노트 창이면 COM 코드 실행(com_state·com_run)도 함께 준비한다(그 창의 프로세스에 묶음, 명세: tools.md)."""
        from .adapters import exe_name
        from .com import ComToolbox, kind_of

        with self.lock:
            res = self.generic.attach(int(hwnd))
            self.mode = "generic"
            exe = exe_name(int(hwnd)).lower()
            kind = kind_of(exe)
            if exe == "outlook.exe":  # 아웃룩은 코드 실행 없이 정해진 메일 도구만(T4)
                from .outlook import OutlookToolbox

                self.com = OutlookToolbox(int(hwnd), log=self.generic.log, approvals=self.generic.approvals, stop=self.stop)
                res["com"] = "outlook"
                return res
            self.com = (ComToolbox(int(hwnd), kind, log=self.generic.log, approvals=self.generic.approvals, stop=self.stop,
                                   backup_dir=backup_dir, allow_code=self.allow_com_code) if kind else None)
            if kind:
                res["com"] = kind
            return res

    def m_attach_web(self, wait=0.0, allow_screenshots=True):
        """브라우저 확장으로 웹 탭을 조작하는 모드. 확장이 `wait`초 안에 연결되면 web 모드가 되고, 아니면 connected=false(모드 그대로).

        브리지(파이프 서버)는 한 번 시작하면 계속 열어 둔다: 확장의 호스트가 나중에 붙을 수 있다.
        """
        from ..web.bridge import WebBridge
        from ..web.tools import WebToolbox

        with self.lock:
            if self.web_bridge is None:
                self.web_bridge = WebBridge()
                self.web_bridge.start()
                self.web = WebToolbox(self.web_bridge, log=self.tools.log, approvals=self.tools.approvals, stop=self.stop,
                                      allow_screenshots=bool(allow_screenshots))
            self.web.allow_screenshots = bool(allow_screenshots)
            self.web.allow_code = self.allow_web_code
        connected = self.web_bridge.wait_connected(float(wait))
        if not connected:
            return {"connected": False, "adapter": "브라우저 확장 미연결"}
        with self.lock:
            self.mode = "web"
        info = self.web_bridge.info()
        return {"connected": True, "extension": info, "title": "브라우저 (%s)" % (info.get("browser") or "?"),
                "adapter": "브라우저 확장(DOM, 정확도 높음)", "generic": True, "web": True}

    def m_attach_cdp(self, port, allow_screenshots=True):
        """앱이 띄운 전용 브라우저(원격 제어 포트)에 연결해 web 모드로 쓴다. 명세: doc/WEB_BROWSER.md"""
        from ..web.cdp import CdpBridge
        from ..web.tools import WebToolbox

        with self.lock:
            if self.web_bridge is not None:
                self.web_bridge.close()
            self.web_bridge = CdpBridge(int(port))
            if not self.web_bridge.wait_connected(5.0):
                self.web_bridge = None
                return {"connected": False, "adapter": "전용 브라우저에 연결하지 못했습니다"}
            self.web_bridge.stop_event = self.stop.event
            self.web = WebToolbox(self.web_bridge, log=self.tools.log, approvals=self.tools.approvals, stop=self.stop,
                                  allow_screenshots=bool(allow_screenshots))
            self.web.allow_code = self.allow_web_code
            self.mode = "web"
        info = self.web_bridge.info()
        return {"connected": True, "extension": info, "title": "웹 브라우저 (%s)" % info.get("browser"),
                "adapter": "전용 브라우저(페이지 요소를 직접 제어, 정확도 높음)", "generic": True, "web": True}

    def m_attach_mybrowser(self, port, path, hwnd, allow_screenshots=True, wait=90.0):
        """사용자의 평소 브라우저(허용 스위치를 켠 Chrome/Edge)에 붙어, **고른 창의 탭만** 웹 모드로 쓴다. 명세: doc/WEB_BROWSER.md
        브라우저에 처음 연결할 때만 허용 창이 뜨고 사용자가 누를 때까지(최대 wait초) 기다린다. 이미 열린 연결이 있으면
        같은 브라우저의 다른 창은 그 연결을 함께 쓴다."""
        import win32gui

        from ..web.cdp import BridgeError
        from ..web.mybrowser import MyBrowserBridge
        from ..web.tools import WebToolbox

        h = int(hwnd)
        bridge = MyBrowserBridge(int(port), str(path), title_fn=lambda: win32gui.GetWindowText(h),
                                 rect_fn=lambda: win32gui.GetWindowRect(h),
                                 front_fn=lambda: win32gui.GetForegroundWindow() == h)
        bridge.stop_event = threading.Event()  # 앞서 누른 중지가 사용자의 창 추가를 막지 않게(도구 실행은 아래에서 다시 묶는다)
        key = (int(port), str(path))
        try:
            if self._browser_open(*key, probe=True):
                bridge.use_connection(self.browser_root[2])
            else:
                self._drop_browser()
                bridge.open(float(wait))
                self.browser_root = (*key, bridge.connection)
                for old in self.browser_webs.values():  # 같은 브라우저에 다시 붙었으면 앞서 고른 창들도 되살린다
                    if (old.bridge.port, old.bridge.ws_path) == key:
                        old.bridge.use_connection(bridge.connection)
            bridge.owns_connection = False  # 연결은 워커가 끊는다(창 고르기에 실패해도 허용받은 연결은 둔다)
            bridge._select_window()
        except BridgeError as e:
            bridge.close()
            return {"connected": False, "error": e.code, "adapter": e.message}
        bridge.stop_event = bridge.connection.stop_event = self.stop.event
        with self.lock:
            previous = self.browser_webs.get(h)
            if previous is not None:
                previous.bridge.close()
            self.web_bridge = bridge
            self.web = self.browser_webs[h] = WebToolbox(bridge, log=self.tools.log, approvals=self.tools.approvals, stop=self.stop,
                                                         allow_screenshots=bool(allow_screenshots))
            self.web.allow_code = self.allow_web_code
            self.mode = "web"
            if self.use_hotkey and not self.hotkey:
                self.hotkey = self.stop.start_hotkey()
        info = bridge.info()
        return {"connected": True, "extension": info, "title": "내 브라우저 (%s)" % info.get("browser"),
                "adapter": "내 브라우저(로그인 그대로, 고른 창의 탭만)", "generic": True, "web": True}

    def m_detach_window(self, window):
        """내 브라우저의 창 하나를 뺀다. 연결은 남긴다(다시 고를 때 허용 창이 뜨지 않게)."""
        with self.lock:
            web = self.browser_webs.pop(int(window), None)
            if web is not None:
                web.bridge.close()
            if not self.browser_webs and self.hotkey:
                self.stop.close()  # 창이 없는 워커가 비상정지 단축키를 붙들고 있으면 다른 워커가 쓰지 못한다
                self.hotkey = False
        return {"windows": len(self.browser_webs)}

    def m_browser_state(self, port, path):
        """허용받은 연결이 살아 있는지(읽기 전용, 브라우저에 아무것도 보내지 않는다)."""
        return {"open": self._browser_open(int(port), str(path))}

    def _browser_open(self, port: int, path: str, probe: bool = False) -> bool:
        if self.browser_root is None or self.browser_root[:2] != (port, path):
            return False
        root = self.browser_root[2]
        if root.ws.closed:
            return False
        if probe:  # 브라우저가 조용히 끊었을 수 있다: 한 번 물어본다
            try:
                root.stop_event = None
                root.call("Browser.getVersion", timeout=3)
            except Exception:  # noqa: BLE001
                return False
        return True

    def _drop_browser(self) -> None:
        if self.browser_root is not None:
            self.browser_root[2].close()
            self.browser_root = None

    def m_attach_excel(self, hwnd, backup_dir=None):
        """사용자가 고른 엑셀 창의 통합 문서에 COM으로 붙어 excel 모드로 쓴다. 명세: doc/specs/tools.md 엑셀 도구.
        붙지 못하면(제한된 보기·편집 중 등) connected=false와 이유를 돌려주고 모드는 그대로 둔다."""
        from .excel import ExcelToolbox

        xl = ExcelToolbox(hwnd=int(hwnd), log=self.tools.log, approvals=self.tools.approvals, stop=self.stop, backup_dir=backup_dir,
                          allow_code=self.allow_excel_code)
        xl.auto_cells = self.xl_auto_cells
        try:
            st = xl.call("xl_state")
        except Exception as e:  # noqa: BLE001
            return {"connected": False, "adapter": "엑셀에 붙지 못했습니다: %s" % e}
        if not st.get("ok"):
            return {"connected": False, "adapter": st.get("error", {}).get("message", "엑셀에 붙지 못했습니다")}
        with self.lock:
            self.xl = xl
            self.mode = "excel"
        wbk = st["workbook"]
        return {"connected": True, "title": "엑셀: %s" % wbk["name"], "workbook": wbk["name"], "sheets": [x["name"] for x in st["sheets"]],
                "protected_view": st.get("protected_view", False), "adapter": "엑셀 COM(통합 문서를 직접 읽고 씀, 정확도 높음)", "generic": True, "excel": True}

    def m_set_code_options(self, excel=None, web=None, com=None, xl_auto_cells=None):
        """사용자 설정: AI가 쓴 코드 실행 허용(엑셀 xl_run · 웹 web_run · COM com_run). GUI만 부르는 특권 메서드."""
        if excel is not None:
            self.m_set_excel_options(bool(excel))
        if xl_auto_cells is not None:
            self.xl_auto_cells = max(0, int(xl_auto_cells))
            if getattr(self, "xl", None) is not None:
                self.xl.auto_cells = self.xl_auto_cells
        if web is not None:
            self.allow_web_code = bool(web)
            for wt in {id(x): x for x in [self.web, *getattr(self, "browser_webs", {}).values()] if x is not None}.values():
                wt.allow_code = self.allow_web_code
        if com is not None:
            self.allow_com_code = bool(com)
            if getattr(self, "com", None) is not None:
                self.com.allow_code = self.allow_com_code
        return {"excel": self.allow_excel_code, "web": self.allow_web_code, "com": self.allow_com_code}

    def m_set_excel_options(self, allow_code=True):
        """사용자 설정: 엑셀 코드 실행(xl_run) 허용. GUI만 부르는 특권 메서드(에이전트 도구 목록에는 없음)."""
        self.allow_excel_code = bool(allow_code)
        if getattr(self, "xl", None) is not None:
            self.xl.allow_code = self.allow_excel_code
        return {"allow_code": self.allow_excel_code}

    def m_detect_adapter(self, hwnd):
        """창 하나의 조작 방식 판정(읽기 전용). GUI가 연결 전에 정확도를 보여 줄 때 쓴다."""
        from .adapters import detect_adapter

        return detect_adapter(int(hwnd))

    def m_web_edit(self, op, args=None, window=None):
        """편집 전 백업(4차 F9): 실행층의 백업과 사용자가 누른 [자동 되돌리기]. AI 도구 목록에는 없다(call_tool로는 못 부른다)."""
        with self.lock:
            if window is not None:
                web = self.browser_webs.get(int(window))
            else:
                web = self.web if self.mode == "web" else None
            if web is None:
                return {"ok": False, "error": {"code": "no_window", "message": "그 브라우저 창은 더 이상 웹 모드로 연결돼 있지 않습니다."}}
            return web.edit(str(op), args or {})

    def m_call_tool(self, name, args=None, window=None):
        with self.lock:
            if window is not None:  # 연결을 함께 쓰는 내 브라우저: 어느 창의 도구인지
                web = self.browser_webs.get(int(window))
                if web is None:
                    return {"ok": False, "error": {"code": "no_window", "message": "그 브라우저 창은 더 이상 연결돼 있지 않습니다."}}
                return web.call(name, args or {})
            if self.mode == "web":
                return self.web.call(name, args or {})
            if self.mode == "excel":
                return self.xl.call(name, args or {})
            if self.mode == "generic":
                if str(name).startswith(("com_", "mail_")) and (getattr(self, "com", None) is None
                                                               or str(name).startswith("mail_") != (getattr(self.com, "label", "") == "아웃룩")):
                    return {"ok": False, "error": {"code": "unsupported", "message": "이 창에서는 쓸 수 없는 도구입니다: %s" % name}}
                if str(name).startswith(("com_", "mail_")):
                    if getattr(self, "com", None) is None:
                        return {"ok": False, "error": {"code": "unsupported", "message": "이 창은 COM 코드 실행 대상(워드·파워포인트·원노트)이 아닙니다."}}
                    return self.com.call(name, args or {})
                return self.generic.call(name, args or {})
            return self.tools.call(name, args or {})

    def m_clip_copy(self, window=None, select="current", item=None, keys_ok=True, approval=None):
        """프로그램 사이 복사(win_paste_from)의 원본 쪽: 이 워커의 창에서 복사한다. 실행층만 부른다(AI 도구 목록에 없음).
        사용자 클립보드는 이 워커 안에 맡아 두고, 결과에는 클립보드 순번과 형식의 종류 이름만 싣는다(내용은 싣지 않는다).
        되돌리기는 붙인 뒤 `clip_restore`로. 웹 모드·화면 지도 창은 지원하지 않는다(실행층이 먼저 거른다)."""
        with self.lock:
            if self.stop.stopped:
                return {"ok": False, "error": {"code": "stopped", "message": "비상정지 상태입니다. 사용자가 재개해야 합니다."}}
            if window is None and self.mode == "generic":
                return self.generic.clip_copy(self.clip, select, item, keys_ok, approval)
            if window is None and self.mode == "excel":
                return self.xl.clip_copy(self.clip, select, item, keys_ok, approval)
            return {"ok": False, "error": {"code": "unsupported", "message": "이 창에서는 복사해 붙이기의 원본으로 쓸 수 없습니다(일반 창·엑셀 창만)."}}

    def m_clip_restore(self, seq=None):
        """복사 뒤 사용자 클립보드를 되돌린다(항상 부른다). 지금 클립보드 순번이 우리 복사의 순번과 같을 때만 되돌리고, 그 사이 사용자가
        다른 것을 복사했으면 그대로 둔다. 맡은 것을 버린다. 워커 잠금을 잡지 않는다(도구 실행 중에도 되돌릴 수 있게)."""
        return self.clip.restore(None if seq is None else int(seq))

    def m_field_names(self):
        """현재 화면의 칸 이름(콘솔의 이름 맞추기용)."""
        _, sc = self.tools.s.current()
        return {"screen": sc.title, "fields": [[f.name, f.kind] for f in sc.fields if not f.hidden],
                "aliases": [a for f in sc.fields for a in f.aliases],
                "tabs": [t for ts in sc.tabsets.values() for t in ts.tabs],
                "toolbar": list(self.tools.map.toolbar.buttons) if self.tools.map.toolbar else []}

    # ---- 대상 지정(GUI가 부른다. AI 도구가 아님). 좌표는 물리 화면 픽셀. 명세: doc/specs/chat-ui.md 6장
    def _busy_lock(self):
        """도구가 오래 도는 중이면 마우스 이동 식별이 멈추지 않도록 짧게만 기다린다."""
        if not self.lock.acquire(timeout=2.0):
            raise RuntimeError("워커가 다른 작업 중입니다. 잠시 뒤 다시 시도하세요.")

    def m_pick_candidates(self, query=None, kind="any", with_image=False, max_side=900, limit=None):
        self._busy_lock()
        try:
            return self.picker.candidates(query, kind, bool(with_image), int(max_side), limit)
        finally:
            self.lock.release()

    def m_identify_at(self, x, y):
        self._busy_lock()
        try:
            return self.picker.identify_at(x, y)
        finally:
            self.lock.release()

    def m_register_temp(self, id, name, kind=None):  # noqa: A002
        self._busy_lock()
        try:
            return self.picker.register_temp(id, name, kind)
        finally:
            self.lock.release()

    # ---- 화면 지도 학습(S6): 지정한 이름 저장·삭제·목록. GUI/실행층만 부른다(AI 도구 아님)
    def m_persist_temp(self, name, target="field", danger=None):
        """임시로 지정한 칸(또는 도구 모음 이름)을 learned 파일에 저장한다. 위험 표시(danger)도 바꿀 수 있다."""
        from ..knowledge import learned as L

        self._busy_lock()
        try:
            if target == "toolbar":
                p = L.persist_toolbar(self.tools.map, name, danger)
            else:
                _, sc = self.tools.s.current()
                p = L.persist_field(self.tools.map, sc, name, danger)
            return {"ok": True, "name": name, "path": str(p)}
        except L.LearnError as e:
            return {"ok": False, "error": e.code, "message": str(e)}
        finally:
            self.lock.release()

    def m_forget_learned(self, name, target="field"):
        from ..knowledge import learned as L

        self._busy_lock()
        try:
            if target == "toolbar":
                tbar = self.tools.map.toolbar
                b = tbar.buttons.get(name) if tbar else None
                if b is None or not (b.learned or b.temp):
                    return {"ok": False, "error": "not_learned", "message": "원래 있던 도구 모음 이름이라 지울 수 없습니다."}
                del tbar.buttons[name]
                ap = Path(self.tools.map.base_dir or "") / "learned" / "_app.yaml"
                if ap.is_file():
                    import yaml
                    from .screenmap import dump_yaml

                    doc = yaml.safe_load(ap.read_text(encoding="utf-8")) or {}
                    (doc.get("toolbar") or {}).pop(name, None)
                    ap.write_text(dump_yaml(doc), encoding="utf-8")
                return {"ok": True, "name": name}
            _, sc = self.tools.s.current()
            L.forget_field(self.tools.map, sc, name)
            return {"ok": True, "name": name}
        except L.LearnError as e:
            return {"ok": False, "error": e.code, "message": str(e)}
        finally:
            self.lock.release()

    def m_list_learned(self):
        from ..knowledge import learned as L

        return {"items": L.list_learned(self.tools.map)}

    def m_clear_temp(self):
        self._busy_lock()
        try:
            return self.picker.clear_temp()
        finally:
            self.lock.release()

    def m_list_tools(self):
        specs = (WEB_SPECS if self.mode == "web" else XL_SPECS if self.mode == "excel"
                 else (list(GENERIC_SPECS) + (([] if getattr(self, "com", None) is None
                                               else list(MAIL_SPECS) if getattr(self.com, "label", "") == "아웃룩" else list(COM_SPECS))))
                 if self.mode == "generic" else TOOL_SPECS)
        return [{"name": n, "description": d, "input_schema": s} for n, d, s in specs]

    def m_issue_approval(self, action, screen=None):
        """사용자 승인 후 GUI/콘솔이 부르는 특권 메서드. 에이전트 도구 목록에는 없다."""
        if self.mode in ("generic", "web", "excel") or str(action).startswith("dialog:"):
            screen = ""  # 팝업 버튼은 화면에 묶지 않는다(answer_dialog는 팝업 제목·버튼 이름으로 검사)
        if screen is None:
            try:
                screen = self.tools.s.current()[1].screen
            except Exception:  # noqa: BLE001
                screen = ""
        return {"token": self.tools.approvals.issue(action, screen), "ttl": self.tools.approvals.ttl}

    def m_set_allow_foreground(self, allow: bool, once: bool = False):
        """사용자 설정: 메시지 방식이 안 통할 때 대상 창을 맨 앞으로 가져와 실제 키 입력을 써도 되는지.

        GUI/콘솔만 부르는 특권 메서드(에이전트 도구 목록에는 없음). 기본은 금지.
        once=True는 실행층이 요청 동안 한 번 켠 것이다: real=true로 다시 부른 호출과 예전부터 허용을 보던 길에만 쓰이고, 워커가 스스로 실제
        입력으로 넘어가는 통로 사다리(5차 G10)는 사용자 설정(once 없이 준 값)만 본다.
        """
        self.tools.allow_foreground = bool(allow)
        self.generic.allow_real = bool(allow)
        if not once:
            self.generic.real_setting = bool(allow)
        return {"allow_foreground": self.tools.allow_foreground}

    def m_set_allow_paste(self, allow: bool):
        """사용자 설정: 긴 글을 실제 입력할 때 클립보드 붙여넣기를 써도 되는지. GUI만 부르는 특권 메서드(기본 허용)."""
        self.generic.allow_paste = bool(allow)
        return {"allow_paste": self.generic.allow_paste}

    def m_set_channel_hints(self, hints=None):
        """통로 기억(5차 G10): 실행층이 이 프로그램에 맞춰 준 통로 순서 힌트. 순서만 바꾸고 승인·비밀번호 칸 검사와는 무관하다.
        실제 입력은 실제 입력이 허용됐을 때만 앞당긴다(워커가 다시 본다)."""
        clean: dict = {}
        for kind, per in (hints or {}).items() if isinstance(hints, dict) else ():
            if kind not in ("type", "select", "click") or not isinstance(per, dict):
                continue
            for ctl, h in list(per.items())[:200]:
                if isinstance(h, dict):
                    clean.setdefault(kind, {})[str(ctl)[:80]] = {
                        k: [c for c in h.get(k) or () if c in ("message", "uia", "real")] for k in ("first", "last", "known")}
        self.generic.channel_hints = clean
        return {"kinds": sorted(clean)}

    def m_real_input_state(self):
        """지금 실제 키보드·마우스 입력 중인지(읽기 전용, 잠금 없이 즉시). GUI가 '건드리지 마세요' 띠에 쓴다."""
        return {**w.real_input_state(), "hotkey": self.stop.presses}

    def m_esc_down(self):
        """Esc가 눌려 있는가(읽기 전용, 잠금 없이). 관리자 창이 앞에 있으면 앱이 볼 수 없어 관리자 워커에게 묻는다. 다른 키는 알려 주지 않는다."""
        return {"down": bool(w.GetAsyncKeyState(0x1B) & 0x8000)}

    def m_focus_rects(self, hint=None):
        """진행 칸 강조용 위치(읽기 전용, 잠금 없이 즉시). GUI가 제어 연결로 부른다. 명세: doc/specs/chat-ui.md"""
        from .focus import focus_rects

        return focus_rects(self, hint or {})

    def m_stop(self, reason="요청"):
        self.stop.stop(reason)
        return {"stopped": True}

    def m_resume(self):
        self.stop.resume()
        return {"stopped": False}

    def m_shutdown(self):
        self.running = False
        if self.web_bridge is not None:
            self.web_bridge.close()
        self._drop_browser()
        return {"bye": True}

    # ------------------------------------------------------------ 처리
    def handle(self, req: dict) -> dict:
        rid = req.get("id")
        method = req.get("method", "")
        fn = getattr(self, "m_" + method, None)
        if fn is None:
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": "없는 메서드: %s" % method}}
        try:
            return {"jsonrpc": "2.0", "id": rid, "result": fn(**(req.get("params") or {}))}
        except Exception as e:  # noqa: BLE001
            code = getattr(e, "code", None) or type(e).__name__
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": str(e)}}


def read_authkey(path: str) -> bytes:
    p = Path(path)
    key = p.read_bytes()
    try:
        p.unlink()  # 한 번 읽고 지운다
    except OSError:
        pass
    return key


def serve(pipe: str, authkey_file: str, app: str = "mockapp", log_dir="default", hotkey=True, connect=False) -> int:
    """connect=True: 앱이 만든 파이프에 워커가 접속한다(관리자 워커 — 관리자 쪽 파이프는 일반 권한 앱이 못 연다)."""
    worker = Worker(app, log_dir, hotkey)
    authkey = read_authkey(authkey_file)
    listener = None if connect else Listener(pipe, family="AF_PIPE", authkey=authkey)

    def client(conn):
        with conn:
            while worker.running:
                try:
                    raw = conn.recv_bytes(16 * 1024 * 1024)
                except (EOFError, OSError):
                    return
                try:
                    req = json.loads(raw.decode("utf-8"))
                    res = worker.handle(req) if isinstance(req, dict) else None
                except ValueError:
                    res = None
                if res is None:
                    res = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "JSON 형식 오류"}}
                conn.send_bytes(json.dumps(res, ensure_ascii=False, default=str).encode("utf-8"))
                if not worker.running:
                    if listener is None:
                        return
                    try:  # accept()에서 기다리는 주 스레드를 깨운다
                        Client(pipe, family="AF_PIPE", authkey=authkey).close()
                    except Exception:  # noqa: BLE001
                        pass
                    return

    threads = []
    try:
        if listener is None:
            main_conn = Client(pipe, family="AF_PIPE", authkey=authkey)
            control_conn = Client(pipe, family="AF_PIPE", authkey=authkey)
            threading.Thread(target=client, args=(control_conn,), daemon=True).start()
            client(main_conn)  # 주 연결이 끊기면(앱 종료) 워커도 끝낸다
            return 0
        while worker.running:
            try:
                conn = listener.accept()
            except Exception:  # noqa: BLE001  잘못된 인증 등
                continue
            t = threading.Thread(target=client, args=(conn,), daemon=True)
            t.start()
            threads.append(t)
            threads = [x for x in threads if x.is_alive()]
            if not worker.running:
                break
    finally:
        worker.stop.close()
        if worker.web_bridge is not None:
            worker.web_bridge.close()
        worker._drop_browser()
        if listener is not None:
            listener.close()
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="easywinwork worker")
    p.add_argument("--pipe", required=True)
    p.add_argument("--authkey-file", required=True)
    p.add_argument("--app", default="mockapp")
    p.add_argument("--no-hotkey", action="store_true")
    p.add_argument("--connect", action="store_true")
    a = p.parse_args(argv)
    return serve(a.pipe, a.authkey_file, a.app, hotkey=not a.no_hotkey, connect=a.connect)


if __name__ == "__main__":
    sys.exit(main())

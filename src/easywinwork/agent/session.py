"""대화 세션 조립(Qt 없음): 대상 창마다 워커를 띄우고, 도구 실행층과 AI 연결(Runner)을 만든다.

콘솔 채팅(chat.py)과 GUI(app/)가 같이 쓴다. 대상은 중간에 바꿀 수 있다(바꾸면 Runner를 새로 만든다).
"""
from __future__ import annotations

import contextlib
from pathlib import Path
from typing import Any

import yaml

from ..automation.client import WorkerClient, WorkerError, launch_worker
from ..automation.screenmap import MAPS_DIR
from .settings import Settings
from .toolexec import Target, ToolExecutor
from .types import UserIO


def known_apps(maps_dir: Path = MAPS_DIR) -> dict[str, dict]:
    """화면 지도가 있는 앱 목록: {앱 id: app.yaml의 match(class, title_contains …)}."""
    out: dict[str, dict] = {}
    if not maps_dir.is_dir():
        return out
    for d in sorted(maps_dir.iterdir()):
        f = d / "app.yaml"
        if f.is_file():
            try:
                raw = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
            except (OSError, yaml.YAMLError):
                continue
            out[d.name] = {"title": raw.get("title", d.name), "match": raw.get("match") or {}}
    return out


WEB_WAIT = 3.0  # 브라우저 창을 대상으로 고를 때 확장이 연결되기를 기다리는 시간(초). 호스트는 0.5초마다 브리지를 찾는다


def is_browser_window(hwnd: int) -> bool:
    """창이 브라우저 프로그램(chrome·edge 등)의 것인가. 판정에 실패하면 아니다."""
    try:
        from ..automation.adapters import BROWSER_EXE, exe_name

        return exe_name(int(hwnd)) in BROWSER_EXE
    except Exception:  # noqa: BLE001
        return False


def is_excel_window(hwnd: int) -> bool:
    """창이 엑셀(excel.exe)의 것인가. 판정에 실패하면 아니다."""
    try:
        from ..automation.adapters import exe_name

        return (exe_name(int(hwnd)) or "").lower() == "excel.exe"
    except Exception:  # noqa: BLE001
        return False


def browser_kind(hwnd: int) -> str | None:
    """창이 Chrome이면 "chrome", Edge이면 "edge", 그 밖에는 None. (내 브라우저에 연결할 수 있는 브라우저만)"""
    try:
        from ..automation.adapters import exe_name

        n = (exe_name(int(hwnd)) or "").lower()
    except Exception:  # noqa: BLE001
        return None
    return "chrome" if n == "chrome.exe" else "edge" if n == "msedge.exe" else None


def find_app_for_window(cls: str, title: str, maps_dir: Path = MAPS_DIR) -> str | None:
    """창(클래스·제목)에 맞는 화면 지도 앱 id. 없으면 None(일반 모드는 아직 없음)."""
    for app, info in known_apps(maps_dir).items():
        m = info["match"]
        if m.get("class") and m["class"] != cls:
            continue
        if m.get("title_contains") and m["title_contains"] not in title:
            continue
        if m.get("title") and m["title"] != title:
            continue
        if m.get("class") or m.get("title_contains") or m.get("title"):
            return app
    return None


class AgentSession:
    def __init__(self, io: UserIO, settings: Settings | None = None):
        self.io = io
        self.settings = settings or Settings()
        self.targets: list[Target] = []
        self.clients: list[WorkerClient] = []
        self.last_excel_note = ""  # 엑셀 COM 연결이 안 돼 일반 모드로 넘어갔을 때의 이유(GUI 안내용)
        self.rules = None  # RuleStore(GUI·콘솔이 설정). 없으면 규칙 사전 기능을 끈다
        self.conversation_name = ""
        self.execu: ToolExecutor | None = None  # 동적 모드(GUI)에서만: 창을 더하고 빼도 유지되는 실행층
        self.on_windows_changed = None  # AI가 request_window로 창을 더했을 때 GUI에 알리는 콜백(없어도 됨)
        self.attach_store = None  # 대화 단위 첨부 작업 폴더(AttachmentStore). attachments()가 처음 부를 때 만든다
        self.code_runner = None  # 제한 실행기(PythonRunner)

    # ------------------------------------------------------------ 첨부(대화 단위 작업 폴더)
    def attachments(self):
        """이 대화의 첨부 저장소. 없으면 만든다. 대화가 바뀌면 reset_attachments()로 비운다."""
        if self.attach_store is None:
            import time
            import uuid

            from .attach_store import DEFAULT_ROOT, AttachmentStore
            from .pyrun import PythonRunner

            self.attach_store = AttachmentStore(DEFAULT_ROOT / ("%d-%s" % (int(time.time()), uuid.uuid4().hex[:6])))
            self.code_runner = PythonRunner(self.attach_store.root)
        return self.attach_store

    def reset_attachments(self) -> None:
        """대화가 바뀔 때: 첨부 사본을 지운다(AI 쪽 기억도 같이 비워지므로 알린 개수도 0으로)."""
        if self.attach_store is not None:
            self.attach_store.clear()
        if self.execu is not None:
            self.execu._announced = 0
            self.execu.reset_approvals()

    # ------------------------------------------------------------ 여러 창(GUI)
    @staticmethod
    def catalogs() -> dict[str, list[dict]]:
        """방식별 도구 목록(워커를 띄우지 않고 읽는다). 동적 모드의 도구 목록은 이것을 합쳐 한 번만 정한다."""
        from ..automation.generic import TOOL_SPECS as G
        from ..automation.tools import TOOL_SPECS as M
        from ..automation.excel import TOOL_SPECS as X
        from ..web.tools import TOOL_SPECS as W

        def conv(specs):
            return [{"name": n, "description": d, "input_schema": sc} for n, d, sc in specs]

        return {"mapped": conv(M), "generic": conv(G), "web": conv(W), "excel": conv(X)}

    @staticmethod
    def window_name(hwnd: int, app: str | None = None) -> str | None:
        if app:
            return app
        try:
            from ..winpick.wininfo import window_info

            stem = window_info(int(hwnd)).exe_name
            if stem.startswith("("):
                return None
            return stem[:-4] if stem.lower().endswith(".exe") else stem
        except Exception:  # noqa: BLE001
            return None

    @staticmethod
    def display_name(title: str, program: str | None) -> str:
        """창 이름 = '창 제목 — 프로그램'. 열린 창 목록(@·창 추가)에 보이는 글과 같아서, 입력창의 @이름·칩·AI가 모두 같은 말을 쓴다.
        제목이 길면 줄이고, 제목이 없으면 프로그램 이름만, 제목에 이미 프로그램 이름이 들어 있으면 제목만 쓴다."""
        t = " ".join((title or "").split())
        if len(t) > 28:
            t = t[:27].rstrip() + "…"
        prog = (program or "").strip()
        if not t:
            return prog or "프로그램"
        if not prog or prog.casefold() in t.casefold():
            return t
        return "%s — %s" % (t, prog)

    def execu_label(self, t: Target) -> str:
        """화면에 보일 대상 이름(창 제목이 바뀌었으면 지금 제목). AI가 부르는 이름(t.name)은 그대로 둔다."""
        return ToolExecutor.label_of(None, t)

    def unique_name(self, base: str) -> str:
        base = (base or "프로그램").strip() or "프로그램"
        names = {t.name for t in self.targets}
        if base not in names:
            return base
        i = 2
        while "%s %d" % (base, i) in names:
            i += 1
        return "%s %d" % (base, i)

    def _register(self, t: Target) -> Target:
        t.name = self.unique_name(t.name)
        self.targets.append(t)
        if self.execu is not None:
            self.execu.add_target(t)
        return t

    def find_target(self, name: str) -> Target | None:
        return next((t for t in self.targets if t.name == name), None)

    def remove_target(self, name: str) -> bool:
        t = self.find_target(name)
        if t is None:
            return False
        self.targets = [x for x in self.targets if x is not t]
        self.clients = [c for c in self.clients if c is not t.client]
        try:
            t.client.close()
        except Exception:  # noqa: BLE001
            pass
        if self.execu is not None:
            self.execu.remove_target(name)
        return True

    def set_access(self, name: str, access: str) -> bool:
        t = self.find_target(name)
        if t is None:
            return False
        t.access = "read" if access == "read" else "write"
        if self.execu is not None:
            self.execu.set_access(name, t.access)
        return True

    # AI의 request_window 도구가 쓰는 창 서비스(ToolExecutor.windows)
    def candidates(self, hint: str = "") -> list[dict]:
        from ..winpick.wininfo import list_windows

        used = {t.hwnd for t in self.targets if t.hwnd}
        out = []
        for w in list_windows():
            if w.hwnd in used:
                continue
            label = "%s — %s" % (w.title or "(제목 없음)", w.exe_name)
            out.append({"id": w.hwnd, "label": label, "hit": bool(hint) and hint.casefold() in label.casefold()})
        out.sort(key=lambda c: not c["hit"])
        seen, uniq = set(), []
        for c in out:  # 같은 문구가 두 번이면 번호를 붙여 구별한다
            n = sum(1 for u in uniq if u["label"].split(" #")[0] == c["label"])
            if n:
                c["label"] += " #%d" % (n + 1)
            seen.add(c["label"]); uniq.append(c)
        return uniq

    def attach(self, hwnd: int, access: str = "write") -> dict:
        from ..winpick.wininfo import window_info

        w = window_info(int(hwnd))
        res = self.add_target(w.hwnd, find_app_for_window(w.cls, w.title), bool(w.needs_admin), title_hint=w.title, access=access)
        if self.on_windows_changed:
            try:
                self.on_windows_changed()
            except Exception:  # noqa: BLE001
                pass
        return {"name": res.get("name", ""), "description": (self.find_target(res.get("name", "")) or Target("", None)).description}

    # ------------------------------------------------------------ 대상
    def add_target(self, hwnd: int, app: str | None, elevated: bool = False, name: str | None = None,
                   title_hint: str = "", access: str = "write") -> dict[str, Any]:
        """창 하나를 대상으로 추가한다. 워커를 띄워 붙이고 attach 결과를 돌려준다.

        app이 None이면 화면 지도가 없는 프로그램으로 보고 **일반 모드**(doc/specs/adapters.md)로 연결한다.
        """
        old = next((t for t in self.targets if t.hwnd and t.hwnd == int(hwnd)), None)
        if old is not None:  # 이미 쓰는 창이면 새로 연결하지 않고 권한만 바꾼다
            self.set_access(old.name, access)
            return {"title": title_hint, "name": old.name, "access": old.access, "already": True}
        program = self.window_name(int(hwnd), app) or app or ""  # 프로그램 이름(화면 지도 앱 id 또는 exe 이름)
        if name is None:  # 창 이름은 '창 제목 — 프로그램'(열린 창 목록에 보이는 글과 같게)
            name = self.display_name(title_hint, program)
        generic = app is None
        web_client = None
        if generic and is_excel_window(hwnd):
            res = self._try_excel(hwnd, name, title_hint, elevated, access)
            if res is not None:
                return res
        browser_win = generic and is_browser_window(hwnd)
        if browser_win and self.settings.use_web_extension:
            web_client, web_res = self._try_web(hwnd, name, title_hint, elevated)
            if web_res is not None:
                web_res["name"] = self.targets[-1].name
                return web_res
        if self.settings.allowed_apps and (generic or app not in self.settings.allowed_apps):
            raise WorkerError({"code": "app_not_allowed",
                               "message": "설정의 '허용 앱 목록'에 없는 프로그램입니다: %s" % (app or title_hint)})
        client = web_client or launch_worker("admin" if elevated else "normal", "generic" if generic else app)
        try:
            res = client.request("attach_generic", hwnd=hwnd) if generic else client.request("attach", hwnd=hwnd)
            if browser_win:  # 평소 브라우저 창: 읽기 위주. 직접 조작은 전용 브라우저 버튼으로
                res["adapter"] = ("평소 브라우저는 읽기 위주(정확도 보통). 직접 조작하려면 상단 '웹 열기'로 전용 브라우저를 쓰세요. — "
                                  + str(res.get("adapter", "")))
        except Exception:
            client.close()
            raise
        self.clients.append(client)
        if self.settings.allow_real_input:
            client.request("set_allow_foreground", allow=True)
        title = res.get("title", title_hint)
        if generic:
            desc = "창 '%s' (일반 모드, 화면 지도 없음. 조작 방식: %s)" % (title, res.get("adapter", ""))
            t = self._register(Target(name or "프로그램", client, desc, generic=True, access=access, hwnd=int(hwnd), title=title,
                                      program=program))
        else:
            t = self._register(Target(name or app, client, "창 '%s' (화면 지도: %s)" % (title, app), access=access, hwnd=int(hwnd), title=title,
                                      program=program or app))
        res["name"], res["access"] = t.name, t.access
        if generic and is_excel_window(hwnd) and self.last_excel_note:
            res["warning"] = ("엑셀에 직접 붙지 못해 일반 모드(화면 읽기)로 연결했습니다: %s 셀 값을 정확히 읽고 쓰려면 문제를 해결한 뒤 창을 다시 추가하세요."
                              % self.last_excel_note)
        return res

    def _try_excel(self, hwnd: int, name: str | None, title_hint: str, elevated: bool, access: str):
        """엑셀 창: 통합 문서에 COM으로 붙으면 excel 모드 대상으로 넣고 결과를 돌려준다. 붙지 못하면(제한된 보기·편집 중·COM 없음)
        None을 돌려 일반 모드(접근성)로 넘어가며, 이유는 결과의 note에 남지 않으므로 last_excel_note에 둔다(GUI가 안내)."""
        self.last_excel_note = ""
        if self.settings.allowed_apps and "excel" not in [a.lower() for a in self.settings.allowed_apps]:
            return None
        client = launch_worker("admin" if elevated else "normal", "generic")
        try:
            r = client.request("attach_excel", hwnd=int(hwnd))
        except Exception as e:  # noqa: BLE001
            r = {"connected": False, "adapter": str(e)}
        if not r.get("connected"):
            self.last_excel_note = str(r.get("adapter") or "")
            client.close()
            return None
        self.clients.append(client)
        with contextlib.suppress(Exception):
            client.request("set_excel_options", allow_code=bool(self.settings.allow_excel_code))
        desc = ("엑셀 통합 문서 '%s' (엑셀 모드: COM으로 셀을 직접 읽고 씀, 화면 지도 없음. 시트: %s)"
                % (r.get("workbook", ""), ", ".join(r.get("sheets", [])[:12])))
        t = self._register(Target(name or "엑셀", client, desc, generic=True, excel=True, access=access, hwnd=int(hwnd),
                                  title=title_hint or r.get("title", ""), program="excel"))
        r["name"], r["access"] = t.name, t.access
        return r

    def _try_web(self, hwnd: int, name: str | None, title_hint: str, elevated: bool):
        """브라우저 창: 확장이 연결돼 있으면 web 모드로 대상에 넣는다. (워커 클라이언트, 결과 또는 None). 결과가 None이면
        워커는 일반 모드 연결에 그대로 쓴다(확장 없음·연결 실패)."""
        client = launch_worker("admin" if elevated else "normal", "generic")
        try:
            r = client.request("attach_web", wait=WEB_WAIT, allow_screenshots=bool(self.settings.allow_screenshots))
        except Exception:  # noqa: BLE001 - 확장 쪽 문제는 일반 모드로 돌아간다
            r = {"connected": False}
        if not r.get("connected"):
            return client, None
        self.clients.append(client)
        if self.settings.allow_real_input:
            client.request("set_allow_foreground", allow=True)
        desc = "브라우저 탭 (웹 모드: 확장으로 DOM을 읽고 조작, 화면 지도 없음. 브라우저: %s)" % ((r.get("extension") or {}).get("browser") or "?")
        self._register(Target(name or "브라우저", client, desc, generic=True, web=True, hwnd=int(hwnd), title="브라우저",
                              program="브라우저"))
        return client, r

    def connect_my_browser(self, hwnd: int, title_hint: str = "", wait: float = 90.0, status_fn=None) -> dict:
        """사용자의 평소 브라우저 창 하나를 로그인 그대로 웹 모드 대상으로 추가한다(고른 창의 탭만).

        브라우저의 허용 스위치가 켜져 있어야 한다(앱이 대신 켜지 않는다). 연결할 때 브라우저가 허용 창을 띄우므로
        사용자가 누를 때까지 최대 wait초 기다린다. 명세: doc/WEB_BROWSER.md
        """
        from ..web import mybrowser as MB

        old = next((t for t in self.targets if t.hwnd and t.hwnd == int(hwnd)), None)
        if old is not None:
            self.set_access(old.name, "write")
            return {"title": title_hint, "name": old.name, "access": old.access, "already": True}
        kind = browser_kind(hwnd)
        if kind is None:
            raise WorkerError({"code": "not_chrome_edge", "message": "Chrome 또는 Edge 창만 '내 브라우저에 연결'할 수 있습니다."})
        st = (status_fn or MB.status)(kind)
        if st["state"] != "ready":
            raise WorkerError({"code": "browser_not_ready", "state": st["state"],
                               "message": "%s에서 원격 디버깅 허용을 아직 켜지 않았거나 브라우저가 꺼져 있습니다(상태: %s)." % (st["name"], st["state"])})
        client = launch_worker("normal", "generic")
        try:
            res = client.request("attach_mybrowser", port=st["port"], path=st["path"], hwnd=int(hwnd),
                                 allow_screenshots=bool(self.settings.allow_screenshots), wait=float(wait))
            if not res.get("connected"):
                raise WorkerError({"code": res.get("error") or "browser_unreachable", "message": res.get("adapter", "내 브라우저에 연결하지 못했습니다")})
        except Exception:
            client.close()
            raise
        self.clients.append(client)
        if self.settings.allow_real_input:
            client.request("set_allow_foreground", allow=True)
        program = st["name"]
        desc = ("내 브라우저 창 (웹 모드: 로그인된 평소 브라우저에서 이 창의 탭만 페이지 요소(DOM)로 읽고 조작, 화면 지도 없음. 브라우저: %s)"
                % res.get("extension", {}).get("browser", program))
        t = self._register(Target(self.display_name(title_hint, program), client, desc, generic=True, web=True, access="write",
                                  hwnd=int(hwnd), title=title_hint, program=program))
        res["name"], res["access"] = t.name, t.access
        return res

    def open_web_browser(self, url: str | None = None) -> dict:
        """전용 브라우저(Edge/Chrome, 전용 프로필)를 띄우거나 재사용하고, 그 브라우저를 웹 모드 대상으로 추가한다.

        사용자의 평소 브라우저는 건드리지 않는다. 사내 시스템은 이 창에서 한 번 로그인하면 유지된다.
        """
        from ..web.browser import launch

        info = launch(url or None)
        old = next((t for t in self.targets if t.web and t.name.startswith("웹 브라우저")), None)
        if old is not None:  # 다시 열면 이전 연결(창이 닫혔을 수 있음)을 걷어내고 새로 붙인다
            self.remove_target(old.name)
        client = launch_worker("normal", "generic")
        try:
            res = client.request("attach_cdp", port=info["port"], allow_screenshots=bool(self.settings.allow_screenshots))
            if not res.get("connected"):
                raise WorkerError({"code": "browser_unreachable", "message": res.get("adapter", "전용 브라우저에 연결하지 못했습니다")})
        except Exception:
            client.close()
            raise
        self.clients.append(client)
        desc = "전용 웹 브라우저 (웹 모드: 페이지 요소(DOM)를 직접 읽고 조작, 화면 지도 없음. 브라우저: %s)" % info.get("browser", "")
        t = self._register(Target("웹 브라우저", client, desc, generic=True, web=True, title="전용 웹 브라우저", program="웹 브라우저"))
        res["name"], res["access"] = t.name, t.access
        res["browser_reused"] = bool(info.get("reused"))
        return res

    def clear_targets(self) -> None:
        for c in self.clients:
            try:
                c.close()
            except Exception:  # noqa: BLE001
                pass
        self.clients, self.targets = [], []
        self.execu = None

    # ------------------------------------------------------------ AI 연결
    def make_runner(self, stream: bool = True, dynamic: bool = False):
        """현재 대상과 설정으로 Runner를 만든다. (SDK는 backends 안에서만 import)

        dynamic=True(GUI)면 창을 대화 중에 더하고 빼도 Runner를 다시 만들지 않는다(AI 대화 기억 유지).
        """
        from .backends import providers

        for c in self.clients:  # 설정이 바뀌었을 수 있다
            try:
                c.request("set_allow_foreground", allow=bool(self.settings.allow_real_input))
            except Exception:  # noqa: BLE001
                pass
        if dynamic:
            if self.execu is None:
                self.execu = ToolExecutor(self.targets, self.io, catalogs=self.catalogs())
                self.execu.windows = self
            execu = self.execu
            execu._brief_sig = None  # 새 AI 연결이므로 사용 중인 창 목록을 다시 알린다
        else:
            execu = ToolExecutor(self.targets, self.io)
        execu.allow_screenshots = self.settings.allow_screenshots
        execu.preapprove_plan = self.settings.preapprove_plan
        execu.store = self.attachments()
        execu.runner = self.code_runner
        execu.allow_code = self.settings.allow_attachment_code
        from .escalate import Thresholds

        execu.escalation.th = Thresholds(max(1, self.settings.escalate_verify_fail), max(1, self.settings.escalate_same_error),
                                         max(1, self.settings.escalate_tool_calls))
        execu.auto_escalate = self.settings.auto_escalate
        execu.backup_dir = str(execu.store.root / "excel-backups")  # 엑셀 쓰기·코드 실행 전 사본(대화 작업 폴더 안)
        for c in self.clients:  # 엑셀 코드 실행 설정은 연결된 워커에 바로 반영
            if any(t.client is c and t.excel for t in self.targets):
                with contextlib.suppress(Exception):
                    c.request("set_excel_options", allow_code=bool(self.settings.allow_excel_code))
        execu.plan_first = self.settings.plan_first
        execu._announced = 0  # 새 AI 연결은 앞선 첨부를 모르므로 목록을 다시 알린다
        execu.rules = self.rules
        execu.conversation = self.conversation_name
        return providers.make_runner(execu, self.settings, stream)

    # ------------------------------------------------------------ 중지
    def stop_workers(self, reason: str = "사용자 중지") -> None:
        """진행 중인 워커 동작을 멈춘다(비상정지와 같은 장치). 첨부 코드 실행도 멈춘다."""
        if self.code_runner is not None:
            self.code_runner.cancel()
        if self.execu is not None:
            self.execu.reset_approvals()  # 미리 받은 승인(계획·일괄)은 중지하면 모두 취소
        for c in self.clients:
            try:
                getattr(c, "control", c.request)("stop", reason=reason)
            except Exception:  # noqa: BLE001
                pass

    def resume_workers(self) -> None:
        for c in self.clients:
            try:
                getattr(c, "control", c.request)("resume")
            except Exception:  # noqa: BLE001
                pass

    def close(self) -> None:
        if self.attach_store is not None:
            self.attach_store.clear()
            import shutil

            shutil.rmtree(self.attach_store.root, ignore_errors=True)
        self.clear_targets()

"""대화 세션 조립(Qt 없음): 대상 창마다 워커를 띄우고, 도구 실행층과 AI 연결(Runner)을 만든다.

콘솔 채팅(chat.py)과 GUI(app/)가 같이 쓴다. 대상은 중간에 바꿀 수 있다(바꾸면 Runner를 새로 만든다).
"""
from __future__ import annotations

import contextlib
import threading
import time
from pathlib import Path
from typing import Any

import yaml

from ..automation.client import BrowserWindowClient, WorkerClient, WorkerError, launch_worker
from ..automation.screenmap import MAPS_DIR
from .settings import Settings
from .toolexec import Target, ToolExecutor
from .types import Event, UserIO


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
READ_WEB_WAIT = 30.0  # 참조 창을 웹 모드로 붙일 때 허용 창을 기다리는 시간(초). 누르지 않으면 화면 읽기로
CLOSE_WAIT = 8.0  # 앱을 끌 때 워커가 스스로 닫히기를 기다리는 시간(초). 넘으면 프로세스를 끝낸다
CLOSING_WAIT = 6.0  # 새 창을 붙이기 전에, 뒤에서 닫는 중인 워커를 기다리는 시간(초). 비상정지 단축키는 워커 하나만 쥘 수 있다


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


class Conversation:
    """지금 보는 대화를 가리키는 표. cid는 저장된 대화 번호(아직 저장 전이거나 기록을 끈 대화는 None)."""

    def __init__(self, cid: str | None = None):
        self.cid = cid


class AttachJob:
    """창 붙이기 한 건. 시작한 대화(conv)를 적어 두어, 붙는 사이 대화가 바뀌면 다른 대화에 넣지 않는다.
    auto는 사용자가 방금 고른 것이 아니라 앱이 스스로 하는 연결(허용 창을 띄우지 않는다)."""

    def __init__(self, conv: Conversation, hwnd: int = 0, title: str = "", auto: bool = False):
        self.conv, self.hwnd, self.title, self.auto = conv, int(hwnd or 0), title or "창", auto
        self.cancelled = False  # 기다리지 않기로 했다(늦게 끝나도 받지 않는다)
        self.done = False  # 대상 목록에 들어갔다
        self.my_browser = False  # 사용자가 허용 창을 누르기를 기다리는 연결(화면의 '연결 대기' 표시용)


class AttachDropped(WorkerError):
    """붙기는 했지만 그 사이 대화가 바뀌었거나 그만두기로 해서 대상에 넣지 않고 닫았다."""

    def __init__(self):
        super().__init__({"code": "conversation_changed", "message": "연결하는 사이 대화가 바뀌었거나 그만두어, 이 창을 추가하지 않았습니다."})


class AgentSession:
    def __init__(self, io: UserIO, settings: Settings | None = None):
        self.io = io
        self.settings = settings or Settings()
        # targets·clients·execu의 대상은 화면 스레드와 작업 스레드가 함께 고친다: _tlock 안에서만, 통째로 새 목록으로 바꾼다.
        # _tlock 안에서는 워커를 부르거나 닫지 않는다(화면이 멈춘다). _browser_lock과 함께 잡을 때는 _browser_lock이 먼저다.
        self._tlock = threading.RLock()
        self.conv = Conversation()
        self._local = threading.local()  # 이 스레드가 지금 하는 AttachJob
        self._launching = 0  # 띄우는 중인 워커 수
        self._starting: list[WorkerClient] = []  # 띄웠지만 아직 대상이 되지 않은 워커(앱을 끌 때 남기지 않으려고)
        self._closing: dict[threading.Thread, list] = {}  # 뒤에서 닫는 중인 워커
        self._closed = False
        self.on_attach_dropped = None  # (AttachJob, Target): 대화가 바뀌어 넣지 않은 창을 알리는 콜백(작업 스레드에서 불린다)
        self.targets: list[Target] = []
        self.clients: list[WorkerClient] = []
        self._browsers: dict[str, WorkerClient] = {}  # 브라우저 종류 → 연결을 붙든 워커. 앱이 도는 동안 남긴다
        self._browser_lock = threading.Lock()  # 창을 잇달아 골라도 연결(허용 창)은 하나만
        self.last_excel_note = ""  # 엑셀 COM 연결이 안 돼 일반 모드로 넘어갔을 때의 이유(GUI 안내용)
        self.attach_timing: dict[int, dict[str, float]] = {}  # 창 번호 → 연결 단계별 걸린 초(F14, 화면이 기록 파일에 남긴다)
        self.rules = None  # RuleStore(GUI·콘솔이 설정). 없으면 규칙 사전 기능을 끈다
        self.channels = None  # ChannelStore(통로 기억, 5차 G10). GUI가 설정. 없으면 통로를 기억하지 않는다
        self.conversation_name = ""
        self.execu: ToolExecutor | None = None  # 동적 모드(GUI)에서만: 창을 더하고 빼도 유지되는 실행층
        self.on_windows_changed = None  # AI가 request_window로 창을 더했을 때 GUI에 알리는 콜백(없어도 됨)
        self.extra_hwnds: set[int] = set()  # 평소 목록 규칙엔 안 맞지만 사용자가 창 추가 팝업에서 직접 고른 창(창 고르기 카드의 답으로 받아 준다, G8)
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
            self.attach_store.runner = self.code_runner  # PDF 쪽 그리기도 같은 실행기(같은 중지·같은 격리)로
        return self.attach_store

    def reset_attachments(self) -> None:
        """대화가 바뀔 때: 첨부 사본을 지운다(AI 쪽 기억도 같이 비워지므로 알린 개수도 0으로)."""
        if self.attach_store is not None:
            self.attach_store.clear()
        if self.execu is not None:
            self.execu._announced = 0
            self.execu.forget_work()  # 읽은 자료(작업 폴더)는 비워졌다. 장부는 대화별 폴더에 남고 다음 요청 앞에 다시 알린다(G15·G22)
            self.execu.reset_approvals()
            self.execu.external_seen = False  # 외부 내용 기억(T5)도 대화마다
            self.execu._ext_urls.clear()

    # ------------------------------------------------------------ 진행 장부(G22)
    ledgers_dir: Path | None = None  # 대화별 장부 폴더가 생기는 곳(None이면 data/ledgers). 시험은 바꿔 끼운다

    def _ledgers_base(self) -> Path:
        if self.ledgers_dir is not None:
            return Path(self.ledgers_dir)
        from .attach_store import DEFAULT_ROOT

        return DEFAULT_ROOT.parent / "ledgers"

    def _ledger_root(self, cid: str | None = None) -> Path | None:
        """이 대화의 장부 폴더. 저장된 대화(번호가 있음)만: 앱을 다시 켜도 남는다. 기록을 끈 대화·아직 번호가 없는 대화는 None(작업 폴더에 둔다)."""
        cid = self.conv.cid if cid is None else cid
        if not cid or cid == "memory":
            return None
        import re

        safe = re.sub(r"[^0-9A-Za-z_-]", "", str(cid))[:80]
        return self._ledgers_base() / safe if safe else None

    def forget_ledgers(self, cid: str | None = None) -> None:
        """대화를 지웠다: 그 대화의 장부 폴더도 지운다. cid가 없으면 모든 대화의 장부를 지운다(기록 모두 지우기)."""
        import shutil

        root = self._ledger_root(cid) if cid else self._ledgers_base()
        if root is None:
            return
        shutil.rmtree(root, ignore_errors=True)
        if self.execu is not None:
            self.execu.drop_ledgers(root if cid else None)

    def purge_ledgers(self, purged: list[str], alive: set[str] | None = None, days: float | None = None) -> None:
        """보관 기간이 지나 지운 대화(purged)의 장부 폴더를 지운다. alive(남은 대화 번호)와 days를 주면, 기록에 없는 대화의 장부 가운데
        그 기간 동안 손대지 않은 것도 지운다(장부는 대화 기록과 수명을 같이한다: 건 이름에 사람 이름이 들어 있을 수 있다)."""
        import time

        for cid in purged or []:
            self.forget_ledgers(str(cid))
        base = self._ledgers_base()
        if alive is None or days is None or not base.is_dir():
            return
        keep = {self._ledger_root(c).name for c in alive if self._ledger_root(c) is not None}
        limit = time.time() - float(days) * 86400
        for d in base.iterdir():
            try:
                if d.is_dir() and d.name not in keep and max([d.stat().st_mtime] + [f.stat().st_mtime for f in d.iterdir()]) < limit:
                    self.forget_ledgers(d.name)
            except OSError:
                pass

    # ------------------------------------------------------------ 여러 창(GUI)
    @staticmethod
    def catalogs() -> dict[str, list[dict]]:
        """방식별 도구 목록(워커를 띄우지 않고 읽는다). 동적 모드의 도구 목록은 이것을 합쳐 한 번만 정한다."""
        from ..automation.generic import TOOL_SPECS as G
        from ..automation.tools import TOOL_SPECS as M
        from ..automation.com import TOOL_SPECS as C
        from ..automation.outlook import TOOL_SPECS as O
        from ..automation.excel import TOOL_SPECS as X
        from ..web.tools import TOOL_SPECS as W

        def conv(specs):
            return [{"name": n, "description": d, "input_schema": sc} for n, d, sc in specs]

        return {"mapped": conv(M), "generic": conv(G), "web": conv(W), "excel": conv(X), "com": conv(C), "mail": conv(O)}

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

    # ------------------------------------------------------------ 창 붙이기와 대화(붙는 사이 대화가 바뀔 수 있다)
    def start_conversation(self, cid: str | None = None) -> list[Target]:
        """대화가 바뀌었다. 이때부터 앞 대화에서 시작한 연결은 들어오지 못한다. 바뀌는 순간의 대상 목록(앞 대화의 창)을 돌려준다."""
        with self._tlock:
            self.conv = Conversation(cid)
            return list(self.targets)

    def new_job(self, hwnd: int = 0, title: str = "", auto: bool = False) -> AttachJob:
        return AttachJob(self.conv, hwnd, title, auto)

    def accepts(self, job: AttachJob) -> bool:
        """이 연결을 지금 대화에 넣어도 되는가: 그만두지 않았고, 시작한 대화를 지금도(또는 다시) 보고 있다."""
        conv = self.conv
        return not self._closed and not job.cancelled and (job.conv is conv or (job.conv.cid is not None and job.conv.cid == conv.cid))

    def cancel(self, job: AttachJob) -> bool:
        """더 기다리지 않는다(늦게 붙어도 닫는다). 이미 대상에 들어갔으면 False."""
        with self._tlock:
            if job.done:
                return False
            job.cancelled = True
            return True

    @contextlib.contextmanager
    def running(self, job: AttachJob):
        """이 블록 안에서(같은 스레드) 붙이는 창은 job의 것이다."""
        before, self._local.job = self._job, job
        try:
            yield job
        finally:
            self._local.job = before

    @property
    def _job(self) -> AttachJob | None:
        return getattr(self._local, "job", None)

    def _mine(self) -> bool:
        """이 스레드가 하는 일이 지금 대화의 것인가(일로 감싸지 않은 호출은 지금 대화의 것)."""
        return self._job is None or self.accepts(self._job)

    def _put(self, t: Target, replace_hwnd: int = 0) -> list[Target] | None:
        """대상 목록·실행층에 넣는다. replace_hwnd를 주면 같은 창의 앞 대상을 빼고 넣는다(뺀 것을 돌려주니 부르는 쪽이 닫는다).
        지금 대화의 것이 아니면 넣지 않고 None."""
        with self._tlock:
            if self._closed or not self._mine():
                return None
            gone = [x for x in self.targets if replace_hwnd and x.hwnd == replace_hwnd]
            for x in gone:
                self._take(x)
            t.name = self.unique_name(t.name)
            self.targets = [*self.targets, t]
            self._starting = [c for c in self._starting if c is not t.client]
            if self.execu is not None:
                self.execu.add_target(t)
            if self._job is not None:
                self._job.done = True
            return gone

    def _drop(self, t: Target) -> None:
        """넣지 못한 창: 연결을 닫고 알린다."""
        with self._tlock:
            self.clients = [c for c in self.clients if c is not t.client]
        self._close_client(t.client)
        if self.on_attach_dropped is not None and self._job is not None and not self._closed:
            with contextlib.suppress(Exception):
                self.on_attach_dropped(self._job, t)
        raise AttachDropped()

    def _register(self, t: Target) -> Target:
        if self._put(t) is None:
            self._drop(t)
        return t

    def _add_client(self, client) -> None:
        with self._tlock:
            if not any(c is client for c in self.clients):
                self.clients = [*self.clients, client]

    def _launch(self, mode: str, app: str) -> WorkerClient:
        """워커를 띄운다. 띄우는 사이 앱을 끄기 시작했으면 바로 끝낸다(프로세스를 남기지 않게)."""
        with self._tlock:
            if self._closed:
                raise WorkerError({"code": "closing", "message": "앱을 끝내는 중입니다."})
            self._launching += 1
        client = None
        try:
            client = launch_worker(mode, app)
        finally:
            with self._tlock:
                self._launching -= 1
                closed = self._closed
                if client is not None:
                    self._starting = [*self._starting, client]
            if client is not None and closed:
                self._kill(client)
        if closed:
            raise WorkerError({"code": "closing", "message": "앱을 끝내는 중입니다."})
        return client

    @staticmethod
    def _kill(client) -> None:
        proc = getattr(client, "proc", None)
        if proc is not None:
            with contextlib.suppress(Exception):
                proc.kill()

    def _close_client(self, client) -> None:
        """워커 연결 하나를 닫는다(목록에서 먼저 뺀 뒤에 부른다). 내 브라우저의 창은 그 창만 떼는데, 그 사이 같은 창을
        다시 붙였으면 떼지 않는다(워커는 창 번호로만 알아서 새로 붙인 것까지 떨어진다)."""
        try:
            if isinstance(client, BrowserWindowClient):
                with self._browser_lock:
                    again = any(isinstance(t.client, BrowserWindowClient) and t.client is not client and t.client.shared is client.shared
                                and t.client.window == client.window for t in self.targets)
                    if not again:
                        client.close()
            else:
                client.close()
        except Exception:  # noqa: BLE001
            pass
        finally:
            with self._tlock:
                self._starting = [c for c in self._starting if c is not client]

    def _close_later(self, clients: list) -> None:
        """뒤에서 차례로 닫는다(워커가 스스로 끝나기까지 몇 초 걸릴 수 있어 화면 스레드에서 기다리지 않는다)."""
        if not clients:
            return

        def work():
            try:
                for c in clients:
                    self._close_client(c)
            finally:
                with self._tlock:
                    self._closing.pop(th, None)

        th = threading.Thread(target=work, daemon=True, name="eww-close")
        with self._tlock:
            self._closing[th] = clients
            th.start()

    def wait_closing(self, timeout: float) -> bool:
        """뒤에서 닫는 중인 워커가 모두 닫힐 때까지 기다린다(최대 timeout초). 다 닫혔으면 True."""
        end = time.time() + timeout
        while True:
            with self._tlock:
                th = next(iter(self._closing), None)
            if th is None:
                return True
            left = end - time.time()
            if left <= 0:
                return False
            th.join(min(left, 0.2))

    def find_target(self, name: str) -> Target | None:
        return next((t for t in self.targets if t.name == name), None)

    def _take(self, t: Target) -> None:
        """대상 목록·실행층에서 뺀다(닫지는 않는다)."""
        with self._tlock:
            self.targets = [x for x in self.targets if x is not t]
            self.clients = [c for c in self.clients if c is not t.client]
            if self.execu is not None:
                self.execu.remove_target(t.name)

    def remove_target(self, name: str, wait: bool = True) -> bool:
        """대상을 뺀다: 먼저 목록·실행층에서 빼고 연결을 닫는다. wait=False면 뒤에서 닫는다(화면 스레드)."""
        with self._tlock:
            t = self.find_target(name)
            if t is None:
                return False
            self._take(t)
        if wait:
            self._close_client(t.client)
        else:
            self._close_later([t.client])
        return True

    def general_browser_blocked(self, t) -> bool:
        """웹 모드가 아닌 Chrome·Edge 창은 조작 정확도가 낮아 읽기만 한다(설정에서 예외를 켤 수 있다)."""
        return t is not None and bool(t.browser) and not t.web and not self.settings.allow_general_browser

    @staticmethod
    def _exact(hwnd: int, spec: dict) -> bool:
        """hwnd가 기록(spec)에 적어 둔 바로 그 창인가: 창 번호와, 그 창을 가진 프로세스 번호가 모두 같다."""
        import ctypes

        want_h, want_pid = int(spec.get("hwnd") or 0), int(spec.get("pid") or 0)
        if not hwnd or not want_h or not want_pid or int(hwnd) != want_h:
            return False
        pid = ctypes.c_ulong(0)
        ctypes.windll.user32.GetWindowThreadProcessId(ctypes.c_void_p(int(hwnd)), ctypes.byref(pid))
        return int(pid.value) == want_pid

    def keep_access(self, name: str, spec: dict) -> bool:
        """이미 붙어 있는 창의 권한을 대화 기록(spec)에 맞춘다(대화를 바꿀 때). 기록을 넘지 않고, 조작은 적어 둔 바로 그 창이거나
        사용자가 지금 조작으로 붙여 둔 창일 때만 남긴다. 기록은 조작인데 보기만으로 낮췄으면 True."""
        with self._tlock:
            t = self.find_target(name)
            if t is None:
                return False
            want = spec.get("access") == "write"
            ok = want and (spec.get("kind") == "webbrowser" or t.access == "write" or self._exact(t.hwnd, spec))
            self.set_access(name, "write" if ok else "read")
            return want and not ok

    def set_access(self, name: str, access: str) -> bool:
        with self._tlock:
            t = self.find_target(name)
            if t is None or not self._mine():  # 앞 대화에서 시작한 일이 이름이 같은 지금 대화의 창을 바꾸지 않게
                return False
            t.access = "read" if access == "read" or self.general_browser_blocked(t) else "write"
            if self.execu is not None:
                self.execu.set_access(name, t.access)
            return True

    _apps: dict | None = None

    def window_choices(self, wins=None, known: dict | None = None) -> list[dict]:
        """고를 수 있는 열린 창(사용 중인 창 제외) — '@' 목록·'창 추가' 팝업·AI의 request_window가 모두 이 목록을 쓴다(R11).
        최소화된 창도 들어간다. 순서: 화면 지도가 있는 프로그램 먼저, 그다음 화면 위쪽(최근에 쓴) 창 순서.
        name은 칩·'@'에 보이고 입력창에 들어가는 이름(창 제목 — 프로그램)이다."""
        if wins is None:
            from ..winpick.wininfo import IsWindow, list_windows, window_info

            wins = list_windows()
            seen = {w.hwnd for w in wins}
            for h in sorted(self.extra_hwnds - seen):  # 사용자가 팝업에서 직접 고른, 평소 목록에 없는 창(살아 있을 때만)
                with contextlib.suppress(OSError):
                    if IsWindow(h):
                        wins.append(window_info(h))
        if known is None:
            if AgentSession._apps is None:
                AgentSession._apps = known_apps()
            known = AgentSession._apps
        used = {t.hwnd for t in self.targets if t.hwnd}
        rows = []
        for w in wins:
            if w.hwnd in used:
                continue
            app = find_app_for_window(w.cls, w.title)
            title = w.title or "(제목 없음)"
            program = self.window_name(w.hwnd, app) or app or ""
            rows.append({"hwnd": int(w.hwnd), "title": title, "exe": w.exe_name, "cls": w.cls, "elevated": bool(w.elevated),
                         "badges": " · ".join(w.badges()), "minimized": bool(getattr(w, "minimized", False)),
                         "mapped": (known.get(app, {}).get("title", app) if app else ""),
                         "name": self.unique_name(self.display_name(w.title, program)),
                         "label": "%s — %s" % (title, w.exe_name),
                         "hidden": bool(getattr(w, "filtered", False))})  # 평소 목록에 없는 창('숨은 창도 보기'로만 보임)
        rows.sort(key=lambda r: not r["mapped"])  # 정렬은 안정적이라 같은 무리 안에서는 화면 위쪽 창 순서가 유지된다
        return rows

    # AI의 request_window 도구가 쓰는 창 서비스(ToolExecutor.windows)
    def candidates(self, hint: str = "") -> list[dict]:
        out = []
        for r in self.window_choices():
            label = r["label"]
            out.append({"id": r["hwnd"], "label": label, "hit": bool(hint) and hint.casefold() in label.casefold(),
                        "title": r["title"], "exe": r["exe"], "mapped": r["mapped"], "badges": r["badges"],
                        "minimized": r["minimized"], "elevated": r["elevated"]})
        out.sort(key=lambda c: not c["hit"])
        seen, uniq = set(), []
        for c in out:  # 같은 문구가 두 번이면 번호를 붙여 구별한다
            n = sum(1 for u in uniq if u["label"].split(" #")[0] == c["label"])
            if n:
                c["label"] += " #%d" % (n + 1)
            seen.add(c["label"]); uniq.append(c)
        return uniq

    def _check_not_stopped(self) -> None:
        """사용자가 중지한 요청의 도구가 뒤늦게 창을 붙이거나 권한을 바꾸지 않게."""
        if getattr(self.execu, "halted", False):
            raise WorkerError({"code": "stopped", "message": "사용자가 작업을 중지해 창을 추가하지 않았습니다."})

    def attach(self, hwnd: int, access: str = "write") -> dict:
        self._check_not_stopped()
        with self.running(self._job or self.new_job(hwnd)):
            return self._attach(hwnd, access)

    def _attach(self, hwnd: int, access: str) -> dict:
        from ..winpick.wininfo import window_info

        w = window_info(int(hwnd))
        self._announce_prompt(w.hwnd)
        res = self.add_target(w.hwnd, find_app_for_window(w.cls, w.title), bool(w.needs_admin), title_hint=w.title, access=access)
        t = self.find_target(res.get("name", ""))
        if access == "write" and t is not None and t.browser and not t.web:  # '창 추가'처럼 내 브라우저 연결까지 잇는다
            return self.upgrade(t.name)
        if self.on_windows_changed:
            try:
                self.on_windows_changed()
            except Exception:  # noqa: BLE001
                pass
        t = self.find_target(res.get("name", ""))
        return {"name": res.get("name", ""), "description": t.description if t else "", "access": t.access if t else access}

    def upgrade(self, name: str) -> dict:
        """참조 전용 창을 조작으로 바꾼다(사용자가 확인한 뒤에 부른다). 화면 읽기로 붙어 있던 Chrome·Edge 창은
        내 브라우저 연결(웹 모드)로 바꿔 붙인다. 연결할 수 없으면 읽기 그대로 두고(설정에서 허용했으면 일반 모드로 조작) 이유를 note에 둔다."""
        self._check_not_stopped()
        t = self.find_target(name)
        if t is None:
            raise KeyError("없는 대상입니다: %s" % name)
        with self.running(self._job or self.new_job(t.hwnd, t.title)):
            return self._upgrade(t, name)

    def _upgrade(self, t: Target, name: str) -> dict:
        note = ""
        if t.generic and not (t.web or t.excel) and t.hwnd and (t.browser or browser_kind(t.hwnd)):
            self._announce_prompt(t.hwnd)
            try:
                name = self.connect_my_browser(t.hwnd, t.title).get("name") or name
                self.set_access(name, "write")
            except AttachDropped:
                raise
            except Exception as e:  # noqa: BLE001 - 연결에 실패하면 설정에 따라 일반 모드 조작 또는 읽기
                self.set_access(name, "write")
                if t.access == "write":
                    note = ("브라우저 연결(웹 모드)은 하지 못해 화면 조작(일반 모드)으로 씁니다: %s 설정 → 브라우저 연결을 켜면 "
                            "마우스를 쓰지 않고 정확히 입력할 수 있다고 사용자에게 안내하세요." % e)
                else:
                    note = ("브라우저 연결(웹 모드)을 하지 못해 읽기만 합니다: %s 웹 모드가 아닌 브라우저는 조작하지 않습니다. "
                            "설정 → 브라우저 연결을 켜면 조작할 수 있다고 사용자에게 안내하세요." % e)
        else:
            self.set_access(name, "write")
        if self.on_windows_changed:
            with contextlib.suppress(Exception):
                self.on_windows_changed()
        found = self.find_target(name)
        out = {"name": name, "description": found.description if found else "", "access": found.access if found else "write"}
        if note:
            out["note"] = note
        return out

    def reattach(self, hwnd: int, spec: dict, cls: str = "", title: str = "", needs_admin: bool = False, status_fn=None) -> dict:
        """대화별 창 기억(G8): 대화를 다시 열 때, 적어 둔 창(agent/winmemo.py의 기록 spec)을 다시 붙인다.

        사용자가 방금 고른 것이 아니라 앱이 스스로 하는 연결이라 더 조심한다. 권한은 적어 둔 것(spec["access"])을 넘지 않는다.
        사용자 확인 창이 뜨는 연결(관리자 권한 확인, 브라우저의 허용 창)과 새 프로그램을 띄우는 연결(꺼져 있는 전용 웹 브라우저)은
        하지 않고 {"skipped": 이유}를 돌려준다(사용자가 '창 추가'로 직접 고르게 둔다). 붙였으면 add_target과 같은 결과.
        """
        job = self._job or self.new_job(hwnd, title)
        job.auto = True
        with self.running(job):
            return self._reattach(hwnd, spec, cls, title, needs_admin, status_fn)

    def _reattach(self, hwnd: int, spec: dict, cls: str, title: str, needs_admin: bool, status_fn) -> dict:
        from .winmemo import WEB_BROWSER

        access = "write" if spec.get("access") == "write" else "read"
        if access == "write" and spec.get("kind") != WEB_BROWSER and not self._exact(hwnd, spec):
            # 적어 둔 바로 그 창이 아니라 조건이 같아 다시 찾은 창이다(프로그램을 다시 켰거나 같은 제목의 다른 창): 조작 권한은
            # 사용자가 그 창을 직접 가리켰을 때만 생기므로 보기만으로 붙이고 알린다(결정 1, 2026-12-16)
            res = self._reattach(hwnd, dict(spec, access="read"), cls, title, needs_admin, status_fn)
            if not res.get("skipped"):
                res["lowered"] = True
            return res
        if spec.get("kind") == WEB_BROWSER:
            from ..web.browser import profile_dir, running_port

            if running_port(profile_dir()) is None:
                return {"skipped": WEB_BROWSER}
            res = self.open_web_browser(None)  # 떠 있는 전용 브라우저에 붙기만 한다(새 창·새 탭을 열지 않는다)
            if access == "read":
                self.set_access(res["name"], "read")
                res["access"] = "read"
            return res
        if needs_admin:
            return {"skipped": "admin"}
        kind = browser_kind(hwnd)
        if kind:
            from ..web import mybrowser as MB

            opened = self.browser_open(hwnd, status_fn)
            try:
                ready = (status_fn or MB.status)(kind)["state"] == "ready"
            except Exception:  # noqa: BLE001 - 모르면 허용 창이 뜰 수 있는 쪽으로 본다
                ready = True
            if ready and not opened:  # 지금 연결하면 브라우저에 허용 창이 뜬다
                return {"skipped": "browser"}
            if opened and (spec.get("kind") == "web" or (access == "read" and self._reads_web(hwnd))):
                try:  # wait=0: 이미 열린 연결이 실제로 살아 있을 때만 붙는다. 끊겨 있으면 다시 연결하지 않는다(허용 창이 뜬다)
                    return self.connect_my_browser(hwnd, title, wait=0, status_fn=status_fn, access=access)
                except WorkerError as e:
                    if e.code in ("not_allowed", "browser_not_ready"):
                        return {"skipped": "browser"}
                    if isinstance(e, AttachDropped) or spec.get("kind") == "web":
                        raise
        return self.add_target(hwnd, find_app_for_window(cls, title), False, title_hint=title, access=access)

    # ------------------------------------------------------------ 대상
    def add_target(self, hwnd: int, app: str | None, elevated: bool = False, name: str | None = None,
                   title_hint: str = "", access: str = "write") -> dict[str, Any]:
        """창 하나를 대상으로 추가한다. 워커를 띄워 붙이고 attach 결과를 돌려준다.

        app이 None이면 화면 지도가 없는 프로그램으로 보고 **일반 모드**(doc/specs/adapters.md)로 연결한다.
        단계별 걸린 초는 attach_timing[hwnd]에 남긴다(어디가 느린지 재기, F14).
        """
        t0, marks = time.time(), {}
        self.attach_timing[int(hwnd)] = marks

        def mark(stage: str) -> None:
            nonlocal t0
            now = time.time()
            marks[stage] = round(marks.get(stage, 0.0) + now - t0, 2)
            t0 = now

        try:
            return self._add_target(hwnd, app, elevated, name, title_hint, access, mark)
        finally:
            mark("마무리")

    def _add_target(self, hwnd, app, elevated, name, title_hint, access, mark) -> dict[str, Any]:
        old = next((t for t in self.targets if t.hwnd and t.hwnd == int(hwnd)), None) if self._mine() else None
        if old is not None:  # 이미 쓰는 창이면 새로 연결하지 않고 권한만 바꾼다
            self.set_access(old.name, access)
            return {"title": title_hint, "name": old.name, "access": old.access, "already": True,
                    "limited": access == "write" and self.general_browser_blocked(old)}
        if access == "read" and app is None and not elevated:  # 참조로 고른 Chrome·Edge도 되면 웹 모드로(화면 밖까지 정확히 읽음)
            res = self._try_reading_web(int(hwnd), title_hint)
            mark("브라우저 읽기 연결")
            if res is not None:
                return res
        self.wait_closing(CLOSING_WAIT)
        program = self.window_name(int(hwnd), app) or app or ""  # 프로그램 이름(화면 지도 앱 id 또는 exe 이름)
        if name is None:  # 창 이름은 '창 제목 — 프로그램'(열린 창 목록에 보이는 글과 같게)
            name = self.display_name(title_hint, program)
        generic = app is None
        web_client = None
        mark("창 확인")
        if generic and is_excel_window(hwnd):
            res = self._try_excel(hwnd, name, title_hint, elevated, access)
            mark("엑셀 붙기")
            if res is not None:
                return res
        browser_win = generic and is_browser_window(hwnd)
        allowed = [a.lower() for a in self.settings.allowed_apps or []]
        if browser_win and self.settings.use_web_extension and (not allowed or "web" in allowed):  # 허용 앱 목록이 있으면 'web'이 있어야
            web_client, web_res = self._try_web(hwnd, name, title_hint, elevated, access)
            mark("웹 확장 연결")
            if web_res is not None:
                return web_res
        if self.settings.allowed_apps and (generic or app not in self.settings.allowed_apps):
            if web_client is not None:
                self._close_client(web_client)  # 웹 모드로 붙지 못하고 남은 워커를 닫는다
            raise WorkerError({"code": "app_not_allowed",
                               "message": "설정의 '허용 앱 목록'에 없는 프로그램입니다: %s" % (app or title_hint)})
        client = web_client or self._launch("admin" if elevated else "normal", "generic" if generic else app)
        mark("워커 띄우기")
        try:
            res = client.request("attach_generic", hwnd=hwnd) if generic else client.request("attach", hwnd=hwnd)
            mark("창 붙기·화면 훑기")
            if browser_win:  # 평소 브라우저 창: 읽기 위주. 직접 조작은 전용 브라우저 버튼으로
                res["adapter"] = ("평소 브라우저는 읽기 위주(정확도 보통). 직접 조작하려면 상단 '웹 열기'로 전용 브라우저를 쓰세요. — "
                                  + str(res.get("adapter", "")))
        except Exception:
            self._close_client(client)
            raise
        self._add_client(client)
        self._send_input_options(client)
        title = res.get("title", title_hint)
        limited = False
        if generic:
            desc = "창 '%s' (일반 모드, 화면 지도 없음. 조작 방식: %s%s)" % (
                title, res.get("adapter", ""), (". 입력 점검: " + res["input_check"]) if res.get("input_check") else "")
            t = Target(name or "프로그램", client, desc, generic=True, access=access, hwnd=int(hwnd), title=title,
                       program=program, browser=(browser_kind(hwnd) or "") if browser_win else "", com=str(res.get("com") or ""))
            if access != "read" and self.general_browser_blocked(t):
                t.access, limited = "read", True
            self._register(t)
        else:
            t = self._register(Target(name or app, client, "창 '%s' (화면 지도: %s)" % (title, app), access=access, hwnd=int(hwnd), title=title,
                                      program=program or app))
        res["name"], res["access"] = t.name, t.access
        if limited:
            res["limited"] = True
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
        client = self._launch("admin" if elevated else "normal", "generic")
        try:
            r = client.request("attach_excel", hwnd=int(hwnd))
        except Exception as e:  # noqa: BLE001
            r = {"connected": False, "adapter": str(e)}
        if not r.get("connected"):
            self.last_excel_note = str(r.get("adapter") or "")
            self._close_client(client)
            return None
        self._add_client(client)
        self._push_code_options(client)
        desc = ("엑셀 통합 문서 '%s' (엑셀 모드: COM으로 셀을 직접 읽고 씀, 화면 지도 없음. 시트: %s)"
                % (r.get("workbook", ""), ", ".join(r.get("sheets", [])[:12])))
        t = self._register(Target(name or "엑셀", client, desc, generic=True, excel=True, access=access, hwnd=int(hwnd),
                                  title=title_hint or r.get("title", ""), program="excel"))
        r["name"], r["access"] = t.name, t.access
        return r

    def _try_reading_web(self, hwnd: int, title_hint: str):
        """참조 창: 브라우저 연결이 켜져 있으면 웹 모드(읽기 전용)로 붙인다. 안 되면 None(안내 없이 화면 읽기로 넘어간다)."""
        if not self._reads_web(hwnd):
            return None
        try:  # 앱이 스스로 하는 연결이면 허용 창이 뜨지 않게 기다리지 않는다(이미 열린 연결만 쓴다)
            wait = 0 if self._job is not None and self._job.auto else READ_WEB_WAIT
            return self.connect_my_browser(hwnd, title_hint, wait=wait, access="read")
        except AttachDropped:
            raise
        except Exception:  # noqa: BLE001 - 설정이 꺼져 있거나 허용하지 않음
            return None

    def _reads_web(self, hwnd: int) -> bool:
        """참조로 고른 창을 웹 모드로 읽어 볼 수 있는 브라우저인가."""
        return not self.settings.use_web_extension and not self.settings.allowed_apps and bool(browser_kind(hwnd))

    def _announce_prompt(self, hwnd: int) -> None:
        """AI가 요청한 창에서 브라우저의 허용 창이 뜨게 될 때 대화창에 알린다(직접 고른 창은 화면이 알린다)."""
        from ..web import mybrowser as MB

        kind = browser_kind(hwnd)
        with contextlib.suppress(Exception):
            if kind and MB.status(kind)["state"] == "ready" and not self.browser_open(hwnd):
                self.io.event(Event("notice", {"level": "warn", "text": "브라우저에 **허용** 창이 뜨면 눌러 주세요(앱·브라우저를 켠 뒤 처음 한 번)."}))

    def _try_web(self, hwnd: int, name: str | None, title_hint: str, elevated: bool, access: str = "write"):
        """브라우저 창: 확장이 연결돼 있으면 web 모드로 대상에 넣는다. (워커 클라이언트, 결과 또는 None). 결과가 None이면
        워커는 일반 모드 연결에 그대로 쓴다(확장 없음·연결 실패)."""
        client = self._launch("admin" if elevated else "normal", "generic")
        try:
            r = client.request("attach_web", wait=WEB_WAIT, allow_screenshots=bool(self.settings.allow_screenshots))
        except Exception:  # noqa: BLE001 - 확장 쪽 문제는 일반 모드로 돌아간다
            r = {"connected": False}
        if not r.get("connected"):
            return client, None
        self._add_client(client)
        self._send_input_options(client)
        desc = "브라우저 탭 (웹 모드: 확장으로 DOM을 읽고 조작, 화면 지도 없음. 브라우저: %s)" % ((r.get("extension") or {}).get("browser") or "?")
        t = self._register(Target(name or "브라우저", client, desc, generic=True, web=True, access=access, hwnd=int(hwnd), title="브라우저",
                                  program="브라우저"))
        r["name"], r["access"] = t.name, t.access
        return client, r

    def connect_my_browser(self, hwnd: int, title_hint: str = "", wait: float = 90.0, status_fn=None, access: str = "write") -> dict:
        """사용자의 평소 브라우저 창 하나를 로그인 그대로 웹 모드 대상으로 추가한다(고른 창의 탭만).

        브라우저의 허용 스위치가 켜져 있어야 한다(앱이 대신 켜지 않는다). 브라우저에 처음 연결할 때 허용 창이 뜨므로
        사용자가 누를 때까지 최대 wait초 기다린다. 같은 브라우저의 다른 창은 그 연결을 함께 쓴다. 명세: doc/WEB_BROWSER.md
        wait=0이면 이미 열린 연결이 살아 있을 때만 붙는다(새로 접속하지 않아 허용 창이 뜨지 않는다).
        """
        from ..web import mybrowser as MB

        old = next((t for t in self.targets if t.hwnd and t.hwnd == int(hwnd)), None) if self._mine() else None
        if old is not None and old.web:
            self.set_access(old.name, access)
            return {"title": title_hint, "name": old.name, "access": old.access, "already": True}
        kind = browser_kind(hwnd)
        if kind is None:
            raise WorkerError({"code": "not_chrome_edge", "message": "Chrome 또는 Edge 창만 '내 브라우저에 연결'할 수 있습니다."})
        st = (status_fn or MB.status)(kind)
        if st["state"] != "ready":
            raise WorkerError({"code": "browser_not_ready", "state": st["state"],
                               "message": "%s에서 원격 디버깅 허용을 아직 켜지 않았거나 브라우저가 꺼져 있습니다(상태: %s)." % (st["name"], st["state"])})
        self.wait_closing(CLOSING_WAIT)
        program = st["name"]
        with self._browser_lock:  # 붙이기와 목록에 넣기를 한 번에: 사이에 다른 스레드의 떼기가 끼어들면 방금 붙인 창이 떨어진다
            shared, res = self._attach_browser(kind, st, int(hwnd), float(wait))
            if not res.get("connected"):
                raise WorkerError({"code": res.get("error") or "browser_unreachable", "message": res.get("adapter", "내 브라우저에 연결하지 못했습니다")})
            if not any(c is shared for c in self.clients):
                self._add_client(shared)  # 중지·재개·설정은 이 워커에도 보낸다
                self._send_input_options(shared)
            desc = ("내 브라우저 창 (웹 모드: 로그인된 평소 브라우저에서 이 창의 탭만 페이지 요소(DOM)로 읽고 조작, 화면 지도 없음. 브라우저: %s)"
                    % res.get("extension", {}).get("browser", program))
            t = Target(self.display_name(title_hint, program), BrowserWindowClient(shared, int(hwnd)), desc, generic=True, web=True,
                       access=access, hwnd=int(hwnd), title=title_hint, program=program)
            gone = self._put(t, replace_hwnd=int(hwnd))  # 화면 읽기로 붙어 있던 같은 창은 웹 모드 연결로 바꾼다
        if gone is None:
            self._drop(t)
        for x in gone:
            self._close_client(x.client)
        res["name"], res["access"] = t.name, t.access
        return res

    def _attach_browser(self, kind: str, st: dict, hwnd: int, wait: float) -> tuple:
        """그 브라우저의 연결을 붙든 워커(없거나 죽었으면 새로 띄움)에 창 하나를 붙인다. wait가 0이면 새로 띄우지 않는다."""
        for attempt in (0, 1):
            held = self._browsers.get(kind)
            if held is None and not wait:
                return None, {"connected": False, "error": "not_allowed", "adapter": "브라우저에 열려 있는 연결이 없습니다."}
            worker = held or self._launch("normal", "generic")
            with self._tlock:
                self._browsers[kind] = worker  # 창 고르기에 실패해도 허용받은 연결은 둔다
                self._starting = [c for c in self._starting if c is not worker]
            try:
                return worker, worker.request("attach_mybrowser", port=st["port"], path=st["path"], hwnd=hwnd,
                                              allow_screenshots=bool(self.settings.allow_screenshots), wait=wait)
            except (OSError, EOFError):  # 워커가 끝나 있었다
                with self._tlock:
                    self._browsers.pop(kind, None)
                    self.clients = [c for c in self.clients if c is not worker]
                self._close_client(worker)
                if attempt or not held:
                    raise
        raise AssertionError("unreachable")

    def browser_open(self, hwnd: int, status_fn=None) -> bool:
        """이 창의 브라우저에 이미 허용받은 연결이 있는가(있으면 허용 창이 뜨지 않는다)."""
        from ..web import mybrowser as MB

        held = self._browsers.get(browser_kind(hwnd) or "") if self._browsers else None
        if held is None or self._browser_lock.locked():
            return False
        try:
            st = (status_fn or MB.status)(browser_kind(hwnd))
            return st["state"] == "ready" and bool(held.control("browser_state", port=st["port"], path=st["path"])["open"])
        except Exception:  # noqa: BLE001 - 모르면 안내를 띄우는 쪽
            return False

    def open_web_browser(self, url: str | None = None) -> dict:
        """전용 브라우저(Edge/Chrome, 전용 프로필)를 띄우거나 재사용하고, 그 브라우저를 웹 모드 대상으로 추가한다.

        사용자의 평소 브라우저는 건드리지 않는다. 사내 시스템은 이 창에서 한 번 로그인하면 유지된다.
        """
        from ..web.browser import launch

        info = launch(url or None)
        with self._tlock:  # 다시 열면 이전 연결(창이 닫혔을 수 있음)을 걷어내고 새로 붙인다. 그 사이 대화가 바뀌었으면 그 대화의 것은 두고
            old = next((t for t in self.targets if t.web and t.name.startswith("웹 브라우저")), None) if self._mine() else None
            if old is not None:
                self._take(old)
        if old is not None:
            self._close_client(old.client)
        self.wait_closing(CLOSING_WAIT)
        client = self._launch("normal", "generic")
        try:
            res = client.request("attach_cdp", port=info["port"], allow_screenshots=bool(self.settings.allow_screenshots))
            if not res.get("connected"):
                raise WorkerError({"code": "browser_unreachable", "message": res.get("adapter", "전용 브라우저에 연결하지 못했습니다")})
        except Exception:
            self._close_client(client)
            raise
        self._add_client(client)
        desc = "전용 웹 브라우저 (웹 모드: 페이지 요소(DOM)를 직접 읽고 조작, 화면 지도 없음. 브라우저: %s)" % info.get("browser", "")
        t = self._register(Target("웹 브라우저", client, desc, generic=True, web=True, title="전용 웹 브라우저", program="웹 브라우저"))
        res["name"], res["access"] = t.name, t.access
        res["browser_reused"] = bool(info.get("reused"))
        return res

    def clear_targets(self) -> None:
        for c in self._take_all():
            self._close_client(c)

    def _take_all(self) -> list:
        """모든 대상을 목록·실행층에서 빼고, 닫을 연결을 돌려준다. 내 브라우저 연결은 남긴다(새 대화에서 허용 창이 다시 뜨지 않게)."""
        with self._tlock:
            targets, clients = self.targets, self.clients
            self.targets, self.clients, self.execu = [], [], None
            kept = list(self._browsers.values())
        return ([t.client for t in targets if isinstance(t.client, BrowserWindowClient)]
                + [c for c in clients if not any(c is k for k in kept)])

    def _push_code_options(self, client) -> None:
        """AI가 쓴 코드 실행 허용 설정(엑셀·웹·COM)을 워커에 알린다. 실행층이 아니라 워커가 막는다."""
        with contextlib.suppress(Exception):
            client.request("set_code_options", excel=bool(self.settings.allow_excel_code), web=bool(self.settings.allow_web_code),
                           com=bool(self.settings.allow_com_code), xl_auto_cells=int(self.settings.xl_auto_cells))

    def _send_input_options(self, client) -> None:
        """새로 띄운 워커에 실제 입력 설정을 알린다(워커 기본값: 실제 입력 금지, 붙여넣기 허용)."""
        if self.settings.allow_real_input:
            client.request("set_allow_foreground", allow=True)
        if not self.settings.allow_clipboard_paste:
            client.request("set_allow_paste", allow=False)

    # ------------------------------------------------------------ AI 연결
    def make_runner(self, stream: bool = True, dynamic: bool = False, resume: str = ""):
        """현재 대상과 설정으로 Runner를 만든다. (SDK는 backends 안에서만 import)

        dynamic=True(GUI)면 창을 대화 중에 더하고 빼도 Runner를 다시 만들지 않는다(AI 대화 기억 유지).
        """
        from .backends import providers

        for c in self.clients:  # 설정이 바뀌었을 수 있다
            try:
                c.request("set_allow_foreground", allow=bool(self.settings.allow_real_input))
                c.request("set_allow_paste", allow=bool(self.settings.allow_clipboard_paste))
            except Exception:  # noqa: BLE001
                pass
        if dynamic:
            if self.execu is None:
                catalogs = self.catalogs()
                with self._tlock:  # 만드는 사이 붙은 창이 빠지지 않게
                    self.execu = ToolExecutor(self.targets, self.io, catalogs=catalogs)
                self.execu.windows = self
                try:  # AI 동작으로 열린 다른 프로그램 창 알아보기(새 창 자동 추가·추천)
                    from ..automation import win32 as _w

                    self.execu.probe, self.execu.parent_of, self.execu.input_tick = _w.app_windows, _w.parent_pid, _w.last_input_tick
                except Exception:  # noqa: BLE001 - 없으면 이 기능만 빠진다
                    pass
            execu = self.execu
            execu._brief_sig = None  # 새 AI 연결이므로 사용 중인 창 목록을 다시 알린다
            execu._howto_sent.clear()  # 작업 요령도 새 연결에 다시 싣는다
        else:
            execu = ToolExecutor(self.targets, self.io)
        from .liveness import Liveness

        if getattr(execu, "live", None) is None:  # AI 무응답 감지(G2): 두 연결이 같은 시계를 쓴다
            execu.live = Liveness(execu)
        execu.live.notice_after = float(max(5, self.settings.ai_quiet_notice_s))
        execu.live.ask_after = float(max(execu.live.notice_after + 5, self.settings.ai_quiet_ask_s))
        execu.allow_screenshots = self.settings.allow_screenshots
        execu.preapprove_plan = self.settings.preapprove_plan
        execu.approval_level = getattr(self.settings, "approval_level", "normal")
        execu.allow_general_browser = self.settings.allow_general_browser
        execu.store = self.attachments()
        execu.runner = self.code_runner
        execu.allow_code = self.settings.allow_attachment_code
        from .escalate import Thresholds

        execu.escalation.th = Thresholds(max(1, self.settings.escalate_verify_fail), max(1, self.settings.escalate_same_error),
                                         max(1, self.settings.escalate_tool_calls))
        execu.auto_escalate = self.settings.auto_escalate
        execu.backup_dir = str(execu.store.root / "excel-backups")  # 엑셀 쓰기·코드 실행 전 사본(대화 작업 폴더 안)
        for c in self.clients:  # 코드 실행 설정(엑셀·웹·COM)은 연결된 워커에 바로 반영
            if any(t.client is c for t in self.targets):
                self._push_code_options(c)
        execu.plan_first = self.settings.plan_first
        execu.real_input_setting = bool(self.settings.allow_real_input)
        execu._announced = 0  # 새 AI 연결은 앞선 첨부를 모르므로 목록을 다시 알린다
        execu._work_retell = True  # 하던 일의 장부와 보관한 자료도 다시 알린다(G15·G22)
        execu.forget_views()  # 새 연결은 앞서 준 페이지 구조 목록을 모른다: 다음 web_snapshot은 전체(5차 G17)
        execu.ledger_root = self._ledger_root
        execu.rules = self.rules
        execu.channels = self.channels
        execu.conversation = self.conversation_name
        execu.side_gate.disable()  # 곁일(G16)은 새 연결이 켤 때만 켜진다(Claude 연결에서 설정이 켜졌을 때). 다른 연결로 바꾸면 꺼진 채
        return providers.make_runner(execu, self.settings, stream, resume=resume)

    # ------------------------------------------------------------ 중지
    def stop_workers(self, reason: str = "사용자 중지") -> None:
        """진행 중인 워커 동작을 멈춘다(비상정지와 같은 장치). 첨부 코드 실행도 멈춘다."""
        if self.code_runner is not None:
            self.code_runner.cancel()
        if self.execu is not None:
            self.execu.halted = True  # 이번 요청의 남은 도구 호출은 모두 멈춘다(다음 요청이 시작될 때 풀림)
            self.execu.reset_approvals()  # 미리 받은 승인(계획·일괄)은 중지하면 모두 취소
        for c in self.clients:
            try:
                getattr(c, "control", c.request)("stop", reason=reason)
            except Exception:  # noqa: BLE001
                pass

    def resume_workers(self) -> None:
        if self.code_runner is not None:
            self.code_runner.resume()  # 중지는 다음 요청이 시작될 때까지 유지된다(대기 중이던 run_python도 돌지 않게)
        for c in self.clients:
            try:
                getattr(c, "control", c.request)("resume")
            except Exception:  # noqa: BLE001
                pass

    def close(self) -> None:
        """앱을 끝낼 때: 워커가 모두 닫히기를 기다리고(최대 CLOSE_WAIT초), 그래도 남은 워커는 끝낸다(프로세스를 남기지 않게)."""
        with self._tlock:
            self._closed = True  # 이 뒤로 붙는 창은 받지 않고 닫는다
            starting = list(self._starting)
        if self.attach_store is not None:
            self.attach_store.clear()  # 편집 전 백업 폴더(작업 폴더 옆)도 같이 지운다
            import shutil

            shutil.rmtree(self.attach_store.root, ignore_errors=True)
        end = time.time() + CLOSE_WAIT
        for c in starting:  # 붙는 중인 워커는 요청을 붙잡고 있어 닫기를 듣지 못한다
            self._kill(c)
        if self._browser_lock.locked():  # 허용 창을 기다리는 중이면 90초를 붙잡지 않는다
            for worker in list(self._browsers.values()):
                self._kill(worker)
        windows, browsers = [], list(self._browsers.values())
        for c in self._take_all():
            if isinstance(c, BrowserWindowClient):
                windows.append(c)
            else:
                self._close_later([c])
        self._close_later(windows + browsers)  # 창을 먼저 떼고 연결을 붙든 워커를 닫는다
        while self._launching and time.time() < end:  # 띄우는 중인 워커는 뜨자마자 끝난다(_launch)
            time.sleep(0.05)
        if not self.wait_closing(max(0.0, end - time.time())):
            with self._tlock:
                left = [c for cs in self._closing.values() for c in cs]
            for c in left:
                self._kill(c)
            self.wait_closing(1.0)
        self._browsers = {}

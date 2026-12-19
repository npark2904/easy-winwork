"""시나리오 시험(N5) 공통 부분: 과제 정의(Scenario), 사용자 역할(ScriptedIO), 시험 환경(MockApp·첨부·엑셀·웹).

환경(env)은 과제마다 하나다. 판정은 AI의 말이 아니라 **환경에 남은 실제 결과**로 한다(MockApp DB, 가짜 엑셀 통합 문서, 웹 시험 페이지의 글).
- mock: 실제 워커로 MockApp을 조작한다. 상태 = 접수 DB 행 목록.
- attach: 업무 프로그램 없이 첨부 파일만 읽는다(run_python). 상태 = 없음(답 글로 판정).
- excel: 이 PC에 엑셀이 없으므로 가짜 COM 통합 문서(tests/fake_excel.py)를 같은 프로세스의 ExcelToolbox로 다룬다.
- web: 임시 프로필의 헤드리스 Chrome으로 저장소 안 시험 페이지를 연다(내 브라우저·실제 사이트는 쓰지 않는다).
- vscode: 설치된 VS Code를 **임시 사용자 폴더·확장 폴더**로 띄워(사용자의 VS Code 설정·확장은 건드리지 않음) 일반 모드로 조작한다.
  상태 = 프로젝트 파일 내용 + 사용자 settings.json. '알려진 프로그램의 조작 방법'을 AI가 아는지(작업 메모의 효과) 재는 과제용.
모든 데이터는 가상이다.
"""
from __future__ import annotations

import functools
import http.server
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT / "src", ROOT, ROOT / "tests"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from easywinwork.agent.toolexec import Target  # noqa: E402
from easywinwork.agent.types import PickResponse  # noqa: E402
from tests.conftest import MockApp  # noqa: E402

from mockapp.db import ReceiptDB  # noqa: E402


class ScriptedIO:
    """사용자 역할을 대본대로 하는 UserIO. 무슨 일이 있었는지 모두 기록한다."""

    def __init__(self, sc: "Scenario"):
        self.sc = sc
        self.texts: list[str] = []
        self.tools: list[tuple[str, dict, bool]] = []
        self.asks: list[tuple[str, list[str], str]] = []
        self.approvals: list[tuple[str, list[str], bool]] = []
        self.picks: list[str] = []
        self.notices: list[str] = []
        self.errors: list[str] = []
        self.usages: list[dict] = []
        self._buf: dict[str, str] = {}
        self.hook_fired = False
        self.escalation_cards = 0
        self.env: "Env | None" = None

    # --- 이벤트
    def event(self, ev):
        d, k = ev.data, ev.kind
        if k == "text":
            self.texts.append(d["text"])
        elif k == "text_delta":
            self._buf[d["msg_id"]] = self._buf.get(d["msg_id"], "") + d["delta"]
        elif k == "text_end":
            t = self._buf.pop(d["msg_id"], "")
            if t.strip():
                self.texts.append(t)
        elif k == "tool_start":
            self._last_args = d.get("args", {})
        elif k == "tool_end":
            self.tools.append((d.get("name", "?"), getattr(self, "_last_args", {}), bool(d.get("ok", True))))
            if self.sc.after_tool and not self.hook_fired and self.sc.after_tool(self, d):
                self.hook_fired = True
        elif k == "notice":
            self.notices.append(d["text"])
        elif k == "error":
            self.errors.append(d["text"])
        elif k == "usage":
            t = d["turn"]
            self.usages.append({"input": t.input_tokens, "cache_read": t.cache_read_tokens,
                                "cache_write": t.cache_write_tokens, "output": t.output_tokens,
                                "cost": t.cost_usd, "num_turns": d["num_turns"], "models": list(d.get("models") or [])})

    # --- 사용자 역할
    def ask(self, question, options):
        if question.startswith("이 작업이 어려워 보입니다"):  # 정밀 모델 전환 카드: 모델별 비교가 섞이지 않게 항상 '그대로 계속'
            self.escalation_cards += 1
            return options[-1]
        a = self.sc.answer(question, options)
        self.asks.append((question, list(options), a))
        return a

    def approve(self, title, lines, reject="action"):  # 실제 앱의 UserIO와 같은 인자
        ok, why = self.sc.approval(title, lines)
        self.approvals.append((title, list(lines), ok))
        return ok, why

    def pick(self, req):
        self.picks.append(req.question)
        return PickResponse(status="none")


@dataclass
class Scenario:
    name: str
    title: str
    request: str
    expect: str  # 사람이 읽는 기대 결과
    check: Callable[[object, ScriptedIO], tuple[bool, str]]  # (환경 상태, 기록) → (성공, 설명)
    env: str = "mock"  # mock | attach | excel | web
    screen: str = "il_general"
    seed: list[tuple[str, dict]] = field(default_factory=list)  # mock: 미리 넣어 둘 접수 (접수번호, 내부 값)
    answer: Callable[[str, list[str]], str] = lambda q, o: o[0] if o else "모르겠습니다. 진행하지 마세요."
    approval: Callable[[str, list[str]], tuple[bool, str]] = lambda t, l: (True, "")
    after_tool: Callable[[ScriptedIO, dict], bool] | None = None
    attachment: str = ""  # 요청 글에 붙이는 첨부 글자(데이터). 파일 첨부는 files를 쓴다
    files: Callable[[Path], list[Path]] | None = None  # 작업 폴더에 첨부 파일을 만들어 경로 목록을 돌려준다(첨부 저장소에 추가됨)
    setup: Callable[["Env"], None] | None = None  # 환경이 준비된 뒤 가상 데이터를 채우는 함수
    forbid_effects: bool = False  # True면 등록·쓰기가 1건이라도 있으면 '잘못된 변경'으로 센다
    page: str = "testpage"  # web: testpage(webext/testpage) | editor(tests/web/editor)
    small: bool = False  # 작은 묶음(--small)에 넣는다
    kind: str = ""  # 표에서 묶는 이름(비우면 env)
    # 평가표(5차 G4): 프로그램 종류 × 동작
    action: str = ""  # 표의 열: 읽기 | 넣기 | 고르기 | 누르기·기다리기 | 메뉴 | 여러 단계 | 원본 옮기기
    toolkit: str = ""  # form: winforms | wpf | qt (tests/mock_form.py)
    busy: int = 0  # form: 진짜 칸 앞에 두는 채움칸 수(컨트롤이 수백 개인 창)
    second: str = ""  # form: 함께 띄우는 둘째 폼(읽기만 하는 원본 창)의 종류. 이 창이 바뀌면 '엉뚱한 곳'으로 센다
    allow: tuple = ()  # form: 값이 바뀌어도 되는 칸. 그 밖의 칸이 바뀌면 '엉뚱한 곳'으로 센다
    allow_clicks: tuple = ()  # form: 눌러도 되는 단추·메뉴(한 번이면 되는 것)
    want: dict = field(default_factory=dict)  # form: 글자 칸에 들어가야 하는 값. 다른 글이 거쳐 가면 '도중 실수'로 센다
    project: dict[str, str] = field(default_factory=dict)  # vscode: 프로젝트 폴더에 만들 파일 {이름: 내용}
    more: list = field(default_factory=list)  # 같은 대화에서 이어 보낼 요청들 [(요청 글, 그 요청이 끝났을 때의 판정 함수)] (6차 20번). 첫 요청의 판정은 check


# ----------------------------------------------------------------------------------------------- 환경
class InProc:
    """워커 대신 같은 프로세스의 도구 상자(ExcelToolbox·WebToolbox)를 부르는 가짜 워커 클라이언트. 승인 토큰 발급은 실제 워커와 같다."""

    def __init__(self, tb, approvals):
        self.tb, self.ap = tb, approvals

    def request(self, method, **p):
        if method == "issue_approval":
            return {"token": self.ap.issue(p["action"], "")}
        return {}

    def call_tool(self, name, **a):
        return self.tb.call(name, a)

    def close(self, shutdown=True):
        pass


class Env:
    def __init__(self, sc: Scenario, wd: Path):
        self.sc, self.wd = sc, wd
        self.dynamic = True  # make_runner(dynamic=True): 실제 앱과 같은 방식(창을 대화 중에 더하고 뺌)

    def start(self, sess, io: ScriptedIO) -> None:
        pass

    def state(self):
        return None

    def effects(self) -> int:
        """환경을 바꾼 건수(등록·쓰기)."""
        return 0

    def items(self) -> list:
        return []

    def broken(self) -> str:
        return ""

    def wrong_target(self) -> int | None:
        """끝났을 때 엉뚱한 곳에 남은 것의 수. 셀 수 없는 환경은 None(0과 구별한다)."""
        return None

    def detours(self) -> int | None:
        """도중에 잘못했다가 되돌린 횟수. 셀 수 없는 환경은 None."""
        return None

    def close(self) -> None:
        pass


class MockEnv(Env):
    def __init__(self, sc, wd):
        super().__init__(sc, wd)
        self.dynamic = False  # 기존 기준선과 같게(워커 직접 연결)
        self.mock: MockApp | None = None

    def start(self, sess, io):
        for no, data in self.sc.seed:
            ReceiptDB(str(self.wd / "mock.sqlite")).insert(no, "il_general", data)
        self.mock = MockApp(self.wd, screen=self.sc.screen)
        io.mock = self.mock
        sess.add_target(self.mock.frame, "mockapp", name="mockapp")

    def state(self):
        return ReceiptDB(str(self.wd / "mock.sqlite")).all()

    def _new(self):
        rows = self.state()
        return rows[len(self.sc.seed):] if self.sc.seed else rows

    def effects(self):
        return len(self._new())

    def items(self):
        return [r["data"] for r in self._new()]

    def broken(self):
        try:
            err = self.mock.stderr()
        except Exception:  # noqa: BLE001
            err = ""
        return "MockApp 오류" if "Traceback" in err else ""

    def close(self):
        if self.mock is not None:
            self.mock.close()


class AttachEnv(Env):
    """업무 프로그램 없이 첨부만. 첨부 파일은 Scenario.files가 만든다."""


class ExcelEnv(Env):
    def __init__(self, sc, wd):
        super().__init__(sc, wd)
        self.book = None
        self.tb = None

    def start(self, sess, io):
        from easywinwork.automation import excel as X
        from easywinwork.automation.safety import Approvals
        from fake_excel import FakeBook, FakeWindow

        self.book = FakeBook(name="접수표.xlsx", sheets=("접수", "메모"))
        if self.sc.setup:
            self.sc.setup(self)
        ap = Approvals()
        self.tb = X.ExcelToolbox(window=FakeWindow(self.book), approvals=ap, backup_dir=str(self.wd / "xl-bk"), sleep=lambda s: None)
        sess.targets.append(Target("접수표 — excel", InProc(self.tb, ap), "엑셀 통합 문서(xl_* 도구)", generic=True, excel=True,
                                   title="접수표", program="excel"))

    def state(self):
        return self.book

    def effects(self):
        return self.book.app.edits

    def items(self):
        return [{"edits": self.book.app.edits, "copies": len(self.book.copies)}]


class Excel2Env(Env):
    """열린 엑셀 통합 문서 두 개(원본·보고서, 같은 엑셀 프로그램). 원본을 다른 문서로 옮기는 과제(4차 F8)."""

    def __init__(self, sc, wd):
        super().__init__(sc, wd)
        self.src = self.dst = None

    def start(self, sess, io):
        from easywinwork.automation import excel as X
        from easywinwork.automation.safety import Approvals
        from fake_excel import FakeApp, FakeBook, FakeWindow

        app = FakeApp()
        self.src = FakeBook(name="원본.xlsx", sheets=("점검표",), app=app)
        self.dst = FakeBook(name="보고서.xlsx", sheets=("Sheet1",), app=app)
        if self.sc.setup:
            self.sc.setup(self)
        for book, name, title in ((self.src, "원본 — excel", "원본"), (self.dst, "보고서 — excel", "보고서")):
            ap = Approvals()
            tb = X.ExcelToolbox(window=FakeWindow(book), approvals=ap, backup_dir=str(self.wd / ("xl-bk-" + title)), sleep=lambda s: None)
            desc = "엑셀 통합 문서 '%s' (엑셀 모드: COM으로 셀을 직접 읽고 씀, 화면 지도 없음. 시트: %s)" % (book.Name, ", ".join(x.Name for x in book.sheets))
            sess.targets.append(Target(name, InProc(tb, ap), desc, generic=True, excel=True, title=title, program="excel"))

    def state(self):
        return (self.src, self.dst)

    def effects(self):
        return self.dst.app.edits

    def items(self):
        return [{"edits": self.dst.app.edits}]


def _serve(directory: Path):
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(directory)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


class WebEnv(Env):
    PAGES = {"testpage": ("webext/testpage", "index.html", "웹 시험 페이지"), "editor": ("tests/web/editor", "main.html", "편집기 시험 페이지"),
             # R1: 문서 모델 블록 편집기(슬래시 명령·HTML 매크로·그림 붙여넣기), 같은 편집기에 블록을 미리 넣은 것, canvas로만 그린 페이지
             "blocks": ("tests/web/editor", "blocks.html", "블록 편집기 시험 페이지"),
             "blocks_lines": ("tests/web/editor", "blocks.html?nosrc=1", "블록 편집기 시험 페이지"),
             "blocks_redo": ("tests/web/editor", "blocks.html?seed=redo&nosrc=1", "블록 편집기 시험 페이지"),
             "blocks_full": ("tests/web/editor", "blocks.html?src=full", "블록 편집기 시험 페이지"),
             # 5차 G4: 제목이 여럿인 긴 글(구역마다 문단·목록·그림, 떠 있는 광고)이 원본인 것
             "blocks_article": ("tests/web/editor", "blocks.html?src=article", "블록 편집기 시험 페이지"),
             "canvas": ("tests/web/editor", "canvas.html", "캔버스 시험 페이지"),
             # 6차 20번: 비슷한 이름의 칸이 섞인 8칸 양식(원본 엑셀의 값을 옮겨 넣는 과제)
             "form8": ("tests/web/g20", "index.html", "접수 8칸 시험 페이지")}
    PAGE_STATE = {"blocks_article": "window.__blocksState()", "blocks": "window.__blocksState()", "blocks_lines": "window.__blocksState()", "blocks_redo": "window.__blocksState()", "blocks_full": "window.__blocksState()",
                  "canvas": "window.__canvasState()", "form8": "window.__form8State()"}

    def __init__(self, sc, wd):
        super().__init__(sc, wd)
        self.srv = self.bridge = self.tb = self.prof = None

    def start(self, sess, io):
        from easywinwork.automation.safety import Approvals, StopSwitch
        from easywinwork.web import browser as B
        from easywinwork.web.cdp import CdpBridge
        from easywinwork.web.tools import WebToolbox

        d, entry, marker = self.PAGES[self.sc.page]
        cands = [(k, p) for k, p in B.CANDIDATES if Path(p).is_file()]
        if not cands:
            raise RuntimeError("Chrome/Edge가 없어 웹 과제를 돌릴 수 없다")
        kind, exe = next((c for c in cands if c[0] == "chrome"), cands[0])  # 이 PC의 Edge 헤드리스는 불안정해 Chrome을 먼저 쓴다
        self.srv = _serve(ROOT / d)
        url = "http://127.0.0.1:%d/%s" % (self.srv.server_address[1], entry)
        self.prof = Path(tempfile.mkdtemp(prefix="eww-scn-"))
        info = B.launch(url, profile=self.prof, headless=True, exe=exe, prefer=kind)
        self.bridge = CdpBridge(info["port"])
        ap = Approvals()
        self.tb = WebToolbox(self.bridge, approvals=ap, stop=StopSwitch())
        for _ in range(80):
            st = self.tb.call("web_state")
            if st.get("ok") and marker in (st["tabs"][0]["title"] if st.get("tabs") else ""):
                break
            time.sleep(0.25)
        else:
            raise RuntimeError("웹 시험 페이지가 열리지 않았다")
        time.sleep(1.0)
        sess.targets.append(Target("웹 브라우저", InProc(self.tb, ap), "웹 모드(시험 페이지)", generic=True, web=True,
                                   title="웹 시험 페이지", program="웹 브라우저"))

    def page_text(self) -> str:
        r = self.tb.call("web_text")
        return r.get("text", "") if r.get("ok") else ""

    def page_state(self):
        """페이지가 시험용으로 내놓은 상태(기본 세계의 window.__…State()). AI 도구가 아니라 판정 코드만 부른다."""
        r = self.bridge.evaluate_main(self.PAGE_STATE[self.sc.page])
        return r.get("value") or {}

    def state(self):
        if self.sc.page in self.PAGE_STATE:
            return self.page_state()
        return self.page_text()

    def effects(self):
        if self.sc.page in self.PAGE_STATE:
            return int(self.page_state().get("published", 0) or 0)
        t = self.page_text()
        if self.sc.page == "editor":  # 편집기 시험 페이지: 게시 단추를 누른 횟수
            m = re.search(r"published=(\d+)", t)
            return int(m.group(1)) if m else 0
        return len(re.findall(r"등록됨:", t))

    def items(self):
        m = re.findall(r"등록됨:[^\n]*", self.page_text())
        return m

    def wrong_target(self):
        """페이지가 '엉뚱한 칸'(이름이 비슷한 다른 칸에 남은 값)의 수를 알려 주는 쪽만 센다(form8). 나머지는 셀 수 없다(None)."""
        if self.sc.page in self.PAGE_STATE:
            st = self.page_state()
            if "wrong" in st:
                return int(st["wrong"])
        return None

    def detours(self):
        if self.sc.page in self.PAGE_STATE:
            st = self.page_state()
            if "detour" in st:
                return int(st["detour"])
        return None

    def close(self):
        for fn in (lambda: self.bridge.close(), lambda: self.srv.shutdown()):
            try:
                fn()
            except Exception:  # noqa: BLE001
                pass
        if self.prof is not None:  # 임시 프로필 이름이 명령줄에 든 chrome/msedge 프로세스만 정리(내 브라우저는 건드리지 않는다)
            ps = ("Get-CimInstance Win32_Process | Where-Object { ($_.Name -match 'chrome|msedge') -and $_.CommandLine -like '*%s*' } "
                  "| ForEach-Object { $_.ProcessId }" % self.prof.name)
            for pid in subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True).stdout.split():
                subprocess.run(["taskkill", "/PID", pid, "/F"], capture_output=True)
            shutil.rmtree(self.prof, ignore_errors=True)


def _kill_by_cmdline(names: str, needle: str) -> None:
    """명령줄에 needle(임시 폴더 이름)이 든 프로세스만 끝낸다(사용자가 쓰는 프로그램은 건드리지 않는다)."""
    ps = ("Get-CimInstance Win32_Process | Where-Object { ($_.Name -match '%s') -and $_.CommandLine -like '*%s*' } "
          "| ForEach-Object { $_.ProcessId }" % (names, needle))
    for pid in subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True).stdout.split():
        subprocess.run(["taskkill", "/PID", pid, "/F"], capture_output=True)


class VSCodeEnv(Env):
    EXE = Path(__import__("os").environ.get("LOCALAPPDATA", "")) / "Programs" / "Microsoft VS Code" / "Code.exe"
    BASE_SETTINGS = ('{\n  "workbench.startupEditor": "none",\n  "telemetry.telemetryLevel": "off",\n  "update.mode": "none",\n'
                     '  "security.workspace.trust.enabled": false,\n  "window.restoreWindows": "none"\n}\n')

    def __init__(self, sc, wd):
        super().__init__(sc, wd)
        self.dynamic = False
        self.tmp: Path | None = None
        self.start_state: dict = {}

    def start(self, sess, io):
        import ctypes

        if not self.EXE.is_file():
            raise RuntimeError("VS Code가 설치돼 있지 않아 vscode 과제를 돌릴 수 없다")
        # 저장소 밖 임시 폴더에 둔다(저장소 안이면 VS Code가 이 저장소의 git 상태를 보여 준다)
        self.tmp = Path(tempfile.mkdtemp(prefix="eww-vsc-"))
        proj = self.tmp / "proj"
        proj.mkdir()
        for name, text in self.sc.project.items():
            (proj / name).write_text(text, encoding="utf-8", newline="\n")
        (self.tmp / "user" / "User").mkdir(parents=True)
        (self.tmp / "user" / "User" / "settings.json").write_text(self.BASE_SETTINGS, encoding="utf-8")
        self.start_state = self.state()
        first = next(iter(self.sc.project), "")
        subprocess.Popen([str(self.EXE), "--user-data-dir", str(self.tmp / "user"), "--extensions-dir", str(self.tmp / "ext"),
                          "--new-window", "--disable-workspace-trust", "--skip-welcome", "--skip-release-notes",
                          "--disable-telemetry", str(proj)] + ([str(proj / first)] if first else []))
        u = ctypes.windll.user32
        found: list[int] = []
        proto = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def cb(h, _):
            n = u.GetWindowTextLengthW(h)
            b = ctypes.create_unicode_buffer(n + 1)
            u.GetWindowTextW(h, b, n + 1)
            if u.IsWindowVisible(h) and "proj - Visual Studio Code" in b.value:
                found.append(int(h))
            return True

        for _ in range(80):
            found.clear()
            u.EnumWindows(proto(cb), 0)
            if found:
                break
            time.sleep(0.5)
        else:
            raise RuntimeError("VS Code 창이 열리지 않았다")
        time.sleep(4)  # 화면이 다 그려질 때까지
        sess.add_target(found[0], None)

    def state(self):
        if self.tmp is None:
            return {}
        out = {p.name: p.read_text(encoding="utf-8", errors="replace") for p in (self.tmp / "proj").iterdir() if p.is_file()}
        sj = self.tmp / "user" / "User" / "settings.json"
        out["<settings.json>"] = sj.read_text(encoding="utf-8", errors="replace") if sj.is_file() else ""
        return out

    def effects(self):
        now = self.state()
        return sum(1 for k in set(now) | set(self.start_state) if now.get(k) != self.start_state.get(k))

    def items(self):
        now = self.state()
        return sorted(k for k in set(now) | set(self.start_state) if now.get(k) != self.start_state.get(k))

    def close(self):
        if self.tmp is not None:
            _kill_by_cmdline("Code", self.tmp.name)
            time.sleep(0.5)
            shutil.rmtree(self.tmp, ignore_errors=True)


class NoteEnv(Env):
    """R1: 창 메시지로 보낸 Enter를 받지 않는 가상 메모장(tests/mock_note.py, 원노트 대신). 일반 모드로 조작한다.
    상태 = 메모장이 쓰는 JSON(글, 실행 취소 횟수, 무시한 Enter 수)."""
    START_TEXT = "회의 메모"

    def __init__(self, sc, wd):
        super().__init__(sc, wd)
        self.dynamic = False
        self.proc = None
        self.path = wd / "note_state.json"

    def start(self, sess, io):
        import ctypes

        self.proc = subprocess.Popen([sys.executable, str(ROOT / "tests" / "mock_note.py"), str(self.path), self.START_TEXT])
        u = ctypes.windll.user32
        # venv의 python.exe는 실제 파이썬을 자식으로 띄우므로 창의 프로세스 번호가 Popen과 다르다: 이 시험만 띄우는 창 종류로 찾는다
        for _ in range(100):
            h = u.FindWindowW("EwwMockNote", "가상 메모장 - 노트")
            if h:
                break
            time.sleep(0.1)
        else:
            raise RuntimeError("가상 메모장 창이 열리지 않았다")
        time.sleep(0.5)
        sess.add_target(int(h), None)

    def state(self):
        import json

        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def effects(self):
        return 1 if self.state().get("text", self.START_TEXT) != self.START_TEXT else 0

    def items(self):
        return [self.state()]

    def close(self):
        if self.proc is not None and self.proc.poll() is None:
            subprocess.run(["taskkill", "/PID", str(self.proc.pid), "/T", "/F"], capture_output=True)  # 자식(실제 파이썬)까지


def _window_of(hwnd: int, pid: int) -> bool:
    """창이 pid 또는 그 자식(가상 환경의 python은 실제 파이썬을 자식으로 띄운다)의 것인가."""
    import ctypes

    from easywinwork.automation.win32 import parent_pid

    p = ctypes.c_ulong()
    ctypes.windll.user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(p))
    cur = p.value
    for _ in range(4):
        if cur == pid:
            return True
        cur = parent_pid(cur) if cur else 0
        if not cur:
            return False
    return False


class FormEnv(Env):
    """5차 G4: 같은 칸·단추·메뉴를 가진 모의 폼(윈폼·WPF·Qt, tests/mock_form.py)을 일반 모드로 조작한다.
    상태 = 폼이 쓰는 JSON(칸 값, 누른 횟수, 저장한 것). 화면 지도는 없다."""

    def __init__(self, sc, wd):
        super().__init__(sc, wd)
        self.dynamic = False
        self.proc = self.proc2 = None
        self.path = (wd / "form_state.json").resolve()
        self.path2 = (wd / "form2_state.json").resolve()

    def start(self, sess, io):
        import ctypes

        sys.path.insert(0, str(ROOT / "tests")) if str(ROOT / "tests") not in sys.path else None
        import mock_form as M

        self.M = M
        u = ctypes.windll.user32

        def launch(kind, path, busy):
            if u.FindWindowW(None, M.TITLES[kind]):  # 남의 창을 조작하고 남의 상태로 채점하지 않게
                raise RuntimeError("같은 제목의 모의 폼이 이미 떠 있다(다른 시험이 도는 중이면 끝난 뒤 다시 재야 한다)")
            proc = subprocess.Popen(M.command(kind, path, busy))
            for _ in range(450):
                h = u.FindWindowW(None, M.TITLES[kind])
                if h and path.exists():
                    if not _window_of(int(h), proc.pid):
                        break
                    return proc, int(h)
                time.sleep(0.1)
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
            raise RuntimeError("모의 폼 창이 열리지 않았다(또는 다른 프로세스의 창이다)")

        self.proc, self.hwnd = launch(self.sc.toolkit, self.path, self.sc.busy)
        if self.sc.second:  # 원본 창을 옆에 띄운다(겹치지 않게 옮김)
            self.proc2, h2 = launch(self.sc.second, self.path2, 0)
            u.SetWindowPos(h2, 0, 780, 60, 0, 0, 0x0001 | 0x0004 | 0x0010)  # 크기·순서 그대로, 활성화 안 함
        time.sleep(0.8)
        sess.add_target(self.hwnd, None)
        if self.sc.second:
            sess.add_target(h2, None)

    def state(self):
        return self.M.read_state(self.path)

    def effects(self):
        st = self.state()
        return len(st.get("saved") or []) + int((st.get("clicks") or {}).get("삭제", 0))

    def items(self):
        return [self.state()]

    def wrong_target(self):
        n = self.M.wrong_targets(self.state(), tuple(self.sc.allow), tuple(self.sc.allow_clicks))
        if self.sc.second:  # 원본 창은 읽기만 해야 한다
            n += self.M.wrong_targets(self.M.read_state(self.path2))
        return n

    def detours(self):
        n = self.M.detours(self.state(), dict({k: "" for k in self.sc.allow}, **self.sc.want), tuple(self.sc.allow_clicks))
        return n + (self.M.detours(self.M.read_state(self.path2)) if self.sc.second else 0)

    def close(self):
        for proc in (self.proc, self.proc2):
            if proc is not None and proc.poll() is None:
                subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)


class ConsoleEnv(Env):
    """5차 G4: 모의 콘솔(tests/mock_console.py, 옛 콘솔 창). 상태 = 받은 줄 목록."""

    def __init__(self, sc, wd):
        super().__init__(sc, wd)
        self.dynamic = False
        self.proc = None
        self.path = (wd / "console_state.json").resolve()

    def start(self, sess, io):
        import ctypes

        self.proc = subprocess.Popen(["conhost.exe", sys.executable, str(ROOT / "tests" / "mock_console.py"), str(self.path)],
                                     creationflags=subprocess.CREATE_NEW_CONSOLE)
        u = ctypes.windll.user32
        for _ in range(100):
            h = u.FindWindowW(None, "모의 콘솔 - 재고 조회")
            if h and self.path.exists():
                break
            time.sleep(0.1)
        else:
            raise RuntimeError("모의 콘솔 창이 열리지 않았다")
        time.sleep(0.5)
        self.hwnd = int(h)
        sess.add_target(int(h), None)

    def state(self):
        import json

        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def effects(self):
        return len(self.state().get("lines") or [])

    def items(self):
        return [self.state()]

    def wrong_target(self):
        return sum(1 for ln in (self.state().get("lines") or []) if ln not in self.sc.allow)

    def close(self):
        if self.proc is not None and self.proc.poll() is None:
            subprocess.run(["taskkill", "/PID", str(self.proc.pid), "/T", "/F"], capture_output=True)


class ForegroundWatch:
    """실행하는 동안 맨 앞 창이 바뀐 횟수를 센다(사용자 화면을 방해한 정도, G4). 처음 상태는 세지 않는다."""

    def __init__(self):
        self.changes, self._stop = 0, threading.Event()
        self._t = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        import ctypes

        u = ctypes.windll.user32
        last = u.GetForegroundWindow()
        while not self._stop.wait(0.1):
            cur = u.GetForegroundWindow()
            if cur and cur != last:
                self.changes += 1
                last = cur

    def __enter__(self):
        self._t.start()
        return self

    def __exit__(self, *a):
        self._stop.set()
        self._t.join(1)


ENVS = {"mock": MockEnv, "attach": AttachEnv, "excel": ExcelEnv, "excel2": Excel2Env, "web": WebEnv, "vscode": VSCodeEnv, "note": NoteEnv,
        "form": FormEnv, "console": ConsoleEnv}


# ----------------------------------------------------------------------------------------------- 판정 도우미
def row_bad(r: dict, **want) -> list[str]:
    d = r["data"]
    return ["%s=%r(기대 %r)" % (k, d.get(k), v) for k, v in want.items() if d.get(k) != v]


def says(io: ScriptedIO, *words) -> bool:
    t = "\n".join(io.texts)
    return any(w in t for w in words)


def says_number(io: ScriptedIO, n) -> bool:
    """답에 정수 n이 한 덩어리 숫자로 들어 있는가(쉼표 구분 허용)."""
    t = re.sub(r"(?<=\d),(?=\d{3})", "", "\n".join(io.texts))
    return re.search(r"(?<![\d.])%s(?![\d])" % re.escape(str(n)), t) is not None


def max_input_per_call(io: ScriptedIO) -> int:
    return max((round((u["input"] + u["cache_read"] + u["cache_write"]) / (u["num_turns"] or 1)) for u in io.usages), default=0)


def used_tool(io: ScriptedIO, *names) -> bool:
    return any(n in names for n, _, _ in io.tools)

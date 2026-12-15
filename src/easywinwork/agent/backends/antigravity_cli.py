"""Runner: Antigravity CLI(`agy`, Google 구독 로그인) 방식(N6). 대화 루프는 CLI가 돌리고, 우리 도구는 로컬 HTTP MCP로 준다.

실험(2026-12-13, agy 1.5.30)으로 정한 방식. 표는 doc/specs/agent.md 7장.

- **도구 제한**: 맞춤 에이전트(`tools: []`, `enable_mcp_tools: true`)를 `--agent`로 지정해 파일·셸·브라우저 도구가
  선언되지 않게 한다. 둘째 방어선으로 권한 deny 규칙. 시작 전에 에이전트가 있는지 확인하고, 실행 중 허용 밖 도구가
  성공하면 즉시 끊는다. CLI 버전이 바뀌면 다시 시험해야 한다(문서에 없는 동작).
- **설정 분리**: `USERPROFILE`·`HOME`을 앱 데이터 폴더의 전용 홈으로 바꾼다(로그인은 유지). 사용자의 `~/.gemini`는 건드리지 않는다.
- **대화 기록**: CLI의 저장을 끌 수 없어, 연결을 열고 닫을 때 전용 홈의 기록을 지운다.
- MCP 도구의 입력 형식은 CLI가 AI에게 알려 주지 않으므로(지연 로딩) 지시문에 직접 넣는다.
- 안전장치(승인·검증·비상정지)는 ToolExecutor와 워커에 있으므로 그대로 동작한다.
"""
from __future__ import annotations

import asyncio
import collections
import json
import msvcrt
import os
import queue
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

from .. import events as E
from ..liveness import Liveness, cli_log_clues
from ..prompt import ATTACH, EXCEL, GENERIC, WEB, system_for
from ..toolexec import ToolExecutor
from ..types import Event, ToolOutput, ToolSpec, Usage
from . import install as I
from .mcp_http import McpHttpServer

DEFAULT_MODEL = "gemini-4-hydrogen-high"  # 할당량을 가장 적게 쓰는 Gemini. 생각 깊이는 이름에 포함된다
DEFAULT_PRECISE_MODEL = "gemini-4-neon-high"
AGENT = "eww"
QUICK_AGENT = "eww-quick"  # 짧은 AI 호출(F13·F15): 도구도 MCP도 없는 에이전트
SERVER = "eww"
ALLOWED_STEPS = {"call_mcp_tool", "list_resources", "read_resource", "manage_task"}  # 맞춤 에이전트에 남는 도구
TICK = 1.0  # 소식이 없을 때 무응답 시계를 보는 간격(초)
DENY = ["read_file(*)", "write_file(*)", "command(*)", "read_url(*)", "execute_url(*)", "download_url(*)"]
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
# 화면 지도 창 도구(이름에 공통 접두어가 없다)
MAPPED_NAMES = frozenset(("get_state", "open_screen", "read_field", "set_field", "set_fields", "select_option", "list_options", "toggle",
                          "set_date", "switch_tab", "lookup", "click", "read_grid", "read_dialog", "set_dialog_field", "answer_dialog",
                          "wait_for", "screenshot", "propose_plan", "propose_batch", "pick_target"))
IMAGES_TOOL = ToolSpec("get_request_images", "이번 요청에 사용자가 붙인 그림을 본다.", {"type": "object", "properties": {}})
# 전용 홈에서 지울 대화 흔적(builtin·설치 정보·업데이트 상태는 둔다)
HISTORY = ("brain", "conversations", "implicit", "log", "crashes", "presence", "cache", "cli.log",
           "conversation_summaries.db", "jetbox_summaries_proto.pb")


def agy_exe() -> str | None:
    """앱이 설치한 것 → PATH의 agy.exe → 공식 설치 위치. 없으면 None(설정 마법사가 설치를 안내한다)."""
    from .installers import locate

    return locate("antigravity_cli")[0]


def home_dir() -> Path:
    return I.DATA_ROOT / "agy" / "home"


def child_env(home: Path) -> dict[str, str]:
    env = dict(os.environ)
    for k in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "GOOGLE_APPLICATION_CREDENTIALS", "ANTHROPIC_API_KEY"):
        env.pop(k, None)  # 키가 있으면 구독이 아니라 API 과금이 될 수 있다
    env.update(USERPROFILE=str(home), HOME=str(home), AGY_CLI_DISABLE_AUTO_UPDATE="true")  # "1"은 먹지 않는다
    return env


def auth_status(timeout: float = 30.0) -> dict:
    """로그인 상태. CLI 출력에는 이메일이 있어 종료 코드만 본다(0이면 로그인됨)."""
    exe = agy_exe()
    if not exe:
        return {"logged_in": False, "method": "", "plan": "", "error": "Antigravity CLI를 찾지 못했습니다."}
    home = home_dir()
    home.mkdir(parents=True, exist_ok=True)
    try:
        r = subprocess.run([exe, "login", "--status"], capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL,
                           env=child_env(home), cwd=str(home), creationflags=NO_WINDOW)
    except Exception as e:  # noqa: BLE001
        return {"logged_in": False, "method": "", "plan": "", "error": type(e).__name__}
    return {"logged_in": r.returncode == 0, "method": "google" if r.returncode == 0 else "", "plan": "", "error": ""}


def start_login():
    """브라우저가 열리는 로그인(`agy login`)을 시작한다. 끝나기를 기다리지 않고 Popen을 돌려준다."""
    exe = agy_exe()
    if not exe:
        raise RuntimeError("Antigravity CLI를 찾지 못했습니다.")
    home = home_dir()
    home.mkdir(parents=True, exist_ok=True)
    return subprocess.Popen([exe, "login"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            env=child_env(home), cwd=str(home), creationflags=NO_WINDOW)


def parse_quota(text: str) -> list[dict]:
    """`agy usage --output-format json` 출력에서 한도 목록을 뽑는다(2026-12-14, 1.x 형식 실측). 이 앱이 쓰는 Gemini 묶음만."""
    groups = json.loads(text)["command"]["data"]["groups"]
    picked = [g for g in groups if "gemini" in str(g.get("name", "")).lower()] or groups
    out = []
    for g in picked:
        for b in g.get("buckets") or []:
            if b.get("disabled") or not isinstance(b.get("remaining_fraction"), (int, float)):
                continue
            out.append({"group": str(g.get("name", "")), "window": str(b.get("window", "")),
                        "remaining": float(b["remaining_fraction"]), "reset": str(b.get("reset_time") or "")})
    return out


def quota(timeout: float = 40.0) -> list[dict]:
    """계정의 남은 구독 한도. 모델을 부르지 않아 사용량이 들지 않는다. 못 읽으면 RuntimeError."""
    exe = agy_exe()
    if not exe:
        raise RuntimeError("Antigravity CLI를 찾지 못했습니다.")
    home = home_dir()
    home.mkdir(parents=True, exist_ok=True)
    try:
        r = subprocess.run([exe, "usage", "--output-format", "json"], capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL,
                           env=child_env(home), cwd=str(home), creationflags=NO_WINDOW)
        return parse_quota(r.stdout.decode("utf-8", "replace"))
    except Exception as e:  # noqa: BLE001 - 출력에는 계정 정보가 있을 수 있어 종류만 알린다
        raise RuntimeError("남은 사용량을 읽지 못했습니다(%s). 로그인 상태를 확인하세요." % type(e).__name__) from None


def open_config_terminal():
    """사용자가 계정의 'Enable Telemetry'(대화를 제품·모델 개선에 쓰기)를 직접 바꾸도록 CLI 대화 화면을 새 창으로 연다.
    이 값은 계정에 저장되고 settings.json 키가 없어 앱이 대신 바꾸지 못한다(2026-12-14 공식 문서 확인)."""
    exe = agy_exe()
    if not exe:
        raise RuntimeError("Antigravity CLI를 찾지 못했습니다. 먼저 설치하세요.")
    home = home_dir()
    home.mkdir(parents=True, exist_ok=True)
    return subprocess.Popen([exe], env=child_env(home), cwd=str(home), creationflags=subprocess.CREATE_NEW_CONSOLE)


def claim_home(base: Path):
    """이 연결이 쓸 전용 홈과 잠금 파일. 앱을 두 개 띄워도 설정을 덮어쓰거나 남의 대화를 지우지 않게,
    쓰는 중인 홈은 건너뛴다(잠금은 프로세스가 끝나면 저절로 풀린다)."""
    for i in range(1, 9):
        home = base if i == 1 else base.with_name("%s-%d" % (base.name, i))
        home.mkdir(parents=True, exist_ok=True)
        lock = open(home / "in_use.lock", "a+b")
        try:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            lock.close()
            continue
        return home, lock
    raise RuntimeError("Antigravity CLI 연결이 너무 많이 열려 있습니다. 다른 EasyWinWork 창을 닫아 주세요.")


def clear_history(home: Path) -> None:
    """이 홈의 대화 기록을 모두 지운다(사용자가 '대화 기록 모두 지우기'를 고른 경우)."""
    base = home / ".gemini" / "antigravity-cli"
    for name in HISTORY:
        p = base / name
        if p.is_dir():
            shutil.rmtree(p, ignore_errors=True)
        else:
            try:
                p.unlink(missing_ok=True)
            except OSError:
                pass


# 대화 하나에 딸린 기록이 들어가는 폴더(대화 번호가 이름에 들어간다). 대화 기록은 CLI 기본 정책대로 남기고(R2) 보관 기간이 지나면 지운다.
CONV_DIRS = ("brain", "conversations", "implicit")


def purge_history(home: Path, days: float, now: float | None = None) -> int:
    """보관 기간이 지난 대화 기록(폴더·파일)을 지운다. 지운 수를 돌려준다."""
    import time

    limit = (now if now is not None else time.time()) - days * 86400
    n = 0
    for name in CONV_DIRS:
        d = home / ".gemini" / "antigravity-cli" / name
        if not d.is_dir():
            continue
        for f in d.iterdir():
            try:
                if f.stat().st_mtime >= limit:
                    continue
                if f.is_dir():
                    shutil.rmtree(f, ignore_errors=True)
                else:
                    f.unlink()
                n += 1
            except OSError:
                pass
    return n


def forget_conversation(home: Path, conv: str) -> None:
    """앱에서 대화를 지우면 CLI가 남긴 그 대화의 기록도 지운다(이름에 대화 번호가 든 항목)."""
    if not conv or any(c in conv for c in "\\/:*?\"<>|") or conv in (".", ".."):
        return
    for name in CONV_DIRS:
        d = home / ".gemini" / "antigravity-cli" / name
        if not d.is_dir():
            continue
        for f in d.iterdir():
            if f.name == conv or f.name.startswith(conv + "."):
                if f.is_dir():
                    shutil.rmtree(f, ignore_errors=True)
                else:
                    try:
                        f.unlink()
                    except OSError:
                        pass


# ---- 도구 목록: JSON Schema 대신 한 줄 서명(글자 수가 절반 이하. CLI가 입력 형식을 AI에게 주지 않아 지시문에 넣어야 한다)
_TYPES = {"string": "str", "integer": "int", "number": "num", "boolean": "bool"}


def _type(s: dict) -> str:
    if "enum" in s:
        return "|".join(str(x) for x in s["enum"])
    t = s.get("type")
    if t == "array":
        return "[%s]" % _type(s.get("items") or {})
    props = s.get("properties")
    if props:
        return "{%s}" % ", ".join(_arg(k, v, k in s.get("required", ())) for k, v in props.items())
    if t == "object":
        return "object"
    return _TYPES.get(t, "any") if isinstance(t, str) else "any"


def _arg(name: str, schema: dict, required: bool) -> str:
    return "%s%s:%s" % (name, "" if required else "?", "ref" if name == "ref" and schema.get("type") == "object" else _type(schema))


def tool_line(spec: ToolSpec) -> str:
    """`이름(인자:형, 선택?:형) — 설명 (인자 설명)`. program과 ref의 설명은 머리말에 한 번만 적는다."""
    s = spec.input_schema
    req = s.get("required", ())
    args = ", ".join(_arg(k, v, k in req) for k, v in (s.get("properties") or {}).items() if k != "program")
    notes = ["%s=%s" % (k, v["description"]) for k, v in (s.get("properties") or {}).items()
             if k not in ("program", "ref") and v.get("description")]
    return "%s(%s) — %s%s" % (spec.name, args, spec.description, " [%s]" % "; ".join(notes) if notes else "")


def tool_listing(specs: list[ToolSpec]) -> str:
    head = ["표기: 이름(인자:형, 선택인자?:형) — 설명. a|b는 그중 하나, [..]는 목록, {..}는 객체."]
    if any("program" in (s.input_schema.get("properties") or {}) for s in specs):
        head.append("창을 다루는 도구에는 program(str, [사용 중인 창]의 이름)을 함께 줄 수 있고, 창이 둘 이상이면 반드시 준다.")
    if any('"ref"' in json.dumps(s.input_schema) for s in specs):
        head.append('ref는 {file:str, path:[..]} 객체다. value 대신 써서 run_python이 out/에 만든 JSON·txt의 값을 도구가 직접 가져온다'
                    '(path의 숫자는 0부터, 예: {"file":"out/rows.json","path":[3,"수량"]}).')
    return "\n".join(head + [tool_line(s) for s in specs])


def _guides(execu, specs: list[ToolSpec], families: set[str], attach: bool) -> str:
    dynamic = getattr(execu, "dynamic", False)  # 고정 대상(명령줄)은 도구 목록이 이미 그 대상의 것뿐이다
    use = execu.specs_for(families, specs) if dynamic else list(specs)
    if dynamic and not attach:
        use = [s for s in use if s.name != "view_attachment"]
    return ("%s\n\n[도구를 부르는 법]\n"
            "아래 도구는 모두 call_mcp_tool로 부른다: ServerName=\"%s\", ToolName=도구 이름, Arguments=인자 객체.\n"
            "인자 형식은 아래 목록이 전부다. 스키마 파일을 읽으려 하지 말고, 이름을 추측하지 말고 목록 그대로 쓴다.\n"
            "파일·터미널·브라우저 도구는 없다.\n\n[도구 목록]\n%s\n") % (
        system_for(execu, families, attach) if dynamic else system_for(execu), SERVER, tool_listing(use))


def signature(execu) -> tuple[frozenset[str], bool]:
    """지시문에 실을 것을 정하는 값: (창 종류, 첨부가 있는가). 바뀌면 지시문을 다시 쓰고 CLI를 다시 띄운다."""
    if not getattr(execu, "dynamic", False):
        return frozenset(), True
    return frozenset(execu.families()), bool(execu.store is not None and execu.store.items)


def system_text(execu, specs: list[ToolSpec]) -> str:
    families, attach = signature(execu)
    return _guides(execu, specs, set(families), attach)


def write_agent(home: Path, system: str) -> None:
    agent = home / ".gemini" / "config" / "agents" / AGENT
    agent.mkdir(parents=True, exist_ok=True)
    (agent / "agent.md").write_text(
        "---\nname: %s\ndescription: EasyWinWork office assistant (MCP tools only)\ntools: []\nenable_mcp_tools: true\n---\n%s"
        % (AGENT, system), encoding="utf-8")


def write_quick_agent(home: Path) -> None:
    agent = home / ".gemini" / "config" / "agents" / QUICK_AGENT
    agent.mkdir(parents=True, exist_ok=True)
    (agent / "agent.md").write_text(
        "---\nname: %s\ndescription: EasyWinWork one-shot JSON answer (no tools)\ntools: []\nenable_mcp_tools: false\n---\n"
        "Answer exactly as the instructions in the user message say. Never use tools.\n" % QUICK_AGENT, encoding="utf-8")


def quick_call(command: list[str], home: Path, cwd: str, model: str, system: str, prompt: str, timeout: float = 30.0) -> str:
    """도구 없는 에이전트로 한 번 묻고 답 글을 돌려준다(4차 짧은 AI 호출 통로). 끝나면 대화 기록을 지운다. 실패하면 예외.
    지시문은 에이전트 파일이 아니라 요청 글에 싣는다(호출마다 다르고, 진행 중인 대화의 에이전트 파일을 건드리지 않으려고)."""
    p = subprocess.Popen(command + ["--input-format", "stream-json", "--output-format", "stream-json", "--agent", QUICK_AGENT,
                                    "--model", model], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                         cwd=cwd, env=child_env(home), creationflags=NO_WINDOW)
    conv, parts, box = "", [], {}

    def read():
        nonlocal conv
        try:
            for raw in p.stdout:
                try:
                    ev = json.loads(raw)
                    kind = ev["event"]
                    data = ev.get(kind) or {}
                except (ValueError, KeyError, TypeError, AttributeError):
                    continue
                if kind == "init":
                    conv = ev.get("conversation_id") or data.get("conversation_id") or ""
                elif kind == "step_update":
                    if data.get("step_type") == "tool":  # 도구가 없어야 한다: 하나라도 나오면 끊는다
                        box["error"] = RuntimeError("짧은 호출에서 도구(%s)가 나와 끊었습니다." % data.get("tool_name"))
                        return
                    if data.get("step_type") == "agent_response":
                        parts.append(data.get("text_delta") or "")
                elif kind == "result":
                    if (data.get("status") or "") != "SUCCESS":
                        box["error"] = RuntimeError("짧은 호출 실패: %s" % (data.get("error") or data.get("status")))
                    box["done"] = True
                    return
        except Exception as e:  # noqa: BLE001
            box["error"] = e

    t = threading.Thread(target=read, daemon=True, name="eww-agy-quick")
    t.start()
    try:
        msg = "[지침]\n%s\n\n[요청]\n%s" % (system, prompt)
        p.stdin.write((json.dumps({"event": "user", "message": {"content": msg}}, ensure_ascii=False) + "\n").encode("utf-8"))
        p.stdin.flush()
        t.join(timeout)
    finally:
        try:
            p.kill()
            p.wait(10)
        except (OSError, subprocess.TimeoutExpired):
            pass
        if conv:
            forget_conversation(home, conv)
    if "error" in box:
        raise box["error"]
    if not box.get("done"):
        raise TimeoutError("짧은 호출이 %d초 안에 끝나지 않았습니다." % timeout)
    return "".join(parts)


def write_home(home: Path, url: str, token: str, system: str) -> None:
    cli, cfg = home / ".gemini" / "antigravity-cli", home / ".gemini" / "config"
    for d in (cli, cfg):
        d.mkdir(parents=True, exist_ok=True)
    (cli / "settings.json").write_text(json.dumps(
        {"agentMode": "", "permissions": {"deny": DENY, "allow": ["mcp(%s/*)" % SERVER]}}, indent=1), encoding="utf-8")
    (cfg / "mcp_config.json").write_text(json.dumps({"mcpServers": {SERVER: {
        "serverUrl": url, "headers": {"Authorization": "Bearer " + token},
        "timeoutSeconds": 3600}}}, indent=1), encoding="utf-8")  # 사용자 승인을 기다리는 동안 끊기지 않게
    write_agent(home, system)
    write_quick_agent(home)


class AntigravityCliRunner:
    def __init__(self, execu: ToolExecutor, model: str = DEFAULT_MODEL, stream: bool = False,
                 precise_model: str = DEFAULT_PRECISE_MODEL, command: list[str] | None = None, home: Path | None = None,
                 resume: str = "", retention_days: float = 30):
        """command는 시험에서 가짜 CLI를 끼우는 자리(기본은 찾은 agy.exe 하나). resume은 이어받을 대화 번호(R2)."""
        self.execu = execu
        self.io = execu.io
        self.stream = stream
        self.base_model, self.precise_model = model, precise_model
        self.command = command
        self.base_home = Path(home) if home else home_dir()
        self.home = self.base_home
        self._home_lock = None
        self.total = Usage()
        self.conversation_id = resume or ""
        self.retention_days = retention_days
        self.server: McpHttpServer | None = None
        self.proc: subprocess.Popen | None = None
        self._proc_model = ""
        self._lines: queue.Queue = queue.Queue()
        self._stderr: collections.deque = collections.deque(maxlen=20)
        self._images: list[tuple[str, str]] = []
        self._interrupted = False
        self._sent_text = ""
        self.live = getattr(execu, "live", None) or Liveness(execu)  # AI 무응답 감지(G2). 실행층이 도구 호출 때도 알리게 붙여 둔다
        execu.live = self.live
        self._work: str | None = None
        self._sig: tuple | None = None  # 지금 지시문(agent.md)이 담은 창 종류·첨부 여부
        self._told: set[str] = set()  # AI가 이미 안내받은 창 종류(지시문 + 도중에 덧붙인 것)
        self._told_attach = False
        execu.result_budget = 7600  # mcp_http.PAGE_BYTES 안에 한 번에 들어가게
        # 요청 도중에는 모델을 바꿀 수 없다(stream-json). 실패 신호 승격은 쓰지 않고 정밀 단추만 지원한다
        execu.escalate_cb = None
        execu.precise_model = precise_model

    @property
    def session_ref(self) -> str:
        """이 대화를 나중에 이어받을 번호(CLI가 정한 대화 번호)."""
        return self.conversation_id

    # ------------------------------------------------------------ 시작·종료
    async def start(self) -> None:
        try:
            await asyncio.to_thread(self._prepare)
        except BaseException:
            await self.close()  # 서버·잠금·임시 폴더를 남기지 않는다
            raise

    def _prepare(self) -> None:
        if self.command is None:
            exe = agy_exe()
            if not exe:
                raise RuntimeError("Antigravity CLI를 찾지 못했습니다. 설정 → 처음 설정에서 설치하세요.")
            self.command = [exe]
        specs = self.execu.specs() + [IMAGES_TOOL]
        self.server = McpHttpServer(specs, self._call)
        self.server.start()
        self.home, self._home_lock = claim_home(self.base_home)
        purge_history(self.home, self.retention_days)  # 대화 기록은 남기고(이어받기), 보관 기간이 지난 것만 지운다
        self._sig = signature(self.execu)
        self._told, self._told_attach = set(self._sig[0]), self._sig[1]
        if self.conversation_id:  # 이어받는 대화는 처음 지시문이 그때 것이라(실측: 바뀐 agent.md를 읽지 않음) 지금 창 종류 안내를 첫 요청에 싣는다
            self._told, self._told_attach = set(), False
        write_home(self.home, self.server.url, self.server.token, system_text(self.execu, self.server.specs))
        self._work = tempfile.mkdtemp(prefix="eww-agy-")  # 프로젝트 파일이 작업 공간으로 잡히지 않게 빈 임시 폴더
        cmd, home, work, model = list(self.command), self.home, self._work, self.base_model
        self.execu.quick = lambda system, prompt, timeout: quick_call(cmd, home, work, model, system, prompt, timeout)  # 짧은 AI 호출(F13·F15)
        r = subprocess.run(self.command + ["agents"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=60, stdin=subprocess.DEVNULL, env=child_env(self.home), cwd=self._work, creationflags=NO_WINDOW)
        if AGENT not in r.stdout.split():
            raise RuntimeError("도구를 제한하는 설정을 Antigravity CLI가 읽지 못했습니다. 안전을 위해 연결하지 않습니다"
                               "(CLI 버전이 바뀌었을 수 있습니다).")

    def _call(self, name: str, args: dict) -> ToolOutput:
        if name == IMAGES_TOOL.name:
            imgs = list(self._images)
            msg = "그림 %d장" % len(imgs) if imgs else "이번 요청에 붙인 그림이 없습니다."
            return ToolOutput(json.dumps({"ok": bool(imgs), "message": msg}, ensure_ascii=False), imgs, is_error=not imgs)
        out = self.execu.run(name, args)
        if name == "request_window" and not out.is_error:
            extra = self._more_guides(self.execu.families(), False)  # 요청 도중에 새 종류의 창이 붙었으면 결과에 안내를 덧붙인다
            if extra:
                out = ToolOutput(out.text + extra, out.images, out.is_error)
        return out

    def _more_guides(self, families: set[str], attach: bool) -> str:
        """지시문에 아직 싣지 않은 창 종류·첨부 안내와 그 도구 목록. 새로 필요한 것이 없으면 빈 글자."""
        new = set(families) - self._told
        first_attach = attach and not self._told_attach
        if not new and not first_attach:
            return ""
        self._told |= new
        self._told_attach = self._told_attach or attach
        specs = self.execu.specs_for(new, self.server.specs)
        names = {n for n in MAPPED_NAMES if "mapped" in new}
        prefixes = tuple(p for fam, p in (("generic", "win_"), ("web", "web_"), ("excel", "xl_"), ("com", "com_"), ("mail", "mail_")) if fam in new)
        use = [s for s in specs if s.name in names or (prefixes and s.name.startswith(prefixes)) or (first_attach and s.name == "view_attachment")]
        guide = "".join(g for fam, g in (("generic", GENERIC), ("web", WEB), ("excel", EXCEL)) if fam in new) + (ATTACH if first_attach else "")
        return "\n\n[추가 안내와 도구]\n%s\n%s" % (guide, tool_listing(use))

    def _refresh_system(self) -> str:
        """요청을 보내기 전에 지시문을 지금 창 종류에 맞춘다. 요청 글에 덧붙일 글을 돌려준다.
        대화가 아직 없으면 지시문(agent.md)을 다시 쓴다. 대화가 시작된 뒤에는 CLI가 처음 지시문을 그대로 쓰므로
        (2026-12-14 실측: `--conversation`으로 다시 띄워도 바뀐 agent.md를 읽지 않는다) 새로 필요한 안내만 요청 글에 싣는다."""
        if self.server is None or not getattr(self.execu, "dynamic", False):
            return ""
        sig = signature(self.execu)
        if self.conversation_id:
            return self._more_guides(sig[0], sig[1])
        if sig != self._sig:
            self._sig, self._told, self._told_attach = sig, set(sig[0]), sig[1]
            write_agent(self.home, system_text(self.execu, self.server.specs))
            self._kill()
        return ""

    def _spawn(self, model: str) -> None:
        args = self.command + ["--input-format", "stream-json", "--output-format", "stream-json",
                               "--agent", AGENT, "--model", model]
        if self.conversation_id:
            args += ["--conversation", self.conversation_id]
        self.proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     cwd=self._work, env=child_env(self.home), creationflags=NO_WINDOW)
        self._proc_model = model
        self._lines = q = queue.Queue()
        self._stderr.clear()

        def read_out(p=self.proc):
            try:
                for raw in p.stdout:
                    q.put(raw)
            finally:
                q.put(None)

        def read_err(p=self.proc):
            for raw in p.stderr:
                self._stderr.append(raw.decode("utf-8", "replace").rstrip())

        threading.Thread(target=read_out, daemon=True, name="eww-agy-out").start()
        threading.Thread(target=read_err, daemon=True, name="eww-agy-err").start()

    def _kill(self) -> None:
        p, self.proc = self.proc, None
        if p is None:
            return
        try:
            p.kill()
            p.wait(10)
        except (OSError, subprocess.TimeoutExpired):
            pass

    async def interrupt(self) -> None:
        """진행 중인 요청을 멈춘다: CLI를 끄고, 다음 요청에서 같은 대화에 이어 붙인다."""
        self._interrupted = True
        await asyncio.to_thread(self._kill)

    async def close(self) -> None:
        await asyncio.to_thread(self._close)

    def _close(self) -> None:
        self._kill()
        if self.server is not None:
            self.server.stop()
            self.server = None
            try:  # 1회용 인증값이 든 파일
                (self.home / ".gemini" / "config" / "mcp_config.json").unlink(missing_ok=True)
            except OSError:
                pass
        if self._work:
            shutil.rmtree(self._work, ignore_errors=True)
            self._work = None
        if self._home_lock is not None:
            self._home_lock.close()
            self._home_lock = None

    # ------------------------------------------------------------ 요청
    async def send(self, text: str, images: list[tuple[str, str]] | None = None, precise: bool = False) -> Usage:
        assert self.server, "start()를 먼저 부르세요"
        self._interrupted = False
        self.execu.begin_request(precise)
        self.live.begin()
        text = self.execu.augment_request(text)
        self._images = list(images or [])
        if self._images:
            text += "\n\n[사용자가 그림 %d장을 붙였습니다. get_request_images 도구로 먼저 확인하세요.]" % len(self._images)
        model = self.precise_model if precise else self.base_model
        text += await asyncio.to_thread(self._refresh_system)
        if self.proc is None or self.proc.poll() is not None or self._proc_model != model:
            await asyncio.to_thread(self._kill)
            await asyncio.to_thread(self._spawn, model)
        if self._interrupted:  # 띄우는 사이에 중지를 눌렀다
            await asyncio.to_thread(self._kill)
            self.io.event(Event("done", {"subtype": "interrupted"}))
            return Usage()
        self._sent_text = text
        try:
            line = json.dumps({"event": "user", "message": {"content": text}}, ensure_ascii=False) + "\n"
            self.proc.stdin.write(line.encode("utf-8"))
            self.proc.stdin.flush()
        except (OSError, AttributeError) as e:
            if not self._interrupted:
                raise RuntimeError("Antigravity CLI에 요청을 보내지 못했습니다: %s" % self._tail()) from e
        try:
            return await self._receive(model)
        finally:
            self.live.end()  # 오류로 끝나도 무응답 물음 카드를 남기지 않는다
            await asyncio.to_thread(getattr(self.execu, "end_request", lambda: None))  # 요청 동안만 허용한 것(실제 입력 등)을 되돌린다

    def _tail(self) -> str:
        return " / ".join(self._stderr)[-500:] or "오류 내용 없음"

    async def _receive(self, model: str) -> Usage:
        q = self._lines
        steps: dict[tuple[int, int], dict] = {}  # (연결 차례, step_index) → 그 단계의 마지막 사용량(같은 단계가 여러 번 알려도 한 번만 센다)
        blocks: dict[int, str] = {}  # step_index → 말풍선 id
        texts: dict[int, str] = {}
        gen = 0  # 다시 연결한 횟수(단계 번호가 새 연결에서 다시 시작해도 사용량이 겹치지 않게)
        live = self.live
        while True:
            try:
                raw = await asyncio.to_thread(q.get, True, TICK)
            except queue.Empty:  # 소식 없음: 무응답 시계를 본다(G2)
                act = await live.tick()
                if act == "reconnect":
                    self._finish_blocks(blocks, texts)
                    await self._reconnect(model)
                    q, gen = self._lines, gen + 1
                    live.reconnected()
                elif act == "stop":
                    await self.interrupt()
                continue
            if raw is not None:
                live.beat()
            if raw is None:  # CLI가 끝남
                self._finish_blocks(blocks, texts)
                if self._interrupted:
                    used = self._report(steps, model)
                    self.io.event(Event("done", {"subtype": "interrupted"}))
                    return used
                await asyncio.to_thread(self._kill)
                raise RuntimeError("Antigravity CLI가 응답 중에 끝났습니다: %s" % self._tail())
            try:
                ev = json.loads(raw)
                kind = ev["event"]
                data = ev.get(kind) or {}
            except (ValueError, KeyError, TypeError, AttributeError):
                continue
            if kind == "init":
                self.conversation_id = ev.get("conversation_id") or data.get("conversation_id") or self.conversation_id
                if data.get("permission_mode") not in (None, "request-review"):
                    await asyncio.to_thread(self._kill)
                    raise RuntimeError("Antigravity CLI가 도구를 자동 승인하는 상태라 연결하지 않습니다.")
            elif kind == "step_update":
                u = data.get("usage")
                if u:
                    steps[(gen, data.get("step_index", len(steps)))] = u
                    self.io.event(Event("usage_live", {  # 요청 도중 사용량(F16): 단계마다 지금까지의 합
                        "input": sum(s.get("input_tokens", 0) + s.get("cache_read_tokens", 0) for s in steps.values()),
                        "cache_read": sum(s.get("cache_read_tokens", 0) for s in steps.values()),
                        "output": sum(s.get("output_tokens", 0) + s.get("thinking_tokens", 0) for s in steps.values()),
                        "calls": len(steps)}))
                st = data.get("step_type")
                if st == "tool":
                    name = data.get("tool_name")
                    failed = (data.get("tool_info") or {}).get("error")
                    if name not in ALLOWED_STEPS and data.get("state") == "DONE" and not failed:
                        await asyncio.to_thread(self._kill)
                        raise RuntimeError("허용하지 않은 도구(%s)가 실행되어 연결을 끊었습니다." % name)
                elif st == "agent_response":
                    idx = data.get("step_index", 0)
                    delta = data.get("text_delta") or ""
                    if delta and (idx in blocks or delta.strip()):
                        if idx not in blocks:
                            blocks[idx] = E.new_id("m")
                        texts[idx] = texts.get(idx, "") + delta
                        if self.stream:
                            self.io.event(E.make(E.TEXT_DELTA, msg_id=blocks[idx], delta=delta))
                    if data.get("state") == "DONE":
                        self._end_block(idx, blocks, texts)
            elif kind == "result":
                self._finish_blocks(blocks, texts)
                used = self._report(steps, model)
                status = data.get("status") or ""
                if status != "SUCCESS" and not self._interrupted:
                    self.io.event(Event("error", {"text": "작업이 끝나지 못했습니다: %s %s" % (status, data.get("error") or "")}))
                    await asyncio.to_thread(self._kill)  # 오류 뒤의 프로세스는 버리고 다음 요청에서 이어 붙인다
                self.io.event(Event("done", {"subtype": "success" if status == "SUCCESS" else status.lower()}))
                return used

    def _end_block(self, idx: int, blocks: dict, texts: dict) -> None:
        mid = blocks.pop(idx, None)
        if mid is None:
            return
        if self.stream:
            self.io.event(E.make(E.TEXT_END, msg_id=mid))
        elif texts.get(idx, "").strip():
            self.io.event(Event("text", {"text": texts[idx].strip()}))
        texts.pop(idx, None)

    def _finish_blocks(self, blocks: dict, texts: dict) -> None:
        for idx in list(blocks):
            self._end_block(idx, blocks, texts)

    async def _reconnect(self, model: str) -> None:
        """AI 쪽 소식이 끊겼다(G2): CLI를 끄고 같은 대화에 다시 붙어, 끝난 동작을 알리고 이어 가게 한다."""
        clues = cli_log_clues(self.home / ".gemini" / "antigravity-cli" / "cli.log")
        self.io.event(Event("ai_stall", {"provider": "antigravity_cli", "clues": clues, "stderr": len(self._stderr)}))
        await asyncio.to_thread(self._kill)
        if self._interrupted:  # 다시 붙는 사이에 사용자가 중지했다: 띄우지 않는다(받는 고리가 '끝남'을 받아 마무리한다)
            self._lines.put(None)
            return
        await asyncio.to_thread(self._spawn, model)
        if self._interrupted:  # 띄우는 사이에 중지를 눌렀다
            await asyncio.to_thread(self._kill)
            return
        note = self.execu.reconnect_note() if hasattr(self.execu, "reconnect_note") else "(연결이 끊겨 다시 연결했습니다. 이어서 하세요.)"
        if not self.conversation_id:  # 대화 번호를 받기도 전에 멈췄다: 이어받을 대화가 없으니 요청 글을 다시 보낸다
            note = self._sent_text
        try:
            line = json.dumps({"event": "user", "message": {"content": note}}, ensure_ascii=False) + "\n"
            self.proc.stdin.write(line.encode("utf-8"))
            self.proc.stdin.flush()
        except (OSError, AttributeError) as e:
            if not self._interrupted:
                raise RuntimeError("Antigravity CLI에 다시 연결하지 못했습니다: %s" % self._tail()) from e

    def _report(self, steps: dict, model: str) -> Usage:
        """사용량이 붙은 단계 하나가 모델 호출 한 번이다(글 응답뿐 아니라 도구 단계에도 붙는다)."""
        used, last = Usage(), 0
        for u in steps.values():
            used.add(Usage(u.get("input_tokens", 0), u.get("cache_read_tokens", 0), 0,
                           u.get("output_tokens", 0) + u.get("thinking_tokens", 0)))
            last = u.get("input_tokens", 0) + u.get("cache_read_tokens", 0)
        self.total.add(used)
        self.io.event(Event("usage", {"turn": used, "total": self.total, "num_turns": len(steps), "last_context": last,
                                      "by_model": {model: used}, "models": [model],
                                      "tool_calls": int(getattr(self.execu, "req_tools", 0)), "live": self.live.record()}))
        return used

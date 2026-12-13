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
from ..prompt import system_for
from ..toolexec import ToolExecutor
from ..types import Event, ToolOutput, ToolSpec, Usage
from . import install as I
from .mcp_http import McpHttpServer

DEFAULT_MODEL = "gemini-4-hydrogen-high"  # 할당량을 가장 적게 쓰는 Gemini. 생각 깊이는 이름에 포함된다
DEFAULT_PRECISE_MODEL = "gemini-4-neon-high"
AGENT = "eww"
SERVER = "eww"
ALLOWED_STEPS = {"call_mcp_tool", "list_resources", "read_resource", "manage_task"}  # 맞춤 에이전트에 남는 도구
DENY = ["read_file(*)", "write_file(*)", "command(*)", "read_url(*)", "execute_url(*)", "download_url(*)"]
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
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


def system_text(execu, specs: list[ToolSpec]) -> str:
    listing = json.dumps([{"name": s.name, "description": s.description, "input_schema": s.input_schema} for s in specs],
                         ensure_ascii=False, separators=(",", ":"))
    return ("%s\n\n[도구를 부르는 법]\n"
            "아래 도구는 모두 call_mcp_tool로 부른다: ServerName=\"%s\", ToolName=도구 이름, Arguments=input_schema에 맞춘 객체.\n"
            "입력 형식은 아래 목록이 전부다. 스키마 파일을 읽으려 하지 말고, 이름을 추측하지 말고 목록 그대로 쓴다.\n"
            "파일·터미널·브라우저 도구는 없다.\n\n[도구 목록]\n%s\n") % (system_for(execu), SERVER, listing)


def write_home(home: Path, url: str, token: str, system: str) -> None:
    cli, cfg = home / ".gemini" / "antigravity-cli", home / ".gemini" / "config"
    agent = cfg / "agents" / AGENT
    for d in (cli, agent):
        d.mkdir(parents=True, exist_ok=True)
    (cli / "settings.json").write_text(json.dumps(
        {"agentMode": "", "permissions": {"deny": DENY, "allow": ["mcp(%s/*)" % SERVER]}}, indent=1), encoding="utf-8")
    (cfg / "mcp_config.json").write_text(json.dumps({"mcpServers": {SERVER: {
        "serverUrl": url, "headers": {"Authorization": "Bearer " + token},
        "timeoutSeconds": 3600}}}, indent=1), encoding="utf-8")  # 사용자 승인을 기다리는 동안 끊기지 않게
    (agent / "agent.md").write_text(
        "---\nname: %s\ndescription: EasyWinWork office assistant (MCP tools only)\ntools: []\nenable_mcp_tools: true\n---\n%s"
        % (AGENT, system), encoding="utf-8")


class AntigravityCliRunner:
    def __init__(self, execu: ToolExecutor, model: str = DEFAULT_MODEL, stream: bool = False,
                 precise_model: str = DEFAULT_PRECISE_MODEL, command: list[str] | None = None, home: Path | None = None):
        """command는 시험에서 가짜 CLI를 끼우는 자리(기본은 찾은 agy.exe 하나)."""
        self.execu = execu
        self.io = execu.io
        self.stream = stream
        self.base_model, self.precise_model = model, precise_model
        self.command = command
        self.base_home = Path(home) if home else home_dir()
        self.home = self.base_home
        self._home_lock = None
        self.total = Usage()
        self.conversation_id = ""
        self.server: McpHttpServer | None = None
        self.proc: subprocess.Popen | None = None
        self._proc_model = ""
        self._lines: queue.Queue = queue.Queue()
        self._stderr: collections.deque = collections.deque(maxlen=20)
        self._images: list[tuple[str, str]] = []
        self._interrupted = False
        self._work: str | None = None
        # 요청 도중에는 모델을 바꿀 수 없다(stream-json). 실패 신호 승격은 쓰지 않고 정밀 단추만 지원한다
        execu.escalate_cb = None
        execu.precise_model = precise_model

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
        clear_history(self.home)  # 지난번에 비정상 종료로 남은 기록
        write_home(self.home, self.server.url, self.server.token, system_text(self.execu, self.server.specs))
        self._work = tempfile.mkdtemp(prefix="eww-agy-")  # 프로젝트 파일이 작업 공간으로 잡히지 않게 빈 임시 폴더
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
        return self.execu.run(name, args)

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
            clear_history(self.home)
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
        text = self.execu.augment_request(text)
        self._images = list(images or [])
        if self._images:
            text += "\n\n[사용자가 그림 %d장을 붙였습니다. get_request_images 도구로 먼저 확인하세요.]" % len(self._images)
        model = self.precise_model if precise else self.base_model
        if self.proc is None or self.proc.poll() is not None or self._proc_model != model:
            await asyncio.to_thread(self._kill)
            await asyncio.to_thread(self._spawn, model)
        if self._interrupted:  # 띄우는 사이에 중지를 눌렀다
            await asyncio.to_thread(self._kill)
            self.io.event(Event("done", {"subtype": "interrupted"}))
            return Usage()
        try:
            line = json.dumps({"event": "user", "message": {"content": text}}, ensure_ascii=False) + "\n"
            self.proc.stdin.write(line.encode("utf-8"))
            self.proc.stdin.flush()
        except (OSError, AttributeError) as e:
            if not self._interrupted:
                raise RuntimeError("Antigravity CLI에 요청을 보내지 못했습니다: %s" % self._tail()) from e
        return await self._receive(model)

    def _tail(self) -> str:
        return " / ".join(self._stderr)[-500:] or "오류 내용 없음"

    async def _receive(self, model: str) -> Usage:
        used, rounds, q = Usage(), 0, self._lines
        blocks: dict[int, str] = {}  # step_index → 말풍선 id
        texts: dict[int, str] = {}
        while True:
            raw = await asyncio.to_thread(q.get)
            if raw is None:  # CLI가 끝남
                self._finish_blocks(blocks, texts)
                if self._interrupted:
                    self._report(used, rounds, model)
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
                    used.add(Usage(u.get("input_tokens", 0), u.get("cache_read_tokens", 0), 0,
                                   u.get("output_tokens", 0) + u.get("thinking_tokens", 0)))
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
                        rounds += 1
                        self._end_block(idx, blocks, texts)
            elif kind == "result":
                self._finish_blocks(blocks, texts)
                self._report(used, rounds, model)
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

    def _report(self, used: Usage, rounds: int, model: str) -> None:
        self.total.add(used)
        self.io.event(Event("usage", {"turn": used, "total": self.total, "num_turns": rounds,
                                      "by_model": {model: used}, "models": [model]}))

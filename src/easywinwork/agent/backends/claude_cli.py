"""Runner: Claude CLI(Claude Agent SDK) 방식. 대화 루프는 CLI가 돌리고, 우리 도구는 같은 프로세스 안의 MCP로 준다.

- 인증: Claude Code 로그인(구독: Pro/Max)을 쓴다. 환경변수 ANTHROPIC_API_KEY가 있으면 CLI가 API 과금으로 바뀌므로
  이 방식에서는 자식 프로세스에 넘기지 않는다.
- CLI 기본 도구(Bash, 파일 읽기·쓰기 등)는 모두 끄고(tools=[]), 사용자·프로젝트 설정 파일도 읽지 않는다
  (setting_sources=[], strict_mcp_config). 우리 MCP 도구만 허용하고 나머지는 묻지 않고 거부(dontAsk).
- 안전장치(승인·검증·비상정지)는 ToolExecutor와 워커에 있으므로 이 방식에서도 그대로 동작한다.
- 곁일 에이전트(G16, 설정 side_agents): 켜면 CLI 내장 도구 가운데 맡기는 도구(Agent) 하나만 열고, 하위 에이전트는 우리 프로필
  (agent/sideagents.py)만 쓴다. 하위 에이전트의 모든 동작도 우리 MCP 도구 → ToolExecutor로 들어온다. 훅이 실행층의 곁일 상태를
  켜고 끄며 한 번에 하나·요청당 상한을 지킨다. 곁일은 위험 동작을 하지 않는다(실행층이 거절, doc/specs/agent.md 5-5).
- CLI 자동 메모리는 끈다(CLAUDE_CODE_DISABLE_AUTO_MEMORY): 작업 폴더가 git 저장소 안이면 setting_sources=[]여도 그 저장소의
  메모리가 실린다(2026-12-16 실측).

`claude_agent_sdk`는 이 파일에서만 import한다(doc/specs/agent.md 2장 규칙 1).
"""
from __future__ import annotations

import asyncio
import os
import re
import shutil
import time
from pathlib import Path

from claude_agent_sdk import (
    AgentDefinition,
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    HookMatcher,
    RateLimitEvent,
    ResultMessage,
    StreamEvent,
    SystemMessage,
    TextBlock,
    ToolUseBlock,
    UserMessage,
    create_sdk_mcp_server,
    tool,
)

from .. import events as E
from .. import sideagents as SA
from ..liveness import Liveness
from ..prompt import SIDE, system_for, window_signature
from ..toolexec import ToolExecutor
from ..types import Event, ToolOutput, ToolSpec, Usage

SERVER = "eww"
DEFAULT_MODEL = "claude-haiku-5-5"
DEFAULT_EFFORT = "high"  # Haiku 5.5 기본값은 medium이라 명시(사용자 결정)
DEFAULT_PRECISE_MODEL = "claude-sonnet-5-5"  # 정밀 단추·실패 신호 때 쓰는 상위 모델(effort는 연결 때 정해져 대화 도중 못 바꿈: WORKLOG)
WORK_DIR = Path(__file__).resolve().parents[4] / "data" / "agent"  # CLI 작업 폴더(프로젝트 파일과 분리)
# CLI 자동 정리(autocompact)의 기준 창 크기. CLI가 이 값에서 여유분(약 3.3만)을 뺀 곳에서 스스로 정리한다(2026-12-15 실측: 10만 → 약 6.7만).
# 기본값(모델 문맥 100만)이면 96.7만에서야 정리해 요청 1회 입력 10만 토큰 규칙(PLAN 3장)을 넘는다. 요약은 CLI가 하고 우리는 기준만 정한다.
# 11만(정리 지점 약 7.7만, 2026-12-18 실측: 문맥 75.0k 호출은 그대로, 다음 78.8k가 되기 직전 정리): 새 대화의 고정분(도구·안내)이 줄어(창 종류별 도구만 싣는다) 작업에 쓸 자리가 늘었고, 너무 잦은
# 정리 알림이 실사용에서 문제였다(2026-12-18). 정리 직전 한 호출에는 약 2.3만 토큰이 남는다. 이 연결은 결과 크기를 줄이지 않지만(result_budget=0) 결과 글자는 3만 자가 상한이고 한 번에 큰 결과
# 도구를 여럿 부르는 일이 드물어, 대부분은 10만 안에 든다(넘으면 그 호출은 Haiku 단가 5배). 12만(8.7만)이 사실상 상한이라 11만을 유지한다.
# 한국어 긴 결과 뒤 호출의 입력 크기는 실사용 사용 기록(diag의 마지막 문맥)으로 확인한다.
AUTO_COMPACT_WINDOW = "110000"
WINDOW_DRAIN = 10.0  # 창 때문에 다시 연결하기 전 interrupt를 보내고 CLI가 끝맺는(결과 메시지) 것을 기다리는 상한(초). 넘으면 그냥 끊는다
WINDOW_TOOL_WAIT = 600.0  # 다시 연결한 뒤 알림 글을 만들기 전 아직 도는 도구(승인 대기 포함)를 기다리는 상한(초)
MAX_TURNS = 60  # 요청 한 번에 모델을 부르는 횟수 상한. 넘으면 '계속할까요?'를 묻고 같은 대화에서 잇는다(R3)
TICK = 1.0  # 소식이 없을 때 무응답 시계를 보는 간격(초)
STOP_GRACE = 15.0  # 중지를 보냈는데도 CLI가 이 초 안에 끝내지 않으면 연결을 끊고 끝낸다(멈춘 CLI에서 화면이 '진행 중'으로 남지 않게)
_END = object()
# 곁일 에이전트(G16)를 켰을 때만 CLI에 주는 환경 변수(2026-12-16 공식 문서와 실험으로 확인: doc/WORKLOG.md)
SIDE_ENV = {"CLAUDE_AGENT_SDK_DISABLE_BUILTIN_AGENTS": "1",  # 내장 하위 에이전트(general-purpose·Explore·Plan·web-fetch 등)를 없앤다: 우리 프로필만(실험 4)
            "CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH": "1",  # 곁일 안에서 다시 맡기지 못한다(실험 5)
            "CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS": "1",  # 한 번에 하나(실행층 훅이 먼저 막는다, 실험 9)
            "CLAUDE_CODE_FORK_SUBAGENT": "0",  # 대화를 통째로 복제하는 방식은 쓰지 않는다
            "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1"}  # 뒤에서 돌리기를 없앤다: 주 AI가 곁일 결과를 기다린다(실험 4 대조군)
# 둘째 방어선: 셸·파일·웹 가져오기 등 CLI 내장 도구를 이름으로 막는다(첫째는 tools 목록에 넣지 않는 것). 곁일을 켜든 끄든 같다.
# 'Agent(fork)'는 맡기는 도구의 복제 방식만 막는다(맡기는 도구 자체는 곁일이 켜졌을 때만 tools에 있다)
BLOCKED_BUILTINS = ["Bash", "PowerShell", "Read", "Write", "Edit", "MultiEdit", "NotebookEdit", "Glob", "Grep", "LS", "WebFetch",
                    "WebSearch", "TodoWrite", "Skill", "SlashCommand", "Monitor", "Workflow", "Agent(fork)"]
DELEGATE = ("Agent", "Task")  # 맡기는 도구의 이름(호출에는 Agent, 시작 소식의 도구 목록에는 Task로 나온다: 실험 1)
# 자동 메모리를 끈다(곁일을 켜든 끄든, 짧은 호출에도): 사용자·프로젝트 설정을 읽지 않는 규칙과 같은 방향(2026-12-16 실측·결정)
NO_MEMORY_ENV = {"CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"}
CONTINUE = "계속"
STOP_AND_REPORT = "멈추고 보고"


def sessions_dir() -> Path:
    """CLI가 대화를 저장하는 폴더(CLI 기본 정책: %USERPROFILE%\\.claude\\projects\\<작업 폴더 이름>). 작업 폴더가 우리 전용이라 우리 대화만 있다."""
    base = Path(os.environ.get("CLAUDE_CONFIG_DIR") or (Path.home() / ".claude"))
    return base / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(WORK_DIR))


def forget_session(sid: str) -> None:
    """앱에서 대화를 지우면 CLI가 저장한 그 대화 파일도 지운다."""
    if not sid or not re.fullmatch(r"[A-Za-z0-9-]{8,80}", sid):
        return
    d = sessions_dir()
    try:
        (d / ("%s.jsonl" % sid)).unlink(missing_ok=True)
    except OSError:
        pass
    shutil.rmtree(d / sid, ignore_errors=True)


def purge_sessions(days: float, now: float | None = None) -> int:
    """보관 기간이 지난 CLI 대화 파일을 지운다. SDK 경로에서는 CLI의 30일 자동 삭제(cleanupPeriodDays)가 돌지 않아서(2026-12-15 실측) 앱이 한다."""
    limit = (now if now is not None else time.time()) - days * 86400
    n = 0
    d = sessions_dir()
    if not d.is_dir():
        return 0
    for f in d.iterdir():
        try:
            if f.stat().st_mtime >= limit:
                continue
            if f.is_file() and f.suffix == ".jsonl":
                f.unlink()
                n += 1
            elif f.is_dir():
                shutil.rmtree(f, ignore_errors=True)
        except OSError:
            pass
    return n


_NO_WINDOW_DONE = False


def hide_child_consoles() -> None:
    """Claude CLI(콘솔 프로그램)를 띄울 때 검은 터미널 창이 생기지 않게 한다.

    배포판은 콘솔이 없는 pythonw로 실행되는데, 이때 콘솔 프로그램을 자식으로 띄우면 윈도우가 새 터미널 창을 만든다.
    그 창을 사용자가 닫으면 CLI가 죽어 'AI 연결 오류'가 난다. SDK는 프로세스 생성 플래그를 받지 않으므로
    anyio.open_process에 CREATE_NO_WINDOW를 붙이는 얇은 포장을 한 번만 씌운다(파이프 통신에는 영향 없음)."""
    global _NO_WINDOW_DONE
    if _NO_WINDOW_DONE or os.name != "nt":
        return
    import functools
    import subprocess

    import anyio

    orig = anyio.open_process

    @functools.wraps(orig)
    async def open_process(*args, **kwargs):
        kwargs["creationflags"] = int(kwargs.get("creationflags") or 0) | subprocess.CREATE_NO_WINDOW
        return await orig(*args, **kwargs)

    anyio.open_process = open_process
    _NO_WINDOW_DONE = True


def cli_exe() -> str | None:
    """쓸 Claude CLI의 경로. 번들된 것 → 앱이 설치한 것(data/cli/claude_cli/) → PATH의 claude.exe →
    공식 설치 위치(~/.local/bin/claude.exe) 순서로 찾는다.

    npm이 만드는 claude.cmd는 SDK가 거부하므로 .exe만 본다. 없으면 None(설정 마법사가 설치를 안내한다).
    """
    import claude_agent_sdk

    from .claude_install import ClaudeInstaller
    from .install import find_on_path, installed_exe

    p = Path(claude_agent_sdk.__file__).parent / "_bundled" / "claude.exe"
    if p.is_file():
        return str(p)
    inst = ClaudeInstaller()
    e = installed_exe(inst) or find_on_path(inst.exe_name)
    if e:
        return str(e)
    return next((str(o) for o in inst.official_paths() if o.is_file()), None)


def auth_status(timeout: float = 30.0) -> dict:
    """로그인 상태: {"logged_in": bool, "method": str, "plan": str, "error": str}. 이메일 등 개인 정보는 돌려주지 않는다."""
    import json
    import subprocess

    exe = cli_exe()
    if not exe:
        return {"logged_in": False, "method": "", "plan": "", "error": "Claude CLI를 찾지 못했습니다."}
    try:
        r = subprocess.run([exe, "auth", "status"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=timeout, stdin=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        d = json.loads(r.stdout or "{}")
    except Exception as e:  # noqa: BLE001
        return {"logged_in": False, "method": "", "plan": "", "error": "%s" % type(e).__name__}
    return {"logged_in": bool(d.get("loggedIn")), "method": str(d.get("authMethod") or ""),
            "plan": str(d.get("subscriptionType") or ""), "error": ""}


def start_login():
    """브라우저가 열리는 로그인(`claude auth login`)을 시작한다. 끝나기를 기다리지 않고 Popen을 돌려준다."""
    import subprocess

    exe = cli_exe()
    if not exe:
        raise RuntimeError("Claude CLI를 찾지 못했습니다.")
    return subprocess.Popen([exe, "auth", "login"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)


def _quad(u: dict) -> tuple[int, int, int, int]:
    """응답 하나의 사용량 → (새 입력, 다시 읽음, 캐시 쓰기, 출력)."""
    return (int(u.get("input_tokens", 0)), int(u.get("cache_read_input_tokens", 0)),
            int(u.get("cache_creation_input_tokens", 0)), int(u.get("output_tokens", 0)))


def _result_ids(msg) -> set[str]:
    """도구 결과 메시지(UserMessage)가 담은 결과들의 도구 호출 id."""
    out: set[str] = set()
    content = msg.content if isinstance(msg.content, list) else []
    for b in content:
        tid = b.get("tool_use_id") if isinstance(b, dict) else getattr(b, "tool_use_id", None)
        if tid:
            out.add(str(tid))
    return out


def _usage_of(vals) -> Usage:
    vals = list(vals)
    return Usage(sum(v[0] for v in vals), sum(v[1] for v in vals), sum(v[2] for v in vals), sum(v[3] for v in vals))


def _mcp_result(out: ToolOutput) -> dict:
    content = [{"type": "text", "text": out.text}]
    content += [{"type": "image", "data": b64, "mimeType": mime} for mime, b64 in out.images]
    return {"content": content, "is_error": out.is_error}


LOAD_ALL_ENV = "EWW_LOAD_ALL_KINDS"  # 측정용 스위치: 1이면 창 종류와 상관없이 도구·안내를 전부 싣는다(창 종류별로 싣기 전의 방식). 앱은 쓰지 않는다


def load_all_kinds() -> bool:
    """측정용(6차 20번): 창 종류별 싣기의 효과를 옛 방식과 비교해 재려고 둔 환경변수. 없으면 늘 False(지금 동작 그대로)."""
    return os.environ.get(LOAD_ALL_ENV) == "1"


def connection_specs(execu: ToolExecutor, sig: tuple[frozenset[str], bool] | None = None) -> list[ToolSpec]:
    """이 연결에 실을 도구 목록. 여러 창 모드(dynamic)에서는 지금 쓰는 창 종류의 도구만 싣는다(Antigravity 연결과 같은 방식).
    모든 종류를 다 실으면 도구 97개·안내가 매 대화의 고정분이 되어 새 대화 첫 호출부터 문맥이 4만 토큰을 넘는다(2026-12-18 실측).
    목록에 없다는 것은 안내일 뿐이고, 쓸 수 있는지는 실행층이 실행할 때 검사한다(지금과 같다)."""
    specs = execu.specs()
    if not getattr(execu, "dynamic", False) or load_all_kinds():
        return specs
    families, attach = sig if sig is not None else window_signature(execu)
    use = execu.specs_for(set(families), specs)
    return use if attach else [s for s in use if s.name != "view_attachment"]


def system_text(execu: ToolExecutor, sig: tuple[frozenset[str], bool] | None = None) -> str:
    if not getattr(execu, "dynamic", False) or load_all_kinds():
        return system_for(execu)
    families, attach = sig if sig is not None else window_signature(execu)
    return system_for(execu, set(families), attach)


def build_server(execu: ToolExecutor, specs: list[ToolSpec] | None = None):
    tools = []
    for spec in (specs if specs is not None else execu.specs()):
        tools.append(tool(spec.name, spec.description, spec.input_schema)(_handler(execu, spec)))
    return create_sdk_mcp_server(name=SERVER, version="1.0.0", tools=tools)


def _handler(execu: ToolExecutor, spec: ToolSpec):
    async def run(args: dict) -> dict:
        # 워커 호출과 사용자 응답 대기는 블로킹이라 별도 스레드에서 실행
        out = await asyncio.to_thread(execu.run, spec.name, args)
        return _mcp_result(out)

    return run


def tool_names(execu: ToolExecutor, specs: list[ToolSpec] | None = None) -> list[str]:
    return ["mcp__%s__%s" % (SERVER, s.name) for s in (specs if specs is not None else connection_specs(execu))]


def side_agents(items: list[tuple[SA.Profile, list[str]]], effort: str = DEFAULT_EFFORT) -> dict[str, AgentDefinition]:
    """곁일 프로필 → CLI 하위 에이전트 정의. 도구는 우리 MCP 도구만(이름에 접두사), 앞에서 돌고(background=False),
    모델과 노력 수준은 주 대화와 같게(effort는 명시: Haiku 기본값은 medium이라 이어받는지에 기대지 않는다)."""
    return {p.name: AgentDefinition(description=p.description, prompt=p.prompt(),
                                    tools=["mcp__%s__%s" % (SERVER, t) for t in names], disallowedTools=list(BLOCKED_BUILTINS),
                                    model="inherit", effort=effort, maxTurns=p.max_turns, background=False)
            for p, names in items}


def _deny(why: str) -> dict:
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": why}}


def _response_text(resp) -> str:
    """맡긴 호출의 결과(훅의 tool_response)에서 글만 꺼낸다(형식이 바뀌어도 실패하지 않게)."""
    if isinstance(resp, str):
        return resp
    if isinstance(resp, dict):
        for key in ("content", "result", "text"):
            if key in resp:
                return _response_text(resp[key])
        return ""
    if isinstance(resp, list):
        return "\n".join(_response_text(x) for x in resp)
    return ""


def side_hooks(execu: ToolExecutor) -> dict:
    """곁일 훅: 실행층의 곁일 상태(SideGate)를 켜고 끄고, 한 번에 하나만 맡기게 하고, 주 대화·곁일의 도구 호출을 가른다.
    도구 호출 전 훅이 실패하면 그 호출을 막는다(on_failure="block"). 훅은 기다리지 않는다(작은 잠금만)."""
    gate = execu.side_gate
    ours = "mcp__%s__" % SERVER

    async def pre(inp, tool_use_id, ctx):
        name, aid = str(inp.get("tool_name") or ""), str(inp.get("agent_id") or "")
        tid = str(inp.get("tool_use_id") or tool_use_id or "")
        if name in DELEGATE:
            why = gate.pre_agent(tid, inp.get("tool_input") or {}, from_side=bool(aid), tools_running=int(getattr(execu, "tool_active", 0)))
        elif name.startswith(ours):
            why = gate.pre_tool(name[len(ours):], aid, tid)
        else:  # 셋째 방어선: 우리 도구와 맡기는 도구 밖의 것은 부를 수 없다
            why = "이 연결에서는 쓸 수 없는 도구입니다: %s" % name
        return _deny(why) if why else {}

    def note(event: str, tid: str) -> dict:
        """곁일이 외부 내용을 읽었으면 맡긴 호출의 결과 뒤에 데이터 표시를 덧붙인다(검토 M3). 아니면 아무것도."""
        text = gate.external_note(tid)
        return {"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}} if text else {}

    async def post(inp, tool_use_id, ctx):
        name, tid = str(inp.get("tool_name") or ""), str(inp.get("tool_use_id") or tool_use_id or "")
        if name in DELEGATE:
            gate.finish(tool_use_id=tid, text=_response_text(inp.get("tool_response")), ok=True)
            return note("PostToolUse", tid)
        if not inp.get("agent_id"):
            gate.tool_done(tid)
        return {}

    async def post_fail(inp, tool_use_id, ctx):
        name, tid = str(inp.get("tool_name") or ""), str(inp.get("tool_use_id") or tool_use_id or "")
        if name in DELEGATE:
            gate.finish(tool_use_id=tid, text=str(inp.get("error") or ""), ok=False)
            return note("PostToolUseFailure", tid)
        if not inp.get("agent_id"):
            gate.tool_done(tid)
        return {}

    async def started(inp, tool_use_id, ctx):
        gate.started(str(inp.get("agent_id") or ""), str(inp.get("agent_type") or ""))
        return {}

    async def stopped(inp, tool_use_id, ctx):
        gate.finish(agent_id=str(inp.get("agent_id") or ""), text=str(inp.get("last_assistant_message") or ""), ok=True)
        return {}

    return {"PreToolUse": [HookMatcher(matcher=None, hooks=[pre], on_failure="block")],
            "PostToolUse": [HookMatcher(matcher=None, hooks=[post])],
            "PostToolUseFailure": [HookMatcher(matcher=None, hooks=[post_fail])],
            "SubagentStart": [HookMatcher(matcher=None, hooks=[started])],
            "SubagentStop": [HookMatcher(matcher=None, hooks=[stopped])]}


def make_options(execu: ToolExecutor, model: str = DEFAULT_MODEL, effort: str = DEFAULT_EFFORT,
                 max_turns: int = MAX_TURNS, stream: bool = False, resume: str = "", side: bool = False) -> ClaudeAgentOptions:
    """side: 곁일 에이전트(G16)를 켠다. 끄면 CLI 내장 도구는 하나도 없다(지금까지와 같은 옵션)."""
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    env = {"MCP_TOOL_TIMEOUT": "3600000",  # 사용자가 승인·질문에 답하는 동안 도구 호출이 끊기지 않게(ms)
           "DISABLE_AUTOUPDATER": "1",  # SDK와 시험한 짝인 CLI 버전을 유지(N7: 앱이 받은 CLI가 스스로 바뀌지 않게)
           "CLAUDE_CODE_AUTO_COMPACT_WINDOW": AUTO_COMPACT_WINDOW, **NO_MEMORY_ENV}
    sig = window_signature(execu)  # 이 연결이 담은 창 종류(요청 사이·도중에 바뀌면 연결을 다시 연다)
    specs = connection_specs(execu, sig)
    items = SA.profiles([s.name for s in specs]) if side else []
    if items and getattr(execu, "dynamic", False):  # 창 도구가 하나도 없는 곁일(창 없음일 때 공통 도구뿐)은 맡길 일이 없다: 정의·안내를 싣지 않는다
        base = {s.name for s in connection_specs(execu, (frozenset(), False))}
        items = [(p, ns) for p, ns in items if set(ns) - base]
    gate = getattr(execu, "side_gate", None)
    if gate is not None:
        gate.enable(items) if items else gate.disable()
    system, tools, allowed, extra = system_text(execu, sig), [], tool_names(execu, specs), {}
    if items:
        system += "\n" + SIDE
        tools, allowed = ["Agent"], allowed + ["Agent"]
        env.update(SIDE_ENV)
        extra = {"agents": side_agents(items, effort), "hooks": side_hooks(execu)}
    return ClaudeAgentOptions(
        cli_path=cli_exe(),  # 인증 확인·로그인과 같은 CLI를 쓴다(SDK 자체 탐색과 어긋나지 않게)
        system_prompt=system,
        tools=tools,
        mcp_servers={SERVER: build_server(execu, specs)},
        strict_mcp_config=True,
        allowed_tools=allowed,
        disallowed_tools=list(BLOCKED_BUILTINS),
        permission_mode="dontAsk",
        setting_sources=[],
        model=model,
        effort=effort,
        max_turns=max_turns,
        cwd=str(WORK_DIR),
        env=env,
        # 대화 기록은 CLI 기본 정책대로 디스크(%USERPROFILE%\.claude\projects)에 저장한다(2026-12-15 사용자 결정, R2).
        # 앱을 다시 켜거나 옛 대화를 열면 그 번호로 이어받는다(resume). 보관 기간이 지난 파일은 앱이 지운다(purge_sessions).
        resume=resume or None,
        include_partial_messages=stream,  # True면 글자가 늘어나는 대로(text_delta) 알린다
        **extra,
    )


QUICK_EFFORT = "low"  # 짧은 호출(F13 요약·F15 판단)은 빨리: 기본 대화의 effort와 별개


def quick_call(system: str, prompt: str, timeout: float = 30.0, model: str = DEFAULT_MODEL, effort: str = QUICK_EFFORT) -> str:
    """도구 없이 한 번 묻고 답 글을 돌려준다(4차 짧은 AI 호출 통로). 세션을 디스크에 남기지 않는다. 실패하면 예외.
    도구 실행 스레드에서 부르므로 새 스레드의 새 이벤트 루프에서 돌린다."""
    from claude_agent_sdk import query

    WORK_DIR.mkdir(parents=True, exist_ok=True)
    opts = ClaudeAgentOptions(
        cli_path=cli_exe(), system_prompt=system, tools=[], mcp_servers={}, strict_mcp_config=True, allowed_tools=[],
        permission_mode="dontAsk", setting_sources=[], model=model, effort=effort, max_turns=1, cwd=str(WORK_DIR),
        env={"DISABLE_AUTOUPDATER": "1", "ANTHROPIC_API_KEY": "", **NO_MEMORY_ENV},  # 구독 로그인을 쓴다(API 키로 과금되지 않게)
        extra_args={"no-session-persistence": None})

    async def run() -> str:
        parts: list[str] = []
        async for msg in query(prompt=prompt, options=opts):
            if isinstance(msg, AssistantMessage):
                parts += [b.text for b in msg.content if isinstance(b, TextBlock)]
            elif isinstance(msg, ResultMessage) and msg.is_error:
                raise RuntimeError("짧은 호출 실패: %s" % (msg.result or msg.subtype))
        return "".join(parts)

    box: dict = {}

    def worker():
        try:
            box["text"] = asyncio.run(asyncio.wait_for(run(), timeout))
        except BaseException as e:  # noqa: BLE001 부른 스레드로 넘긴다
            box["error"] = e

    import threading

    t = threading.Thread(target=worker, daemon=True, name="eww-quick")
    t.start()
    t.join(timeout + 5)
    if "error" in box:
        raise box["error"]
    if "text" not in box:
        raise TimeoutError("짧은 호출이 %d초 안에 끝나지 않았습니다." % timeout)
    return box["text"]


class ClaudeCliRunner:
    def __init__(self, execu: ToolExecutor, model: str = DEFAULT_MODEL, effort: str = DEFAULT_EFFORT,
                 stream: bool = False, precise_model: str = DEFAULT_PRECISE_MODEL, resume: str = "", side: bool = False):
        self.execu = execu
        self.io = execu.io
        self.stream = stream
        self._effort = effort
        self.side = side  # 곁일 에이전트(G16)
        self._sig = window_signature(execu)  # 지금 연결이 담은 창 종류·첨부 여부(바뀌면 같은 대화로 다시 연다)
        self.options = make_options(execu, model, effort, stream=stream, resume=resume, side=side)
        self.session_ref = resume  # CLI 대화 번호(첫 응답에서 정해진다). 앱이 저장해 두었다가 이어받기에 쓴다
        self.client: ClaudeSDKClient | None = None
        # 모델 계층화(N3): 기본 모델은 대화 내내, 정밀 모델은 요청 하나 동안만(요청이 끝나면 기본으로 되돌린다)
        self.base_model, self.precise_model, self.current = model, precise_model, model
        self._loop: asyncio.AbstractEventLoop | None = None
        self._prev_mu: dict[str, dict] = {}  # 직전 요청까지의 모델별 누적(CLI는 요청마다가 아니라 연결 전체의 누적 값을 준다)
        self._prev_cost = 0.0
        execu.escalate_cb = self.escalate_now
        execu.result_budget = 0  # Gemini 방식이 줄여 둔 결과 크기를 되돌린다(같은 실행층을 이어 쓸 때)
        execu.precise_model = precise_model
        execu.quick = lambda system, prompt, timeout: quick_call(system, prompt, timeout, model=model)  # 짧은 AI 호출 통로(F13·F15)
        self.total = Usage()
        self.live = getattr(execu, "live", None) or Liveness(execu)  # AI 무응답 감지(G2). 실행층이 도구 호출 때도 알리게 붙여 둔다
        execu.live = self.live
        self._stop_at = 0.0  # 중지를 보낸 때(0이면 보낸 적 없음)
        self._dropped = False  # 멈춘 CLI를 끊어 둔 상태(다음 요청에서 같은 대화에 다시 붙는다)
        self._carry = Usage()  # 이번 요청에서 다시 연결하기 전까지 쓴 양(끊긴 연결은 합계를 주지 못한다)
        self._carry_calls = 0
        self._carry_side = 0  # 그 가운데 곁일의 응답 수
        self._live_u: dict[str, tuple[int, int, int, int]] = {}  # 응답 번호 → (새 입력, 다시 읽음, 캐시 쓰기, 출력): 요청 도중 사용량(F16)
        self._side_u: dict[str, tuple[int, int, int, int]] = {}  # 같은 꼴: 곁일(하위 에이전트)의 응답. 결과 메시지의 usage에는 빠져 있다(실험 6)
        self._sent_text = ""  # 이번 요청으로 보낸 글(대화 번호를 받기 전에 끊기면 다시 보낸다)
        self._open_block: str | None = None  # 지금 글자가 늘어나는 중인 말(블록) id
        self._streamed = 0  # 이번 AI 메시지에서 스트리밍으로 이미 보낸 글 블록 수

    def _new_client(self, options):
        """SDK 클라이언트를 만든다(시험에서 가짜를 끼우는 자리)."""
        return ClaudeSDKClient(options=options)

    async def start(self) -> None:
        hide_child_consoles()
        self.client = self._new_client(self.options)
        # API 키가 환경변수에 있으면 CLI가 API 과금으로 바뀐다 → 구독 로그인을 쓰도록 자식 프로세스에 넘기지 않음
        saved = os.environ.pop("ANTHROPIC_API_KEY", None)
        try:
            await self.client.connect()
        finally:
            if saved is not None:
                os.environ["ANTHROPIC_API_KEY"] = saved

    async def _set_model(self, model: str) -> None:
        """대화 기억을 그대로 둔 채 모델만 바꾼다(SDK의 set_model. 요청 도중에도 다음 API 호출부터 적용됨: 실측)."""
        assert self.client
        await self.client.set_model(model)
        self.current = model

    def escalate_now(self) -> None:
        """(도구 실행 스레드에서 부름) 지금 요청의 남은 부분을 정밀 모델로 처리하도록 바꾼다. 실패하면 예외."""
        loop = self._loop
        if loop is None or self.client is None:
            raise RuntimeError("AI 연결이 없습니다")
        if self.current == self.precise_model:
            return
        asyncio.run_coroutine_threadsafe(self._set_model(self.precise_model), loop).result(timeout=30)

    async def send(self, text: str, images: list[tuple[str, str]] | None = None, precise: bool = False) -> Usage:
        """사용자 요청 하나를 처리한다. images는 (mime, base64) 목록(첨부 이미지). precise면 이 요청만 정밀 모델로 처리한다."""
        self._stop_at = 0.0  # 다시 연결하는 동안 누른 중지가 사라지지 않게 먼저 비운다(S2)
        win = False
        if self.client is None and self._dropped:  # 멈춘 CLI를 끊어 둔 뒤의 다음 요청: 같은 대화에 다시 붙는다(대화 번호가 없으면 새 대화)
            await self._reopen()
        elif self.client is not None and self._windows_added():  # 요청 사이에 새 종류의 창(또는 첨부)이 생겼다: 지금 종류의 도구·안내로 같은 대화에 다시 붙는다.
            # 창이 줄기만 했으면 그대로 둔다: 안 쓰는 도구는 실행층이 막고, 다시 열면 CLI 재시작과 대화 전체 캐시 다시 쓰기가 든다(Antigravity와 같다)
            await self._drop_client()
            await self._reopen()
            win = True
        assert self.client, "start()를 먼저 부르세요"
        self._loop = asyncio.get_running_loop()
        if self._stop_at:  # 다시 연결하는 사이 사용자가 중지했다: 요청을 보내지 않고 끝낸다
            self.io.event(Event("done", {"subtype": "interrupted"}))
            return Usage()
        self.execu.begin_request(precise)
        self.live.begin()
        if win:
            self.live.win_reconnects += 1
        self._carry, self._carry_calls, self._live_u, self._side_u = Usage(), 0, {}, {}
        self._carry_side = 0
        want = self.precise_model if precise else self.base_model
        if want != self.current:
            await self._set_model(want)
        try:
            return await self._send(text, images)
        finally:
            self.live.end()  # 오류로 끝나도 무응답 물음 카드를 남기지 않는다
            await asyncio.to_thread(getattr(self.execu, "end_request", lambda: None))  # 요청 동안만 허용한 것(실제 입력 등)을 되돌린다
            if self.current != self.base_model and self.client is not None:  # 요청이 끝나면(중지·오류 포함) 기본 모델로 돌아온다
                try:
                    await self._set_model(self.base_model)
                except Exception:  # noqa: BLE001 - 연결이 이미 끊겼으면 다음 연결이 기본 모델로 시작한다
                    pass

    async def _send(self, text: str, images: list[tuple[str, str]] | None = None) -> Usage:
        text = self.execu.augment_request(text)  # 규칙 사전 중 관련 항목만 요청 뒤에 붙인다
        self._sent_text = text  # 대화 번호를 받기도 전에 끊기면 이 글을 다시 보낸다(그림은 다시 싣지 못한다)
        if images:
            content = [{"type": "text", "text": text}] + [
                {"type": "image", "source": {"type": "base64", "media_type": m, "data": d}} for m, d in images]

            async def one():
                yield {"type": "user", "message": {"role": "user", "content": content}, "parent_tool_use_id": None}

            await self.client.query(one())
        else:
            await self.client.query(text)
        total = Usage()
        while True:
            used, subtype = await self._receive()
            total.add(used)
            if subtype in ("reconnect", "windows"):  # 소식이 끊겼다(G2) / 도중에 새 종류의 창이 붙었다: 같은 대화에 다시 붙어 끝난 동작을 알리고 잇는다
                if not await self._reconnect(stall=subtype == "reconnect"):  # 다시 붙는 사이에 사용자가 중지했다
                    self._emit_partial_usage(total)
                    self.io.event(Event("done", {"subtype": "interrupted"}))
                    return total
                continue
            if subtype != "error_max_turns":
                return total
            # R3: 호출 상한에 닿으면 오류로 끝내지 않고 묻는다. 같은 연결(같은 대화)에 이어 보내므로 문맥이 유지된다
            ans = await asyncio.to_thread(self.io.ask, "작업이 길어지고 있습니다(이번 요청에서 모델 호출 %d회). 계속할까요?"
                                          % self.options.max_turns, [CONTINUE, STOP_AND_REPORT])
            self.live.rest()  # 사용자가 답을 고민한 시간은 AI의 침묵이 아니다
            if ans == CONTINUE:
                await self.client.query("(사용자가 계속하라고 했습니다. 하던 작업을 이어서 하세요.)")
            else:
                await self.client.query("(사용자가 여기서 멈추라고 했습니다. 도구를 더 부르지 말고, 지금까지 한 일과 남은 일을 짧게 보고하세요.)")

    async def _next(self, it):
        try:
            return await it.__anext__()
        except StopAsyncIteration:
            return _END

    async def _receive(self) -> tuple[Usage, str]:
        """응답 하나(결과 메시지까지)를 받는다. 소식이 없는 동안에는 1초마다 무응답 시계를 본다(G2).
        돌려주는 종류: CLI의 결과 종류 / "reconnect"(다시 연결해야 함) / "interrupted"(멈춘 CLI를 끊고 끝냄)."""
        used, subtype = Usage(), ""
        self._open_block, self._streamed = None, 0
        live = self._live_u
        pending: set[str] = set()  # 아직 결과를 받지 못한 주 대화의 도구 호출 id
        it = self.client.receive_response().__aiter__()
        nxt = None
        try:
            while True:
                nxt = asyncio.ensure_future(self._next(it))
                while True:
                    done, _ = await asyncio.wait({nxt}, timeout=TICK)
                    if done:
                        break
                    act = await self.live.tick()
                    if act == "reconnect":
                        return used, "reconnect"
                    if act == "stop" and not self._stop_at:
                        self._stop_at = time.monotonic()
                        asyncio.ensure_future(self._soft_interrupt())
                    if self._stop_at and getattr(self.execu, "tool_active", 0):
                        self._stop_at = time.monotonic()  # 도구가 끝난 뒤부터 센다(끝난 결과를 CLI가 받아 마무리할 시간)
                    if self._stop_at and time.monotonic() - self._stop_at > STOP_GRACE:
                        await self._drop_client()  # 중지에도 답이 없는 CLI: 끊고 끝낸다. 다음 요청에서 같은 대화에 다시 붙는다
                        self._close_block()
                        self._emit_partial_usage(used)  # 끊은 연결은 합계를 주지 못한다: 응답별로 받은 값을 남긴다
                        self.io.event(Event("done", {"subtype": "interrupted"}))
                        return used, "interrupted"
                msg = nxt.result()
                nxt = None
                if msg is _END:
                    break
                self.live.beat()
                if isinstance(msg, AssistantMessage) and not msg.parent_tool_use_id:
                    pending |= {b.id for b in msg.content if isinstance(b, ToolUseBlock)}  # 이 응답이 부른 도구들(한 응답에 여럿일 수 있다)
                elif isinstance(msg, UserMessage) and not msg.parent_tool_use_id:
                    pending -= _result_ids(msg)
                    if not pending and not getattr(self.execu, "tool_active", 0) and self._windows_added():
                        # 마지막 응답의 도구가 모두 결과를 받았고 도는 도구도 없다(request_window 등으로 지금 연결에 없는 창 종류가 붙었다):
                        # CLI는 연결 도중 도구 목록 바뀜을 받지 않는다(SDK가 알림을 전하지 않음, 2026-12-18). 다음 모델 호출 전에 새 목록으로 다시 붙는다.
                        # 한 응답에 도구가 여럿이면 마지막 결과를 받은 뒤에만 끊는다(앞 결과에서 끊으면 뒤 도구가 주인 없이 실행돼 두 번 실행될 수 있다: 검토 16r M1)
                        await self._settle_for_windows(it)
                        return used, "windows"
                if isinstance(msg, StreamEvent):
                    self._on_stream(msg)
                elif isinstance(msg, AssistantMessage) and msg.parent_tool_use_id:
                    # 곁일(하위 에이전트)의 응답: 글은 화면에 내지 않는다(돌려준 글은 주 AI가 받아 정리한다). 사용량만 센다
                    if msg.usage:
                        self._side_u[msg.message_id or "s%d" % len(self._side_u)] = _quad(msg.usage)
                        self._emit_live()
                elif isinstance(msg, AssistantMessage):
                    if msg.error:
                        self.io.event(Event("error", {"text": "AI 응답 오류: %s" % msg.error}))
                    if msg.usage:
                        live[msg.message_id or str(len(live))] = _quad(msg.usage)
                        self._emit_live()
                    streamed, self._streamed = self._streamed, 0
                    for b in msg.content:
                        if isinstance(b, TextBlock) and b.text.strip() and not streamed:
                            self.io.event(Event("text", {"text": b.text}))
                elif isinstance(msg, RateLimitEvent):
                    info = msg.rate_limit_info
                    self.io.event(Event("quota", {"type": info.rate_limit_type or "", "status": info.status,
                                                  "utilization": info.utilization, "resets_at": info.resets_at}))
                    if info.status != "allowed":
                        self.io.event(Event("notice", {"text": "사용량 한도 %s: %s%s" % (
                            info.rate_limit_type or "", info.status,
                            " (사용률 %.0f%%)" % (info.utilization * 100) if info.utilization is not None else "")}))
                elif isinstance(msg, SystemMessage):
                    if msg.subtype == "compact_boundary":  # CLI가 스스로 앞부분을 요약해 문맥을 줄였다
                        self.io.event(Event("notice", {"text": "대화가 길어져 AI가 앞부분을 자동으로 정리했습니다(이어서 작업합니다).",
                                                       "level": "info"}))
                        getattr(self.execu, "memory_trimmed", lambda: None)()  # 다음 요청 앞에 하던 일의 장부·보관한 자료를 다시 알린다(G15·G22)
                    sid = (msg.data or {}).get("session_id") if isinstance(msg.data, dict) else None
                    if sid:
                        self.session_ref = str(sid)
                elif isinstance(msg, ResultMessage):
                    if msg.session_id:
                        self.session_ref = msg.session_id
                    subtype = msg.subtype or ""
                    u = msg.usage or {}
                    cost = None
                    if msg.total_cost_usd is not None:  # 연결 전체의 누적 값이므로 직전까지의 값을 빼서 이 요청 몫만 쓴다
                        cost = max(0.0, msg.total_cost_usd - self._prev_cost)
                        self._prev_cost = msg.total_cost_usd
                    used = Usage(u.get("input_tokens", 0), u.get("cache_read_input_tokens", 0),
                                 u.get("cache_creation_input_tokens", 0), u.get("output_tokens", 0), cost)
                    by_model = self._by_model(msg.model_usage, used)
                    calls = int(msg.num_turns or 0)
                    side_calls = len(self._side_u)
                    if side_calls:  # 곁일 몫을 더한다: 모델별 값(modelUsage)에는 들어 있고 usage에는 빠져 있다(실험 6)
                        if msg.model_usage and not any(v is used for v in by_model.values()):
                            used = Usage(sum(v.input_tokens for v in by_model.values()), sum(v.cache_read_tokens for v in by_model.values()),
                                         sum(v.cache_write_tokens for v in by_model.values()), sum(v.output_tokens for v in by_model.values()), cost)
                        else:
                            used.add(_usage_of(self._side_u.values()))
                        calls += side_calls
                        self._side_u = {}
                    if self._carry_calls:  # 다시 연결하기 전까지 쓴 양을 더한다(끊긴 연결은 합계를 주지 못해 응답별 값으로 셈)
                        mine = by_model.setdefault(self.current, Usage())
                        if mine is not used:  # 모델별 값이 없을 때는 같은 것을 가리킨다(두 번 더하지 않게)
                            mine.add(self._carry)
                        used.add(self._carry)
                        calls += self._carry_calls
                        side_calls += self._carry_side
                        self._carry, self._carry_calls, self._carry_side = Usage(), 0, 0
                    self.total.add(used)
                    last = list(live.values())[-1] if live else None
                    self.io.event(Event("usage", {"turn": used, "total": self.total, "num_turns": calls,
                                                  "last_context": sum(last[:3]) if last else 0,
                                                  "by_model": by_model, "models": list(by_model),
                                                  "tool_calls": int(getattr(self.execu, "req_tools", 0)), "live": self.live.record(),
                                                  "side_calls": side_calls}))
                    live.clear()
                    if subtype == "error_max_turns":
                        continue  # 오류가 아니라 '계속할까요?'를 묻는다(_send)
                    if msg.is_error:
                        self.io.event(Event("error", {"text": "작업이 끝나지 못했습니다: %s %s" % (
                            msg.subtype, "; ".join(msg.errors or []))}))
                    self.io.event(Event("done", {"subtype": msg.subtype}))
        finally:
            if nxt is not None and not nxt.done():
                nxt.cancel()
                try:
                    await nxt
                except (asyncio.CancelledError, Exception):  # noqa: BLE001 - 버리는 연결의 받기
                    pass
        return used, subtype

    async def _settle_for_windows(self, it) -> None:
        """창 때문에 연결을 끊기 전에 CLI를 깨끗이 멈춘다(검토 16r S1): interrupt를 보내고 결과 메시지(또는 WINDOW_DRAIN초)까지 받는다.
        그동안 CLI가 이미 시작한 모델 호출의 사용량을 세고, 대화 기록이 진행 중인 채 끊기지 않게 한다. 상한을 넘으면 그냥 끊는다."""
        client = self.client
        deadline = time.monotonic() + WINDOW_DRAIN
        try:
            await asyncio.wait_for(client.interrupt(), WINDOW_DRAIN / 2)
        except Exception:  # noqa: BLE001 - 멈추라는 말이 안 먹으면 상한 시간 뒤 그냥 끊는다
            return
        while not self._stop_at:
            left = deadline - time.monotonic()
            if left <= 0:
                return
            try:
                m = await asyncio.wait_for(self._next(it), left)
            except Exception:  # noqa: BLE001 - 시간 초과: 그냥 끊는다
                return
            if m is _END or isinstance(m, ResultMessage):
                return
            self.live.beat()
            if isinstance(m, AssistantMessage) and m.usage:
                box = self._side_u if m.parent_tool_use_id else self._live_u
                box[m.message_id or "d%d" % len(box)] = _quad(m.usage)
                self._emit_live()

    async def _wait_tools_idle(self) -> None:
        """아직 도는 도구(승인 카드를 기다리는 것 포함)가 끝나기를 기다린다(상한 WINDOW_TOOL_WAIT). 그 결과를 알림 글에 담으려고."""
        await asyncio.sleep(0.2)  # 방금 받은 도구 호출이 막 시작하려는 틈
        deadline = time.monotonic() + WINDOW_TOOL_WAIT
        while getattr(self.execu, "tool_active", 0) and not self._stop_at and time.monotonic() < deadline:
            await asyncio.sleep(0.2)

    def _windows_added(self) -> bool:
        """지금 연결에 없는 창 종류(또는 첨부)가 새로 생겼는가. 창이 줄기만 했으면 그대로 둔다(안 쓰는 도구가 남을 뿐, 실행층이 막는다)."""
        if load_all_kinds():  # 측정용: 이미 다 실었으니 창이 늘어도 다시 연결하지 않는다
            return False
        now = window_signature(self.execu)
        return not now[0] <= self._sig[0] or (now[1] and not self._sig[1])

    def _emit_live(self) -> None:
        """요청 도중 지금까지 쓴 양(F16). 곁일 몫도 더한다."""
        vals = list(self._live_u.values()) + list(self._side_u.values())
        self.io.event(Event("usage_live", {"input": sum(a + b + c for a, b, c, _ in vals), "cache_read": sum(b for _, b, _, _ in vals),
                                           "output": sum(d for _, _, _, d in vals), "calls": len(vals)}))

    def _emit_partial_usage(self, used: Usage) -> None:
        """합계(결과 메시지)를 받지 못하고 끝날 때: 응답별로 받아 둔 값과 다시 연결하기 전의 값을 더해 사용량으로 알린다."""
        vals = list(self._live_u.values())
        part = _usage_of(vals + list(self._side_u.values()))  # 곁일 몫도
        part.add(self._carry)
        calls = len(vals) + len(self._side_u) + self._carry_calls
        side_calls = len(self._side_u) + self._carry_side  # 끝 줄의 '곁일 포함'(검토 L9)
        self._carry, self._carry_calls, self._live_u, self._side_u = Usage(), 0, {}, {}
        self._carry_side = 0
        if not calls:
            return
        used.add(part)
        self.total.add(part)
        self.io.event(Event("usage", {"turn": part, "total": self.total, "num_turns": calls,
                                      "last_context": sum(vals[-1][:3]) if vals else 0, "by_model": {self.current: part},
                                      "models": [self.current], "tool_calls": int(getattr(self.execu, "req_tools", 0)),
                                      "live": self.live.record(), "side_calls": side_calls}))

    def _close_block(self) -> None:
        if self._open_block is not None:
            self.io.event(E.make(E.TEXT_END, msg_id=self._open_block))
            self._open_block = None

    async def _soft_interrupt(self) -> None:
        try:
            if self.client:
                await self.client.interrupt()
        except Exception:  # noqa: BLE001 - 답이 없으면 STOP_GRACE 뒤에 끊는다
            pass

    async def _drop_client(self) -> None:
        c, self.client = self.client, None
        self._dropped = True
        gate = getattr(self.execu, "side_gate", None)
        if gate is not None:  # 끊는 연결의 곁일도 함께 끝난다: 새 연결에서 주 대화의 도구가 '곁일 도는 중'으로 막히지 않게
            gate.clear("AI 연결을 다시 맺어 멈춤")
        if c is not None:
            try:
                await asyncio.wait_for(c.disconnect(), 10)
            except (Exception, asyncio.CancelledError):  # noqa: BLE001 - 멈춘 CLI라 끊기도 실패할 수 있다
                pass

    async def _reopen(self) -> None:
        """끊어 둔 연결을 같은 대화 번호로 다시 연다. 도구·안내는 지금 창 종류로 새로 정한다."""
        self._sig = window_signature(self.execu)
        self.options = make_options(self.execu, self.base_model, self._effort, stream=self.stream, resume=self.session_ref, side=self.side)
        self._prev_mu, self._prev_cost = {}, 0.0  # 새 연결은 누적 값을 0부터 준다
        self.current = self.base_model
        self._dropped = False
        await self.start()

    async def _reconnect(self, stall: bool = True) -> bool:
        """AI 쪽 소식이 끊겼다(G2): 지금 연결을 버리고 같은 대화에 다시 붙어, 끝난 동작을 알리고 이어 가게 한다.
        stall=False는 요청 도중 새 종류의 창이 붙어 도구 목록을 새로 받으려고 다시 붙는 것(무응답 이벤트를 내지 않는다).
        다시 붙는 사이에 사용자가 중지했으면 아무것도 보내지 않고 False."""
        if stall:
            self.io.event(Event("ai_stall", {"provider": "claude_cli", "clues": []}))
        if self._live_u or self._side_u:  # 끊긴 연결이 쓴 양: 응답별로 받은 값을 더해 둔다(곁일 몫도)
            vals = list(self._live_u.values()) + list(self._side_u.values())
            self._carry.add(_usage_of(vals))
            self._carry_calls += len(vals)
            self._carry_side += len(self._side_u)
            self._live_u, self._side_u = {}, {}
        self._close_block()
        want = self.current
        await self._drop_client()
        await self._reopen()
        if want != self.current:
            await self._set_model(want)
        self.live.reconnected()
        if not stall:
            self.live.win_reconnects += 1
            await self._wait_tools_idle()  # 끊는 순간 아직 도는 도구(승인 대기 등)가 끝난 뒤에 알림 글을 만든다: 그 동작을 '끝난 일'로 알려 다시 하지 않게
        if self._stop_at:
            return False
        resumed = bool(self.session_ref)  # 대화 번호를 받기도 전에 멈췄으면 이어받을 대화가 없다: 요청 글을 다시 보낸다
        await self.client.query((self.execu.reconnect_note() if stall else self.execu.reconnect_note("windows")) if resumed else self._sent_text)
        return True

    def _by_model(self, mu: dict | None, fallback: Usage) -> dict[str, Usage]:
        """이 요청에서 모델별로 쓴 양. CLI가 주는 modelUsage는 연결 전체 누적이라 직전 값과의 차이를 낸다. 없으면 현재 모델 하나로 본다."""
        if not mu:
            return {self.current: fallback}
        out: dict[str, Usage] = {}
        for model, v in mu.items():
            p = self._prev_mu.get(model) or {}
            d = Usage(max(0, v.get("inputTokens", 0) - p.get("inputTokens", 0)),
                      max(0, v.get("cacheReadInputTokens", 0) - p.get("cacheReadInputTokens", 0)),
                      max(0, v.get("cacheCreationInputTokens", 0) - p.get("cacheCreationInputTokens", 0)),
                      max(0, v.get("outputTokens", 0) - p.get("outputTokens", 0)),
                      max(0.0, float(v.get("costUSD", 0.0)) - float(p.get("costUSD", 0.0))))
            if d.input_tokens or d.output_tokens or d.cache_read_tokens or d.cache_write_tokens:
                out[model] = d
        self._prev_mu = {m: dict(v) for m, v in mu.items()}
        return out or {self.current: fallback}

    def _on_stream(self, msg: StreamEvent) -> None:
        """API 스트림 이벤트 → text_delta / text_end. (하위 에이전트 글은 무시)"""
        if msg.parent_tool_use_id:
            return
        ev = msg.event or {}
        t = ev.get("type")
        if t == "content_block_start" and (ev.get("content_block") or {}).get("type") == "text":
            self._open_block = E.new_id("m")
        elif t == "content_block_delta":
            d = ev.get("delta") or {}
            if d.get("type") == "text_delta" and d.get("text"):
                if self._open_block is None:  # start를 놓쳐도 글은 잃지 않는다
                    self._open_block = E.new_id("m")
                self._streamed = 1
                self.io.event(E.make(E.TEXT_DELTA, msg_id=self._open_block, delta=d["text"]))
        elif t == "content_block_stop" and self._open_block is not None:
            self.io.event(E.make(E.TEXT_END, msg_id=self._open_block))
            self._open_block = None

    async def interrupt(self) -> None:
        self._stop_at = self._stop_at or time.monotonic()  # 답이 없으면 STOP_GRACE 뒤에 받는 고리가 연결을 끊고 끝낸다
        if self.client:
            try:
                await self.client.interrupt()
            except Exception:  # noqa: BLE001 - 다시 연결하는 중이라 아직 붙지 않은 연결일 수 있다. 중지 표시는 이미 세웠다
                pass

    async def close(self) -> None:
        if self.client:
            await self.client.disconnect()
            self.client = None

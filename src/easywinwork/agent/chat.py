"""AI 채팅 콘솔(GUI 전 단계): 터미널에서 요청하면 AI가 도구로 프로그램을 조작한다(dev/AI_채팅.bat).

지금 방식: Claude CLI(Claude Agent SDK, 구독 로그인). 대상 프로그램마다 워커를 하나씩 띄운다.
예) easywinwork chat                                  # MockApp 하나
    easywinwork chat --target fiti:fiti:시험관리       # 이름:화면지도:창 제목 일부
"""
from __future__ import annotations

import argparse
import asyncio
import sys

from ..automation.client import WorkerClient, WorkerError, launch_worker
from .toolexec import Target, ToolExecutor
from .types import Event, PickRequest, PickResponse

YES = {"y", "yes", "예", "네", "ㅛ", "승인"}


class ConsoleIO:
    def __init__(self, out=print, ask=input):
        self.out = out
        self.inp = ask
        self._buf: dict[str, str] = {}

    def event(self, ev: Event) -> None:
        d = ev.data
        if ev.kind == "text":
            self.out("\nAI: " + d["text"].strip())
        elif ev.kind == "text_delta":
            self._buf[d["msg_id"]] = self._buf.get(d["msg_id"], "") + d["delta"]
        elif ev.kind == "text_end":
            t = self._buf.pop(d["msg_id"], "").strip()
            if t:
                self.out("\nAI: " + t)
        elif ev.kind == "tool_start":
            args = ", ".join("%s=%s" % (k, v) for k, v in d["args"].items())
            self.out("  · %s(%s)" % (d["name"], args))
        elif ev.kind == "tool_end":
            if not d["ok"]:
                self.out("    ✗ %s" % d["summary"][:160])
        elif ev.kind == "notice":
            self.out("  ⚠ " + d["text"])
        elif ev.kind == "error":
            self.out("✗ " + d["text"])
        elif ev.kind == "usage":
            t, tot = d["turn"], d["total"]
            self.out("  [토큰] 입력 %d (캐시 읽기 %d, 쓰기 %d) · 출력 %d · 왕복 %d회 | 누적 입력 %d · 출력 %d" % (
                t.input_tokens, t.cache_read_tokens, t.cache_write_tokens, t.output_tokens, d["num_turns"],
                tot.input_tokens + tot.cache_read_tokens + tot.cache_write_tokens, tot.output_tokens))

    def ask(self, question: str, options: list[str]) -> str:
        self.out("\n❓ " + question)
        for i, o in enumerate(options, 1):
            self.out("   %d) %s" % (i, o))
        a = self.inp("답(번호 또는 직접 입력)> ").strip()
        if a.isdigit() and 1 <= int(a) <= len(options):
            return options[int(a) - 1]
        return a

    def approve(self, title: str, lines: list[str], reject: str = "action", changes: dict | None = None) -> tuple[bool, str]:
        self.out("\n┌─ 승인 요청: " + title)
        if changes:
            self.out("│ 바뀌는 것: " + changes.get("summary", ""))
            for g in changes.get("groups", []):
                for it in g.get("items", []):
                    self.out("│   [%s] %s %s" % (it.get("effect"), it.get("target"), it.get("detail")))
        for ln in lines:
            self.out("│ " + ln)
        self.out("└─")
        a = self.inp("승인할까요? (y=승인 / 그 밖의 글 = 거절 사유)> ").strip()
        if a.lower() in YES:
            return True, ""
        return False, a

    def pick(self, req: PickRequest) -> PickResponse:
        """지정 카드(콘솔판): 후보 번호를 고르거나, 글로 설명하거나, 0으로 해당 없음."""
        self.out("\n📍 " + req.question)
        for i, c in enumerate(req.candidates, 1):
            v = (" = %s" % c["value"]) if c.get("value") not in (None, "") else ""
            self.out("   %d) %s (%s)%s" % (i, c.get("label", c.get("id")), c.get("kind", "?"), v))
        self.out("   0) 해당 없음")
        a = self.inp("번호 또는 설명> ").strip()
        if a == "0" or not a:
            return PickResponse(status="none")
        if a.isdigit() and 1 <= int(a) <= len(req.candidates):
            return PickResponse(status="picked", candidate_id=str(req.candidates[int(a) - 1].get("id")))
        return PickResponse(status="text", text=a)


def _parse_target(s: str) -> tuple[str, str, str | None]:
    parts = s.split(":", 2)
    name = parts[0]
    app = parts[1] if len(parts) > 1 and parts[1] else name
    title = parts[2] if len(parts) > 2 and parts[2] else None
    return name, app, title


async def _loop(runner, io: ConsoleIO) -> None:
    await runner.start()
    io.out("\n요청을 입력하세요. 끝내려면 '끝'. 비상정지: Ctrl+Alt+Q")
    while True:
        try:
            text = (await asyncio.to_thread(io.inp, "\n요청> ")).strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not text:
            continue
        if text in ("끝", "exit", "quit"):
            break
        try:
            await runner.send(text)
        except Exception as e:  # noqa: BLE001
            io.out("✗ AI 연결 오류: %s: %s" % (type(e).__name__, e))


def main(argv=None) -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
    p = argparse.ArgumentParser(prog="easywinwork chat")
    p.add_argument("--target", action="append", default=None,
                   help="이름:화면지도:창제목일부 (여러 번 쓰면 여러 프로그램). 기본 mockapp")
    p.add_argument("--mode", choices=["normal", "admin", "x86"], default="normal")
    p.add_argument("--model", default=None)
    p.add_argument("--effort", default=None)
    a = p.parse_args(argv)

    io = ConsoleIO()
    clients: list[WorkerClient] = []
    targets: list[Target] = []
    try:
        for spec in a.target or ["mockapp"]:
            name, app, title = _parse_target(spec)
            print("워커 시작 중... %s (%s)" % (name, a.mode))
            c = launch_worker(a.mode, app)
            clients.append(c)
            try:
                r = c.request("attach", title_contains=title)
            except WorkerError as e:
                print("✗ %s: %s\n대상 프로그램을 먼저 실행한 뒤 다시 여세요." % (name, e))
                return 2
            print("연결됨: %s → %s" % (name, r["title"]))
            if r.get("warning"):
                print("⚠ " + r["warning"])
            targets.append(Target(name, c, "창 '%s' (화면 지도: %s)" % (r["title"], app)))

        execu = ToolExecutor(targets, io)
        if a.model and a.model.startswith("gemini"):  # Antigravity CLI(Google 구독). 생각 깊이는 모델 이름에 포함
            from .backends.antigravity_cli import AntigravityCliRunner

            runner = AntigravityCliRunner(execu, a.model)
            print("AI: Antigravity CLI 방식(구독 로그인), 모델 %s" % a.model)
        else:
            from .backends.claude_cli import DEFAULT_EFFORT, DEFAULT_MODEL, ClaudeCliRunner

            runner = ClaudeCliRunner(execu, a.model or DEFAULT_MODEL, a.effort or DEFAULT_EFFORT)
            print("AI: Claude CLI 방식(구독 로그인), 모델 %s, effort %s" % (runner.options.model, runner.options.effort))

        async def go():
            try:
                await _loop(runner, io)
            finally:
                await runner.close()

        asyncio.run(go())
        return 0
    except KeyboardInterrupt:
        return 130
    finally:
        for c in clients:
            c.close()

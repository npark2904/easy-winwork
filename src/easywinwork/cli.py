"""명령줄 진입점: `easywinwork <명령>`.

- gui      : 채팅 화면(PySide6, 정식 앱)
- chat     : AI 채팅 콘솔(Claude CLI 방식, 구독 로그인)
- console  : 도구 콘솔(AI 없이 도구를 직접 호출)
- demo     : 자동입력 데모
- worker   : 자동화 워커(IPC 서버) 실행
- set-key  : Claude API 키를 Windows 자격 증명 관리자에 저장
"""
from __future__ import annotations

import argparse
import sys


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="easywinwork")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("gui", help="채팅 화면(GUI)")
    sub.add_parser("chat", help="AI 채팅 콘솔")
    sub.add_parser("console", help="도구 콘솔")
    sub.add_parser("demo", help="자동입력 데모")
    w = sub.add_parser("worker", help="자동화 워커(IPC 서버)")
    w.add_argument("--pipe", required=True)
    w.add_argument("--authkey-file", required=True)
    w.add_argument("--app", default="mockapp")
    w.add_argument("--no-hotkey", action="store_true")
    sub.add_parser("set-key", help="API 키 저장(keyring)")
    args, rest = p.parse_known_args(argv)

    if args.cmd == "gui":
        from easywinwork.app.main import main as run
        return run(rest)
    if args.cmd == "chat":
        from easywinwork.agent.chat import main as run
        return run(rest)
    if args.cmd == "console":
        from easywinwork.automation.console import main as run
        return run(rest)
    if args.cmd == "demo":
        from easywinwork.automation.demo import main as run
        return run(rest)
    if args.cmd == "worker":
        from easywinwork.automation.worker import serve
        return serve(args.pipe, args.authkey_file, args.app, hotkey=not args.no_hotkey)
    if args.cmd == "set-key":
        from easywinwork.common.secrets import set_key_interactive
        return set_key_interactive()
    return 1


if __name__ == "__main__":
    sys.exit(main())

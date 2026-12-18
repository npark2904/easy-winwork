"""시험용 가짜 Antigravity CLI. 실제 agy처럼 전용 홈(USERPROFILE)의 설정을 읽고, MCP 서버를 HTTP로 부르고,
stream-json 모양의 이벤트를 낸다. 요청 글의 첫 줄이 지시다.

  CALL <도구> <JSON>   MCP 도구를 부르고 결과 글자를 답으로 낸다
  LIST                 tools/list의 이름들을 답으로 낸다
  ECHO <글>            글을 답으로 낸다
  HANG                 답하지 않는다(중지 시험)
  QUIET                살아 있는 채 아무 소식도 내지 않는다(무응답 감지 시험). 다시 연결 알림이 오면 그 사실을 답한다
  SLOWTOOL <도구>      도구를 부르고(실행층이 오래 걸리게 한다) 결과를 답한다
  DIE                  응답 중에 끝난다
  BADTOOL              허용 밖 도구(run_command)가 성공한 것처럼 낸다
  SIDE <종류> <도구> <금지도구> [other]  곁일 흐름(곁일 에이전트 G16): 맡기기 단계 → 곁일의 호출(도구, 금지도구) → 주 대화의 호출(거절돼야 함)
                       → (other면 다른 하위 에이전트의 메시지 단계 → 주 대화의 호출(거절돼야 함)) → 하위 대화의 보고 기록·메시지 단계 → 주 대화의 호출(허락돼야 함). 호출마다 `_meta`에 대화 번호를 싣는다
  SIDEBAD              허용하지 않은 종류(browser)의 하위 에이전트가 만들어진 것처럼 낸다
  SIDENOMETA <도구>    `_meta` 없이 도구를 부른다
환경변수 FAKE_AGY: noagent(에이전트를 못 읽음) | autoapprove(자동 승인 상태) | loggedout | quicktool(짧은 호출에서 도구를 냄)
`--agent eww-quick`(짧은 호출)이면 요청 글과 상관없이 FAKE_QUICK_REPLY(없으면 {"ok": true})를 답한다.
"""
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

home = Path(os.environ["USERPROFILE"])
cfg = home / ".gemini" / "config"
mode = os.environ.get("FAKE_AGY", "")


def out(obj):
    sys.stdout.buffer.write((json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8"))
    sys.stdout.buffer.flush()


def rpc(method, params=None):
    server = json.loads((cfg / "mcp_config.json").read_text(encoding="utf-8"))["mcpServers"]["eww"]
    req = urllib.request.Request(server["serverUrl"], data=json.dumps(
        {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}).encode("utf-8"),
        headers={"Content-Type": "application/json", **server["headers"]})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())["result"]


def main():
    args = sys.argv[1:]
    if args[:1] == ["agents"]:
        if mode != "noagent" and (cfg / "agents" / "eww" / "agent.md").is_file():
            print("eww")
        return 0
    if args[:2] == ["login", "--status"]:
        print("Signed in as someone@example.com" if mode != "loggedout" else "Not signed in")
        return 1 if mode == "loggedout" else 0
    model = args[args.index("--model") + 1]
    conv = args[args.index("--conversation") + 1] if "--conversation" in args else "conv-%d" % os.getpid()
    brain = home / ".gemini" / "antigravity-cli" / "brain" / conv
    brain.mkdir(parents=True, exist_ok=True)  # 실제 CLI처럼 대화 기록을 남긴다
    out({"event": "init", "conversation_id": conv,
         "init": {"model": model, "tools": [], "permission_mode": "always-proceed" if mode == "autoapprove" else "request-review"}})
    step = 0
    for raw in sys.stdin.buffer:
        text = json.loads(raw)["message"]["content"]
        (brain / "transcript.jsonl").open("a", encoding="utf-8").write(text + "\n")
        cmd, _, rest = text.split("\n")[0].partition(" ")
        step += 1
        reply = ""
        agent = args[args.index("--agent") + 1] if "--agent" in args else ""
        if agent == "eww-quick":
            if not (cfg / "agents" / "eww-quick" / "agent.md").is_file() or not text.startswith("[지침]"):
                sys.stderr.write("no quick agent\n")
                return 4
            if mode == "quicktool":
                out({"event": "step_update", "step_update": {"step_index": step, "state": "DONE", "step_type": "tool", "tool_name": "run_command"}})
                time.sleep(30)
            cmd, reply = "", os.environ.get("FAKE_QUICK_REPLY", '{"ok": true}')
        if cmd == "DIE":
            sys.stderr.write("fake crash\n")
            return 3
        if cmd == "QUIET":
            time.sleep(60)
        if text.startswith("[알림: AI 연결이 오래 응답하지 않아"):
            cmd, rest = "ECHO", "reconnected"
        if cmd == "SLOWTOOL":
            cmd, rest = "CALL", rest + " {}"
        if cmd == "HANG":
            out({"event": "step_update", "step_update": {"step_index": step, "state": "ACTIVE", "step_type": "agent_response", "text_delta": "생각 중"}})
            time.sleep(60)
        if cmd == "BADTOOL":
            out({"event": "step_update", "step_update": {"step_index": step, "state": "DONE", "step_type": "tool", "tool_name": "run_command", "tool_info": {}}})
            time.sleep(30)
        if cmd == "SIDEBAD":
            info = {"subagents": [{"type_name": "browser", "role": "x", "initial_prompt": "p", "conversation_id": "sub-bad-0001"}]}
            out({"event": "step_update", "step_update": {"step_index": step, "state": "DONE", "step_type": "subagent", "tool_name": "invoke_subagent",
                                                         "subagent_info": info}})
            time.sleep(30)
        if cmd == "SIDENOMETA":
            res = rpc("tools/call", {"name": rest.strip(), "arguments": {}})
            reply = "".join(c["text"] for c in res["content"] if c["type"] == "text")
        if cmd == "SIDE":
            ptype, tool, bad, smode = (rest.split() + ["", "", "", ""])[:4]
            sub = "sub-conv-%d" % os.getpid()
            main_meta = {"antigravity.google/conversation_id": conv, "antigravity.google/root_conversation_id": conv}
            sub_meta = {"antigravity.google/conversation_id": sub, "antigravity.google/parent_conversation_id": conv,
                        "antigravity.google/root_conversation_id": conv}

            def call(meta, name):
                res = rpc("tools/call", {"name": name, "arguments": {}, "_meta": meta})
                return "".join(c["text"] for c in res["content"] if c["type"] == "text")

            info = {"subagents": [{"type_name": ptype, "role": "시험 곁일", "initial_prompt": "p"}]}
            out({"event": "step_update", "step_update": {"step_index": step, "state": "ACTIVE", "step_type": "subagent", "tool_name": "invoke_subagent",
                                                         "subagent_info": info}})
            info["subagents"][0]["conversation_id"] = sub  # 실측: DONE은 ACTIVE 0.1초 뒤이고 곁일의 첫 도구 호출보다 앞선다
            out({"event": "step_update", "step_update": {"step_index": step, "state": "DONE", "step_type": "subagent", "tool_name": "invoke_subagent",
                                                         "subagent_info": info}})
            time.sleep(0.3)
            a = call(sub_meta, tool)
            b = call(sub_meta, bad)
            c = call(main_meta, tool)
            logs = brain.parent / sub / ".system_generated" / "logs"
            logs.mkdir(parents=True, exist_ok=True)

            def transcript(report):
                with (logs / "transcript_full.jsonl").open("w", encoding="utf-8") as f:
                    for i, (ti, to) in enumerate(((100, 10), (150, 20))):
                        f.write(json.dumps({"step_index": i + 1, "type": "PLANNER_RESPONSE", "input_tokens": ti, "cache_read_tokens": 5, "output_tokens": to,
                                            "tool_calls": [{"name": "call_mcp_tool", "args": {}}]}) + "\n")
                    f.write(json.dumps({"step_index": 3, "type": "GENERIC", "content": "도구 결과"}) + "\n")
                    if report:
                        f.write(json.dumps({"step_index": 4, "type": "PLANNER_RESPONSE", "input_tokens": 0, "output_tokens": 0,
                                            "tool_calls": [{"name": "send_message", "args": {"Message": "보고"}}]}) + "\n")

            transcript(False)
            e = ""
            if smode == "other":  # 다른 하위 에이전트의 메시지가 먼저 전달된다: 이 곁일은 아직 보고하지 않았으니 끝나면 안 된다
                step += 1
                out({"event": "step_update", "step_update": {"step_index": step, "state": "DONE", "step_type": "system_message"}})
                time.sleep(1.5)
                e = call(main_meta, tool)
            transcript(True)
            step += 1
            out({"event": "step_update", "step_update": {"step_index": step, "state": "DONE", "step_type": "system_message"}})
            time.sleep(0.3)
            d = call(main_meta, tool)
            reply = " ### ".join(x[:160] for x in (a, b, c, e, d))
            step += 1
        if cmd == "CALL":
            name, _, raw_args = rest.partition(" ")
            res = rpc("tools/call", {"name": name, "arguments": json.loads(raw_args or "{}")})
            reply = "".join(c["text"] for c in res["content"] if c["type"] == "text")
            images = sum(1 for c in res["content"] if c["type"] == "image")
            if images:
                reply += " images=%d" % images
            out({"event": "step_update", "step_update": {"step_index": step, "state": "DONE", "step_type": "tool",
                                                         "tool_name": "call_mcp_tool", "tool_info": {"name": name},
                                                         "usage": {"input_tokens": 100, "output_tokens": 5}}})
            step += 1
        elif cmd == "LIST":
            reply = " ".join(t["name"] for t in rpc("tools/list")["tools"])
        elif cmd == "ECHO":
            reply = "%s|model=%s|conv=%s" % (rest, model, conv)
        half = len(reply) // 2
        out({"event": "step_update", "step_update": {"step_index": step, "state": "ACTIVE", "step_type": "agent_response", "text_delta": reply[:half],
                                                     "usage": {"input_tokens": 1, "output_tokens": 1}}})  # 같은 단계가 다시 알리면 마지막 값만 센다
        out({"event": "step_update", "step_update": {"step_index": step, "state": "DONE", "step_type": "agent_response", "text_delta": reply[half:],
                                                     "usage": {"input_tokens": 200, "output_tokens": 7, "cache_read_tokens": 50}}})
        out({"event": "result", "result": {"status": "SUCCESS", "response": reply}})
    return 0


sys.exit(main())

"""API 방식 AI(Claude API, Gemini)와 우리 도구 루프(AgentLoop): 가짜 HTTP 서버로 시험한다. 실제 API 호출·키 없음.

확인: 도구 호출 왕복, 안전장치(위험 버튼 승인)가 CLI 방식과 똑같이 동작, 회사별 요청·응답 형식, 서명·생각 블록 돌려보내기,
스키마 변환, 중지, 입력 줄이기, 키 없음·HTTP 오류 메시지, 키가 오류·화면 이벤트에 새지 않음.
"""
from __future__ import annotations

import asyncio
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_agent import FakeIO, FakeWorker, j, make  # noqa: E402

from easywinwork.agent import providers  # noqa: E402
from easywinwork.agent.backends import gemini as G  # noqa: E402
from easywinwork.agent.backends.claude_api import ClaudeApiBackend  # noqa: E402
from easywinwork.agent.backends.claude_api import parse_response as c_parse, to_messages  # noqa: E402
from easywinwork.agent.backends.gemini import GeminiBackend, convert_schema  # noqa: E402
from easywinwork.agent.backends.http import ApiError  # noqa: E402
from easywinwork.agent.loop import AgentLoop, Message, ToolCall, estimate_tokens, trim_history  # noqa: E402
from easywinwork.agent.types import ToolOutput  # noqa: E402

SECRET = "sk-test-SECRET-1234"


class Fake:
    """스크립트된 응답을 차례로 돌려주는 가짜 서버. 받은 요청(머리글·본문)을 기록한다."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.seen: list[tuple[str, dict, dict]] = []
        outer = self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                n = int(self.headers.get("content-length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
                outer.seen.append((self.path, {k.lower(): v for k, v in self.headers.items()}, body))
                r = outer.responses.pop(0) if outer.responses else {"content": [{"type": "text", "text": "끝"}], "stop_reason": "end_turn"}
                code, payload = (r if isinstance(r, tuple) else (200, r))
                raw = json.dumps(payload).encode()
                self.send_response(code)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *a):
                pass

        self.srv = HTTPServer(("127.0.0.1", 0), H)
        self.url = "http://127.0.0.1:%d" % self.srv.server_port
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


@pytest.fixture
def fake():
    made = []

    def mk(responses):
        f = Fake(responses)
        made.append(f)
        return f

    yield mk
    for f in made:
        f.close()


def run(loop: AgentLoop, text: str, images=None):
    async def go():
        await loop.start()
        try:
            return await loop.send(text, images)
        finally:
            await loop.close()

    return asyncio.run(go())


def claude_msg(blocks, stop="end_turn", usage=None):
    return {"content": blocks, "stop_reason": stop, "usage": usage or {"input_tokens": 100, "output_tokens": 20}}


def gem_msg(parts, finish="STOP"):
    return {"candidates": [{"content": {"role": "model", "parts": parts}, "finishReason": finish}],
            "usageMetadata": {"promptTokenCount": 120, "candidatesTokenCount": 10, "thoughtsTokenCount": 5, "cachedContentTokenCount": 20}}


# ------------------------------------------------------------------ Claude API
def test_claude_tool_round_trip_and_request_shape(fake):
    f = fake([claude_msg([{"type": "thinking", "thinking": "", "signature": "SIG"},
                          {"type": "tool_use", "id": "tu1", "name": "set_field", "input": {"field": "접수바이어", "value": "가나다"}}], "tool_use"),
              claude_msg([{"type": "text", "text": "입력했습니다."}])])
    ex, io, ws = make()
    loop = AgentLoop(ex, ClaudeApiBackend("claude-haiku-5-5", "high", url=f.url + "/v1/messages", key=SECRET))
    used = run(loop, "바이어 입력해줘")
    assert ws[0].values["접수바이어"] == "가나다"  # 도구가 실제로 실행됨
    assert [e.kind for e in io.events if e.kind in ("text", "tool_start", "tool_end", "usage", "done")] == \
        ["tool_start", "tool_end", "text", "usage", "done"]
    assert used.input_tokens == 200 and used.output_tokens == 40
    path, headers, body = f.seen[0]
    assert path == "/v1/messages" and headers["x-api-key"] == SECRET and "anthropic-version" in headers
    assert body["model"] == "claude-haiku-5-5" and body["output_config"] == {"effort": "high"}
    assert "thinking" not in body and body["cache_control"] == {"type": "ephemeral"} and "temperature" not in body
    assert {"set_field", "get_state"} <= {t["name"] for t in body["tools"]}
    # 두 번째 요청: 생각 블록(서명)이 그대로 돌아가고, 도구 결과는 한 user 메시지에 들어간다
    msgs = f.seen[1][2]["messages"]
    assert msgs[1]["content"][0] == {"type": "thinking", "thinking": "", "signature": "SIG"}
    assert msgs[2]["role"] == "user" and msgs[2]["content"][0]["type"] == "tool_result" and msgs[2]["content"][0]["tool_use_id"] == "tu1"


def test_claude_danger_button_still_needs_approval(fake):
    """안전장치는 루프가 아니라 도구 실행층·워커에 있다: API 방식에서도 위험 버튼은 승인을 거친다."""
    f = fake([claude_msg([{"type": "tool_use", "id": "a", "name": "click", "input": {"button": "등록"}}], "tool_use"),
              claude_msg([{"type": "text", "text": "등록 안 함"}])])
    ex, io, ws = make(approve=False)
    run(AgentLoop(ex, ClaudeApiBackend(url=f.url + "/v1/messages", key=SECRET)), "등록해")
    assert io.approvals  # 사용자에게 물었다
    result = f.seen[1][2]["messages"][-1]["content"][0]
    assert result["is_error"] is True and "user_declined" in result["content"][0]["text"]
    assert not any(c[0] == "click" and c[1].get("approval") for c in ws[0].calls)


def test_claude_images_and_tool_images(fake):
    f = fake([claude_msg([{"type": "tool_use", "id": "s", "name": "screenshot", "input": {}}], "tool_use"), claude_msg([{"type": "text", "text": "봤습니다"}])])
    ex, io, ws = make()
    run(AgentLoop(ex, ClaudeApiBackend(url=f.url + "/v1/messages", key=SECRET)), "화면 봐줘", images=[("image/png", "QUJD")])
    first = f.seen[0][2]["messages"][0]["content"]
    assert first[1] == {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "QUJD"}}
    res = f.seen[1][2]["messages"][-1]["content"][0]["content"]
    assert any(b["type"] == "image" for b in res)


def test_claude_refusal_and_max_tokens_are_shown(fake):
    f = fake([claude_msg([], "refusal")])
    ex, io, _ = make()
    run(AgentLoop(ex, ClaudeApiBackend(url=f.url + "/v1/messages", key=SECRET)), "x")
    assert any(e.kind == "notice" and "처리하지 않았습니다" in e.data["text"] for e in io.events)
    assert [e for e in io.events if e.kind == "done"][0].data["subtype"] == "blocked"


def test_claude_parse_and_messages_without_state():
    r = c_parse(claude_msg([{"type": "text", "text": "a"}, {"type": "tool_use", "id": "t", "name": "n", "input": {"x": 1}}], "tool_use",
                           {"input_tokens": 5, "cache_read_input_tokens": 7, "cache_creation_input_tokens": 3, "output_tokens": 2}))
    assert r.text == "a" and r.calls[0].args == {"x": 1} and (r.usage.cache_read_tokens, r.usage.cache_write_tokens) == (7, 3)
    h = [Message("user", text="q"), Message("assistant", text="a", calls=[ToolCall("t", "n", {"x": 1})]),
         Message("tool", results=[(ToolCall("t", "n", {}), ToolOutput("{}", [], False))]), Message("user", text="q2")]
    m = to_messages(h)
    assert [x["role"] for x in m] == ["user", "assistant", "user"]  # 도구 결과와 다음 요청은 같은 역할이라 합쳐진다
    assert m[1]["content"][1]["type"] == "tool_use"


# ------------------------------------------------------------------ Gemini
def test_gemini_round_trip_signatures_and_request_shape(fake):
    sig_part = {"functionCall": {"name": "set_field", "args": {"field": "접수바이어", "value": "라마"}}, "thoughtSignature": "SIGX"}
    f = fake([gem_msg([sig_part]), gem_msg([{"text": "완료"}])])
    ex, io, ws = make()
    loop = AgentLoop(ex, GeminiBackend("gemini-test", base=f.url + "/v1beta/models/", key=SECRET))
    used = run(loop, "입력")
    assert ws[0].values["접수바이어"] == "라마"
    path, headers, body = f.seen[0]
    assert path == "/v1beta/models/gemini-test:generateContent" and headers["x-goog-api-key"] == SECRET
    assert body["systemInstruction"]["parts"][0]["text"] and body["toolConfig"]["functionCallingConfig"]["mode"] == "AUTO"
    assert any(d["name"] == "set_field" for d in body["tools"][0]["functionDeclarations"])
    contents = f.seen[1][2]["contents"]
    assert contents[1] == {"role": "model", "parts": [sig_part]}  # 서명이 붙은 원본 그대로
    fr = contents[2]
    assert fr["role"] == "user" and fr["parts"][0]["functionResponse"]["name"] == "set_field"
    assert fr["parts"][0]["functionResponse"]["response"]["result"]["ok"] is True
    assert used.input_tokens == 200 and used.cache_read_tokens == 40 and used.output_tokens == 30


def test_gemini_function_id_echoed_and_images_follow(fake):
    f = fake([gem_msg([{"functionCall": {"id": "fc9", "name": "screenshot", "args": {}}}]), gem_msg([{"text": "ok"}])])
    ex, io, _ = make()
    run(AgentLoop(ex, GeminiBackend(base=f.url + "/m/", key=SECRET)), "봐")
    parts = f.seen[1][2]["contents"][-1]["parts"]
    assert parts[0]["functionResponse"]["id"] == "fc9"
    assert "inlineData" in parts[1]  # 그림은 functionResponse 뒤 사용자 그림 파트


def test_gemini_blocked_and_empty(fake):
    f = fake([{"promptFeedback": {"blockReason": "SAFETY"}, "usageMetadata": {}}])
    ex, io, _ = make()
    run(AgentLoop(ex, GeminiBackend(base=f.url + "/m/", key=SECRET)), "x")
    assert any(e.kind == "notice" and "SAFETY" in e.data["text"] for e in io.events)


def test_gemini_schema_conversion_covers_all_real_tools():
    ex, _io, _ = make()
    specs = ex.specs()

    def check(s):
        assert isinstance(s, dict) and s.get("type") in ("string", "integer", "number", "boolean", "array", "object")
        if s["type"] == "object":
            assert s["properties"]
            for v in s["properties"].values():
                check(v)
        if s["type"] == "array":
            check(s["items"])
        if "enum" in s:
            assert s["type"] == "string" and all(isinstance(e, str) for e in s["enum"])
        assert set(s) <= {"type", "description", "enum", "properties", "required", "items", "nullable"}

    empty = 0
    for t in specs:
        c = convert_schema(t.input_schema, top=True)
        if c is None:
            empty += 1
            continue
        check(c)
    assert empty >= 1  # 인자 없는 도구는 parameters를 생략한다
    assert convert_schema({"type": ["integer", "string"]})["type"] == "string"
    assert convert_schema({})["type"] == "string"
    assert convert_schema({"type": "string", "enum": ["a", 1]}) == {"type": "string"}


# ------------------------------------------------------------------ 루프 공통
def test_missing_key_and_http_errors_are_readable(fake, monkeypatch):
    monkeypatch.setattr("easywinwork.agent.backends.claude_api.get_key", lambda c: None)
    ex, io, _ = make()
    with pytest.raises(ApiError, match="Claude API 키가 없습니다"):
        run(AgentLoop(ex, ClaudeApiBackend()), "x")
    monkeypatch.setattr("easywinwork.agent.backends.gemini.get_key", lambda c: None)
    with pytest.raises(ApiError, match="Gemini API 키가 없습니다"):
        run(AgentLoop(ex, GeminiBackend()), "x")
    f = fake([(401, {"error": {"message": "invalid x-api-key"}})])
    with pytest.raises(ApiError) as e:
        run(AgentLoop(ex, ClaudeApiBackend(url=f.url + "/v1/messages", key=SECRET)), "x")
    assert "401" in str(e.value) and "키" in str(e.value) and SECRET not in str(e.value)


def test_retry_on_429_then_success(fake, monkeypatch):
    import easywinwork.agent.backends.http as H

    monkeypatch.setattr(H.time, "sleep", lambda s: None)
    f = fake([(429, {"error": {"message": "slow"}}), claude_msg([{"type": "text", "text": "ok"}])])
    ex, io, _ = make()
    run(AgentLoop(ex, ClaudeApiBackend(url=f.url + "/v1/messages", key=SECRET)), "x")
    assert len(f.seen) == 2 and any(e.kind == "text" for e in io.events)


def test_key_never_in_events(fake):
    f = fake([claude_msg([{"type": "text", "text": "ok"}])])
    ex, io, _ = make()
    run(AgentLoop(ex, ClaudeApiBackend(url=f.url + "/v1/messages", key=SECRET)), "x")
    assert SECRET not in json.dumps([e.data for e in io.events], default=str)


def test_max_rounds_stops(fake):
    call = claude_msg([{"type": "tool_use", "id": "t", "name": "get_state", "input": {}}], "tool_use")
    f = fake([call] * 10)
    ex, io, _ = make()
    run(AgentLoop(ex, ClaudeApiBackend(url=f.url + "/v1/messages", key=SECRET), max_rounds=3), "x")
    assert len(f.seen) == 3 and any(e.kind == "error" and "3번" in e.data["text"] for e in io.events)
    assert [e for e in io.events if e.kind == "done"][0].data["subtype"] == "max_rounds"


def test_interrupt_during_model_call():
    """모델 호출이 오래 걸려도 중지가 바로 반영된다."""
    gate = threading.Event()

    class Slow:
        model = "x"

        def step(self, system, history, tools):
            gate.wait(5)
            raise AssertionError("버려져야 함")

    ex, io, _ = make()
    loop = AgentLoop(ex, Slow())

    async def go():
        await loop.start()
        t = asyncio.ensure_future(loop.send("x"))
        await asyncio.sleep(0.2)
        await loop.interrupt()
        used = await asyncio.wait_for(t, 2)
        gate.set()
        return used

    asyncio.run(go())
    assert [e for e in io.events if e.kind == "done"][0].data["subtype"] == "interrupted"
    assert loop.history[-1].role == "assistant" and "중지" in loop.history[-1].text


def test_interrupt_between_tool_calls_keeps_pairs_valid(fake):
    two = claude_msg([{"type": "tool_use", "id": "a", "name": "get_state", "input": {}},
                      {"type": "tool_use", "id": "b", "name": "get_state", "input": {}}], "tool_use")
    f = fake([two])
    ex, io, ws = make()
    loop = AgentLoop(ex, ClaudeApiBackend(url=f.url + "/v1/messages", key=SECRET))
    orig = ex.run

    def run_then_stop(name, args):
        out = orig(name, args)
        loop._cancel.set()  # 첫 도구가 끝난 직후 중지
        return out

    ex.run = run_then_stop

    async def go():
        await loop.start()
        await loop.send("x")

    asyncio.run(go())
    tool_msg = [m for m in loop.history if m.role == "tool"][0]
    assert [c.id for c, _ in tool_msg.results] == ["a", "b"] and tool_msg.results[1][1].is_error  # 결과 짝이 끝까지 채워진다
    assert [e for e in io.events if e.kind == "done"][0].data["subtype"] == "interrupted"


def test_trim_history_drops_old_results_then_old_requests():
    big = ToolOutput("x" * 60_000, [("image/png", "A")], False)
    h = []
    for i in range(6):
        c = ToolCall("t%d" % i, "get_state", {})
        h += [Message("user", text="요청%d" % i), Message("assistant", calls=[c]), Message("tool", results=[(c, big)])]
    assert estimate_tokens(h) > 90_000
    n = trim_history(h, 40_000)
    assert n > 0 and estimate_tokens(h) <= 40_000 or h[0].role == "user"
    # 최근 두 도구 결과 묶음은 줄이지 않는다(요청이 빠진 경우에도 마지막 것은 남음)
    assert h[-1].role == "tool" and h[-1].results[0][1].text == big.text
    # 짝: 도구 결과 앞에는 항상 같은 번호의 assistant 호출이 있다
    for i, m in enumerate(h):
        if m.role == "tool":
            assert [c.id for c, _ in m.results] == [c.id for c in h[i - 1].calls]
    assert h[0].role == "user"


# ------------------------------------------------------------------ 회사 목록
def test_providers_registry_and_runner_factory(monkeypatch):
    assert providers.get("nope").id == "claude_cli"
    assert providers.default_model("gemini_api").startswith("gemini")
    ex, _io, _ = make()
    r = providers.make_runner("claude_api", ex, "claude-haiku-5-5", "high")
    assert isinstance(r, AgentLoop) and r.backend.model == "claude-haiku-5-5"
    r = providers.make_runner("gemini_api", ex, "gemini-x", "high")
    assert isinstance(r.backend, GeminiBackend) and r.backend.model == "gemini-x"
    monkeypatch.setattr("easywinwork.common.secrets.get_key", lambda c: "k" if c == "gemini" else None)
    assert providers.auth_status("gemini_api")["logged_in"] is True
    assert providers.auth_status("claude_api")["logged_in"] is False

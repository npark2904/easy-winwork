"""ModelBackend: Gemini API(generateContent). `AgentLoop`가 부른다. 키는 keyring → GEMINI_API_KEY(GOOGLE_API_KEY) 순.

- 표준 라이브러리 HTTP로 부른다(새 패키지 설치 없이).
- 도구 정의는 Gemini가 받는 JSON Schema 일부로 바꾼다(`convert_schema`): 여러 타입·아무 값은 글자로, 값이 글자가 아닌 enum은 뺀다.
  글자로 바뀐 칸은 AI가 "3"처럼 글자로 보내므로 워커 도구가 숫자 글자를 받아야 한다(값 칸은 원래 글자다).
- 모델의 답(parts)은 서명(thoughtSignature)까지 통째로 state에 두었다가 다음 호출에 그대로 돌려보낸다(어기면 400).
- 도구 결과의 그림은 functionResponse 뒤에 사용자 그림 파트로 붙인다.
- Google이 '무료 등급'의 입력을 제품 개선에 쓸 수 있으므로, 업무 화면을 보내기 전에 약관·사내 규정을 확인해야 한다(PLAN R5).
"""
from __future__ import annotations

import json
from typing import Any

from ...common.secrets import get_key
from ..loop import Message, StepResult, ToolCall
from ..types import ToolSpec, Usage
from .http import ApiError, post_json

BASE = "https://generativelanguage.googleapis.com/v1beta/models/"
DEFAULT_MODEL = "gemini-3-flash-preview"
MAX_OUTPUT = 16000


def convert_schema(s: Any, top: bool = False) -> dict | None:
    """우리 도구의 JSON Schema → Gemini가 받는 부분집합. 빈 객체는 None(호출하는 쪽이 parameters를 생략)."""
    if not isinstance(s, dict):
        return {"type": "string"}
    t = s.get("type")
    nullable = False
    note = ""
    if isinstance(t, list):
        names = [x for x in t if x != "null"]
        nullable = "null" in t
        if len(names) == 1:
            t = names[0]
        else:
            t, note = "string", "(숫자도 글자로 적는다)"
    if t is None:
        t, note = "string", "(어떤 값이든 글자로 적는다. 숫자·목록은 JSON 글자)"
    out: dict[str, Any] = {}
    desc = (s.get("description") or "") + note
    if t == "object":
        props = {k: convert_schema(v) for k, v in (s.get("properties") or {}).items()}
        if not props:
            return None if top else {"type": "string", "description": (desc + " (JSON 객체를 글자로)").strip()}
        out = {"type": "object", "properties": props}
        req = [r for r in s.get("required") or [] if r in props]
        if req:
            out["required"] = req
    elif t == "array":
        out = {"type": "array", "items": convert_schema(s.get("items") or {"type": "string"})}
    else:
        out = {"type": t}
        if "enum" in s and t == "string" and all(isinstance(e, str) for e in s["enum"]):
            out["enum"] = list(s["enum"])
    if desc:
        out["description"] = desc
    if nullable:
        out["nullable"] = True
    return out


class GeminiBackend:
    def __init__(self, model: str = DEFAULT_MODEL, base: str = BASE, key: str | None = None):
        self.model, self.base, self._key = model, base, key

    def check(self) -> None:
        if not (self._key or get_key("gemini")):
            raise ApiError("Gemini API 키가 없습니다. 설정 → AI 연결에서 키를 저장하세요.")

    def step(self, system: str, history: list[Message], tools: list[ToolSpec]) -> StepResult:
        key = self._key or get_key("gemini")
        if not key:
            raise ApiError("Gemini API 키가 없습니다. 설정 → AI 연결에서 키를 저장하세요.")
        decls = []
        for t in tools:
            d: dict[str, Any] = {"name": t.name, "description": t.description}
            p = convert_schema(t.input_schema, top=True)
            if p:
                d["parameters"] = p
            decls.append(d)
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": to_contents(history),
            "tools": [{"functionDeclarations": decls}],
            "toolConfig": {"functionCallingConfig": {"mode": "AUTO"}},
            "generationConfig": {"maxOutputTokens": MAX_OUTPUT},
        }
        d = post_json("%s%s:generateContent" % (self.base, self.model), {"x-goog-api-key": key}, body)
        return parse_response(d)


def _inline(mime: str, b64: str) -> dict:
    return {"inlineData": {"mimeType": mime, "data": b64}}


def to_contents(history: list[Message]) -> list[dict]:
    out: list[dict] = []

    def add(role: str, parts: list[dict]) -> None:
        if out and out[-1]["role"] == role:
            out[-1]["parts"].extend(parts)
        else:
            out.append({"role": role, "parts": list(parts)})

    for m in history:
        if m.role == "user":
            add("user", [{"text": m.text}] + [_inline(a, b) for a, b in m.images])
        elif m.role == "assistant":
            if m.state:
                add("model", list(m.state))  # 서명 포함 원본 그대로
            else:
                parts = ([{"text": m.text}] if m.text.strip() else [])
                parts += [{"functionCall": {"name": c.name, "args": c.args}} for c in m.calls]
                add("model", parts or [{"text": "(내용 없음)"}])
        else:
            parts, pics = [], []
            for c, o in m.results:
                fr: dict[str, Any] = {"name": c.name, "response": {"result": _result_value(o.text)}}
                if c.wire_id:
                    fr["id"] = c.wire_id
                parts.append({"functionResponse": fr})
                pics += [_inline(a, b) for a, b in o.images]
            add("user", parts + pics)
    return out


def _result_value(text: str) -> Any:
    try:
        v = json.loads(text)
    except ValueError:
        return text
    return v


def parse_response(d: dict) -> StepResult:
    u = d.get("usageMetadata") or {}
    cached = int(u.get("cachedContentTokenCount") or 0)
    usage = Usage(max(0, int(u.get("promptTokenCount") or 0) - cached), cached, 0,
                  int(u.get("candidatesTokenCount") or 0) + int(u.get("thoughtsTokenCount") or 0))
    pf = d.get("promptFeedback") or {}
    cands = d.get("candidates") or []
    if not cands:
        why = pf.get("blockReason") or "응답 없음"
        return StepResult("", [], usage, stop="blocked", note="Gemini가 이 요청을 처리하지 않았습니다(%s)." % why)
    c = cands[0]
    parts = (c.get("content") or {}).get("parts") or []
    text = "".join(p.get("text", "") for p in parts if "text" in p and not p.get("thought"))
    calls = []
    for p in parts:
        fc = p.get("functionCall")
        if fc:
            wid = str(fc.get("id") or "")
            calls.append(ToolCall(wid, fc["name"], fc.get("args") or {}, wid))
    fr = c.get("finishReason") or "STOP"
    stop, note = ("tool_use" if calls else "end"), ""
    if not calls and fr == "MAX_TOKENS":
        stop, note = "max_tokens", "AI의 답이 길이 제한에서 잘렸습니다. 요청을 나눠서 다시 해 보세요."
    elif not calls and fr not in ("STOP", "FINISH_REASON_UNSPECIFIED"):
        stop, note = "blocked", "Gemini가 답을 멈췄습니다(%s)." % fr
    return StepResult(text, calls, usage, state=parts, stop=stop, note=note)

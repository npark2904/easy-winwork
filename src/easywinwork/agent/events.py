"""코어와 UI가 주고받는 이벤트·명령의 종류와 만드는 함수. 명세: doc/specs/chat-ui.md 4장.

모든 값은 JSON으로 바꿀 수 있어야 한다(나중에 UI를 다른 프로세스로 분리해도 형식이 그대로이도록).
이벤트는 기존 `Event(kind, data)`를 그대로 쓴다.
"""
from __future__ import annotations

import json
import uuid
from typing import Any

from .types import Event

# ---- 코어 -> UI 이벤트 종류
TURN_START = "turn_start"  # 사용자 말이 접수됨
TEXT = "text"  # 기존: 완성된 AI 글 한 덩어리
TEXT_DELTA = "text_delta"  # AI 글이 늘어남
TEXT_END = "text_end"  # 그 말풍선 끝
TOOL_START = "tool_start"
TOOL_END = "tool_end"
ASK = "ask"  # 질문 카드
APPROVE = "approve"  # 승인 카드
PICK = "pick"  # 지정 카드
WINDOW_ASK = "window_ask"  # 창 고르기 카드(request_window)
IMAGE = "image"  # 이미지 카드
NOTICE = "notice"
USAGE = "usage"
USAGE_LIVE = "usage_live"  # 요청 도중 지금까지 쓴 양(AI 응답 단위 누적: input/output/calls). 기록은 요청 끝의 USAGE로만 한다
AI_WAIT = "ai_wait"  # AI 쪽 소식이 오래 없음: seconds(기다린 초, 0이면 다시 응답함). agent/liveness.py
AI_STALL = "ai_stall"  # 무응답으로 다시 연결함: provider, clues(CLI 자체 기록의 경고·오류 줄, 계정 줄은 뺀 것)
QUOTA = "quota"  # 구독 한도 알림(Claude CLI가 상태가 바뀔 때 준다)
DONE = "done"
PROGRESS = "progress"  # 일괄 처리 진행: done/total/label (총 개수를 알 때만 막대 길이가 정해진다)
ERROR = "error"
CARD_STATE = "card_state"  # 카드가 닫힘: answered | cancelled | expired
SIDE_START = "side_start"  # 곁일 에이전트가 시작됨(G16): name(프로필), label(보일 이름), goal(맡긴 일 한 줄)
SIDE_END = "side_end"  # 곁일이 끝남: name, label, ok, result(돌려준 글의 '결과' 한 줄 또는 '중지됨')

CARD_KINDS = (ASK, APPROVE, PICK, WINDOW_ASK)

# ---- UI -> 코어 명령 (UI가 GuiIO / 컨트롤러의 같은 이름 메서드를 부른다)
COMMANDS = ("send", "answer", "decide", "pick_result", "stop", "select_target", "new_chat")


def new_id(prefix: str) -> str:
    return "%s%s" % (prefix, uuid.uuid4().hex[:8])


def make(kind: str, /, **data: Any) -> Event:
    """이벤트를 만든다. JSON으로 바꿀 수 없는 값이 있으면 바로 알려 준다."""
    json.dumps(data, ensure_ascii=False)  # TypeError 발생 시 호출한 곳의 실수
    return Event(kind, data)


def card_state(card_id: str, state: str, summary: str = "") -> Event:
    return make(CARD_STATE, card_id=card_id, state=state, summary=summary)

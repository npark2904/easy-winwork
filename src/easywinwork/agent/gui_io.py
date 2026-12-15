"""GUI용 UserIO: 카드(질문·승인·지정)를 UI에 띄우고 사용자의 답을 기다린다. 명세: doc/specs/chat-ui.md 4장.

Qt를 import하지 않는다(순수 파이썬). UI는 `sink`로 이벤트를 받고, 사용자가 답하면
`answer`/`decide`/`pick_result`를 부른다. 도구 실행 스레드는 카드가 닫힐 때까지 기다린다.
"""
from __future__ import annotations

import dataclasses
import threading
import time
from typing import Any, Callable

from . import events as E
from .types import Event, PickRequest, PickResponse, PICK_STATUS, Rejection

CANCELLED_TEXT = "(사용자가 답하지 않고 중지했습니다)"
APPROVE_TTL = 600  # 승인 카드 유효 시간(초). 도구 실행층의 사전 승인 유효 시간과 같다.


class _Card:
    def __init__(self, card_id: str, kind: str):
        self.id = card_id
        self.kind = kind
        self.done = threading.Event()
        self.state = "active"  # active | answered | cancelled | expired
        self.result: Any = None
        self.summary = ""
        self.tag = ""


class CardBroker:
    """열린 카드를 관리한다. 같은 카드에 두 번 답해도 첫 답만 인정한다."""

    def __init__(self, sink: Callable[[Event], None]):
        self._sink = sink
        self._lock = threading.Lock()
        self._cards: dict[str, _Card] = {}

    def open(self, kind: str, payload: dict[str, Any], ttl: float | None = None, tag: str = ""):
        """카드를 띄우고 닫힐 때까지 기다린다. (state, result)를 돌려준다. tag는 그 카드만 골라 닫을 때 쓰는 표시다."""
        card = _Card(E.new_id("c"), kind)
        card.tag = tag
        data = dict(payload, card_id=card.id)
        if ttl is not None:
            data["expires_at"] = time.time() + ttl
        with self._lock:
            self._cards[card.id] = card
        self._sink(E.make(kind, **data))
        if not card.done.wait(ttl):
            self._close(card.id, "expired", None, "시간이 지났습니다")
        return card.state, card.result

    def resolve(self, card_id: str, result: Any, summary: str = "") -> bool:
        """사용자의 답. 이미 닫힌 카드(두 번째 답, 만료, 취소)면 False."""
        return self._close(card_id, "answered", result, summary)

    def cancel_all(self, reason: str = "중지") -> int:
        with self._lock:
            ids = [c.id for c in self._cards.values() if c.state == "active"]
        return sum(1 for i in ids if self._close(i, "cancelled", None, reason))

    def cancel_tagged(self, tag: str, reason: str) -> int:
        """표시(tag)가 붙은 열린 카드만 닫는다(예: AI가 다시 응답해 무응답 물음이 필요 없어짐)."""
        with self._lock:
            ids = [c.id for c in self._cards.values() if c.state == "active" and c.tag == tag]
        return sum(1 for i in ids if self._close(i, "cancelled", None, reason))

    def active_ids(self) -> list[str]:
        with self._lock:
            return [c.id for c in self._cards.values() if c.state == "active"]

    def _close(self, card_id: str, state: str, result: Any, summary: str) -> bool:
        with self._lock:
            card = self._cards.get(card_id)
            if card is None or card.state != "active":
                return False
            card.state, card.result, card.summary = state, result, summary
            card.done.set()
        self._sink(E.card_state(card_id, state, summary))
        return True


class GuiIO:
    """`UserIO` 구현(GUI용). `sink(event)`는 UI 스레드로 전달하는 일을 맡는다(예: Qt 신호)."""

    def __init__(self, sink: Callable[[Event], None], approve_ttl: float = APPROVE_TTL):
        self.sink = sink
        self.approve_ttl = approve_ttl
        self.broker = CardBroker(sink)
        self.save_chooser: Callable[[str], str | None] | None = None  # 저장 창을 띄워 경로를 돌려준다(GUI가 지정)

    # ---------------------------------------------------------------- UserIO
    def event(self, ev: Event) -> None:
        self.sink(ev)

    def ask(self, question: str, options: list[str]) -> str:
        state, res = self.broker.open(E.ASK, {"question": question, "options": list(options)})
        return res if state == "answered" else CANCELLED_TEXT

    def ask_tagged(self, question: str, options: list[str], tag: str) -> str:
        """표시가 붙은 질문 카드(무응답 물음). `cancel_tagged`로 그 카드만 닫을 수 있다."""
        state, res = self.broker.open(E.ASK, {"question": question, "options": list(options)}, tag=tag)
        return res if state == "answered" else CANCELLED_TEXT

    def cancel_tagged(self, tag: str, reason: str) -> int:
        return self.broker.cancel_tagged(tag, reason)

    def ask_window(self, payload: dict) -> str:
        """창 고르기 카드(request_window). 답: 후보 id / "up:<이름>" / "__none__" / "__refresh__". 닫히거나 중지되면 ""."""
        state, res = self.broker.open(E.WINDOW_ASK, dict(payload))
        return str(res) if state == "answered" else ""

    def window_answer(self, card_id: str, value: str, label: str = "") -> bool:
        summary = {"__none__": "목록에 없음", "__refresh__": "목록 새로 고침"}.get(value) or ("고른 창: " + label if label else "창을 고름")
        return self.broker.resolve(card_id, str(value), summary)

    def approve(self, title: str, lines: list[str], reject: str = "action", changes: dict | None = None) -> tuple[bool, str]:
        """reject: 카드의 거절 선택지 종류. "action"(고쳐서 다시·건너뛰기·중단) / "plan"(고쳐서 다시·중단) / "rule"(안 함).
        changes: 코드 승인 카드의 '바뀌는 것'(F13, `agent/quick.py` 형식). 있으면 카드가 목록을 보이고 코드를 접는다."""
        payload = {"title": title, "lines": list(lines), "danger": True, "reject": reject}
        if changes:
            payload["changes"] = changes
        state, res = self.broker.open(E.APPROVE, payload, ttl=self.approve_ttl)
        if state == "answered":
            return res
        return False, "승인 시간이 지났습니다" if state == "expired" else "사용자가 중지했습니다"

    def pick(self, req: PickRequest) -> PickResponse:
        state, res = self.broker.open(E.PICK, dataclasses.asdict(req))
        if state == "answered":
            return res
        return PickResponse(status="cancelled")

    def save_file(self, src, suggested_name: str) -> str | None:
        """확인 카드 → (승인하면) 저장 창에서 위치 선택 → 복사. 취소·거절이면 None."""
        import shutil
        from pathlib import Path

        size = Path(src).stat().st_size
        kb = "%.1fMB" % (size / 1048576) if size >= 1048576 else "%dKB" % max(1, round(size / 1024))
        state, res = self.broker.open(E.APPROVE, {"title": "AI가 만든 파일 '%s'을(를) 저장할까요?" % suggested_name,
                                                  "lines": ["크기: %s" % kb, "승인하면 저장 위치를 고르는 창이 열립니다."],
                                                  "danger": False, "reject": "rule"}, ttl=self.approve_ttl)
        if state != "answered" or not res[0] or self.save_chooser is None:
            return None
        dest = self.save_chooser(suggested_name)
        if not dest:
            return None
        shutil.copyfile(src, dest)
        return str(dest)

    # ------------------------------------------------- UI가 부르는 명령
    def answer(self, card_id: str, text: str) -> bool:
        return self.broker.resolve(card_id, str(text), "답: " + str(text)[:80])

    def decide(self, card_id: str, approved: bool, feedback: str = "", choice: str = "") -> bool:
        if approved:
            return self.broker.resolve(card_id, (True, ""), "승인")
        why = str(feedback).strip()
        label = {"fix": "고쳐서 다시", "skip": "이 동작만 건너뜀", "stop": "작업 중단"}.get(choice, "")
        text = " — ".join(x for x in (label, why) if x)
        return self.broker.resolve(card_id, (False, Rejection(why, choice)), "거절: " + text if text else "거절")

    def pick_result(self, card_id: str, status: str, candidate_id: str | None = None,
                    point: tuple[int, int] | None = None, text: str = "", name: str = "",
                    remember: bool = False) -> bool:
        if status not in PICK_STATUS:
            raise ValueError("status는 %s 중 하나여야 합니다: %r" % (", ".join(PICK_STATUS), status))
        res = PickResponse(status, candidate_id, tuple(point) if point else None, text, name, remember)
        summary = {"picked": "지정: " + (name or candidate_id or str(point)), "none": "해당 없음",
                   "cancelled": "취소", "text": "설명: " + text[:60]}[status]
        return self.broker.resolve(card_id, res, summary)

    def stop(self) -> int:
        """중지·종료: 열린 카드를 모두 취소로 풀어 준다(도구 실행 스레드가 멈춰 있지 않게)."""
        return self.broker.cancel_all("중지")

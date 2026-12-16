"""대화 기록 저장소(SQLite + Windows DPAPI 암호화). 명세: doc/specs/chat-ui.md 4-4.

- 제목·내용은 항목마다 DPAPI(현재 Windows 사용자 계정에 묶임)로 암호화한다. 시각·종류만 평문.
- 스크린샷·첨부 내용·도구 인자/결과 원문은 저장하지 않는다(HistoryRecorder가 걸러냄).
- 보관 기간이 지난 대화는 `purge`로 지운다.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from . import events as E
from .types import Event

DEFAULT_PATH = Path(__file__).resolve().parents[3] / "data" / "history" / "history.db"
DEFAULT_RETENTION_DAYS = 30
_DESC = "EasyWinWork"


def _enc(b: bytes) -> bytes:
    import win32crypt

    return bytes(win32crypt.CryptProtectData(b, _DESC, None, None, None, 0))


def _dec(b: bytes) -> bytes:
    import win32crypt

    return bytes(win32crypt.CryptUnprotectData(b, None, None, None, 0)[1])


def _seal(obj: Any) -> bytes:
    return _enc(json.dumps(obj, ensure_ascii=False).encode("utf-8"))


def _open(b: bytes) -> Any:
    return json.loads(_dec(b).decode("utf-8"))


class HistoryStore:
    def __init__(self, path: Path | str = DEFAULT_PATH):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(str(self.path), check_same_thread=False)
        self._db.executescript(
            "CREATE TABLE IF NOT EXISTS conv(id TEXT PRIMARY KEY, created REAL, updated REAL, title BLOB);"
            "CREATE TABLE IF NOT EXISTS item(n INTEGER PRIMARY KEY AUTOINCREMENT, conv TEXT, ts REAL,"
            " kind TEXT, data BLOB);"
            "CREATE INDEX IF NOT EXISTS item_conv ON item(conv, n);")
        cols = [r[1] for r in self._db.execute("PRAGMA table_info(conv)")]
        if "pinned" not in cols:  # 예전 기록 파일에 '고정' 칸을 덧붙인다
            self._db.execute("ALTER TABLE conv ADD COLUMN pinned INTEGER DEFAULT 0")
            self._db.commit()
        if "cli" not in cols:  # AI(CLI) 쪽 대화 번호: 옛 대화를 열면 CLI의 이어받기(resume)로 잇는다(R2)
            self._db.execute("ALTER TABLE conv ADD COLUMN cli BLOB")
            self._db.commit()
        if "wins" not in cols:  # 이 대화가 쓰던 창(다시 찾을 수 있는 정보). 창 제목이 들어 있어 내용처럼 암호화한다(G8)
            self._db.execute("ALTER TABLE conv ADD COLUMN wins BLOB")
            self._db.commit()

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # ---------------------------------------------------------------- 쓰기
    def new_conversation(self, title: str = "") -> str:
        cid = E.new_id("h")
        now = time.time()
        with self._lock:
            self._db.execute("INSERT INTO conv(id, created, updated, title) VALUES(?,?,?,?)", (cid, now, now, _seal(title)))
            self._db.commit()
        return cid

    def set_title(self, cid: str, title: str) -> None:
        with self._lock:
            self._db.execute("UPDATE conv SET title=? WHERE id=?", (_seal(title), cid))
            self._db.commit()

    def set_pinned(self, cid: str, pinned: bool) -> None:
        with self._lock:
            self._db.execute("UPDATE conv SET pinned=? WHERE id=?", (1 if pinned else 0, cid))
            self._db.commit()

    def set_cli_session(self, cid: str, ref: dict | None) -> None:
        """이 대화를 이어받을 AI 쪽 대화 번호({"provider": 제공사, "id": CLI 대화 번호}). None이면 지운다."""
        with self._lock:
            self._db.execute("UPDATE conv SET cli=? WHERE id=?", (_seal(ref) if ref else None, cid))
            self._db.commit()

    def cli_session(self, cid: str) -> dict | None:
        with self._lock:
            row = self._db.execute("SELECT cli FROM conv WHERE id=?", (cid,)).fetchone()
        try:
            return _open(row[0]) if row and row[0] else None
        except Exception:  # noqa: BLE001 - 읽을 수 없으면 이어받기 대신 대화 글로 잇는다
            return None

    def cli_sessions(self) -> list[dict]:
        """저장된 모든 대화의 AI 쪽 대화 번호(지울 때·보관 기간 정리 때 CLI 기록도 함께 지우려고)."""
        with self._lock:
            rows = self._db.execute("SELECT cli FROM conv WHERE cli IS NOT NULL").fetchall()
        out = []
        for (b,) in rows:
            try:
                out.append(_open(b))
            except Exception:  # noqa: BLE001
                pass
        return out

    def set_windows(self, cid: str, specs: list[dict]) -> None:
        """이 대화가 쓰던 창 목록(agent/winmemo.py의 기록). 빈 목록도 '창 없음'으로 적는다(적은 적 없음과 구별)."""
        with self._lock:
            self._db.execute("UPDATE conv SET wins=? WHERE id=?", (_seal(list(specs)), cid))
            self._db.commit()

    def windows(self, cid: str) -> list[dict] | None:
        """이 대화가 쓰던 창 목록. 적은 적이 없으면(이 기능 전의 대화) None."""
        with self._lock:
            row = self._db.execute("SELECT wins FROM conv WHERE id=?", (cid,)).fetchone()
        try:
            got = _open(row[0]) if row and row[0] else None
        except Exception:  # noqa: BLE001 - 읽을 수 없으면 기록이 없는 것으로 본다
            return None
        return [s for s in got if isinstance(s, dict)] if isinstance(got, list) else None

    def append(self, cid: str, kind: str, data: dict) -> None:
        now = time.time()
        with self._lock:
            self._db.execute("INSERT INTO item(conv, ts, kind, data) VALUES(?,?,?,?)", (cid, now, kind, _seal(data)))
            self._db.execute("UPDATE conv SET updated=? WHERE id=?", (now, cid))
            self._db.commit()

    # ---------------------------------------------------------------- 읽기
    def conversations(self) -> list[dict]:
        with self._lock:
            rows = self._db.execute(
                "SELECT id, created, updated, title, COALESCE(pinned,0) FROM conv ORDER BY COALESCE(pinned,0) DESC, updated DESC"
            ).fetchall()
        return [{"id": i, "created": c, "updated": u, "title": _open(t), "pinned": bool(p)} for i, c, u, t, p in rows]

    def search(self, query: str) -> set[str]:
        """제목이나 (내 말·AI 답변) 글에 `query`가 들어 있는 대화 id들. 저장 내용이 암호화돼 있어 복호화해서 찾는다."""
        q = query.strip().casefold()
        if not q:
            return set()
        found: set[str] = set()
        with self._lock:
            convs = self._db.execute("SELECT id, title FROM conv").fetchall()
            for cid, t in convs:
                try:
                    if q in str(_open(t) or "").casefold():
                        found.add(cid)
                except Exception:  # noqa: BLE001 - 읽을 수 없는 항목은 건너뛴다
                    pass
            for cid, d in self._db.execute("SELECT conv, data FROM item WHERE kind IN ('user','ai')"):
                if cid in found:
                    continue
                try:
                    if q in str(_open(d).get("text", "")).casefold():
                        found.add(cid)
                except Exception:  # noqa: BLE001
                    pass
        return found

    def load(self, cid: str) -> list[dict]:
        with self._lock:
            rows = self._db.execute("SELECT ts, kind, data FROM item WHERE conv=? ORDER BY n", (cid,)).fetchall()
        return [{"ts": ts, "kind": k, "data": _open(d)} for ts, k, d in rows]

    # ---------------------------------------------------------------- 지우기
    def delete(self, cid: str) -> None:
        with self._lock:
            self._db.execute("DELETE FROM item WHERE conv=?", (cid,))
            self._db.execute("DELETE FROM conv WHERE id=?", (cid,))
            self._db.commit()

    def delete_all(self) -> None:
        with self._lock:
            self._db.execute("DELETE FROM item")
            self._db.execute("DELETE FROM conv")
            self._db.commit()
            self._db.execute("VACUUM")  # 지운 내용이 파일에 남지 않게

    def purge(self, days: float = DEFAULT_RETENTION_DAYS, now: float | None = None) -> int:
        """마지막 활동이 `days`일 이전인 대화를 지운다. 지운 대화 수를 돌려준다. 지운 대화 번호는 `purged`에 남긴다
        (대화별로 따로 둔 것 — 진행 장부 — 도 같이 지우게)."""
        limit = (now if now is not None else time.time()) - days * 86400
        with self._lock:
            ids = [r[0] for r in self._db.execute("SELECT id FROM conv WHERE updated < ?", (limit,))]
            self.purged = list(ids)
            for i in ids:
                self._db.execute("DELETE FROM item WHERE conv=?", (i,))
                self._db.execute("DELETE FROM conv WHERE id=?", (i,))
            self._db.commit()
            if ids:
                self._db.execute("VACUUM")
        return len(ids)


class HistoryRecorder:
    """UI로 가는 이벤트를 보면서 저장할 것만 골라 기록한다. `enabled=False`면 아무것도 안 쓴다(메모리 전용 모드)."""

    def __init__(self, store: HistoryStore | None, conv_id: str | None, enabled: bool = True):
        self.store = store if enabled else None
        self.conv_id = conv_id
        self._buf: dict[str, str] = {}  # msg_id -> 스트리밍 중인 글
        self._cards: dict[str, dict] = {}  # card_id -> 카드 요청 내용
        self._titled = False

    def __call__(self, ev: Event) -> None:
        if self.store is None or self.conv_id is None:
            return
        k, d = ev.kind, ev.data
        if k == E.TURN_START:
            names = [a.get("name", "") if isinstance(a, dict) else str(a) for a in d.get("attachments") or []]
            self._write("user", {"text": d.get("text", ""), "attachments": names})
            if not self._titled:
                self._titled = True
                self.store.set_title(self.conv_id, " ".join(str(d.get("text", "")).split())[:40])
        elif k == E.TEXT:
            self._write("ai", {"text": d.get("text", "")})
        elif k == E.TEXT_DELTA:
            self._buf[d["msg_id"]] = self._buf.get(d["msg_id"], "") + d.get("delta", "")
        elif k == E.TEXT_END:
            text = self._buf.pop(d["msg_id"], "")
            if text:
                self._write("ai", {"text": text})
        elif k == E.TOOL_END:
            self._write("tool", {"name": d.get("name", ""), "ok": bool(d.get("ok", True))})  # 인자·결과는 저장 안 함
        elif k == E.SIDE_START:  # 곁일 묶음(G16): 이름과 맡긴 일 한 줄만
            self._write("side", {"label": d.get("label", ""), "goal": str(d.get("goal", ""))[:120]})
        elif k == E.SIDE_END:
            self._write("side_end", {"result": str(d.get("result", ""))[:120], "ok": bool(d.get("ok", True)),
                                     **({"stopped": True} if d.get("stopped") else {})})
        elif k in E.CARD_KINDS:
            # 카드 질문 내용만 기억해 두었다가 닫힐 때 답과 함께 한 줄로 남긴다(지정 카드의 캡처는 버린다).
            keep = {x: d[x] for x in ("question", "title", "lines", "reason") if x in d}
            self._cards[d["card_id"]] = dict(keep, card=k)
        elif k == E.CARD_STATE:
            req = self._cards.pop(d["card_id"], None)
            if req is not None:
                self._write("card", dict(req, state=d.get("state"), summary=d.get("summary", "")))
        elif k in (E.NOTICE, E.ERROR):
            self._write(k, {"text": d.get("text", "")})

    def _write(self, kind: str, data: dict) -> None:
        self.store.append(self.conv_id, kind, data)

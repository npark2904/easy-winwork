"""진행 장부(5차 G22): 여러 건을 넣는 작업에서 건마다 어디까지 했는지를 파일에 적는다.
장부 폴더는 실행층이 정한다: 저장된 대화면 `data/ledgers/<대화 번호>`(앱을 다시 켜도 남음), 아니면 대화 작업 폴더.

왜: 수십 건을 넣다가 중지하거나 AI의 기억이 정리되면 "몇 번째까지 넣었는가"가 AI의 기억에만 있었다. 다시 시작하면 같은 건을
두 번 등록할 수 있다. 그래서 상태는 파일에 두고, 이미 넣은 건은 **내용으로** 알아본다(파일 이름이나 순서가 바뀌어도 같은 건).

상태: waiting(기다림) → doing(넣는 중) → entered(넣음) → verified(확인됨). 그 밖에 failed(실패)·skipped(건너뜀).
- doing인 채로 남은 건은 **넣어졌는지 모르는 것**이다(중지·멈춤·응답 없음). 다시 넣기 전에 조회로 먼저 확인하라고 알린다.
- 장부에는 건을 알아볼 짧은 이름과 내용의 지문만 적고 값은 적지 않는다(값은 원래 파일에 있다).
Qt·Windows API를 쓰지 않는 순수 코드이며 두 AI 연결이 같이 쓰는 공통 층이다.
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

FILE = "ledgers.json"
MAX_ROWS = 2000
WAITING, DOING, ENTERED, VERIFIED, FAILED, SKIPPED = "waiting", "doing", "entered", "verified", "failed", "skipped"
STATES = (WAITING, DOING, ENTERED, VERIFIED, FAILED, SKIPPED)
KO = {WAITING: "기다림", DOING: "넣는 중(됐는지 모름)", ENTERED: "넣음", VERIFIED: "확인됨", FAILED: "실패", SKIPPED: "건너뜀"}
DONE = {ENTERED, VERIFIED, SKIPPED}


def _text(v) -> str:
    return re.sub(r"\s+", " ", "" if v is None else str(v)).strip()


def signature(row: dict) -> str:
    """한 건의 내용 지문. 빈 칸은 없는 칸과 같게 보고, 칸 순서와 공백 차이는 보지 않는다."""
    body = sorted((_text(k), _text(v)) for k, v in row.items() if _text(v))
    return hashlib.sha256(json.dumps(body, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def label_of(row: dict, keys: list[str]) -> str:
    """사람과 AI가 알아볼 짧은 이름. 열쇠 칸이 없으면 앞의 두 칸."""
    use = [k for k in keys if _text(row.get(k))] or [k for k in row if _text(row.get(k))][:2]
    s = " · ".join(_text(row.get(k)) for k in use[:3])
    return s[:60] + "…" if len(s) > 60 else s


@dataclass
class Entry:
    sig: str
    label: str
    state: str = WAITING
    note: str = ""
    at: float = 0.0
    key: str = ""  # 열쇠 칸의 지문(열쇠를 정했을 때만): 값이 바뀐 같은 건을 알아본다


@dataclass
class Ledger:
    name: str
    source: str = ""  # 행 목록 파일(작업 폴더 기준)
    keys: list[str] = field(default_factory=list)
    entries: list[Entry] = field(default_factory=list)  # 지금 행 목록과 같은 순서
    past: list[Entry] = field(default_factory=list)  # 지금 목록에는 없지만 이미 손댄 건(다시 나타나면 알아본다)
    at: float = 0.0

    def counts(self) -> dict[str, int]:
        out = {s: 0 for s in STATES}
        for e in self.entries:
            out[e.state] += 1
        return out

    @property
    def left(self) -> int:
        return sum(1 for e in self.entries if e.state in (WAITING, DOING))


def _match(rows: list[dict], keys: list[str], old: list[Entry]) -> tuple[list[Entry], list[Entry]]:
    """새 행 목록의 건마다 옛 기록을 찾아 잇는다. 같은 내용이 여럿이면 하나씩 짝짓는다. (이은 목록, 짝이 없는 옛 기록)"""
    pool: dict[str, list[Entry]] = {}
    for e in old:
        pool.setdefault(e.sig, []).append(e)
    out: list[Entry | None] = []
    fresh = []
    for r in rows:
        sig = signature(r)
        key = signature({k: r.get(k) for k in keys}) if keys and any(_text(r.get(k)) for k in keys) else ""
        hit = pool.get(sig)
        out.append(hit.pop(0) if hit else None)
        fresh.append(Entry(sig, label_of(r, keys), key=key))
    rest = [e for es in pool.values() for e in es]
    for i, e in enumerate(out):
        if e is not None:
            e.label, e.key = fresh[i].label, fresh[i].key or e.key
            continue
        e = out[i] = fresh[i]
        if e.key:  # 열쇠는 같은데 값이 다르다: 이미 넣은 것을 고친 건일 수 있다
            same = next((x for x in rest if x.key == e.key and x.state in (DOING, ENTERED, VERIFIED)), None)
            if same is not None:
                e.note = "같은 건을 다른 값으로 이미 넣었습니다. 새로 넣을지 고칠지 먼저 확인하세요"
    return out, rest  # type: ignore[return-value]


class LedgerBook:
    """한 대화의 장부들. 바뀔 때마다 파일에 바로 쓴다(도중에 꺼져도 남게)."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.path = self.root / FILE
        self.books: dict[str, Ledger] = {}
        self._lock = threading.RLock()
        self._load()

    def _load(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            for d in raw.get("ledgers", []):
                led = Ledger(str(d["name"]), str(d.get("source", "")), [str(k) for k in d.get("keys", [])],
                             [Entry(**e) for e in d.get("entries", [])], [Entry(**e) for e in d.get("past", [])], float(d.get("at", 0)))
                if all(e.state in STATES for e in led.entries + led.past):
                    self.books[led.name] = led
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            pass  # 없거나 깨졌으면 빈 장부로 시작한다

    def _save(self) -> None:
        try:
            self.root.mkdir(parents=True, exist_ok=True)  # 대화별 장부 폴더는 처음 쓸 때 만든다
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"ledgers": [asdict(x) for x in self.books.values()]}, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.path)
        except OSError:
            pass  # 쓰지 못해도 이번 실행 동안은 기억한다

    # ------------------------------------------------------------ 만들기·잇기
    def peek(self, name: str, rows: list[dict], keys: list[str] | None = None) -> list[Entry]:
        """행마다 지금 장부에 적힌 상태(장부는 바꾸지 않는다). 승인받기 전에 '이미 넣은 건'을 보이는 데 쓴다."""
        with self._lock:
            led = self.books.get(name)
            old = [Entry(**asdict(e)) for e in (led.entries + led.past)] if led else []
            return _match(rows, list(keys or (led.keys if led else [])), old)[0]

    def open(self, name: str, rows: list[dict], keys: list[str] | None = None, source: str = "") -> Ledger:
        """장부를 만들거나, 같은 이름의 장부가 있으면 **이어 쓴다**(이미 넣은 건의 상태를 지키고 새 건만 더한다)."""
        with self._lock:
            led = self.books.get(name)
            if led is None:
                led = self.books[name] = Ledger(name)
            if keys is not None:
                led.keys = [str(k) for k in keys]
            led.entries, rest = _match(rows, led.keys, led.entries + led.past)
            led.past = [e for e in rest if e.state != WAITING][-MAX_ROWS:]
            led.source, led.at = source or led.source, time.time()
            self._save()
            return led

    def get(self, name: str = "") -> Ledger | None:
        """이름으로. 비우면 가장 최근에 쓴 장부."""
        with self._lock:
            if name:
                return self.books.get(name)
            return max(self.books.values(), key=lambda x: x.at, default=None)

    # ------------------------------------------------------------ 적기
    def mark(self, led: Ledger, row: int, state: str, note: str = "") -> Entry:
        with self._lock:
            e = led.entries[row]
            e.state, e.note, e.at = state, _text(note)[:200], time.time()
            led.at = e.at
            self._save()
            return e

    def next_rows(self, led: Ledger, n: int = 1, retry: bool = False) -> list[int]:
        """다음에 할 건. 됐는지 모르는 건을 먼저, 그다음 기다리는 건. 실패한 건은 retry일 때만."""
        with self._lock:
            order = [DOING, WAITING] + ([FAILED] if retry else [])
            return [i for s in order for i, e in enumerate(led.entries) if e.state == s][:max(1, n)]

    # ------------------------------------------------------------ 알리기
    def status(self, led: Ledger) -> dict:
        with self._lock:
            c = led.counts()
            out: dict = {"name": led.name, "total": len(led.entries), "counts": {k: v for k, v in c.items() if v}}
            for s, key in ((DOING, "unsure"), (FAILED, "failed")):
                rows = [{"row": i, "item": e.label, **({"note": e.note} if e.note else {})} for i, e in enumerate(led.entries) if e.state == s]
                if rows:
                    out[key] = rows[:20]
            return out

    def brief(self) -> str:
        """남은 일이 있는 장부를 요청 앞에 알리는 글. 건 이름은 화면·첨부에서 온 글자라 싣지 않고 수만 적는다."""
        with self._lock:
            rows = []
            for led in sorted(self.books.values(), key=lambda x: x.at):
                c = led.counts()
                if c[WAITING] or c[DOING] or c[FAILED]:
                    rows.append("- «%s»: 모두 %d건 — %s" % (_text(led.name)[:60], len(led.entries),
                                                          ", ".join("%s %d" % (KO[s], c[s]) for s in STATES if c[s])))
            if not rows:
                return ""
            return "\n".join(["[하던 일의 장부 — 사용자가 이어서 하라고 하면 work_ledger(next)로 다음 건부터 하세요. 이미 넣은 건은 다시 넣지 않고, "
                              "'됐는지 모름'은 먼저 조회해 확인합니다. 새 요청이 다른 일이면 이 장부를 건드리지 마세요]"] + rows[-5:])

    def clear(self) -> None:
        with self._lock:
            self.books = {}
            try:
                self.path.unlink()
            except OSError:
                pass

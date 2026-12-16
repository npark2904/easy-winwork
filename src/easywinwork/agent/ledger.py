"""진행 장부(5차 G22): 여러 건을 넣는 작업에서 건마다 어디까지 했는지를 파일에 적는다.
장부 폴더는 실행층이 정한다: 저장된 대화면 `data/ledgers/<대화 번호>`(앱을 다시 켜도 남고, 대화 기록과 함께 지워짐), 아니면 대화 작업 폴더.

왜: 수십 건을 넣다가 중지하거나 AI의 기억이 정리되면 "몇 번째까지 넣었는가"가 AI의 기억에만 있었다. 다시 시작하면 같은 건을
두 번 등록할 수 있다. 그래서 상태는 파일에 두고, 이미 넣은 건은 **내용으로** 알아본다(파일 이름이나 순서가 바뀌어도 같은 건).

상태: waiting(기다림) → doing(넣는 중) → entered(넣음) → verified(확인됨). 그 밖에 failed(실패)·skipped(건너뜀).
- 원칙: 장부는 "묻지 않고 넘어가는 등록"을 줄이기만 한다. **확실하지 않은 것을 '안 넣음'이나 '넣음'으로 적지 않는다.**
  doing인 채로 남은 건은 넣어졌는지 모르는 것이다(중지·멈춤·응답 없음·누른 뒤 창이 뜸). 다시 넣기 전에 조회로 먼저 확인하라고 알린다.
- 넣은 건(entered·verified)은 AI가 기다림·실패·건너뜀으로 되돌릴 수 없다(`can_mark`). 같은 값을 다시 넣는 일은 장부를 지운다(사용자에게 물음).
- 같은 이름으로 다시 열면 순서를 갈아엎지 않고 지문으로 합친다: 있던 건은 자리와 상태를 그대로 두고, 새 건은 뒤에 더한다.
  건마다 지금 행 목록 파일의 순번(src, 목록에 없으면 -1)을 따로 적어 둔다.
- 장부에는 건을 알아볼 짧은 이름과 내용의 지문만 적고 값은 적지 않는다(값은 원래 파일에 있다).
- **같은 창이면 같은 결과**: 누른 뒤 창이 떠서 '모름'으로 둔 건을 AI가 조회한 뒤 넣음(또는 실패)으로 적으면, 그 창의 표식(제목+글,
  숫자는 #)을 그 장부의 '정상 완료 창'(또는 '실패 창')으로 기억한다. 그 뒤 같은 표식의 창이 뜨면 묻지 않고 넣음(실패)으로 적는다.
  표식은 같은지만 비교하고(창의 글을 해석하지 않음) 승인 여부에는 쓰지 않는다. 파일에는 표식의 지문만 적는다.
- 파일이 있는데 읽지 못하면(잠김·깨짐) 빈 장부로 시작하지 않는다: 오류(error)를 두고 쓰지 않는다. 깨진 파일은 옆에 이름을 바꿔 남긴다.
Qt·Windows API를 쓰지 않는 순수 코드이며 두 AI 연결이 같이 쓰는 공통 층이다.
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from dataclasses import asdict, dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path

FILE = "ledgers.json"
MAX_ROWS = 2000
WAITING, DOING, ENTERED, VERIFIED, FAILED, SKIPPED = "waiting", "doing", "entered", "verified", "failed", "skipped"
STATES = (WAITING, DOING, ENTERED, VERIFIED, FAILED, SKIPPED)
KO = {WAITING: "기다림", DOING: "넣는 중(됐는지 모름)", ENTERED: "넣음", VERIFIED: "확인됨", FAILED: "실패", SKIPPED: "건너뜀"}
PUT = {ENTERED, VERIFIED}  # 넣은 건
DONE = PUT | {SKIPPED}  # 다시 할 일이 아닌 건(건너뜀은 '넣음'과 따로 센다)
MAX_WINDOWS = 5  # 장부마다 기억하는 완료 창·실패 창 표식 수
LOAD_TRIES = 3  # 잠긴 파일(백신 검사 등)은 짧게 두어 번 다시 읽는다
_NUM = re.compile(r"[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?")


class LedgerUnreadable(RuntimeError):
    """장부 파일이 있는데 읽지 못했다. 덮어쓰지 않으려고 장부 기능을 멈춘다."""


def _text(v) -> str:
    return re.sub(r"\s+", " ", "" if v is None else str(v)).strip()


def _value(v) -> str:
    """지문에 쓰는 값: 공백을 정리하고 **숫자 표기만** 맞춘다(10 = 10.0 = "10", 1,000 = 1000).
    앞에 0이 붙은 번호(007)·날짜·칸 이름은 그대로 둔다(다른 건으로 보면 '새 건'이 되어 더 묻는 쪽이다)."""
    if isinstance(v, bool):
        return str(v)
    s = _text(v)
    if not _NUM.fullmatch(s):
        return s
    digits = s.lstrip("+-").split(".")[0].replace(",", "")
    if len(digits) > 1 and digits.startswith("0"):
        return s
    try:
        d = Decimal(s.replace(",", ""))
    except InvalidOperation:
        return s
    out = format(d.normalize(), "f")
    return "0" if out in ("-0", "+0") else out


def signature(row: dict) -> str:
    """한 건의 내용 지문. 빈 칸은 없는 칸과 같게 보고, 칸 순서·공백·숫자 표기 차이는 보지 않는다."""
    body = sorted((_text(k), _value(v)) for k, v in row.items() if _text(v))
    return hashlib.sha256(json.dumps(body, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def window_stamp(windows: list[dict]) -> tuple[str, str]:
    """누른 뒤 뜬 창들의 표식: 제목과 창의 글을 공백 정리하고 숫자를 #로 바꿔(접수번호처럼 건마다 다른 숫자를 같게 봄) 이은 것의 지문.
    (지문, 사람에게 보일 제목 40자). 창이 없으면 ("", "")."""
    parts, titles = [], []
    for d in windows or []:
        if not isinstance(d, dict):
            continue
        title, text = _text(d.get("title")), _text(d.get("text"))
        parts.append(re.sub(r"\d+", "#", title + " / " + text))
        titles.append(title)
    if not parts:
        return "", ""
    return hashlib.sha256(" | ".join(parts).encode("utf-8")).hexdigest()[:16], ", ".join(titles)[:40]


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
    src: int = -1  # 지금 행 목록 파일에서의 순번(목록에 없으면 -1)
    stamp: str = ""  # 누른 뒤 뜬 창의 표식 지문(그 창 때문에 '모름'으로 둔 건)

    @property
    def active(self) -> bool:
        """지금 목록에 있는 건, 또는 목록에서 빠졌어도 됐는지 모르는 건."""
        return self.src >= 0 or self.state == DOING


@dataclass
class Ledger:
    name: str
    source: str = ""  # 행 목록 파일(작업 폴더 기준)
    keys: list[str] = field(default_factory=list)
    entries: list[Entry] = field(default_factory=list)  # 처음 연 순서. 다시 열어도 자리는 바뀌지 않고 새 건만 뒤에 붙는다
    at: float = 0.0
    ok_windows: list[str] = field(default_factory=list)  # 정상 완료 창의 표식 지문(최근 MAX_WINDOWS개)
    fail_windows: list[str] = field(default_factory=list)  # 실패 창의 표식 지문

    def counts(self) -> dict[str, int]:
        out = {s: 0 for s in STATES}
        for e in self.entries:
            if e.active:
                out[e.state] += 1
        return out

    @property
    def total(self) -> int:
        return sum(1 for e in self.entries if e.active)

    @property
    def left(self) -> int:
        return sum(1 for e in self.entries if e.active and e.state in (WAITING, DOING))


def _merge(rows: list[dict], keys: list[str], old: list[Entry]) -> tuple[list[Entry], list[Entry]]:
    """새 행 목록을 옛 기록에 지문으로 합친다. 같은 내용이 여럿이면 하나씩 짝짓는다.
    돌려주는 것: (합친 장부 — 옛 건은 자리 그대로, 새 건은 뒤에 / 행마다 그 건)."""
    pool: dict[str, list[Entry]] = {}
    for e in old:
        e.src = -1
        pool.setdefault(e.sig, []).append(e)
    per_row: list[Entry] = []
    new: list[Entry] = []
    for i, r in enumerate(rows):
        sig = signature(r)
        key = signature({k: r.get(k) for k in keys}) if keys and any(_text(r.get(k)) for k in keys) else ""
        hit = pool.get(sig)
        if hit:
            e = hit.pop(0)
            e.label, e.key, e.src = label_of(r, keys), key or e.key, i
        else:
            e = Entry(sig, label_of(r, keys), key=key, src=i)
            if key:  # 열쇠는 같은데 값이 다르다: 이미 넣은 것을 고친 건일 수 있다
                if any(x.key == key and x.state in (DOING, ENTERED, VERIFIED) for x in old):
                    e.note = "같은 건을 다른 값으로 이미 넣었습니다. 새로 넣을지 고칠지 먼저 확인하세요"
            new.append(e)
        per_row.append(e)
    merged = old + new
    if len(merged) > MAX_ROWS:  # 넘치면 지금 목록에 없고 아무 일도 없던 건부터 버린다
        drop = len(merged) - MAX_ROWS
        keep = []
        for e in merged:
            if drop and e.src < 0 and e.state == WAITING:
                drop -= 1
                continue
            keep.append(e)
        merged = keep[-MAX_ROWS:] if len(keep) > MAX_ROWS else keep
    return merged, per_row


class LedgerBook:
    """한 대화의 장부들. 바뀔 때마다 파일에 바로 쓴다(도중에 꺼져도 남게)."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.path = self.root / FILE
        self.books: dict[str, Ledger] = {}
        self.error = ""  # 읽지 못했으면 그 이유(이 동안은 장부를 쓰지 않는다)
        self.locked = False  # 읽지 못한 이유가 잠김이면 다음에 다시 읽어 본다
        self.save_error = ""  # 마지막 저장이 실패했으면 그 이유
        self._lock = threading.RLock()
        self._load()

    def _load(self) -> None:
        self.error, self.locked = "", False
        raw = None
        for i in range(LOAD_TRIES):
            try:
                raw = self.path.read_text(encoding="utf-8")
                break
            except FileNotFoundError:
                return  # 처음 쓰는 대화
            except OSError as e:
                if i == LOAD_TRIES - 1:
                    self.error, self.locked = "장부 파일을 읽지 못했습니다(%s)" % type(e).__name__, True
                    return
                time.sleep(0.15)
        try:
            data = json.loads(raw)
            books = {}
            for d in data.get("ledgers", []):
                ents = []
                for i, e in enumerate(d.get("entries", [])):
                    e = dict(e)
                    e.setdefault("src", i)  # 옛 형식: 장부 순서가 그때 목록 순서였다
                    ents.append(Entry(**e))
                for e in d.get("past", []):  # 옛 형식: 목록에서 빠진 건
                    ents.append(Entry(**{**e, "src": -1}))
                if not all(isinstance(e.sig, str) and e.state in STATES for e in ents):
                    raise ValueError("모르는 상태")
                led = Ledger(str(d["name"]), str(d.get("source", "")), [str(k) for k in d.get("keys", [])], ents, float(d.get("at", 0)),
                             [str(x) for x in d.get("ok_windows", [])][-MAX_WINDOWS:], [str(x) for x in d.get("fail_windows", [])][-MAX_WINDOWS:])
                books[led.name] = led
            self.books = books
        except (ValueError, TypeError, KeyError, AttributeError):
            keep = self.path.with_name("ledgers.broken-%s.json" % time.strftime("%Y%m%d-%H%M%S"))
            try:
                self.path.replace(keep)
                where = " 깨진 파일은 %s로 남겼습니다." % keep.name
            except OSError:
                where = ""
            self.error = "장부 파일이 깨져 읽지 못했습니다.%s" % where

    def reload_if_locked(self) -> None:
        """잠겨서 못 읽었던 장부를 다시 읽어 본다(실행층이 쓸 때마다 부름)."""
        with self._lock:
            if self.error and self.locked:
                self._load()

    def _check(self) -> None:
        if self.error:
            raise LedgerUnreadable(self.error)

    def _save(self) -> None:
        if self.error:  # 읽지 못한 파일을 빈 내용으로 덮어쓰지 않는다
            return
        try:
            self.root.mkdir(parents=True, exist_ok=True)  # 대화별 장부 폴더는 처음 쓸 때 만든다
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"ledgers": [asdict(x) for x in self.books.values()]}, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.path)
            self.save_error = ""
        except OSError as e:
            self.save_error = "장부 파일에 쓰지 못했습니다(%s). 이번 실행 동안은 기억하지만 앱을 다시 켜면 남지 않을 수 있습니다." % type(e).__name__

    # ------------------------------------------------------------ 만들기·잇기
    def peek(self, name: str, rows: list[dict], keys: list[str] | None = None) -> list[Entry]:
        """행마다 지금 장부에 적힌 상태(장부는 바꾸지 않는다). 승인받기 전에 '이미 넣은 건'을 보이는 데 쓴다."""
        with self._lock:
            self._check()
            led = self.books.get(name)
            old = [Entry(**asdict(e)) for e in led.entries] if led else []
            return _merge(rows, list(keys or (led.keys if led else [])), old)[1]

    def open(self, name: str, rows: list[dict], keys: list[str] | None = None, source: str = "") -> Ledger:
        """장부를 만들거나, 같은 이름의 장부가 있으면 **합친다**(있던 건의 자리·상태를 지키고 새 건만 뒤에 더한다)."""
        with self._lock:
            self._check()
            led = self.books.get(name)
            if led is None:
                led = self.books[name] = Ledger(name)
            if keys is not None:
                led.keys = [str(k) for k in keys]
            led.entries = _merge(rows, led.keys, led.entries)[0]
            led.source, led.at = source or led.source, time.time()
            self._save()
            return led

    def get(self, name: str = "") -> Ledger | None:
        """이름으로. 비우면 장부가 하나뿐일 때만 그것(여럿이면 None: 어느 장부인지 이름을 받아야 한다)."""
        with self._lock:
            self._check()
            if name:
                return self.books.get(name)
            return next(iter(self.books.values())) if len(self.books) == 1 else None

    def remove(self, name: str) -> bool:
        with self._lock:
            self._check()
            if self.books.pop(name, None) is None:
                return False
            self._save()
            return True

    # ------------------------------------------------------------ 적기
    @staticmethod
    def can_mark(e: Entry, state: str) -> str:
        """AI가 적을 수 있는가. 안 되면 이유. 넣은 건을 기다림·실패·건너뜀으로 되돌리면 중복 막기를 비켜 갈 수 있어 막는다."""
        if e.state in PUT and state in (WAITING, FAILED, SKIPPED):
            return ("이미 넣은 것으로 적힌 건(%s)은 %s(으)로 되돌릴 수 없습니다. 같은 값을 일부러 다시 넣어야 하면 "
                    "work_ledger(action='clear')로 장부를 지우세요(사용자에게 묻습니다)." % (KO[e.state], KO[state]))
        return ""

    def mark(self, led: Ledger, row: int, state: str, note: str = "", stamp: str = "", learn: bool = False) -> Entry:
        """건의 상태를 적는다. stamp: 그 건 때문에 뜬 창의 표식(모름으로 둘 때). learn(AI가 조회한 뒤 적음): 그 건에 표식이 있으면
        넣음·확인됨이면 '정상 완료 창', 실패면 '실패 창'으로 기억한다."""
        with self._lock:
            self._check()
            e = led.entries[row]
            if learn and e.stamp and state in (ENTERED, VERIFIED, FAILED):
                good, bad = (led.ok_windows, led.fail_windows) if state != FAILED else (led.fail_windows, led.ok_windows)
                if e.stamp in bad:
                    bad.remove(e.stamp)
                if e.stamp in good:
                    good.remove(e.stamp)
                good.append(e.stamp)
                del good[:-MAX_WINDOWS]
            e.state, e.note, e.at = state, _text(note)[:200], time.time()
            e.stamp = stamp if state == DOING else ""
            led.at = e.at
            self._save()
            return e

    @staticmethod
    def known_window(led: Ledger, stamp: str) -> str:
        """그 표식을 이 장부에서 본 적이 있으면 'ok'(정상 완료 창) 또는 'fail'(실패 창), 아니면 ""."""
        if not stamp:
            return ""
        return "ok" if stamp in led.ok_windows else "fail" if stamp in led.fail_windows else ""

    @staticmethod
    def find(led: Ledger, sig: str, prefer: int | None = None) -> int | None:
        """지문으로 건을 찾는다. prefer 자리가 그 지문이면 그것, 아니면 아직 넣지 않은 건 → 넣는 중인 건 → 나머지 순."""
        if prefer is not None and 0 <= prefer < len(led.entries) and led.entries[prefer].sig == sig:
            return prefer
        for group in ((WAITING, FAILED, SKIPPED), (DOING,), STATES):
            for i, e in enumerate(led.entries):
                if e.sig == sig and e.state in group:
                    return i
        return None

    def next_rows(self, led: Ledger, n: int = 1, retry: bool = False) -> list[int]:
        """다음에 할 건(장부 순번). 됐는지 모르는 건을 먼저, 그다음 기다리는 건(지금 목록 순서로). 실패한 건은 retry일 때만."""
        with self._lock:
            order = [DOING, WAITING] + ([FAILED] if retry else [])
            out = []
            for s in order:
                rows = [i for i, e in enumerate(led.entries) if e.state == s and e.active]
                out += sorted(rows, key=lambda i: (led.entries[i].src < 0, led.entries[i].src, i))
            return out[:max(1, n)]

    # ------------------------------------------------------------ 알리기
    def status(self, led: Ledger) -> dict:
        with self._lock:
            c = led.counts()
            out: dict = {"name": led.name, "total": led.total, "counts": {k: v for k, v in c.items() if v}}
            for s, key in ((DOING, "unsure"), (FAILED, "failed")):
                rows = [{"row": i, "item": e.label, **({"note": e.note} if e.note else {})}
                        for i, e in enumerate(led.entries) if e.state == s and e.active]
                if rows:
                    out[key] = rows[:20]
            if self.save_error:
                out["ledger_warning"] = self.save_error
            return out

    def brief(self) -> str:
        """남은 일이 있는 장부를 요청 앞에 알리는 글. 건 이름은 화면·첨부에서 온 글자라 싣지 않고 수만 적는다."""
        with self._lock:
            if self.error:
                return "[하던 일의 장부 — %s 이미 넣은 건을 알 수 없으니 넣기 전에 조회로 확인하세요]" % self.error
            rows = []
            for led in sorted(self.books.values(), key=lambda x: x.at):
                c = led.counts()
                if c[WAITING] or c[DOING] or c[FAILED]:
                    rows.append("- «%s»: 모두 %d건 — %s" % (_text(led.name)[:60], led.total,
                                                          ", ".join("%s %d" % (KO[s], c[s]) for s in STATES if c[s])))
            if not rows:
                return ""
            return "\n".join(["[하던 일의 장부 — 사용자가 이어서 하라고 하면 work_ledger(next, name)로 다음 건부터 하세요. 이미 넣은 건은 다시 넣지 않고, "
                              "'됐는지 모름'은 먼저 조회해 확인합니다. 새 요청이 다른 일이면 이 장부를 건드리지 마세요]"] + rows[-5:])

    def clear(self) -> None:
        with self._lock:
            self.books = {}
            self.error, self.locked = "", False
            try:
                self.path.unlink()
            except OSError:
                pass

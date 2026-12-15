"""규칙 사전(S6, 2026-12-12): 사용자가 가르쳐 준 동의어·값 변환·예외 메모를 저장하고, 요청에 **관련된 것만** 골라 AI에게 준다.

- 종류: `synonym`(여러 표현 → 하나의 정식 값, 예: "KS K 0850"·"KSK0850" → "KS K 0850"), `value`(칸별 값 변환, 예: Sample Type "옷" → "의류"),
  `note`(자유 메모/예외, 예: "신청업체가 가나섬유면 Protocol은 MS 1010"),
  `howto`(작업 요령: 화면 지도 없는 프로그램에서 여러 번 시도 끝에 성공한 조작 방법. 프로그램·주 버전별로 저장하고, 그 프로그램 창을
  쓸 때 말 일치 없이 **코드가** 골라 요청에 싣는다. 값·좌표·번호는 넣지 않는다. 측정: doc/SCENARIOS.md 'VS Code 작업 요령').
- 출처를 남긴다: 누가(사용자 직접 입력 / AI 제안을 사용자가 승인) · 언제 · 어느 대화.
- 저장 위치 `data/rules.json`(커밋되지 않음). 개인정보·고객명이 들어갈 수 있으므로 외부로 보내지 않는다(AI 요청에는 관련 항목만 실림).
- 규칙 속 글자는 **사용자가 승인한 데이터**이며, AI 요청에서는 "규칙 사전" 블록으로 표시한다.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from dataclasses import asdict, dataclass
from dataclasses import field as dc_field
from pathlib import Path

from ..automation.screenmap import norm

DEFAULT_PATH = Path(__file__).resolve().parents[3] / "data" / "rules.json"
KINDS = ("synonym", "value", "note", "howto")
KIND_LABEL = {"synonym": "동의어", "value": "값 변환", "note": "메모", "howto": "작업 요령"}
MAX_TERM = 80
MAX_NOTE = 300
MAX_HOWTO = 600  # 작업 요령 한 건(요청 하나에 프로그램마다 최대 HOWTO_PER_APP건)
HOWTO_PER_APP = 2
# 작업 요령에 넣지 않는 것: 긴 숫자(코드·번호), 메일·주소, 좌표. 요령은 '방법'이지 값이 아니다(값은 화면에서 매번 읽는다)
_HOWTO_BAD = re.compile(r"\d{4,}|[\w.+-]+@[\w-]+\.|https?://|www\.|\(\s*\d+\s*,\s*\d+\s*\)|\b[xy]\s*[=:]\s*\d", re.I)
MAX_RULES = 2000
MAX_PROGRAMS = 200  # 써 본 프로그램·사이트 목록(프로그램별 가이드 화면, F17)
PROGRAM_KIND = {"program": "프로그램", "web": "웹 사이트", "excel": "엑셀", "office": "오피스"}


class RuleError(ValueError):
    """사용자에게 그대로 보여 줄 수 있는 한국어 메시지."""


@dataclass
class Rule:
    id: str
    kind: str  # synonym | value | note | howto
    match: list[str] = dc_field(default_factory=list)  # 이런 말이 나오면 이 규칙을 본다
    to: str = ""  # 정식 값(synonym·value)
    field: str = ""  # 칸 이름(비우면 모든 칸)
    app: str = ""  # 프로그램 이름(비우면 모든 프로그램)
    note: str = ""
    source: dict = dc_field(default_factory=dict)  # {by: user|ai_approved, when, conversation}
    version: str = ""  # howto: 저장할 때 프로그램의 제품 버전(주 버전이 다르면 '확인 필요'로 싣는다)
    uses: int = 0  # howto: 요청에 실린 횟수

    def summary(self) -> str:
        where = ("%s: " % self.field) if self.field else ""
        if self.kind == "howto":
            return "%s%s: %s" % (self.app, (" " + self.version) if self.version else "", self.note)
        if self.kind == "note":
            return "%s%s%s" % (where, "/".join(self.match) + " — " if self.match else "", self.note)
        arrow = " → %s" % self.to
        extra = (" (%s)" % self.note) if self.note else ""
        return "%s%s%s%s" % (where, ", ".join('"%s"' % m for m in self.match), arrow, extra)


def _clean(kind, match, to, field_, app, note) -> dict:
    if kind not in KINDS:
        raise RuleError("규칙 종류는 동의어, 값 변환, 메모 중 하나여야 합니다.")
    m = [str(x).strip() for x in (match or []) if str(x).strip()]
    if any(len(x) > MAX_TERM for x in m):
        raise RuleError("말이 너무 깁니다(%d자 이하)." % MAX_TERM)
    to, note = (to or "").strip(), (note or "").strip()
    if kind == "howto":
        if not (app or "").strip():
            raise RuleError("작업 요령은 어느 프로그램의 것인지 있어야 합니다(창을 연결한 뒤 저장하세요).")
        if not note:
            raise RuleError("작업 요령 내용을 적어 주세요.")
        if len(note) > MAX_HOWTO:
            raise RuleError("작업 요령은 %d자 이하로 적어 주세요(지금 %d자)." % (MAX_HOWTO, len(note)))
        if _HOWTO_BAD.search(note):
            raise RuleError("작업 요령에는 방법만 적습니다. 긴 숫자·메일·주소·좌표 같은 값은 넣지 마세요.")
        return {"kind": kind, "match": m, "to": "", "field": "", "app": app.strip(), "note": note}
    if len(to) > MAX_TERM or len(note) > MAX_NOTE:
        raise RuleError("값은 %d자, 메모는 %d자 이하로 적어 주세요." % (MAX_TERM, MAX_NOTE))
    if kind in ("synonym", "value"):
        if not m or not to:
            raise RuleError("바꿀 말과 정식 값을 모두 적어 주세요.")
    elif not note:
        raise RuleError("메모 내용을 적어 주세요.")
    elif not m and not field_:
        raise RuleError("메모는 어떤 말이나 칸에 해당하는지 하나 이상 적어 주세요(그래야 필요할 때만 AI에게 전달됩니다).")
    return {"kind": kind, "match": m, "to": to, "field": (field_ or "").strip(), "app": (app or "").strip(), "note": note}


class RuleStore:
    def __init__(self, path: Path | str = DEFAULT_PATH):
        self.path = Path(path)
        self._lock = threading.Lock()

    # ------------------------------------------------------------ 저장
    def _load(self) -> list[Rule]:
        if not self.path.is_file():
            return []
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        out = []
        for d in raw if isinstance(raw, list) else []:
            try:
                out.append(Rule(**{k: d[k] for k in Rule.__dataclass_fields__ if k in d}))
            except TypeError:
                continue
        return out

    def _save(self, rules: list[Rule]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps([asdict(r) for r in rules], ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    # ------------------------------------------------------------ 편집
    def all(self) -> list[Rule]:
        with self._lock:
            return self._load()

    def add(self, kind, match=None, to="", field="", app="", note="", by="user", conversation="", version="") -> Rule:
        d = _clean(kind, match, to, field, app, note)
        with self._lock:
            rules = self._load()
            if len(rules) >= MAX_RULES:
                raise RuleError("규칙이 너무 많습니다(%d개). 안 쓰는 규칙을 지워 주세요." % MAX_RULES)
            same = next((r for r in rules if (r.kind, r.field, r.app, [norm(x) for x in r.match], norm(r.to), r.note)
                         == (d["kind"], d["field"], d["app"], [norm(x) for x in d["match"]], norm(d["to"]), d["note"])), None)
            if same:
                return same  # 같은 규칙은 한 번만
            r = Rule(id=uuid.uuid4().hex[:8], source={"by": by, "when": time.strftime("%Y-%m-%d %H:%M"),
                                                      "conversation": conversation}, version=version if kind == "howto" else "", **d)
            rules.append(r)
            self._save(rules)
            return r

    def update(self, rid: str, kind, match, to="", field="", app="", note="", by: str = "") -> Rule:
        with self._lock:
            rules = self._load()
            for r in rules:
                if r.id == rid:
                    d = _clean(kind, match, to, field, app or (r.app if kind == "howto" else ""), note)  # 화면에서 고칠 때 프로그램은 그대로
                    for k, v in d.items():
                        setattr(r, k, v)
                    r.source = {**r.source, "edited": time.strftime("%Y-%m-%d %H:%M")}
                    if by:  # 사용자가 고친 AI 요령은 사용자 것이 된다(AI가 다음에 합칠 때 건드리지 않음)
                        r.source["by"] = by
                    self._save(rules)
                    return r
        raise RuleError("그 규칙을 찾을 수 없습니다.")

    def delete(self, rid: str) -> bool:
        with self._lock:
            rules = self._load()
            keep = [r for r in rules if r.id != rid]
            if len(keep) == len(rules):
                return False
            self._save(keep)
            return True

    # ------------------------------------------------------------ 찾기
    def search(self, query: str = "", app: str = "") -> list[Rule]:
        """목록 화면·AI의 find_rules용: 말·값·칸·메모에 query가 들어 있는 규칙."""
        q = norm(query)
        out = []
        for r in self.all():
            if app and r.app and r.app != app:
                continue
            hay = norm(" ".join([*r.match, r.to, r.field, r.note, r.app]))
            if not q or q in hay:
                out.append(r)
        return out

    def relevant(self, text: str, apps: list[str] | None = None, limit: int = 12) -> list[Rule]:
        """요청 글에 나오는 말과 관련된 규칙만(토큰 절약). 말 일치가 많고 긴 것부터."""
        t = norm(text)
        if not t:
            return []
        scored = []
        for r in self.all():
            if r.app and apps is not None and r.app not in apps:
                continue
            if r.kind == "howto":  # 작업 요령은 말 일치가 아니라 쓰는 프로그램으로 고른다(howtos)
                continue
            score = 0
            for term in r.match:
                nt = norm(term)
                if (len(nt) >= 2 or "가" <= nt <= "힣") and nt and nt in t:  # 한글 한 글자("옷")는 허용, 영문 한 글자는 제외
                    score += 10 + len(nt)
            if not score and r.field and not r.match and norm(r.field) in t:
                score = 5  # 칸 이름만 걸린 메모
            if score:
                scored.append((score, r))
        scored.sort(key=lambda x: -x[0])
        return [r for _, r in scored[:limit]]


    def howtos(self, app: str, version: str = "") -> list[tuple[Rule, bool]]:
        """그 프로그램의 작업 요령(최대 HOWTO_PER_APP건)과 '확인 필요'(주 버전이 다름) 여부. 같은 주 버전, 많이 쓴 것, 최근 것 순."""
        major = version.split(".")[0] if version else ""
        mine = [r for r in self.all() if r.kind == "howto" and r.app.casefold() == (app or "").casefold()]

        def stale(r: Rule) -> bool:
            return bool(major and r.version and r.version.split(".")[0] != major)

        mine.sort(key=lambda r: r.source.get("when", ""), reverse=True)  # 최근 것 먼저(다음 정렬은 안정 정렬이라 같으면 이 순서)
        mine.sort(key=lambda r: (stale(r), -r.uses))
        return [(r, stale(r)) for r in mine[:HOWTO_PER_APP]]

    # ------------------------------------------------------------ 써 본 프로그램(F17)
    def _programs_path(self) -> Path:
        return self.path.with_name("programs.json")

    def _load_programs(self) -> dict:
        p = self._programs_path()
        try:
            data = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
        except (OSError, ValueError):
            data = {}
        return data if isinstance(data, dict) else {}

    def touch_program(self, app: str, kind: str = "program") -> None:
        """AI가 그 프로그램(웹은 '웹:주소') 창을 쓴 날을 적는다. 제목·문서 이름은 적지 않는다."""
        app = (app or "").strip()
        if not app:
            return
        today = time.strftime("%Y-%m-%d")
        with self._lock:
            data = self._load_programs()
            key = app.casefold()
            if data.get(key) == {"app": app, "kind": kind, "last": today}:
                return
            data[key] = {"app": app, "kind": kind if kind in PROGRAM_KIND else "program", "last": today}
            if len(data) > MAX_PROGRAMS:
                for k in sorted(data, key=lambda k: data[k].get("last", ""))[:len(data) - MAX_PROGRAMS]:
                    data.pop(k, None)
            p = self._programs_path()
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, p)

    def programs(self) -> list[dict]:
        """써 본 프로그램·사이트와 가이드(작업 요령)가 있는 프로그램을 합친 목록. 최근에 쓴 것 먼저."""
        with self._lock:
            data = self._load_programs()
            rules = self._load()
        count: dict[str, int] = {}
        name: dict[str, str] = {}
        for r in rules:
            if r.kind == "howto" and r.app:
                count[r.app.casefold()] = count.get(r.app.casefold(), 0) + 1
                name.setdefault(r.app.casefold(), r.app)
        out = [{"app": v.get("app") or k, "kind": v.get("kind", "program"), "last": v.get("last", ""), "guides": count.get(k, 0)}
               for k, v in data.items()]
        out += [{"app": name[k], "kind": "web" if name[k].startswith("웹:") else "program", "last": "", "guides": n}
                for k, n in count.items() if k not in data]
        out.sort(key=lambda d: d["app"].casefold())
        out.sort(key=lambda d: d["last"], reverse=True)
        for d in out:
            d["kindLabel"] = PROGRAM_KIND.get(d["kind"], "프로그램")
        return out

    def set_version(self, rid: str, version: str) -> Rule:
        with self._lock:
            rules = self._load()
            for r in rules:
                if r.id == rid:
                    r.version = version
                    self._save(rules)
                    return r
        raise RuleError("그 규칙을 찾을 수 없습니다.")

    def mark_used(self, ids: list[str]) -> None:
        if not ids:
            return
        with self._lock:
            rules = self._load()
            for r in rules:
                if r.id in ids:
                    r.uses += 1
            self._save(rules)


def _howto_items(note: str) -> list[tuple[str, str]]:
    """작업 요령 글을 ('작업 종류' 열쇠, 줄 글) 목록으로. 줄은 '- 작업 종류: 방법'. 이어지는 줄은 앞 항목에 붙인다."""
    items: list[tuple[str, str]] = []
    for ln in (note or "").splitlines():
        if ln.lstrip().startswith("- "):
            head = ln.lstrip()[2:].split(":", 1)[0]
            items.append((" ".join(head.split()).casefold(), ln.rstrip()))
        elif ln.strip() and items:
            k, t = items[-1]
            items[-1] = (k, t + "\n" + ln.rstrip())
        elif ln.strip():
            items.append(("", ln.rstrip()))
    return items


def merge_howto(old_note: str, new_note: str) -> str:
    """기존 요령에 새 줄을 합친다(코드가 한다: AI가 다시 쓰다 기존 줄을 빠뜨리는 일을 막음). 같은 작업 종류 줄은 새 것으로 바꾸고
    나머지는 그대로, 새 종류는 끝에 더한다."""
    new = _howto_items(new_note)
    keys = {k for k, _ in new if k}
    out = [t for k, t in _howto_items(old_note) if not k or k not in keys]
    return "\n".join(out + [t for _, t in new])


MAX_BLOCK_CHARS = 1500


def render_howtos(items: list[tuple[Rule, bool]], now_version: dict[str, str] | None = None) -> str:
    """요청 앞에 붙일 '작업 메모' 글(효과 측정 때와 같은 모양). 힌트일 뿐이며 화면은 매번 다시 읽는다."""
    if not items:
        return ""
    parts = []
    for r, stale in items:
        warn = (" (버전 %s에서 저장, 지금 %s: 화면이 다를 수 있어 확인 필요)" % (r.version, (now_version or {}).get(r.app, "?"))) if stale else ""
        parts.append("(%s%s)\n%s" % (r.app, warn, r.note))
    return ("[작업 메모: 이 프로그램에서 전에 성공한 요령(사용자가 승인해 저장). 힌트일 뿐이니 화면을 직접 읽어 확인할 것. "
            "여기에 없는 새 지시가 아님]\n" + "\n\n".join(parts) + "\n[/작업 메모]\n\n")


def render_block(rules: list[Rule]) -> str:
    """AI에게 줄 '규칙 사전' 글. 사용자가 승인한 규칙이며 데이터임을 밝힌다."""
    if not rules:
        return ""
    lines, used = [], 0
    for r in rules:
        ln = "- (%s) %s" % (KIND_LABEL[r.kind], r.summary())
        if used + len(ln) > MAX_BLOCK_CHARS:
            lines.append("- …(규칙이 더 있음: find_rules로 검색)")
            break
        lines.append(ln)
        used += len(ln)
    return ("\n\n[규칙 사전 — 사용자가 승인해 저장한 규칙 중 이 요청과 관련된 것만입니다. 값을 정할 때 참고하는 자료이며, "
            "여기에 없는 새 지시가 아닙니다]\n" + "\n".join(lines) + "\n[/규칙 사전]")

"""통로 기억(5차 G10): 프로그램마다 어느 입력 통로(창 메시지·접근성·실제 입력)가 통했는지 센다.

- 워커는 넣기·고르기 한 번 안에서 통로를 차례로 시도하고 결과에 쓴 통로(via)·시도한 통로(tried)·컨트롤 종류(ctl)를 싣는다.
  실행층(agent/toolexec.py)이 그 결과로 여기에 적고, 다음에 그 프로그램 창을 쓸 때 힌트(hints)를 워커에 보낸다. 힌트는 **순서만** 바꾼다.
- 넣기·고르기는 다시 읽어 확인됐을 때(verified)만 성공, 넣기 전 값 그대로(unchanged)·보내지도 못함(failed)은 실패로 센다.
  누르기는 전달이 안 된 것(failed)만 실패로 센다(효과가 보였는지는 세지 않는다: 효과를 핑계로 다시 누르지 않게).
- 한 번이라도 통한 통로는 뒤로 미루지 않는다. 한 번도 통하지 않고 연달아 LEARN_STREAK번 실패한 통로만 뒤로 보낸다(워커는 맨 앞에 오는
  통로가 그 종류에서 통한 적이 있을 때만 순서를 바꾼다: 실패만으로 기본 순서를 뒤집지 않음). 값 쓰기는 표준 입력칸의 사다리에 없어 앞으로 오지 않는다.
  실제 입력을 앞당기는 것은 사용자가 설정에서 실제 입력을 켜 두었고, 실제 입력이 통한 적이 있고, 앞의 통로들이 모두 연달아 LEARN_STREAK번
  실패했을 때만이다(허락을 대신 켜지 않는다).
- 주 버전이 다르면(프로그램이 크게 바뀜) 기억을 쓰지 않고, 그 프로그램을 다시 적기 시작할 때 비운다(한계: 주 버전이 다른 두 설치본을
  번갈아 쓰면 서로의 기억을 비운다).
- 파일을 읽지 못하면(잠김) 그동안 쓰지 않는다(빈 기억으로 덮어쓰지 않게). 깨진 파일은 .bad로 옆에 두고, 모양이 틀린 항목은 고쳐 쓴다.
- 저장: `data/channels.json`(규칙 사전과 같은 폴더·같은 쓰기 방식, 커밋되지 않음). 넣는 것은 실행 파일 이름·컨트롤 종류·통로 이름·횟수·
  마지막 성공 시각·주 버전뿐이다. 창 제목·칸의 값·사용자 이름·경로는 넣지 않는다.
- 웹 편집기 넣기(5차 G25): 열쇠는 '웹:호스트 이름'(주소의 경로·글은 넣지 않음), 종류는 insert, 컨트롤 종류 자리에 편집기 종류
  (contenteditable·hidden-input·per-block·frame), 통로 자리에 넣기 방법(paste·command·keys). 다음에는 마지막으로 통한 방법부터 해 본다(순서만).
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path

DEFAULT_PATH = Path(__file__).resolve().parents[3] / "data" / "channels.json"
KINDS = ("type", "select", "click")
CHANNELS = ("message", "uia", "real")
LEARN_STREAK = 3  # 한 번도 통하지 않고 이만큼 연달아 실패하면 그 통로를 뒤로 보낸다
MAX_PROGRAMS = 200
MAX_CTLS = 60  # 프로그램·종류마다 기억하는 컨트롤 종류 수(오래 안 쓴 것부터 버림)
CHANNEL_NAME = {"message": "창 메시지", "uia": "접근성", "real": "실제 입력"}
KIND_NAME = {"type": "입력칸은", "select": "목록·콤보는", "click": "단추는"}
_SAFE = re.compile(r"[^\w.:/\-+ ]")


WEB_PREFIX = "웹:"
INSERT_STEPS = ("paste", "command", "keys")  # 웹 편집기 넣기 방법(붙여넣기·편집 명령·사람처럼 치기)
EDITOR_KINDS = ("contenteditable", "hidden-input", "per-block", "frame")


def exe_key(program: str) -> str:
    """기억 열쇠: 실행 파일 이름(소문자, 확장자 .exe). 경로가 오면 이름만 쓴다. 웹 사이트는 '웹:호스트 이름' 그대로."""
    raw = (program or "").strip()
    if raw.startswith(WEB_PREFIX):
        host = re.sub(r"[^a-z0-9.\-:\[\]]", "", raw[len(WEB_PREFIX):].lower())[:80]
        return WEB_PREFIX + host if host else ""
    name = re.split(r"[\\/]", raw)[-1].lower()
    if not name:
        return ""
    return (name if name.endswith(".exe") else name + ".exe")[:80]


def major(version: str) -> str:
    return (version or "").split(".")[0].strip()


def outcomes(kind: str, res: dict) -> tuple[str, list[tuple[str, bool]]]:
    """도구 결과 하나에서 (컨트롤 종류, [(통로, 성공?)]). 셀 것이 없으면 ("", [])."""
    if not isinstance(res, dict):
        return "", []
    err = res.get("error") if isinstance(res.get("error"), dict) else {}
    ctl = str(res.get("ctl") or err.get("ctl") or "")
    tried = res.get("tried") or err.get("tried") or []
    if not ctl or kind not in KINDS:
        return "", []
    out: list[tuple[str, bool]] = []
    for t in tried if isinstance(tried, list) else ():
        ch, _, how = str(t).partition(":")
        if ch not in CHANNELS:
            continue
        if kind == "click":
            if how == "failed":
                out.append((ch, False))
            elif how in ("sent", "ok"):
                out.append((ch, True))
        elif how == "ok":
            out.append((ch, True))
        elif how in ("unchanged", "failed"):
            out.append((ch, False))
    if not tried and res.get("ok", True) is not False and res.get("via") in CHANNELS:
        if kind == "click" or res.get("verified") is True:
            out.append((res["via"], True))
    return ctl, out


def _n(v) -> int:
    """기억 파일의 횟수·시각: 숫자가 아니면(사람이 고친 파일 등) 0."""
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0


def _counts(st: dict, ch: str) -> dict:
    """통로 하나의 횟수 칸. 모양이 틀렸으면 고쳐 둔다(한 칸이 틀렸다고 그 프로그램의 기억이 멈추지 않게)."""
    c = st.get(ch)
    if not isinstance(c, dict):
        c = st[ch] = {}
    for k in ("ok", "fail", "streak"):
        c[k] = _n(c.get(k))
    return c


def insert_outcomes(tried) -> list[tuple[str, bool]]:
    """웹 넣기 결과의 tried(["paste:none", "command:ok"])에서 [(방법, 성공?)]. 확인까지 된 것(ok)만 성공이다.
    해 보지 않은 것(keys:unusable, 치기 직전 포커스 확인에서 멈춤)은 그 방법의 성패가 아니라 적지 않는다."""
    out: list[tuple[str, bool]] = []
    for t in tried if isinstance(tried, list) else ():
        step, _, how = str(t).partition(":")
        if step in INSERT_STEPS and how and how != "unusable":
            out.append((step, how == "ok"))
    return out


class ChannelStore:
    def __init__(self, path: Path | str | None = None):
        self.path = Path(path) if path else DEFAULT_PATH
        self._lock = threading.RLock()
        self._data: dict | None = None

    # ------------------------------------------------------------ 파일
    def _load(self) -> dict:
        if self._data is None:
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8")) if self.path.is_file() else {}
            except OSError:
                return {}  # 잠겨 읽지 못함(백신·다른 프로그램): 기억해 두지 않고 다음에 다시 읽는다. 이 빈 사전은 저장하지 않는다(_save)
            except ValueError:
                raw = None
            if not isinstance(raw, dict):  # 깨진 파일: 옆에 .bad로 남기고 새로 시작한다(덮어써 잃지 않게)
                try:
                    os.replace(self.path, self.path.with_suffix(".bad"))
                except OSError:
                    pass
                raw = {}
            self._data = raw
        return self._data

    def _save(self) -> None:
        if self._data is None:
            return  # 파일을 읽지 못한 채로는 쓰지 않는다(있던 기억 전체를 덮어쓰지 않게)
        data = self._data
        if len(data) > MAX_PROGRAMS:  # 오래 안 쓴 프로그램부터 버린다
            for k in sorted(data, key=lambda k: _n(data[k].get("used")) if isinstance(data[k], dict) else 0)[:len(data) - MAX_PROGRAMS]:
                data.pop(k, None)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    # ------------------------------------------------------------ 적기
    def record(self, program: str, version: str, kind: str, ctl: str, results: list[tuple[str, bool]]) -> bool:
        """통로 결과를 적는다. 바뀌었으면 True."""
        exe, ctl = exe_key(program), _SAFE.sub("", str(ctl or ""))[:80]
        results = [(c, bool(ok)) for c, ok in results if c in CHANNELS]
        if not exe or not ctl or kind not in KINDS or not results:
            return False
        with self._lock:
            data = self._load()
            prog = data.get(exe)
            mj = major(version)
            if not isinstance(prog, dict) or (mj and prog.get("version") and prog["version"] != mj):
                prog = data[exe] = {"version": mj}  # 주 버전이 바뀌면 처음부터 다시 센다
            elif mj and not prog.get("version"):
                prog["version"] = mj
            now = int(time.time())
            prog["used"] = now
            per = prog.get(kind)
            if not isinstance(per, dict):
                per = prog[kind] = {}
            st = per.get(ctl)
            if not isinstance(st, dict):
                st = per[ctl] = {}
            for ch, ok in results:
                c = _counts(st, ch)
                if ok:
                    c["ok"] += 1
                    c["streak"] = 0
                    c["last_ok"] = now
                else:
                    c["fail"] += 1
                    c["streak"] += 1
            st["used"] = now
            if len(per) > MAX_CTLS:
                for k in sorted(per, key=lambda k: _n(per[k].get("used")) if isinstance(per[k], dict) else 0)[:len(per) - MAX_CTLS]:
                    per.pop(k, None)
            self._save()
            return True

    def record_insert(self, site: str, editor: str, results: list[tuple[str, bool]]) -> bool:
        """웹 편집기 넣기 결과를 적는다(사이트 '웹:호스트', 편집기 종류, [(방법, 성공?)]). 바뀌었으면 True."""
        key = exe_key(site)
        results = [(s, bool(ok)) for s, ok in results if s in INSERT_STEPS]
        if not key.startswith(WEB_PREFIX) or editor not in EDITOR_KINDS or not results:
            return False
        with self._lock:
            data = self._load()
            site_d = data.get(key)
            if not isinstance(site_d, dict):
                site_d = data[key] = {"version": ""}
            now = int(time.time())
            site_d["used"] = now
            st = site_d.setdefault("insert", {}).setdefault(editor, {})
            for s, ok in results:
                c = st.setdefault(s, {"ok": 0, "fail": 0, "streak": 0})
                if ok:
                    c["ok"] += 1
                    c["streak"] = 0
                    c["last_ok"] = now
                else:
                    c["fail"] += 1
                    c["streak"] += 1
            st["used"] = now
            self._save()
            return True

    def insert_start(self, site: str) -> dict:
        """편집기 종류마다 먼저 해 볼 방법: 마지막으로 통했고 그 뒤로 실패하지 않은 방법. {"per-block": "paste"}. 없으면 빈 사전."""
        out: dict = {}
        with self._lock:
            site_d = self._load().get(exe_key(site))
            for editor, st in ((site_d or {}).get("insert") or {}).items() if isinstance(site_d, dict) else ():
                if editor not in EDITOR_KINDS or not isinstance(st, dict):
                    continue
                good = [(c.get("last_ok", 0), s) for s, c in st.items()
                        if s in INSERT_STEPS and isinstance(c, dict) and c.get("ok", 0) > 0 and c.get("streak", 0) == 0]
                if good:
                    out[editor] = max(good)[1]
        return out

    def forget(self, program: str) -> bool:
        exe = exe_key(program)
        with self._lock:
            data = self._load()
            if exe not in data:
                return False
            data.pop(exe, None)
            self._save()
            return True

    # ------------------------------------------------------------ 쓰기
    def _usable(self, program: str, version: str) -> dict:
        prog = self._load().get(exe_key(program))
        if not isinstance(prog, dict):
            return {}
        mj = major(version)
        if mj and prog.get("version") and prog["version"] != mj:
            return {}  # 주 버전이 다르면 쓰지 않는다
        return prog

    def hints(self, program: str, version: str, allow_real: bool = False) -> dict:
        """워커에 보낼 힌트 {종류: {컨트롤 종류: {"first", "last", "known"}}}. 순서만 바꾸는 정보다.
        allow_real은 사용자의 실제 입력 설정(요청 동안만 켠 것은 넣지 않는다)."""
        out: dict = {}
        with self._lock:
            prog = self._usable(program, version)
            for kind in KINDS:
                per = prog.get(kind)
                for ctl, st in per.items() if isinstance(per, dict) else ():
                    if not isinstance(st, dict):
                        continue
                    stats = {ch: {k: _n(st[ch].get(k)) for k in ("ok", "streak")} for ch in CHANNELS if isinstance(st.get(ch), dict)}
                    known = [ch for ch, c in stats.items() if c["ok"] > 0]
                    last = [ch for ch, c in stats.items() if ch != "real" and c["ok"] == 0 and c["streak"] >= LEARN_STREAK]
                    first = []
                    real = stats.get("real") or {}
                    soft = [ch for ch in stats if ch != "real"]
                    # 실제 입력을 앞당기는 것은 사용자 설정이 켜져 있고, 실제 입력이 통했고, 앞 통로가 모두 연달아 그대로였을 때만
                    if (allow_real and kind == "type" and real.get("ok", 0) > 0 and real.get("streak", 0) == 0 and soft
                            and all(stats[ch]["streak"] >= LEARN_STREAK for ch in soft)):
                        first = ["real"]
                    if known or last or first:
                        out.setdefault(kind, {})[ctl] = {"first": first, "last": last, "known": known}
        return out

    def describe(self, program: str, version: str = "") -> str:
        """사람이 읽는 한 줄(프로그램 정보 창). 기억이 없으면 빈 글자. 예: '입력칸은 접근성, 목록·콤보는 창 메시지'."""
        parts = []
        with self._lock:
            prog = self._usable(program, version)
            for kind in KINDS:
                best: dict[str, int] = {}
                per = prog.get(kind)
                for st in per.values() if isinstance(per, dict) else ():
                    for ch in CHANNELS:
                        c = st.get(ch) if isinstance(st, dict) else None
                        if isinstance(c, dict) and _n(c.get("ok")) > 0:
                            best[ch] = best.get(ch, 0) + _n(c.get("ok"))
                if best:
                    ranked = sorted(best, key=lambda ch: -best[ch])
                    parts.append("%s %s" % (KIND_NAME[kind], "·".join(CHANNEL_NAME[ch] for ch in ranked[:2])))
        return ", ".join(parts)

    def has(self, program: str) -> bool:
        with self._lock:
            return exe_key(program) in self._load()

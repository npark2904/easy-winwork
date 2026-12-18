"""화면 지도(YAML) 읽기와 이름 찾기. 형식은 doc/specs/screenmap.md 참고."""
from __future__ import annotations

import difflib
import re
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field as PField

Kind = Literal["text", "number", "combo", "date", "check", "lookup", "code", "button", "grid"]

ROOT = Path(__file__).resolve().parents[3]
MAPS_DIR = ROOT / "screenmaps"

DANGER_WORDS = ("등록", "수정", "삭제", "저장", "지움", "전송", "확정", "발송", "승인", "상신", "종료", "끝내기", "출력", "인쇄")


class Locate(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")
    id: int | None = None
    cls: str | None = PField(default=None, alias="class")
    text: str | None = None
    x: int | None = None
    y: int | None = None
    w: int | None = None
    h: int | None = None
    nth: int | None = None  # 같은 클래스 컨트롤 중 n번째(0부터, 폼 안 열거 순서). 사용자가 지정한 임시 칸용


class WindowMatch(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")
    cls: str | None = PField(default=None, alias="class")
    text: str | None = None
    title: str | None = None
    title_contains: str | None = None


class LookupRef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    button: str | None = None
    code: str | None = None
    source_title: str | None = None
    fills: list[str] = []  # 검색이 고르면서 함께 채우는 칸 이름(예: 업체명). 직접 쓰기를 막는다


class Field(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    kind: Kind
    locate: Locate
    tab: dict[str, str] = {}
    required: bool = False
    lookup: LookupRef | None = None
    aliases: list[str] = []
    description: str = ""
    danger: bool = False
    hidden: bool = False
    options: list[str] | None = None
    input: dict | None = None
    columns: list[str] | None = None
    test_key: str | None = None
    temp: bool = False  # 사용자가 화면에서 지정한 임시 칸(이 세션에서만 유효, 파일에 저장하지 않음)
    learned: bool = False  # 사용자가 "다음에도 쓰게 저장"한 칸(screenmaps/<앱>/learned/에 보관, 지도 파일은 건드리지 않음)


class TabParent(BaseModel):
    tabset: str
    tab: str


class TabSet(BaseModel):
    model_config = ConfigDict(extra="forbid")
    locate: Locate
    tabs: list[str]
    parent: TabParent | None = None
    header_h: int = 20


class OpenBy(BaseModel):
    menu: list[str] | None = None


class Screen(BaseModel):
    model_config = ConfigDict(extra="forbid")
    screen: str
    title: str
    match: WindowMatch
    open: OpenBy | None = None
    size: list[int] | None = None
    tabsets: dict[str, TabSet] = {}
    fields: list[Field] = []

    def model_post_init(self, _ctx):
        self._reindex()
        for f in self.fields:
            for n in (f.lookup.fills if f.lookup else []):
                if n not in self._by_name:
                    raise ValueError("'%s'의 lookup.fills에 없는 칸 이름: %s" % (f.name, n))

    def filled_by(self, name: str) -> str | None:
        """name이 어떤 검색 칸이 채워 주는 칸이면 그 검색 칸 이름."""
        return next((f.name for f in self.fields if f.lookup and name in f.lookup.fills), None)

    def add_temp(self, f: Field) -> None:
        """임시 칸 등록(메모리만). 같은 이름의 임시 칸이 있으면 바꾼다. 지도에 있는 칸 이름과는 겹칠 수 없다."""
        old = self._by_name.get(f.name)
        if old is not None and not old.temp:
            raise ValueError("지도에 있는 칸 이름입니다: %s" % f.name)
        self.fields = [x for x in self.fields if not (x.temp and x.name == f.name)] + [f]
        self._reindex()

    def clear_temp(self) -> int:
        n = sum(1 for x in self.fields if x.temp)
        if n:
            self.fields = [x for x in self.fields if not x.temp]
            self._reindex()
        return n

    def _reindex(self):
        self._by_name = {f.name: f for f in self.fields}
        self._norm = {}
        for f in self.fields:
            for n in [f.name, *f.aliases]:
                self._norm.setdefault(norm(n), f)

    def field(self, name: str) -> Field:
        """이름 → 별칭 → 정규화 일치 순서로 찾는다. 없으면 KeyError(비슷한 후보 포함)."""
        f = self._by_name.get(name) or self._norm.get(norm(name))
        if f:
            return f
        raise UnknownName(name, self.candidates(name))

    def candidates(self, name: str, n=5) -> list[str]:
        names = [f.name for f in self.fields if not f.hidden]
        hits = difflib.get_close_matches(name, names, n=n, cutoff=0.4)
        k = norm(name)
        hits += [x for x in names if k and k in norm(x) and x not in hits]
        return hits[:n]

    def tab_of(self, tab_name: str) -> tuple[str, str] | None:
        for ts_name, ts in self.tabsets.items():
            for t in ts.tabs:
                if t == tab_name or norm(t) == norm(tab_name) or norm(t).startswith(norm(tab_name)):
                    return ts_name, t
        return None

    def tab_path(self, tabset: str, tab: str) -> list[tuple[str, str]]:
        """바깥 → 안쪽 탭 경로."""
        path = [(tabset, tab)]
        ts = self.tabsets[tabset]
        while ts.parent:
            path.insert(0, (ts.parent.tabset, ts.parent.tab))
            ts = self.tabsets[ts.parent.tabset]
        return path


class ToolButton(BaseModel):
    x: int
    y: int
    danger: bool = False
    enabled: bool = True
    temp: bool = False  # 사용자가 붙인 임시 이름(세션 한정)
    learned: bool = False  # 저장된 이름(learned/_app.yaml)


class Toolbar(BaseModel):
    window: WindowMatch
    buttons: dict[str, ToolButton]


class MenuHead(BaseModel):
    x: int
    y: int
    items: list[str] = []


class Menus(BaseModel):
    window: WindowMatch
    items: dict[str, MenuHead]


class LookupPopup(BaseModel):
    """돋보기 검색 팝업 구조(앱 공통)."""
    match: WindowMatch
    keyword: Locate
    search: Locate
    select: Locate
    close: Locate
    grid: Locate
    header_h: int = 20
    row_h: int = 18


class AppMap(BaseModel):
    model_config = ConfigDict(extra="forbid")
    app: str
    title: str = ""
    match: WindowMatch
    toolbar: Toolbar | None = None
    menus: Menus | None = None
    lookup_popup: LookupPopup | None = None
    dialog_title: str | None = None
    screens: list[str] = []
    loaded: dict[str, Screen] = {}
    base_dir: str | None = None  # 이 지도를 읽어 온 폴더(학습 결과를 쓸 곳)

    def screen(self, name_or_title: str) -> Screen:
        for s in self.loaded.values():
            if name_or_title in (s.screen, s.title) or norm(name_or_title) in (norm(s.screen), norm(s.title)):
                return s
        raise UnknownName(name_or_title, [s.title for s in self.loaded.values()])

    def clear_temp(self) -> int:
        """사용자가 지정한 임시 칸·임시 도구 모음 이름을 모두 지운다."""
        n = sum(sc.clear_temp() for sc in self.loaded.values())
        if self.toolbar:
            for k in [k for k, b in self.toolbar.buttons.items() if b.temp]:
                del self.toolbar.buttons[k]
                n += 1
        return n

    def screen_by_title(self, title: str) -> Screen | None:
        for s in self.loaded.values():
            if s.match.title == title or (s.match.title_contains and s.match.title_contains in title):
                return s
        return None


class UnknownName(KeyError):
    def __init__(self, name, candidates):
        super().__init__(name)
        self.name = name
        self.candidates = candidates

    def __str__(self):
        return "이름을 찾을 수 없음: %s (후보: %s)" % (self.name, ", ".join(self.candidates) or "없음")


_NORM_RE = re.compile(r"[\s\-_/().,:<>·]+")


def norm(s: str) -> str:
    return _NORM_RE.sub("", s or "").lower()


_SPACED = re.compile(r"(?<!\S)\S(?:\s+\S)+(?!\S)")  # 한 글자씩 띄운 글("저 장", "등  록"): 단추 글을 넓게 보이려고 흔히 이렇게 쓴다


_ACCEL_MARK = re.compile(r"\(\s*[&_]?[A-Za-z0-9]{1,3}\s*\)|&")


_SEND_WORD = re.compile(r"(?<!내)보내기")  # '보내기'는 위험, 바로 앞이 '내'인 '내보내기'(파일로 내보내기)는 아니다


def has_danger_word(text: str) -> bool:
    """글에 위험 단어가 그대로 들어 있나(띄어쓰기·단축키 표시를 다듬지 않은 단순 포함 검사)."""
    return any(wd in text for wd in DANGER_WORDS) or bool(_SEND_WORD.search(text))


def is_danger_text(text: str) -> bool:
    t = text or ""
    t = t + " " + _SPACED.sub(lambda m: re.sub(r"\s+", "", m.group(0)), _ACCEL_MARK.sub(" ", t))
    return has_danger_word(t)


def load_app(app: str | Path) -> AppMap:
    d = Path(app) if (Path(app) / "app.yaml").is_file() else MAPS_DIR / str(app)
    am = AppMap.model_validate(yaml.safe_load((d / "app.yaml").read_text(encoding="utf-8")))
    am.base_dir = str(d)
    for s in am.screens:
        sc = Screen.model_validate(yaml.safe_load((d / f"{s}.yaml").read_text(encoding="utf-8")))
        am.loaded[sc.screen] = sc
    _merge_learned(am, d)
    return am


LEARNED_DIR = "learned"


def _merge_learned(am: AppMap, d: Path) -> None:
    """screenmaps/<앱>/learned/에 저장된 사용자 학습 결과(칸·도구 모음 이름)를 지도에 더한다. 지도에 있는 이름과 겹치면 무시."""
    ld = d / LEARNED_DIR
    if not ld.is_dir():
        return
    for sc in am.loaded.values():
        f = ld / f"{sc.screen}.yaml"
        if not f.is_file():
            continue
        try:
            raw = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
            taken = {norm(n) for x in sc.fields for n in [x.name, *x.aliases]}
            for item in raw.get("fields") or []:
                fld = Field.model_validate({**item, "learned": True, "temp": False})
                if norm(fld.name) in taken:
                    continue
                sc.fields.append(fld)
                taken.add(norm(fld.name))
            sc._reindex()
        except Exception:  # noqa: BLE001 - 깨진 학습 파일 때문에 지도 전체가 안 열리면 안 된다
            continue
    fa = ld / "_app.yaml"
    if fa.is_file() and am.toolbar:
        try:
            raw = yaml.safe_load(fa.read_text(encoding="utf-8")) or {}
            for name, b in (raw.get("toolbar") or {}).items():
                if name not in am.toolbar.buttons:
                    am.toolbar.buttons[name] = ToolButton.model_validate({**b, "learned": True, "temp": False})
        except Exception:  # noqa: BLE001
            pass


class _NoAliasDumper(yaml.SafeDumper):
    def ignore_aliases(self, data):
        return True


def dump_yaml(obj: dict) -> str:
    return yaml.dump(obj, Dumper=_NoAliasDumper, allow_unicode=True, sort_keys=False, width=200,
                     default_flow_style=None)

"""화면 지도 학습 저장: 사용자가 지정·수정한 칸 이름을 `screenmaps/<앱>/learned/`에 보관한다(S6, 2026-12-12).

- 원래 지도 파일(`<화면>.yaml`, `app.yaml`)은 **건드리지 않는다**(MockApp 지도는 스크립트로 다시 생성되고, 실제 Fiti 지도는
  사람이 손본 파일이므로). 학습 결과는 따로 두고 `load_app()`이 불러올 때 더한다. 지도에 있는 이름과 겹치면 지도가 우선.
- `learned/<화면>.yaml`: `fields:` 목록(지도와 같은 칸 형식). `learned/_app.yaml`: `toolbar:` 버튼 이름.
- 저장할 때 위치 지정(locate)이 다시 찾아지는지는 호출한 쪽(워커 `register_temp`)이 이미 확인했다.
"""
from __future__ import annotations

from pathlib import Path

import yaml

from ..automation.screenmap import LEARNED_DIR, AppMap, Field, Screen, dump_yaml, norm


class LearnError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _dir(am: AppMap) -> Path:
    if not am.base_dir:
        raise LearnError("no_dir", "이 화면 지도는 폴더에서 읽은 것이 아니라 저장할 곳이 없습니다.")
    d = Path(am.base_dir) / LEARNED_DIR
    d.mkdir(parents=True, exist_ok=True)
    return d


def _read(p: Path) -> dict:
    if p.is_file():
        return yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    return {}


def _field_doc(f: Field) -> dict:
    d = f.model_dump(by_alias=True, exclude_none=True, exclude_defaults=True)
    d.pop("temp", None)
    d.pop("learned", None)
    d["name"], d["kind"] = f.name, f.kind
    d["description"] = f.description if f.description and f.description != "사용자가 지정한 칸(임시)" else "사용자가 지정한 칸"
    return d


def persist_field(am: AppMap, sc: Screen, name: str, danger: bool | None = None) -> Path:
    """현재 세션의 임시 칸(또는 이미 저장된 칸) `name`을 learned 파일에 저장한다. danger를 주면 위험 표시를 바꾼다."""
    f = next((x for x in sc.fields if x.name == name and (x.temp or x.learned)), None)
    if f is None:
        raise LearnError("not_temp", "저장할 수 있는 칸이 아닙니다(임시로 지정했거나 이미 저장한 칸만): %s" % name)
    if danger is not None:
        f.danger = bool(danger)
    f.temp, f.learned = False, True
    p = _dir(am) / ("%s.yaml" % sc.screen)
    doc = _read(p)
    doc["screen"] = sc.screen
    fields = [x for x in doc.get("fields") or [] if norm(x.get("name", "")) != norm(name)]
    fields.append(_field_doc(f))
    doc["fields"] = fields
    p.write_text(dump_yaml(doc), encoding="utf-8")
    return p


def forget_field(am: AppMap, sc: Screen, name: str) -> bool:
    """저장된 칸을 지운다(메모리에서도). 원래 지도의 칸은 지울 수 없다."""
    f = next((x for x in sc.fields if x.name == name), None)
    if f is None or not (f.learned or f.temp):
        raise LearnError("not_learned", "지도에 원래 있는 칸이라 지울 수 없습니다: %s" % name)
    sc.fields = [x for x in sc.fields if x is not f]
    sc._reindex()
    p = _dir(am) / ("%s.yaml" % sc.screen)
    doc = _read(p)
    before = len(doc.get("fields") or [])
    doc["fields"] = [x for x in doc.get("fields") or [] if norm(x.get("name", "")) != norm(name)]
    if len(doc["fields"]) != before:
        p.write_text(dump_yaml(doc), encoding="utf-8")
    return True


def persist_toolbar(am: AppMap, name: str, danger: bool | None = None) -> Path:
    tbar = am.toolbar
    b = tbar.buttons.get(name) if tbar else None
    if b is None or not (b.temp or b.learned):
        raise LearnError("not_temp", "저장할 수 있는 도구 모음 이름이 아닙니다: %s" % name)
    if danger is not None:
        b.danger = bool(danger)
    b.temp, b.learned = False, True
    p = _dir(am) / "_app.yaml"
    doc = _read(p)
    tb = doc.setdefault("toolbar", {})
    tb[name] = {"x": b.x, "y": b.y, "danger": b.danger, "enabled": b.enabled}
    p.write_text(dump_yaml(doc), encoding="utf-8")
    return p


def list_learned(am: AppMap) -> list[dict]:
    out = []
    for sc in am.loaded.values():
        for f in sc.fields:
            if f.learned or f.temp:
                out.append({"screen": sc.screen, "name": f.name, "kind": f.kind, "danger": f.danger, "saved": f.learned,
                            "target": "field"})
    if am.toolbar:
        for n, b in am.toolbar.buttons.items():
            if b.learned or b.temp:
                out.append({"screen": "", "name": n, "kind": "button", "danger": b.danger, "saved": b.learned,
                            "target": "toolbar"})
    return out

"""자주 쓰는 요청(즐겨찾기) 저장소. 입력창에서 `/`를 치면 목록이 뜬다. 값은 사용자가 직접 저장한 글뿐이다(JSON 파일)."""
from __future__ import annotations

import json
import time
import uuid
from pathlib import Path

DEFAULT_PATH = Path(__file__).resolve().parents[3] / "data" / "templates.json"
MAX_ITEMS = 100
MAX_TEXT = 4000
MAX_NAME = 40


class TemplateStore:
    def __init__(self, path: Path | str = DEFAULT_PATH):
        self.path = Path(path)
        self.items: list[dict] = []
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else []
            self.items = [x for x in raw if isinstance(x, dict) and x.get("id") and x.get("text")]
        except (OSError, ValueError):
            self.items = []

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.items, ensure_ascii=False, indent=1), encoding="utf-8")

    def add(self, name: str, text: str) -> dict:
        text = (text or "").strip()
        if not text:
            raise ValueError("저장할 요청 글이 비어 있습니다.")
        if len(text) > MAX_TEXT:
            raise ValueError("요청 글이 너무 깁니다(%d자 이하)." % MAX_TEXT)
        name = " ".join((name or "").split())[:MAX_NAME] or " ".join(text.split())[:MAX_NAME]
        dup = next((x for x in self.items if x["text"] == text), None)
        if dup:  # 같은 글은 이름만 바꿔 하나로 둔다
            dup["name"] = name
            self._save()
            return dup
        if len(self.items) >= MAX_ITEMS:
            raise ValueError("즐겨찾기는 %d개까지입니다. 안 쓰는 것을 지워 주세요." % MAX_ITEMS)
        it = {"id": uuid.uuid4().hex[:8], "name": name, "text": text, "ts": time.time()}
        self.items.insert(0, it)
        self._save()
        return it

    def delete(self, tid: str) -> bool:
        n = len(self.items)
        self.items = [x for x in self.items if x["id"] != tid]
        if len(self.items) != n:
            self._save()
        return len(self.items) != n

    def search(self, query: str = "") -> list[dict]:
        q = (query or "").strip().lower()
        if not q:
            return list(self.items)
        return [x for x in self.items if q in x["name"].lower() or q in x["text"].lower()]

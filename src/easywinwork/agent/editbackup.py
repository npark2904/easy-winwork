"""편집 전 백업(4차 F9): AI가 웹 글 편집기에 처음 쓰기 직전의 본문을 대화 작업 폴더 `backups/`에 둔다.

- 백업은 실행층(toolexec)이 시킨다. 한 요청에서 그 편집 영역에 처음 쓰는 도구 직전에 한 번. AI에게는 이름만 알린다(내용은 주지 않음).
- 파일 하나 = 백업 하나(JSON: 주소·탭 제목·시각·편집 영역 HTML과 글). 대화마다 최근 KEEP개까지. 대화를 바꾸거나 지우면 작업 폴더째 지워진다.
- 화면의 [보기] 창은 걸러 낸 HTML만 미리 보이고(스크립트·이벤트 속성·그림 주소·링크 주소 없음), [복사]는 걸러 낸 서식 + 글을 준다.
- 되돌리기는 사용자가 누르는 [자동 되돌리기]뿐이다(AI용 되돌리기 도구는 없다). 명세: doc/WEB_BROWSER.md '편집 전 백업'.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

from ..automation.richclip import clean_html

FOLDER = "backups"
KEEP = 5  # 대화마다 남기는 백업 수(오래된 것부터 지운다)
COPY_LIMIT = 1_200_000  # 복사할 때 읽는 원문 글자 수 상한(페이지 부품은 100만 자 넘는 편집 영역을 백업하지 않는다)
PREVIEW_LIMIT = 200_000  # 미리보기에 싣는 원문 글자 수(넘으면 앞부분만 보이고 그렇다고 적는다)
_ID = re.compile(r"^([0-9]{8})-([0-9]{9,10})-tab[0-9A-Za-z_]{1,24}$")  # 날짜-시분초천분의일초-탭


def _order(name: str) -> tuple:
    """파일 이름(확장자 뺀 것)의 시각 순서. 형식이 다르면 맨 앞."""
    m = _ID.match(name)
    return (m.group(1), int(m.group(2))) if m else ("", -1)


def preview_html(html: str) -> tuple[str, bool]:
    """보기 창에 싣는 HTML: 허용한 태그만 남기고 그림은 '[그림]' 글자로, 링크는 글만(주소를 불러오거나 열지 않게). (HTML, 잘렸나)."""
    clean, _, _ = clean_html(html, limit=PREVIEW_LIMIT)
    clean = re.sub(r"<img\b[^>]*>", "[그림]", clean)
    clean = re.sub(r"</?a\b[^>]*>", "", clean)
    return clean, len(html or "") > PREVIEW_LIMIT


def copy_formats(html: str, text: str) -> tuple[str, str]:
    """[복사]가 클립보드에 넣는 (서식 HTML, 글). 서식은 걸러 낸 것(그림은 원래 주소를 둔다)."""
    clean, _, _ = clean_html(html, web_images=True, limit=COPY_LIMIT)
    return clean, str(text or "")


class EditBackups:
    def __init__(self, root: Path | str):
        self.dir = Path(root) / FOLDER

    def save(self, window: str, data: dict) -> dict:
        """페이지 부품이 준 백업(html·text·url·title·tab·ref·page_id…)을 파일로 두고 요약을 돌려준다. 오래된 것은 KEEP개만 남기고 지운다."""
        self.dir.mkdir(parents=True, exist_ok=True)
        tab = re.sub(r"[^0-9A-Za-z_]", "", str(data.get("tab", "")))[:24] or "x"
        now = time.time()
        day, clock = time.strftime("%Y%m%d", time.localtime(now)), int(time.strftime("%H%M%S", time.localtime(now))) * 1000 + int(now * 1000) % 1000
        last = max((_order(p.stem) for p in self.dir.glob("*.json")), default=("", -1))
        if (day, clock) <= last:  # 같은 순간(또는 시계가 거꾸로): 이름이 늘 앞의 것보다 뒤에 오게
            day, clock = last[0], last[1] + 1
        bid = "%s-%09d-tab%s" % (day, clock, tab)
        rec = {"id": bid, "created": time.strftime("%Y-%m-%d %H:%M:%S"), "window": str(window),
               "tab": data.get("tab"), "url": str(data.get("url") or ""), "title": str(data.get("title") or ""),
               "label": str(data.get("label") or ""), "frame": str(data.get("frame") or ""),
               "ref": data.get("ref"), "page_id": str(data.get("page_id") or ""),
               "structure": data.get("structure") if isinstance(data.get("structure"), dict) else None,
               "html": str(data.get("html") or ""), "text": str(data.get("text") or "")}
        (self.dir / (bid + ".json")).write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
        self._prune()
        return self._meta(rec)

    def _prune(self) -> None:
        files = sorted(self.dir.glob("*.json"), key=lambda p: _order(p.stem))
        for p in files[:-KEEP] if len(files) > KEEP else []:
            try:
                p.unlink()
            except OSError:
                pass

    @staticmethod
    def _meta(rec: dict) -> dict:
        return {k: rec.get(k) for k in ("id", "created", "window", "tab", "url", "title", "label")} | {"chars": len(rec.get("text") or "")}

    def list(self) -> list[dict]:
        """최근 것부터, 내용(html·글) 없이."""
        out = []
        if not self.dir.is_dir():
            return out
        for p in sorted(self.dir.glob("*.json"), key=lambda p: _order(p.stem), reverse=True):
            try:
                out.append(self._meta(json.loads(p.read_text(encoding="utf-8"))))
            except (OSError, ValueError):
                continue
        return out

    def load(self, bid: str) -> dict | None:
        if not _ID.match(str(bid or "")):
            return None
        p = self.dir / (str(bid) + ".json")
        try:
            rec = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return rec if isinstance(rec, dict) else None

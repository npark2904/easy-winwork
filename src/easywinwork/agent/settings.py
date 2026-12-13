"""앱 설정(JSON 파일). 비밀(API 키 등)은 여기에 넣지 않는다(keyring). 명세: doc/specs/chat-ui.md 9장, PLAN P4."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

DEFAULT_PATH = Path(__file__).resolve().parents[3] / "data" / "settings.json"


@dataclass
class Settings:
    model: str = "claude-haiku-5-5"
    effort: str = "high"
    history_enabled: bool = True  # 대화 기록을 디스크에 저장
    retention_days: int = 30
    allow_screenshots: bool = True  # 화면 캡처를 AI에게 보내도 되는가
    preapprove_plan: bool = True  # 계획 승인 후 그 버튼은 다시 묻지 않음(끄면 위험 버튼마다 매번 묻는다)
    allow_attachment_code: bool = True  # 첨부 파일을 AI가 파이썬 코드로 읽게 허용(제한 실행기 run_python). 끄면 첨부 내용을 읽지 못한다
    allow_real_input: bool = False  # 창 메시지가 안 먹는 프로그램에 실제 키보드·마우스 입력을 써도 되는가(창이 앞으로 나오고 커서가 움직임)
    use_web_extension: bool = False  # 브라우저 창은 확장이 연결돼 있으면 DOM 방식(web_*)으로, 없으면 일반 모드(접근성·비전)로
    web_home_url: str = ""  # '웹 열기'가 처음 여는 주소(사내 시스템)
    highlight_active: bool = True  # AI가 조작 중인 칸을 대상 창 위에 강조 표시
    allowed_apps: list[str] = field(default_factory=list)  # 비어 있으면 화면 지도가 있는 모든 앱
    hide_to_tray: bool = True  # 창을 닫으면 트레이로
    theme: str = "quiet"  # 화면 테마(quiet 밝음 / dark 어두움). 새 테마는 app/qml/Theme.qml에 추가

    def save(self, path: Path | str = DEFAULT_PATH) -> None:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: Path | str = DEFAULT_PATH) -> "Settings":
        p = Path(path)
        s = cls()
        if p.exists():
            try:
                raw = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return s
            known = {f.name: f for f in fields(cls)}
            if raw.get("dark") is True and "theme" not in raw:  # 옛 설정(dark 스위치) 변환
                raw["theme"] = "dark"
            for k, v in raw.items():
                if k in known and isinstance(v, type(getattr(s, k))):
                    setattr(s, k, v)
        return s

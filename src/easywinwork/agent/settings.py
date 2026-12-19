"""앱 설정(JSON 파일). 비밀은 여기에 넣지 않는다. 명세: doc/specs/chat-ui.md 9장, PLAN P4."""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

DEFAULT_PATH = Path(__file__).resolve().parents[3] / "data" / "settings.json"


@dataclass
class Settings:
    model: str = "claude-haiku-5-5"
    effort: str = "high"
    model_precise: str = "claude-sonnet-5-5"  # 정밀 단추·실패 신호 때 요청 하나 동안 쓰는 상위 모델(effort는 기본과 같음: 연결 때 정해져 대화 도중 못 바꿈)
    auto_escalate: bool = False  # 실패 신호가 나면 묻지 않고 정밀 모델로 전환(기본은 카드로 묻기)
    escalate_verify_fail: int = 2  # 재검증 불일치 이 횟수면 승격 신호
    escalate_same_error: int = 3  # 같은 도구가 같은 오류로 이 횟수 실패하면 승격 신호
    escalate_tool_calls: int = 40  # 계획 제안 없이 도구를 이 횟수 넘게 부르면 승격 신호
    history_enabled: bool = True  # 대화 기록을 디스크에 저장
    retention_days: int = 30
    allow_screenshots: bool = True  # 화면 캡처를 AI에게 보내도 되는가
    preapprove_plan: bool = True  # 계획 승인 후 그 버튼은 다시 묻지 않음(끄면 위험 버튼마다 매번 묻는다)
    approval_level: str = "normal"  # 승인 수준(F15): normal(지금처럼 묻기) / auto(판단 AI에 맡기고 예외 네 가지만 늘 묻기, agent/automode.py)
    allow_attachment_code: bool = True  # 첨부 파일을 AI가 파이썬 코드로 읽게 허용(제한 실행기 run_python). 끄면 첨부 내용을 읽지 못한다
    allow_real_input: bool = False  # 창 메시지가 안 먹는 프로그램에 실제 키보드·마우스 입력을 써도 되는가(창이 앞으로 나오고 커서가 움직임)
    allow_clipboard_paste: bool = True  # 긴 글의 실제 입력에 클립보드 붙여넣기 사용(클립보드가 비었거나 글자만 있을 때만, 쓰고 되돌림)
    allow_general_browser: bool = False  # 웹 모드가 아닌 Chrome·Edge 창도 조작하게 허용(정확도가 낮아 기본은 읽기만)
    allow_excel_code: bool = True  # 열린 엑셀 통합 문서에 AI가 쓴 코드(xl_run)를 실행하게 허용(실행마다 승인·사본 저장). 끄면 xl_run만 막힌다
    allow_web_code: bool = True  # 웹 페이지에서 AI가 쓴 자바스크립트(web_run) 실행 허용(실행마다 승인). 끄면 web_run만 막힌다
    xl_auto_cells: int = 50  # 엑셀 xl_plan: 이보다 많은 칸을 바꾸면 결과에 주의로 알린다(승인은 하지 않음, 2026-12-15). 0이면 모든 쓰기 승인
    allow_com_code: bool = True  # COM 자동화가 있는 프로그램(워드·파워포인트·원노트)에서 AI가 쓴 코드(com_run) 실행 허용(실행마다 승인)
    use_web_extension: bool = False  # 브라우저 창은 확장이 연결돼 있으면 DOM 방식(web_*)으로, 없으면 일반 모드(접근성·비전)로
    web_home_url: str = ""  # '웹 열기'가 처음 여는 주소(사내 시스템)
    highlight_active: bool = True  # AI가 조작 중인 칸을 대상 창 위에 강조 표시
    allowed_apps: list[str] = field(default_factory=list)  # 비어 있으면 화면 지도가 있는 모든 앱
    hide_to_tray: bool = True  # 창을 닫으면 트레이로
    theme: str = "quiet"  # 화면 테마(quiet 밝음 / fluent / dark 어두움 / system 윈도우 설정 따름). 새 테마는 app/qml/Theme.qml에 추가
    font_scale: int = 100  # 글자 크기 배율(%). Ctrl+휠·Ctrl+±·Ctrl+0, 70~200
    always_on_top: bool = False  # 창을 항상 다른 창 위에 둔다(업무 화면 옆에 작게 띄워 쓸 때)
    notify: bool = True  # 창이 비활성일 때 작업 완료·승인 필요를 알림(작업 표시줄 깜빡임·트레이 알림)
    usd_krw: int = 1400  # 사용 통계에서 달러를 원으로 환산할 때 사용자가 직접 정한 환율(원/달러)
    usd_krw_manual: bool = False  # True면 usd_krw, False면 자동으로 가져온 usd_krw_auto를 쓴다
    usd_krw_auto: int = 0  # 마지막으로 가져온 환율(0이면 아직 없음)
    usd_krw_date: str = ""  # 가져온 날짜(하루에 한 번만 가져온다)
    ai_quiet_notice_s: int = 60  # AI 쪽 소식이 이 초 넘게 없으면 기다린 시간을 화면에 보인다(G2)
    ai_quiet_ask_s: int = 180  # 이 초를 넘으면 카드로 묻는다: 계속 기다리기 / 다시 연결해 이어서 / 중지. 자동 모드는 한 번은 스스로 다시 연결
    plan_first: bool = False  # 입력·등록 등 바꾸는 작업은 먼저 계획을 보여 주고 승인받은 뒤 실행
    side_agents: bool = True  # 곁일 에이전트(G16): 여러 단계 곁일(편집기에 넣기·그림 옮기기·긴 원본 범위 찾기)을 하위 에이전트에게 따로 맡겨 주 대화의 토큰을 줄인다. 두 AI 연결 모두(Antigravity는 보고가 메시지로 와서 곁일 중 주 대화의 우리 도구 호출을 거절한다)
    ai_provider: str = "claude_cli"  # 쓸 AI 연결: claude_cli | antigravity_cli. 설정 마법사 1단계에서 고른다
    agy_model: str = "gemini-helium-high"  # antigravity_cli의 기본 모델(생각 깊이는 이름에 포함)
    agy_model_precise: str = "gemini-4-neon-high"  # antigravity_cli의 정밀 단추 모델
    wizard_steps: dict = field(default_factory=dict)  # 설정 마법사 단계별 기록: {단계 id: "done" | "skipped"}. 기록이 없는 필수 단계만 다시 띄운다
    training_ack: list[str] = field(default_factory=list)  # '대화 학습 사용 끄기'를 확인했다고 누른 AI 제공사
    corp_notice: list[str] = field(default_factory=list)  # 회사 요금제라 끄기 대신 '회사 정책' 안내를 본 AI 제공사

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
            for k in ("agy_model", "agy_model_precise"):  # 옛 하이드로겐 선택은 같은 생각 깊이의 헬륨으로(2026-12-19)
                m = re.fullmatch(r"gemini-4-hydrogen-(low|medium|high|xhigh)", getattr(s, k))
                if m:
                    setattr(s, k, "gemini-helium-" + m.group(1))
        return s

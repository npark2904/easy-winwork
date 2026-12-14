"""첫 실행 설정 마법사(N0). 명세: doc/specs/chat-ui.md 설정 마법사 장.

- 단계는 **목록(STEPS)** 이다: 새 필수 설정이 생기면 여기에 한 줄 더하고 화면(qml/SetupWizard.qml)에 그 단계의 화면을 더한다.
- 사용자가 끝낸/건너뛴 단계는 설정(`wizard_steps`)에 기록한다. 다음 실행부터는 기록이 없는 필수 단계만 마법사로 띄운다.
- 이미 된 단계(브라우저 설정됨·학습 끄기 확인함)는 자동으로 통과한다. AI 연결 단계는 로그인돼 있어도 한 번은 보인다(AI를 고르는 자리).
- 앱이 계정·브라우저 설정을 대신 바꾸지 않는다. 링크만 기본 브라우저로 연다.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass

from PySide6.QtCore import QObject, Property, Signal, Slot

# Antigravity CLI(Google) 연결을 마법사 목록에 보일지. 실험·구현이 끝나 켰다(N6). 문제가 생기면 False로 끈다.
ANTIGRAVITY_READY = True


@dataclass(frozen=True)
class Step:
    id: str
    title: str
    why: str  # 비전문가에게 보이는 한두 문장
    required: bool = True


STEPS = [
    Step("ai", "AI 연결", "AI가 일하려면 AI 서비스 계정으로 로그인해야 합니다. 쓸 AI를 고르고 로그인하세요."),
    Step("privacy", "대화 학습 사용 끄기", "개인 요금제는 유료여도 계정 설정에 따라 내 대화가 AI 학습에 쓰일 수 있습니다. 끄기를 권장합니다."),
    Step("browser", "브라우저 연결", "웹 업무는 평소 쓰는 브라우저를 AI가 조작해야 합니다. 브라우저 설정을 한 번 켜 두면 로그인한 그대로 쓸 수 있습니다."),
    Step("finish", "마침", "설정이 끝났습니다.", required=False),
]
STEP_BY_ID = {s.id: s for s in STEPS}

PROVIDERS = [
    {"id": "claude_cli", "name": "Claude", "detail": "Claude CLI · Claude 구독 계정(Pro/Max 등)으로 로그인", "available": True},
    {"id": "antigravity_cli", "name": "Gemini", "detail": "Antigravity CLI · Google 구독 계정(Google AI Pro/Ultra)으로 로그인", "available": False},
]

# 학습 사용 끄기 안내: AI 제공사별 표(이름, 안내 문구, 설정 페이지 주소). 고른 AI의 것만 보인다.
# 주소·스위치 이름은 공식 도움말 기준이지만 화면은 바뀔 수 있어, 앱은 **링크만 열고** 계정 설정을 대신 바꾸지 않는다.
PRIVACY = {
    "claude_cli": {
        "provider": "Claude (Anthropic)",
        "text": "Pro·Max 같은 개인 요금제는 계정의 '모델 개선에 도움(Help improve Claude)' 스위치가 켜져 있으면 대화가 AI 학습에 쓰일 수 있습니다. "
                "아래 설정 페이지에서 끄기를 권장합니다. 시크릿(비공개) 대화는 학습에 쓰이지 않습니다.",
        "url": "https://claude.ai/settings/data-privacy-controls",
        "button": "Claude 개인정보 설정 열기",
        "doc_url": "https://support.claude.com/en/articles/8325621-i-would-like-to-input-sensitive-data-into-my-chats-with-claude-who-can-view-my-conversations",
        "note": "설정 페이지 주소는 바뀔 수 있습니다. 열리지 않으면 계정 설정의 '개인정보' 메뉴에서 같은 이름의 항목을 찾으세요.",
    },
    "antigravity_cli": {
        "provider": "Google (Antigravity)",
        "text": "개인 Google 계정으로 Antigravity를 쓰면 대화가 Google의 제품·모델 개선에 쓰이고 담당자가 검토할 수 있습니다. "
                "'Enable Telemetry'를 끄면 개선용 사용을 멈춥니다(서비스 제공·안전을 위한 처리는 계속됩니다). 이 값은 Google 계정에 저장되며 "
                "앱이 대신 바꿀 수 없어, 바꾸는 화면을 열어 드립니다.",
        "url": "",
        "terminal": True,  # 링크 대신 Antigravity CLI 화면을 연다
        "button": "학습 사용 설정 열기",
        "steps": "① 단추를 누르면 검은 창(Antigravity CLI)이 열립니다. ② /config 를 입력하고 Enter. ③ Enable Telemetry 를 고르고 off 로 바꿉니다. "
                 "④ Esc로 나온 뒤 창을 닫습니다. 다시 켜는 것도 같은 방법입니다.",
        "doc_url": "https://antigravity.google/terms",
        "doc_button": "약관 보기",
        "note": "끄면 Antigravity의 일부 타사 모델(Claude 고급 모델 등)을 쓸 수 없습니다. 이 앱은 Gemini 모델만 쓰므로 영향이 없습니다. "
                "Google Cloud 프로젝트·Gemini Enterprise처럼 회사와 계약한 계정은 회사 정책을 따릅니다.",
    },
}
COMMERCIAL_NOTE = "회사(기업) 요금제와 API는 기본적으로 대화를 AI 학습에 쓰지 않습니다."
# 로그인 상태가 알려 주는 요금제 값이 이 중 하나면 회사 요금제로 본다(끄기 안내 대신 회사 정책 안내). 모르는 값은 개인 요금제로 본다.
CORPORATE_PLANS = ("team", "enterprise")
CORPORATE_TEXT = ("회사 요금제입니다. 대화는 기본적으로 AI 학습에 쓰이지 않으며, "
                  "데이터 보관·처리는 회사 계약과 관리자 정책을 따릅니다.")


def is_corporate(provider: str, plan: str) -> bool:
    return provider == "claude_cli" and (plan or "").strip().lower() in CORPORATE_PLANS


def provider_list() -> list[dict]:
    """마법사 1단계에 보일 AI 목록. 아직 구현되지 않은 것은 뺀다."""
    out = []
    for p in PROVIDERS:
        avail = p["available"] or (p["id"] == "antigravity_cli" and ANTIGRAVITY_READY)
        if avail:
            out.append({**p, "available": True})
    return out


def privacy_for(provider: str, plan: str = "") -> dict:
    d = {"terminal": False, "steps": "", "doc_button": "공식 도움말", **PRIVACY.get(provider, PRIVACY["claude_cli"]),
         "commercial": COMMERCIAL_NOTE, "corporate": is_corporate(provider, plan)}
    if d["corporate"]:  # 끌 설정이 없다: 안내만 하고 링크·확인 단추를 두지 않는다
        d.update(text=CORPORATE_TEXT, steps="", note="", commercial="", doc_url="")
    return d


def auto_done(step_id: str, ctx: dict) -> bool:
    """사용자가 아무것도 하지 않아도 이미 된 단계인가. ctx: auth_ok, provider, plan, training_ack·corp_notice(목록), browser_ready."""
    if step_id == "ai":
        return bool(ctx.get("auth_ok"))
    if step_id == "privacy":
        p = ctx.get("provider")
        if p in (ctx.get("training_ack") or []):
            return True
        # 회사 정책 안내를 이미 본 제공사: 지금도 회사 요금제이거나, 로그인 전이라 알 수 없으면 다시 묻지 않는다
        return p in (ctx.get("corp_notice") or []) and (is_corporate(p, ctx.get("plan", "")) or not ctx.get("auth_ok"))
    if step_id == "browser":
        return bool(ctx.get("browser_ready"))
    return False


def pending_ids(recorded: dict, ctx: dict) -> list[str]:
    """지금 마법사로 보여 줄 필수 단계: 기록이 없고 아직 안 된 것.
    AI 연결은 로그인돼 있어도 기록이 없으면 보인다. 학습 안내를 '완료'한 뒤 제공사·계정이 바뀌면 다시 보인다('나중에'는 다시 묻지 않음)."""
    out = []
    for s in STEPS:
        if not s.required:
            continue
        rec = recorded.get(s.id)
        if s.id == "ai":
            show = rec is None
        elif s.id == "privacy":
            show = not auto_done(s.id, ctx) and (rec is None or (rec == "done" and bool(ctx.get("provider"))))
        else:
            show = rec is None and not auto_done(s.id, ctx)
        if show:
            out.append(s.id)
    return out


class SetupWizard(QObject):
    openChanged = Signal()
    stepsChanged = Signal()
    cliChanged = Signal()
    _cliEvent = Signal(object)  # 설치 스레드 → 화면 스레드

    def __init__(self, controller):
        super().__init__(controller)
        self.c = controller
        self._open = False
        self._ids: list[str] = []  # 이번에 보이는 단계(순서)
        self._idx = 0
        self._review = False  # 설정에서 다시 연 경우: 자동으로 건너뛰지 않고 처음부터 보여 준다
        self._start_pending = False
        controller.authChanged.connect(self._on_state)
        controller.browserStatusChanged.connect(self._on_state)
        # AI 연결 설치기(N7): 고른 제공사의 CLI가 있는지, 없으면 앱이 내려받아 설치한다
        self._cli_path = ""
        self._cli_source = ""
        self._cli_state = "checking"  # checking | found | missing | installing | error
        self._cli_text = ""
        self._cli_progress = -1.0  # 0~1, 모르면 -1
        self._cli_cancel: threading.Event | None = None
        self._cliEvent.connect(self._on_cli_event)

    # ---------------------------------------------------------------- 상태
    def _recorded(self) -> dict:
        return self.c.settings.wizard_steps

    def _ctx(self) -> dict:
        s = self.c.settings
        return {"auth_ok": self.c._auth_ok, "provider": s.ai_provider, "training_ack": s.training_ack,
                "plan": self.c._auth_plan, "corp_notice": s.corp_notice,
                "browser_ready": any(r["state"] == "ready" for r in self.c._browser_rows)}

    def _state_of(self, sid: str) -> str:
        if sid == "finish":
            return "todo"
        rec = self._recorded().get(sid)
        if sid == "privacy" and rec == "done" and not auto_done(sid, self._ctx()):
            return "todo"  # 다른 제공사·계정에서 끝낸 것
        if rec:
            return rec
        return "done" if auto_done(sid, self._ctx()) else "todo"

    def _save(self) -> None:
        self.c.applySettings_quiet()

    def _record(self, sid: str, state: str) -> None:
        if self._recorded().get(sid) != state:
            self._recorded()[sid] = state
            self._save()

    # ---------------------------------------------------------------- 화면이 읽는 값
    @Property(bool, notify=openChanged)
    def isOpen(self):
        return self._open

    @Property(int, notify=stepsChanged)
    def index(self):
        return self._idx

    @Property(str, notify=stepsChanged)
    def current(self):
        return self._ids[self._idx] if self._ids else ""

    @Property("QVariantList", notify=stepsChanged)
    def steps(self):
        out = []
        for i, sid in enumerate(self._ids):
            st = STEP_BY_ID[sid]
            title, why = st.title, st.why
            if sid == "privacy" and self._corporate():
                title, why = "데이터 보안", "회사 요금제는 따로 끌 설정이 없습니다. 확인하고 다음으로 넘어가세요."
            elif sid == "ai" and self.c._auth_ok:
                why = "이미 로그인되어 있습니다. 쓸 AI를 확인하고 '다음'을 누르세요(다른 AI로 바꿀 수 있습니다)."
            out.append({"id": sid, "title": title, "why": why, "state": self._state_of(sid), "current": i == self._idx})
        return out

    @Property("QVariantList", notify=stepsChanged)
    def settingsRows(self):
        """설정 화면의 '처음 설정' 목록: 모든 단계의 상태."""
        label = {"done": "완료", "skipped": "건너뜀", "todo": "아직 안 함"}
        return [{"id": s.id, "title": s.title, "state": self._state_of(s.id), "text": label[self._state_of(s.id)]}
                for s in STEPS if s.id != "finish"]

    @Property("QVariantList", constant=True)
    def providers(self):
        return provider_list()

    @Property(str, notify=stepsChanged)
    def provider(self):
        return self.c.settings.ai_provider

    def _corporate(self) -> bool:
        return self.c._auth_ok and is_corporate(self.c.settings.ai_provider, self.c._auth_plan)

    @Property("QVariantMap", notify=stepsChanged)
    def privacy(self):
        return privacy_for(self.c.settings.ai_provider, self.c._auth_plan if self.c._auth_ok else "")

    @Property(bool, notify=stepsChanged)
    def trainingAcked(self):
        return self.c.settings.ai_provider in self.c.settings.training_ack

    @Property(str, notify=cliChanged)
    def cliState(self):
        return self._cli_state

    @Property(str, notify=cliChanged)
    def cliText(self):
        return self._cli_text

    @Property(float, notify=cliChanged)
    def cliProgress(self):
        return self._cli_progress

    @Property(str, notify=cliChanged)
    def cliSource(self):
        return self._cli_source

    # ---------------------------------------------------------------- AI 연결 설치(N7)
    def _cli_set(self, state: str, text: str = "", progress: float = -1.0) -> None:
        self._cli_state, self._cli_text, self._cli_progress = state, text, progress
        self.cliChanged.emit()

    @Slot()
    def refreshCli(self) -> None:
        """고른 제공사의 CLI가 있는지 확인한다(파일 확인뿐이라 바로 끝난다). 설치 중에는 건드리지 않는다."""
        if self._cli_state == "installing":
            return
        from ..agent.backends.installers import SIZE_HINT, installer_for, locate

        pid = self.c.settings.ai_provider
        path, src = locate(pid)
        self._cli_path, self._cli_source = path or "", src
        if path:
            where = {"bundled": "프로그램에 포함됨", "app": "이 프로그램이 설치함", "system": "이 PC에 설치되어 있음"}[src]
            self._cli_set("found", "AI 연결 프로그램 준비됨(%s)" % where)
        else:
            hosts = ", ".join(installer_for(pid).hosts)
            self._cli_set("missing", "AI 연결 프로그램이 없습니다. [설치]를 누르면 공식 주소(%s)에서 %s를 내려받아 "
                                     "이 프로그램 폴더 안에 설치합니다." % (hosts, SIZE_HINT.get(pid, "")))

    @Slot()
    def installCli(self) -> None:
        """사용자가 [설치]를 눌렀을 때만: 고른 제공사의 CLI를 내려받아 검증·설치한다(백그라운드)."""
        if self._cli_state == "installing":
            return
        from ..agent.backends.install import InstallError, install
        from ..agent.backends.installers import installer_for

        inst = installer_for(self.c.settings.ai_provider)
        cancel = threading.Event()
        self._cli_cancel = cancel
        self._cli_set("installing", "설치 정보를 확인하는 중…")
        emit = self._cliEvent.emit
        last = [-1]

        def progress(done: int, total: int | None) -> None:
            mb = done >> 20
            if mb != last[0]:  # 1MB마다 한 번만 화면에 알린다
                last[0] = mb
                emit(("progress", done, total))

        def work():
            try:
                r = install(inst, progress=progress, cancel=cancel)
                emit(("done", r.version))
            except InstallError as e:
                emit(("error", e.kind, e.message))
            except Exception as e:  # noqa: BLE001
                emit(("error", "unknown", "설치하지 못했습니다: %s" % type(e).__name__))

        threading.Thread(target=work, daemon=True, name="eww-cli-install").start()

    @Slot()
    def cancelInstall(self) -> None:
        if self._cli_cancel is not None:
            self._cli_cancel.set()

    @Slot(object)
    def _on_cli_event(self, ev) -> None:
        kind = ev[0]
        if kind == "progress":
            done, total = ev[1], ev[2]
            if total:
                self._cli_set("installing", "내려받는 중… %d / %d MB" % (done >> 20, total >> 20), done / total)
            else:
                self._cli_set("installing", "내려받는 중… %d MB" % (done >> 20))
        elif kind == "done":
            self._cli_state = "checking"
            self.refreshCli()
            self._cli_text += " · 버전 %s" % ev[1]
            self.cliChanged.emit()
            self.c.refreshAuth()  # 새 CLI로 로그인 상태를 다시 본다
        elif kind == "error":
            from ..agent.backends.install import CANCELLED

            manual = "" if ev[1] == CANCELLED else (" 직접 설치하려면 공식 파일을 data\\cli\\%s\\ 폴더에 넣으세요." % self.c.settings.ai_provider)
            self._cli_set("error" if ev[1] != CANCELLED else "missing", ev[2] + manual)

    # ---------------------------------------------------------------- 열고 닫기
    @Slot()
    def startupCheck(self) -> None:
        """앱을 켤 때: 기록 없는 필수 단계가 있으면(첫 실행, 또는 새 버전에서 필수 단계가 늘어남) 그것만 마법사로 띄운다.
        로그인 상태는 비동기로 확인하므로 결과가 온 뒤에 판단한다."""
        self._start_pending = True
        self.refreshCli()
        self.c.refreshBrowserStatus()
        self.c.refreshAuth()

    def _decide_start(self) -> None:
        self._start_pending = False
        ctx = self._ctx()
        for s in STEPS:  # 이미 된 단계는 기록해 둔다(다시 묻지 않도록). AI 연결은 사용자가 화면을 본 뒤에 기록한다
            if s.required and s.id != "ai" and s.id not in self._recorded() and auto_done(s.id, ctx):
                self._recorded()[s.id] = "done"
        todo = pending_ids(self._recorded(), ctx)
        self._save()
        if not todo:
            self.stepsChanged.emit()
            return
        self._ids = todo + ["finish"]
        self._idx, self._review = 0, False
        self._set_open(True)

    @Slot()
    def reopen(self) -> None:
        """설정의 '설정 마법사 다시 열기': 모든 단계를 처음부터 보여 준다."""
        self._ids = [s.id for s in STEPS]
        self._idx, self._review = 0, True
        self.refreshCli()
        self.c.refreshBrowserStatus()
        self._set_open(True)

    def _set_open(self, v: bool) -> None:
        self._open = v
        self.openChanged.emit()
        self.stepsChanged.emit()

    @Slot()
    def close(self) -> None:
        """마법사를 닫는다(앱은 그대로 쓸 수 있다). 끝내지 않은 필수 단계는 '건너뜀'으로 남는다."""
        for sid in self._ids:
            if sid != "finish" and (sid not in self._recorded() or self._state_of(sid) == "todo"):
                self._record(sid, "done" if self._state_of(sid) == "done" else "skipped")
        self._set_open(False)

    # ---------------------------------------------------------------- 이동
    def _go(self, i: int) -> None:
        self._idx = max(0, min(i, len(self._ids) - 1))
        self.stepsChanged.emit()

    def _advance(self) -> None:
        """다음 단계로. 이미 된 단계는 완료로 기록하고 건너뛴다(다시 열어 둘러보는 중이면 건너뛰지 않음)."""
        i = self._idx + 1
        while not self._review and i < len(self._ids) - 1 and self._state_of(self._ids[i]) == "done":
            self._record(self._ids[i], "done")
            i += 1
        self._go(i)

    @Slot()
    def next(self) -> None:
        sid = self.current
        if sid == "finish":
            self.close()
            return
        if sid == "privacy" and self._corporate():  # 회사 정책 안내는 '다음'이 확인이다(training_ack에는 남기지 않는다)
            s = self.c.settings
            if s.ai_provider not in s.corp_notice:
                s.corp_notice.append(s.ai_provider)
                self._save()
            self._record(sid, "done")
        elif sid and self._state_of(sid) == "done":
            self._record(sid, "done")
        self._advance()

    @Slot()
    def skip(self) -> None:
        """'나중에': 이 단계를 건너뛴다(설정에 남는다)."""
        sid = self.current
        if sid and sid != "finish" and self._state_of(sid) != "done":
            self._record(sid, "skipped")
        self._advance()

    @Slot()
    def back(self) -> None:
        self._go(self._idx - 1)

    # ---------------------------------------------------------------- 단계별 동작
    @Slot(str)
    def chooseProvider(self, pid: str) -> None:
        if any(p["id"] == pid for p in provider_list()) and pid != self.c.settings.ai_provider:
            self.c.settings.ai_provider = pid
            self._save()
            self.refreshCli()
            self.c.providerChanged()
            self.stepsChanged.emit()

    @Slot()
    def ackTraining(self) -> None:
        """'확인했습니다': 사용자가 학습 끄기 설정을 확인했다고 눌렀다(앱은 확인할 수 없다)."""
        s = self.c.settings
        if s.ai_provider not in s.training_ack:
            s.training_ack.append(s.ai_provider)
        self._record("privacy", "done")
        self._advance()

    @Slot()
    def openPrivacyLink(self) -> None:
        p = privacy_for(self.c.settings.ai_provider)
        if not p["terminal"]:
            self.c.openLink(p["url"])
            return
        try:
            from ..agent.backends.antigravity_cli import open_config_terminal

            open_config_terminal()
        except Exception as e:  # noqa: BLE001
            self.c.toast.emit("설정 화면을 열지 못했습니다: %s" % e)

    @Slot()
    def openPrivacyDoc(self) -> None:
        url = privacy_for(self.c.settings.ai_provider).get("doc_url") or ""
        if url:
            self.c.openLink(url)

    def _on_state(self) -> None:
        """로그인·브라우저 상태가 바뀌었을 때: 시작 판단, 화면 갱신. 단계는 저절로 넘어가지 않고 '다음' 단추만 켜진다."""
        if self._start_pending and not self.c._auth_text.startswith("확인 중"):
            self._decide_start()
            return
        self.stepsChanged.emit()

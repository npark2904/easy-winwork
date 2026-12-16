"""GUI 시나리오(별도 프로세스에서 실행: tests/test_app_ui.py가 부른다).

  python tests/ui_scenarios.py <이름>   → 성공하면 종료코드 0, 실패하면 예외와 함께 1.
Qt 화면은 offscreen(창을 띄우지 않음)으로 렌더링한다. overlay만 실제 창 플랫폼을 쓴다.
"""
from __future__ import annotations

import asyncio
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))
SCEN = sys.argv[1] if len(sys.argv) > 1 else "render"
if SCEN in ("overlay", "focus_real", "input_warning"):
    # 진짜 창이 필요한 장면: 시험 프로세스가 물려준 화면 없음(offscreen) 설정을 지운다(전체 시험에서 실측)
    os.environ.pop("QT_QPA_PLATFORM", None)
else:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.environ["QT_QUICK_BACKEND"] = "software"
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

from PySide6.QtCore import QCoreApplication, QMetaObject, QObject, Qt  # noqa: E402
from PySide6.QtQuickControls2 import QQuickStyle  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from easywinwork.agent import events as E  # noqa: E402
from easywinwork.agent.history import HistoryStore  # noqa: E402
from easywinwork.agent.settings import Settings  # noqa: E402
from easywinwork.agent.toolexec import Target, ToolExecutor  # noqa: E402
from easywinwork.agent.types import Event, Usage  # noqa: E402
from easywinwork.app.controller import ChatController  # noqa: E402
from easywinwork.app.main import App  # noqa: E402

QQuickStyle.setStyle("Basic")
app = QApplication([])
BAD_QML = ("TypeError", "ReferenceError", "unavailable", "is not a type", "Cannot ", "is not defined", "ReferenceError")


def pump(cond, timeout=10.0, what="조건"):
    t0 = time.time()
    while time.time() - t0 < timeout:
        QCoreApplication.processEvents()
        if cond():
            return
        time.sleep(0.01)
    raise AssertionError("시간 초과: " + what)


def make_gui(tmp: Path, **kw):
    ctl = ChatController(settings=Settings(**kw), store=HistoryStore(tmp / "h.db"), settings_path=tmp / "s.json",
                         rules_path=tmp / "rules.json")
    gui = App(controller=ctl, tray=False)
    gui.window.resize(1200, 800)
    return gui, ctl


def check_qml(gui):
    bad = [w for w in gui.qml_warnings if any(b in w for b in BAD_QML)]
    assert not bad, "QML 경고:\n" + "\n".join(bad[:8])


class FakeClient:
    def request(self, method, **p):
        return {}

    def call_tool(self, name, **a):
        return {"ok": True}


class FakeRunner:
    def __init__(self, script):
        self.script, self.seen, self.interrupted = script, [], False
        self.precise_seen: list[bool] = []

    async def start(self): ...

    async def send(self, text, images=None, precise=False):
        self.precise_seen.append(bool(precise))
        self.seen.append((text, images or []))
        await self.script(self, text, images or [])

    async def interrupt(self):
        self.interrupted = True

    async def close(self): ...


def install(ctl, runner):
    ctl.session.targets = [Target("mock", FakeClient(), "시험")]
    ctl.session.make_runner = lambda stream=True, **kw: runner
    ctl._target_title = "시험 대상"
    ctl.targetChanged.emit()


def kinds(ctl):
    return [it["kind"] for it in ctl.chat.items]


def find_item(item, name):
    """화면 항목 트리(childItems)에서 objectName으로 찾는다(리스트 항목 안은 findChild로 안 잡힌다)."""
    if item.objectName() == name:
        return item
    for ch in item.childItems():
        r = find_item(ch, name)
        if r is not None:
            return r
    return None


def shot(gui, name):
    out = os.environ.get("EWW_SHOT_DIR")
    if out:
        Path(out).mkdir(parents=True, exist_ok=True)
        gui.window.grabWindow().save(str(Path(out) / (name + ".png")))


# ---------------------------------------------------------------- 시나리오
def s_render(tmp):
    gui, ctl = make_gui(tmp)
    ctl.loadDemo()
    pump(lambda: False, 0.6) if False else None
    for _ in range(40):
        QCoreApplication.processEvents()
        time.sleep(0.02)
    img = gui.window.grabWindow()
    assert img.width() >= 1000 and not img.isNull()
    shot(gui, "demo")
    from PySide6.QtCore import QMetaObject, QObject, Qt as _Qt
    cv = gui.window.findChild(QObject, "chatView")
    QMetaObject.invokeMethod(cv, "toTop", _Qt.ConnectionType.DirectConnection)
    for _ in range(15):
        QCoreApplication.processEvents()
        time.sleep(0.02)
    shot(gui, "demo_top")
    ctl.setSetting("theme", "fluent")
    for _ in range(20):
        QCoreApplication.processEvents()
        time.sleep(0.02)
    shot(gui, "demo_top_fluent")
    ctl.togglePanel()
    for _ in range(20):
        QCoreApplication.processEvents()
        time.sleep(0.02)
    shot(gui, "panel_fluent")
    ctl.togglePanel()
    ctl.setSetting("theme", "dark")
    for _ in range(20):
        QCoreApplication.processEvents()
        time.sleep(0.02)
    shot(gui, "demo_dark")
    for th in ("dark", "fluent", "quiet"):  # 설정 창(입력칸·스위치·콤보)을 두 테마로
        ctl.setSetting("theme", th)
        dlg = gui.window.findChild(QObject, "settingsDlg")
        QMetaObject.invokeMethod(dlg, "open", _Qt.ConnectionType.DirectConnection)
        for _ in range(25):
            QCoreApplication.processEvents()
            time.sleep(0.02)
        shot(gui, "settings_" + th)
        QMetaObject.invokeMethod(dlg, "close", _Qt.ConnectionType.DirectConnection)
        for _ in range(10):
            QCoreApplication.processEvents()
            time.sleep(0.02)
    check_qml(gui)
    assert kinds(ctl) == ["user", "progress", "ai", "ask", "pick", "approve", "notice", "error"], kinds(ctl)
    ctl.shutdown()


def s_stream_history(tmp):
    gui, ctl = make_gui(tmp)

    async def script(r, text, images):
        io = ctl.io
        io.event(E.make(E.TOOL_START, name="get_state", args={}))
        io.event(E.make(E.TOOL_END, name="get_state", ok=True, elapsed=0.1, summary="ok"))
        for part in ("**안녕", "하세요** ", "\n\n| a | b |\n|---|---|\n| 1 | 2 |"):
            io.event(E.make(E.TEXT_DELTA, msg_id="m1", delta=part))
            await asyncio.sleep(0.05)
        io.event(E.make(E.TEXT_END, msg_id="m1"))
        io.event(E.make(E.USAGE_LIVE, input=80, output=10, calls=1))  # 요청 도중 사용량(F16)
        ans = await asyncio.to_thread(io.ask, "어느 쪽?", ["A", "B"])
        io.event(E.make(E.TEXT, text="선택: " + ans))
        io.event(Event("usage", {"turn": Usage(100, 50, 0, 20), "total": Usage(100, 50, 0, 20), "num_turns": 2}))

    runner = FakeRunner(script)
    runner.session_ref = "sess-1"  # CLI가 정한 대화 번호(이어받기용)
    install(ctl, runner)
    ctl.send("처음 요청입니다")
    assert ctl.busy
    pump(lambda: any(it["kind"] == "ask" for it in ctl.chat.items), what="질문 카드")
    # 스트리밍이 끝난 AI 말: 표 블록까지 만들어졌다
    ai = next(it for it in ctl.chat.items if it["kind"] == "ai")
    pump(lambda: ai["blocks"].rowCount() == 2, what="블록 2개(문단, 표)")
    assert ai["streaming"] is False
    assert ai["blocks"].index(1).data(ai["blocks"].roleNames() and [k for k, v in ai["blocks"].roleNames().items() if bytes(v) == b"btype"][0]) == "table"
    card = next(it for it in ctl.chat.items if it["kind"] == "ask")
    assert card["state"] == "active" and card["payload"]["options"] == ["A", "B"]
    shot(gui, "stream_ask")
    live = ctl.usageRows[0]
    assert live["label"] == "처리 중인 요청" and "입력 80" in live["text"] and "호출 1회" in live["text"], live
    changed = []
    ctl.usageChanged.connect(lambda: changed.append(1))
    ctl.answer(card["cardId"], "B")
    pump(lambda: not ctl.busy, what="요청 끝")
    assert changed  # 기록 직후 사용량 화면에 알린다(설정 창을 열어 둔 채로도 바뀜)
    assert card["state"] == "answered" and "B" in card["summary"]
    assert [it["text"] for it in ctl.chat.items if it["kind"] == "ai"][-1] == "선택: B"
    assert "footer" in kinds(ctl) and "새 입력 100 · 다시 읽음 50" in ctl.statusText  # 새로 읽은 것과 다시 읽은 것을 나눠 보인다(G3)
    # 사용 통계: 요청 한 건이 숫자로 기록되고 설정 창에 오늘·이번 달·전체가 나온다('이번 달 예상'은 없앰, F16)
    rows = ctl.usageRows
    assert [r["label"] for r in rows] == ["오늘", "이번 달", "전체", "최근 요청"], rows
    assert "다시 읽음 50" in rows[0]["text"]
    assert "모델 호출 2회" in rows[3]["text"] and "도구 0회" in rows[3]["text"]  # 지난 요청의 호출 수를 다시 볼 수 있다(G3)
    assert "요청 1회" in rows[0]["text"] and "새 입력 100" in rows[0]["text"] and "출력 20" in rows[0]["text"] and "원)" in rows[0]["text"]
    ctl.setSetting("usd_krw", 1500)
    assert ctl.settingsMap["usd_krw"] == 1500
    # 대화가 길어져도 앱은 띠·정리 단추를 띄우지 않는다(CLI가 스스로 정리, R2). 큰 사용량이 와도 대화는 그대로
    n_items = ctl.chat.rowCount()
    ctl._apply(Event("usage", {"turn": Usage(100000, 200000, 0, 100), "total": Usage(), "num_turns": 3}))
    assert not hasattr(ctl, "compactChat") and not hasattr(ctl, "contextLong")
    assert ctl.chat.rowCount() == n_items + 1 and kinds(ctl)[-1] == "footer"
    assert gui.window.findChild(QObject, "ctxBanner") is None
    assert "처음 요청입니다" in ctl._recap()
    # 진행 줄 하나, 실행 기록 하나
    assert kinds(ctl).count("progress") == 1 and ctl.runlog.rowCount() == 1 and ctl.runlog.items[0]["done"]
    # 대화 기록(암호화 저장소)에 남았고 제목이 붙었다
    assert ctl.convs.rowCount() == 1 and ctl.convs.items[0]["title"] == "처음 요청입니다"
    cid = ctl.convs.items[0]["id"]
    items = ctl._store.load(cid)
    assert [i["kind"] for i in items] == ["user", "tool", "ai", "card", "ai"], [i["kind"] for i in items]
    # 첫 대화의 CLI 대화 번호가 기록에 저장됐다(다음에 이어받기용, R2)
    assert ctl._store.cli_session(cid) == {"provider": ctl.settings.ai_provider, "id": "sess-1"}, ctl._store.cli_session(cid)
    # 이전 대화 열기 = 이어받기: 같은 CLI 대화 번호로 연결하고, 대화 글은 붙이지 않는다
    ctl.newChat()
    assert ctl.chat.rowCount() == 0 and not ctl.readOnly and ctl._cli_ref is None
    ctl.openConversation(cid)
    assert not ctl.readOnly and kinds(ctl) == ["user", "progress", "ai", "ask", "ai", "notice"], kinds(ctl)
    runner_r = FakeRunner(lambda r, t, i: asyncio.sleep(0))
    asked: list = []
    ctl.session.make_runner = lambda stream=True, **kw: (asked.append(kw.get("resume", "")), runner_r)[1]
    ctl.send("이어받는 요청")
    pump(lambda: not ctl.busy, what="이어받기 요청 끝")
    assert asked == ["sess-1"] and runner_r.seen[0][0] == "이어받는 요청", (asked, runner_r.seen[:1])
    # 이어받기가 안 되면(CLI 기록이 지워짐 등) 새 연결 + 이전 대화 글을 참고용으로 붙인다
    ctl.newChat()
    ctl.openConversation(cid)

    class NoResume(FakeRunner):
        async def start(self):
            raise RuntimeError("No conversation found")

    runner2 = FakeRunner(lambda r, t, i: asyncio.sleep(0))
    made = [NoResume(lambda r, t, i: asyncio.sleep(0)), runner2]
    ctl.session.make_runner = lambda stream=True, **kw: made.pop(0)
    ctl.send("이어서 하는 요청")
    pump(lambda: not ctl.busy, what="이어가기 요청 끝")
    seen = runner2.seen[0][0]
    assert "[이전 대화 기록" in seen and "처음 요청입니다" in seen and seen.rstrip().endswith("이어서 하는 요청"), seen[:200]
    assert "사용자: 이어서 하는 요청" not in seen  # 이번 요청은 기록에 중복해서 넣지 않는다
    assert any("이어받지 못해" in (it.get("text") or "") for it in ctl.chat.items)
    users = [i for i in ctl._store.load(cid) if i["kind"] == "user"]
    assert users[-1]["data"]["text"] == "이어서 하는 요청"  # 같은 대화에 이어 기록(뒤에 '이어받지 못해' 알림)
    assert ctl.convs.rowCount() == 1  # 새 대화가 생기지 않고 같은 대화에 이어 기록
    ctl.send("세 번째")  # 이미 연결돼 있으면 이전 글을 또 붙이지 않는다
    pump(lambda: not ctl.busy, what="세 번째 요청 끝")
    assert "[이전 대화 기록" not in runner2.seen[1][0]
    # 연결이 끊기면(터미널을 닫는 등) Runner를 버리고 다음 요청에서 다시 연결해 같은 CLI 대화를 이어받는다
    async def boom(r, t, i):
        raise ConnectionError("CLI 종료됨")
    runner3 = FakeRunner(boom)
    runner4 = FakeRunner(lambda r, t, i: asyncio.sleep(0))
    runners = [runner3, runner4]
    resumes: list = []
    ctl.session.make_runner = lambda stream=True, **kw: (resumes.append(kw.get("resume", "")), runners.pop(0))[1]
    ctl.core.put(("reset",))
    pump(lambda: ctl._runner is None, what="Runner 버림")
    ctl.send("끊길 요청")
    pump(lambda: not ctl.busy and any(it["kind"] == "error" for it in ctl.chat.items), what="연결 오류 표시")
    assert ctl._runner is None and ctl._need_seed
    ctl.send("다시 시도")
    pump(lambda: not ctl.busy and runner4.seen, what="재연결")
    assert resumes == ["", "sess-1"] and runner4.seen[0][0] == "다시 시도", (resumes, runner4.seen[:1])  # 이어받아 대화 글을 붙이지 않음
    # /clear: 화면 대화와 AI 기억을 비운다(새 대화와 같음)
    assert ctl.send("/clear") and ctl.chat.rowCount() == 0 and ctl._cli_ref is None
    ctl.openConversation(cid)
    for _ in range(20):
        QCoreApplication.processEvents()
        time.sleep(0.02)
    shot(gui, "history_resume")
    # 삭제
    ctl.deleteConversation(cid)
    assert ctl.convs.rowCount() == 0 and not ctl.readOnly
    check_qml(gui)
    ctl.shutdown()


def s_precise(tmp):
    """정밀 단추: 켜고 보낸 요청 하나만 정밀로 가고 자동으로 꺼진다. 답변마다 모델 표시, 모델별 사용 통계(요청 수는 1)."""
    gui, ctl = make_gui(tmp)

    async def script(r, text, images):
        ctl.io.event(Event("usage", {"turn": Usage(100, 0, 0, 10), "total": Usage(), "num_turns": 2,
                                     "by_model": {"claude-haiku-5-5": Usage(60, 0, 0, 5, 0.001), "claude-sonnet-5-5": Usage(40, 0, 0, 5, 0.01)},
                                     "models": ["claude-haiku-5-5", "claude-sonnet-5-5"]}))

    runner = FakeRunner(script)
    install(ctl, runner)
    root = gui.window.contentItem()
    btn = find_item(root, "btnPrecise")
    assert btn is not None and not ctl.precise and btn.property("primary") is False
    assert ctl.preciseModelLabel == "Sonnet 5.5"
    ctl.setPrecise(True)
    pump(lambda: btn.property("primary") is True, what="정밀 단추 켜짐 표시")
    ctl.send("어려운 요청")
    pump(lambda: not ctl.busy, what="요청 끝")
    assert runner.precise_seen == [True] and not ctl.precise, "보낸 뒤 자동으로 꺼져야 함"
    pump(lambda: btn.property("primary") is False, what="정밀 단추 꺼짐 표시")
    foot = [it["text"] for it in ctl.chat.items if it["kind"] == "footer"][-1]
    assert "모델 Haiku 5.5 → Sonnet 5.5" in foot, foot
    ctl.send("쉬운 요청")
    pump(lambda: not ctl.busy and len(runner.precise_seen) == 2, what="두 번째 요청 끝")
    assert runner.precise_seen == [True, False]
    rows = {r["label"]: r["text"] for r in ctl.usageRows}
    assert "요청 2회" in rows["오늘"], rows  # 모델이 둘이어도 요청 수는 요청 수대로
    assert "Sonnet 5.5 2회" in rows["모델별(이번 달)"] and "Haiku 5.5 2회" in rows["모델별(이번 달)"], rows
    ctl.setSetting("model_precise", "claude-opus-5-5")
    assert ctl.settingsMap["model_precise"] == "claude-opus-5-5" and ctl.preciseModelLabel == "Opus 5.5"
    ctl.setSetting("auto_escalate", True)
    assert ctl.settingsMap["auto_escalate"] is True
    check_qml(gui)
    ctl.shutdown()


def s_stop(tmp):
    gui, ctl = make_gui(tmp)
    got = {}

    async def script(r, text, images):
        got["ans"] = await asyncio.to_thread(ctl.io.approve, "등록할까요?", ["a: 1"])

    runner = FakeRunner(script)
    install(ctl, runner)
    ctl.send("등록해줘")
    pump(lambda: any(it["kind"] == "approve" for it in ctl.chat.items), what="승인 카드")
    card = next(it for it in ctl.chat.items if it["kind"] == "approve")
    ctl.stop()
    pump(lambda: not ctl.busy, what="중지 후 종료")
    assert got["ans"][0] is False and card["state"] == "cancelled"
    assert runner.interrupted
    ctl.shutdown()


def s_stop_while_connecting(tmp):
    """AI에 연결하는 사이(보내기 직후) 중지하면 요청을 보내지 않는다."""
    gui, ctl = make_gui(tmp)

    async def script(r, text, images): ...

    runner = FakeRunner(script)

    async def slow_start():
        await asyncio.sleep(0.8)

    runner.start = slow_start
    install(ctl, runner)
    ctl.send("등록해줘")
    ctl.stop()
    pump(lambda: not ctl.busy, what="중지 후 종료")
    assert runner.seen == [], runner.seen
    ctl.send("다시 해줘")  # 다음 요청은 정상으로 간다
    pump(lambda: not ctl.busy and runner.seen, what="다음 요청")
    assert [t for t, _ in runner.seen][-1].endswith("다시 해줘")
    ctl.shutdown()


def s_settings_during_work(tmp):
    """작업 중에 저장한 설정은 끝난 뒤 새 AI 연결에 반영되고, 작업 중인 대화는 지울 수 없다."""
    import threading as _t

    gui, ctl = make_gui(tmp)
    gate = _t.Event()

    async def script(r, text, images):
        await asyncio.to_thread(gate.wait, 10)

    made = []
    runner = FakeRunner(script)
    install(ctl, runner)
    ctl.session.make_runner = lambda stream=True, **kw: made.append(1) or runner
    ctl.send("첫 요청")
    pump(lambda: ctl.busy and made, what="작업 시작")
    ctl.applySettings()
    toasts = []
    ctl.toast.connect(toasts.append)
    conv = ctl._conv_id
    ctl.deleteConversation(conv)
    assert ctl._conv_id == conv and any("지울 수 없습니다" in t for t in toasts)
    gate.set()
    pump(lambda: not ctl.busy, what="끝")
    ctl.send("둘째 요청")
    pump(lambda: not ctl.busy and len(runner.seen) == 2, what="둘째 요청")
    assert len(made) == 2  # 끝난 뒤 연결을 새로 만들었다
    ctl.shutdown()


def _find_item(item, name):
    """화면 항목 트리에서 objectName이 같은 첫 항목(목록 안 카드는 findChild로 안 찾힌다)."""
    if item.objectName() == name:
        return item
    for c in item.childItems():
        r = _find_item(c, name)
        if r is not None:
            return r
    return None


def _click_item(gui, item):
    """화면 항목의 가운데를 마우스 왼쪽 단추로 누른다."""
    from PySide6.QtCore import QPointF
    from PySide6.QtTest import QTest

    p = item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()
    QTest.mouseClick(gui.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)
    QCoreApplication.processEvents()


def s_approve_choices(tmp):
    """승인 카드의 거절 선택지: 고쳐서 다시(글은 선택) / 이 동작만 건너뛰기 / 작업 중단(앱이 바로 멈춤)."""
    from PySide6.QtCore import QObject

    gui, ctl = make_gui(tmp)
    got = []

    async def script(r, text, images):
        for kind in ("action", "plan", "rule", "action"):
            got.append(await asyncio.to_thread(ctl.io.approve, "진행할까요?", ["a: 1"], kind))
            if got[-1][1] and getattr(got[-1][1], "kind", "") == "stop":
                return

    runner = FakeRunner(script)
    install(ctl, runner)
    ctl.send("등록해줘")

    def card(n):
        pump(lambda: sum(it["kind"] == "approve" for it in ctl.chat.items) == n, what="승인 카드 %d" % n)
        for _ in range(30):
            QCoreApplication.processEvents(); time.sleep(0.01)
        items = []

        def walk(i):
            if i.objectName() == "approveYes" and i.isVisible():
                items.append(i.parentItem())
            for c in i.childItems():
                walk(c)

        walk(gui.window.contentItem())
        assert len(items) == 1
        return items[0]

    def click(btn):
        QMetaObject.invokeMethod(btn, "click", Qt.ConnectionType.DirectConnection)
        for _ in range(10):
            QCoreApplication.processEvents()

    def shown(row):
        return [n for n in ("approveNo", "approveFix", "approveSkip", "approveStop") if _find_item(row, n).isVisible()]

    row = card(1)
    assert shown(row) == ["approveFix", "approveSkip", "approveStop"]
    check_qml(gui)
    click(_find_item(row, "approveFix"))
    why = _find_item(gui.window.contentItem(), "approveWhy")
    why.setProperty("text", "접수일이 틀림")
    click(_find_item(gui.window.contentItem(), "approveSendFix"))
    row = card(2)
    assert got[0] == (False, "접수일이 틀림") and got[0][1].kind == "fix"
    assert shown(row) == ["approveFix", "approveStop"]
    click(row.childItems()[0] if row.childItems()[0].objectName() == "approveYes" else _find_item(row, "approveYes"))
    row = card(3)
    assert got[1] == (True, "") and shown(row) == ["approveNo"]
    click(_find_item(row, "approveNo"))
    row = card(4)
    assert got[2] == (False, "") and got[2][1].kind == ""
    click(_find_item(row, "approveStop"))
    pump(lambda: not ctl.busy, what="중단 후 종료")
    assert got[3][1].kind == "stop" and runner.interrupted
    assert any("작업 중단" in (it.get("summary") or "") for it in ctl.chat.items if it["kind"] == "approve")

    # '새 내용' 단추: 조금 올린 정도로는 뜨지 않고, 멀리 올리면 뜬다
    for i in range(60):
        ctl._add(kind="notice", level="info", text="줄 %d" % i)
    view = gui.window.findChild(QObject, "chatView")
    lst = _find_item(view, "chatList")
    btn = _find_item(view, "newContent")

    def scroll_up(px):
        QMetaObject.invokeMethod(lst, "positionViewAtEnd")
        for _ in range(20):
            QCoreApplication.processEvents(); time.sleep(0.01)
        lst.setProperty("contentY", lst.property("contentY") - px)
        QMetaObject.invokeMethod(lst, "movementEnded")
        for _ in range(10):
            QCoreApplication.processEvents()

    scroll_up(100)
    assert not btn.isVisible(), view.property("fromBottom")
    scroll_up(600)
    assert btn.isVisible() and view.property("stick") is False, view.property("fromBottom")
    ctl.shutdown()


def s_progress_cards(tmp):
    """F11: 도구 실행 중에 승인·질문 카드가 떠도 그 도구가 끝나면 단계가 끝남으로 바뀌고,
    끝남 소식이 없는 단계는 요청이 끝날 때 '중단'으로 끝난다. F12: 긴 코드는 높이 제한 상자 안에."""
    gui, ctl = make_gui(tmp)
    code = ["    x = %d" % i for i in range(60)]

    async def script(r, text, images):
        io = ctl.io
        io.event(E.make(E.TOOL_START, name="xl_run", args={}))
        await asyncio.to_thread(io.approve, "코드를 실행할까요?", ["대상: 시험", "하는 일: 값 넣기", "아래 코드를 실행합니다:"] + code + ["실행 전 사본을 만듭니다."])
        io.event(E.make(E.TOOL_END, name="xl_run", ok=True, elapsed=0.5, summary="ok"))
        io.event(E.make(E.TOOL_START, name="get_state", args={}))
        await asyncio.to_thread(io.ask, "어느 쪽?", ["A", "B"])
        io.event(E.make(E.TOOL_START, name="set_fields", args={}))  # 끝남 소식 없이 요청이 끝난다

    runner = FakeRunner(script)
    install(ctl, runner)
    ctl.send("해줘")
    pump(lambda: any(it["kind"] == "approve" for it in ctl.chat.items), what="승인 카드")
    for _ in range(30):
        QCoreApplication.processEvents(); time.sleep(0.01)
    box = _find_item(gui.window.contentItem(), "approveCode")
    assert box is not None and box.isVisible() and 0 < box.height() <= 222, box.height() if box else None
    flick = _find_item(box, "approveCodeFlick")
    assert flick.property("contentHeight") > flick.height()  # 안쪽에서 스크롤된다
    card = next(it for it in ctl.chat.items if it["kind"] == "approve")
    ctl.decide(card["cardId"], True, "")
    pump(lambda: any(it["kind"] == "ask" for it in ctl.chat.items), what="질문 카드")
    ask = next(it for it in ctl.chat.items if it["kind"] == "ask")
    ctl.answer(ask["cardId"], "A")
    pump(lambda: not ctl.busy, what="요청 끝")
    steps = [s for it in ctl.chat.items if it["kind"] == "progress" for s in it["steps"]]
    assert [s["name"] for s in steps] == ["xl_run", "get_state", "set_fields"], steps
    assert all(s["done"] for s in steps), steps
    assert steps[0]["ok"] is True and not steps[0].get("stopped")  # 카드가 떴어도 끝남 소식으로 끝났다
    assert steps[1].get("stopped") and steps[2].get("stopped")
    assert all(it["done"] for it in ctl.runlog.items)
    check_qml(gui)
    ctl.shutdown()


def s_attach_twice(tmp):
    """F14: 연결 중에 같은 창을 다시 골라도 연결은 한 번(알림 없음), 그동안 뼈대 칩, 끝나면 진짜 칩 하나. 걸린 시간은 기록 파일에."""
    import threading as _t

    from easywinwork.app import controller as C

    C.ATTACH_LOG = tmp / "attach.jsonl"
    gui, ctl = make_gui(tmp)
    gate, calls = _t.Event(), []

    def slow_add(hwnd, app, elevated=False, name=None, title_hint="", access="write"):
        calls.append(hwnd)
        ctl.session.attach_timing[int(hwnd)] = {"워커 띄우기": 0.1}
        gate.wait(10)
        ctl.session.targets.append(Target("메모장 — notepad", FakeClient(), "시험", generic=True, hwnd=int(hwnd), title="메모장"))
        return {"name": "메모장 — notepad", "access": access, "generic": True, "adapter": "접근성(UIA)"}

    ctl.session.add_target = slow_add
    toasts = []
    ctl.toast.connect(toasts.append)
    n_items = ctl.chat.rowCount()
    hw = 4242
    ctl._is_alive = lambda h: True  # 가짜 창 번호를 '닫힌 창'으로 정리하지 않게
    ctl.attachWindow(hw, "Notepad", "메모장")
    ctl.attachWindow(hw, "Notepad", "메모장")  # 두 번째 시도: 조용히 거절
    for _ in range(30):
        QCoreApplication.processEvents(); time.sleep(0.01)
    assert ctl.attachingHwnds == [hw] and len(ctl.attaching) == 1
    sk = _find_item(gui.window.contentItem(), "winChipLoading")
    assert sk is not None and sk.isVisible()
    gate.set()
    pump(lambda: not ctl.attachingHwnds, what="연결 끝")
    for _ in range(20):
        QCoreApplication.processEvents(); time.sleep(0.01)
    assert calls == [hw], calls
    assert [r["name"] for r in ctl.use.items] == ["메모장 — notepad"], (ctl.use.items, ctl.session.targets,
                                                                     [it.get("text") for it in ctl.chat.items])
    assert _find_item(gui.window.contentItem(), "winChipLoading") is None
    assert not toasts and not any(it["kind"] == "error" for it in ctl.chat.items[n_items:])
    import json as _j
    rec = _j.loads((tmp / "attach.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert rec["stages"] == {"워커 띄우기": 0.1} and rec["secs"] >= 0
    check_qml(gui)
    ctl.shutdown()


def s_attach(tmp):
    from openpyxl import Workbook

    gui, ctl = make_gui(tmp)
    seen = {}

    async def script(r, text, images):
        seen["text"], seen["images"] = text, images

    runner = FakeRunner(script)
    install(ctl, runner)
    wb = Workbook()
    wb.active.append(["Style No", "수량"])
    wb.active.append(["TEST-009", 3])
    x = tmp / "접수.xlsx"
    wb.save(x)
    from PySide6.QtGui import QColor, QImage
    img = QImage(40, 30, QImage.Format.Format_RGB32)
    img.fill(QColor("red"))
    png = tmp / "화면.png"
    img.save(str(png))
    bad = tmp / "악성.exe"
    bad.write_bytes(b"x")
    toasts = []
    ctl.toast.connect(toasts.append)
    ctl.addFiles([str(x), str(png), str(bad)])
    assert ctl.attach.rowCount() == 2 and any("지원하지 않는" in t for t in toasts)
    pump(lambda: all(a["state"] == "준비됨" for a in ctl.attach.items), what="첨부 읽기")
    # 첨부 목록이 화면에 보이고, ×로 지울 수 있다
    root = gui.window.contentItem()
    pump(lambda: _find_item(root, "attachList").isVisible(), 3, "첨부 목록 표시")
    ctl.addFiles([str(x)])
    pump(lambda: ctl.attach.rowCount() == 3 and all(a["state"] == "준비됨" for a in ctl.attach.items), what="셋째 첨부")
    _click_item(gui, _find_item(root, "attachRemove"))  # 첫 첨부의 ×
    pump(lambda: ctl.attach.rowCount() == 2, 3, "첨부 빼기")
    assert [a["name"] for a in ctl.attach.items] == ["화면.png", "접수.xlsx"]
    ctl.removeAttachment(1)
    ctl.removeAttachment(0)
    pump(lambda: not _find_item(root, "attachList").isVisible(), 3, "비면 목록 숨김")
    ctl.addFiles([str(x), str(png)])
    pump(lambda: all(a["state"] == "준비됨" for a in ctl.attach.items), what="첨부 다시 읽기")
    pump(lambda: _find_item(root, "attachList").isVisible(), 3, "첨부 목록 다시 표시")
    ctl.previewAttachment(0)
    ctl.send("첨부 보고 접수해줘")
    pump(lambda: not ctl.busy, what="요청 끝")
    # 새 방식: 요청에는 사용자의 글만 가고(내용 주입 없음), 파일은 작업 폴더에 복사돼 목록으로만 알려진다
    assert seen["text"] == "첨부 보고 접수해줘" and not seen["images"]
    st = ctl.session.attach_store
    assert [it.stored for it in st.items] == ["att1.xlsx", "att2.png"] and all(it.path.exists() for it in st.items)
    man = st.manifest(st.items)
    assert "접수.xlsx" in man and "TEST-009" not in man and "내용은 아직 읽지 않았습니다" in man
    desc, imgs = st.view(2)
    assert imgs and imgs[0][0] == "image/png"
    assert ctl.attach.rowCount() == 0
    user = next(it for it in ctl.chat.items if it["kind"] == "user")
    assert user["attachments"] == ["접수.xlsx", "화면.png"]
    check_qml(gui)
    ctl.shutdown()


def s_export(tmp):
    """AI의 export_file → 확인 카드 → 저장 창(UI 스레드) → 사용자가 고른 위치에 복사."""
    import threading

    from PySide6.QtWidgets import QFileDialog

    from easywinwork.agent.attach_store import AttachmentStore
    from easywinwork.agent.pyrun import PythonRunner
    from easywinwork.agent.toolexec import ToolExecutor

    gui, ctl = make_gui(tmp)
    store = AttachmentStore(tmp / "work")
    (store.root / "out" / "결과.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    ex = ToolExecutor([], ctl.io, catalogs=ctl.session.catalogs())
    ex.store, ex.runner = store, PythonRunner(store.root)
    dest = tmp / "고른곳.csv"
    asked = []

    def fake_dialog(parent, caption, path, *a, **k):
        asked.append(Path(path).name)
        return str(dest), ""

    QFileDialog.getSaveFileName = staticmethod(fake_dialog)
    box = {}
    t = threading.Thread(target=lambda: box.update(out=ex.run("export_file", {"file": "out/결과.csv"})))
    t.start()
    pump(lambda: any(it["kind"] == "approve" for it in ctl.chat.items), what="저장 확인 카드")
    card = next(it for it in ctl.chat.items if it["kind"] == "approve")
    assert "결과.csv" in str(card["payload"])
    ctl.decide(card["cardId"], True, "")
    pump(lambda: not t.is_alive(), what="저장 끝")
    assert asked == ["결과.csv"] and dest.read_text(encoding="utf-8") == "a,b\n1,2\n"
    assert '"saved": true' in box["out"].text
    check_qml(gui)
    ctl.shutdown()


def s_attach_pdf(tmp):
    """스캔 PDF를 첨부하면 쪽 그림이 AI 요청에 실리고 미리보기에 첫 쪽 그림이 나온다."""
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QColor, QImage

    from pdf_builder import build_pdf

    gui, ctl = make_gui(tmp)
    seen = {}

    async def script(r, text, images):
        seen["text"], seen["images"] = text, images

    install(ctl, FakeRunner(script))
    img = QImage(2400, 3200, QImage.Format.Format_RGB888)  # 큰 스캔: 줄여서 보내야 함
    img.fill(QColor(240, 240, 255))
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "JPEG")
    pdf = tmp / "스캔.pdf"
    pdf.write_bytes(build_pdf([{"image": ("jpeg", 2400, 3200, bytes(buf.data()))}]))
    ctl.addFiles([str(pdf)])
    pump(lambda: all(a["state"] == "준비됨" for a in ctl.attach.items) and ctl.attach.rowCount() == 1, what="첨부 읽기")
    previews = []
    ctl.previewReady.connect(previews.append)
    ctl.previewAttachment(0)
    pump(lambda: previews, 3, "미리보기")
    assert previews[0]["imageId"], "스캔 PDF 첫 쪽 그림이 미리보기에 없음"
    assert any("스캔본" in n for n in previews[0]["notes"])
    ctl.send("이 접수요청서를 읽어 줘")
    pump(lambda: not ctl.busy, what="요청 끝")
    assert not seen["images"]  # 쪽 그림은 AI가 view_attachment로 요청할 때만 간다
    st = ctl.session.attach_store
    assert "글자 없음" in st.manifest(st.items) or "스캔" in st.manifest(st.items)
    desc, imgs = st.view(1)
    assert len(imgs) == 1
    sent = QImage.fromData(__import__("base64").b64decode(imgs[0][1]))
    assert max(sent.width(), sent.height()) <= 1568, "큰 스캔 그림을 줄이지 않고 보냄"
    check_qml(gui)
    ctl.shutdown()


def _real_worker(tmp, drop=("Style No",)):
    """MockApp + 워커(지도에서 칸 하나를 지운 화면 지도). (mock, client, appmap 경로)"""
    from conftest import MockApp
    from test_pick_worker import trimmed_map
    from easywinwork.automation.client import launch_worker

    mock = MockApp(tmp)
    amap = trimmed_map(tmp, drop)
    client = launch_worker("normal", str(amap), hotkey=False)
    client.request("attach", hwnd=mock.frame)
    return mock, client


def s_pick(tmp):
    """AI가 pick_target을 부르고, 사용자가 후보를 고르거나 캡처를 찍으면 이름 없는 칸을 쓸 수 있다."""
    import json

    mock, client = _real_worker(tmp)
    gui, ctl = make_gui(tmp)
    try:
        execu = ToolExecutor([Target("mock", client, "모의")], ctl.io)
        out = {}

        async def script(r, text, images):
            out["r1"] = await asyncio.to_thread(execu.run, "pick_target",
                                                {"question": "'스타일 번호' 칸이 어디인가요?", "query": "Style No", "kind": "field"})
            if text.startswith("점"):
                out["r2"] = await asyncio.to_thread(execu.run, "set_field", {"field": out["name"], "value": "TEST-777"})

        runner = FakeRunner(script)
        install(ctl, runner)
        ctl.session.targets = [Target("mock", client, "모의")]

        # (1) 후보 목록에서 고르기
        ctl.send("후보로 고르기")
        pump(lambda: any(it["kind"] == "pick" for it in ctl.chat.items), 20, "지정 카드")
        card = next(it for it in ctl.chat.items if it["kind"] == "pick")
        pl = card["payload"]
        assert pl["candidates"] and pl["shot"]["id"] and len(pl["shot"]["src_size"]) == 2
        assert not any(c.get("secret") for c in pl["candidates"])
        shot(gui, "pick_card")
        unmapped = [c for c in pl["candidates"] if not c["mapped"]]
        assert unmapped, "지도에서 지운 칸이 후보에 있어야 함"
        target_c = next(c for c in unmapped if c["kind"] in ("edit", "combo") and c.get("near") is not None) \
            if any(c.get("near") for c in unmapped) else unmapped[0]
        ctl.pickCandidate(card["cardId"], target_c["id"], "스타일번호", False)
        pump(lambda: not ctl.busy, 20, "요청 끝")
        r1 = json.loads(out["r1"].text)
        assert r1["status"] == "picked" and r1["field"] == "스타일번호" and r1.get("temporary"), r1
        # AI에게 좌표·핸들이 새지 않았다
        assert "rect" not in out["r1"].text and "hwnd" not in out["r1"].text
        # 임시 칸으로 실제 입력 → 다시 읽어 검증
        res = client.call_tool("set_field", field="스타일번호", value="TEST-555")
        assert res.get("ok", True) and res.get("verified", True), res
        assert client.call_tool("read_field", field="스타일번호")["value"] == "TEST-555"

        # (2) 캡처 위 좌표로 지정 → 확인 질문 → 맞습니다
        client.request("clear_temp")  # 앞에서 등록한 임시 칸을 지워 다시 "지도에 없는 칸" 상태로
        out.clear()
        ctl.send("점으로 고르기")
        pump(lambda: sum(1 for it in ctl.chat.items if it["kind"] == "pick") == 2, 20, "두 번째 지정 카드")
        card2 = [it for it in ctl.chat.items if it["kind"] == "pick"][1]
        c2 = next(c for c in card2["payload"]["candidates"] if c["mapped"] is False)
        cx, cy = (c2["rect"][0] + c2["rect"][2]) // 2, (c2["rect"][1] + c2["rect"][3]) // 2
        out["name"] = "점으로지정칸"
        ctl.pickPoint(card2["cardId"], cx, cy, "점으로지정칸", False)
        pump(lambda: any(it["kind"] == "ask" and "맞나요" in it["payload"]["question"] for it in ctl.chat.items), 20, "확인 질문")
        ask = next(it for it in ctl.chat.items if it["kind"] == "ask")
        ctl.answer(ask["cardId"], "맞습니다")
        pump(lambda: not ctl.busy, 20, "요청 끝")
        r1 = json.loads(out["r1"].text)
        assert r1["status"] == "picked" and r1["field"] == "점으로지정칸", r1
        assert json.loads(out["r2"].text).get("ok", True)

        # (3) 해당 없음 → 추측하지 말라는 안내
        out.clear()
        ctl.send("해당 없음")
        pump(lambda: sum(1 for it in ctl.chat.items if it["kind"] == "pick") == 3, 20, "세 번째 카드")
        card3 = [it for it in ctl.chat.items if it["kind"] == "pick"][2]
        ctl.pickNone(card3["cardId"])
        pump(lambda: not ctl.busy, 20, "요청 끝")
        assert json.loads(out["r1"].text)["status"] == "none"
        check_qml(gui)
    finally:
        ctl.shutdown()
        client.close()
        mock.close()


def s_overlay(tmp):
    """실제 화면 덮개: 마우스를 올린 칸이 강조되고, 클릭이 대상 프로그램에 전달되지 않는다."""
    import ctypes

    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    from easywinwork.app.overlay import LivePicker

    if not ctypes.windll.user32.GetSystemMetrics(80):  # SM_CMONITORS
        print("모니터 없음: 건너뜀")
        return
    mock, client = _real_worker(tmp, drop=())
    try:
        before = mock.dump()["model"]
        cands = client.request("pick_candidates", query="접수일자", kind="field")["candidates"]
        c = next(x for x in cands if x["id"] == "m:접수일자")
        cx, cy = (c["rect"][0] + c["rect"][2]) // 2, (c["rect"][1] + c["rect"][3]) // 2
        lp = LivePicker(client)
        got = []
        lp.picked.connect(lambda x, y: got.append((x, y)))
        lp.start()
        ov = lp.overlay
        pump(lambda: ov.isVisible(), 5, "덮개 표시")
        ctypes.windll.user32.SetCursorPos(cx, cy)
        pump(lambda: ov.highlight is not None and ov.highlight[0] <= cx <= ov.highlight[2], 8, "강조 테두리")
        hl = ov.highlight
        assert abs(hl[0] - c["rect"][0]) <= 3 and abs(hl[1] - c["rect"][1]) <= 3, (hl, c["rect"])
        QTest.mouseClick(ov, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(5, 60))
        pump(lambda: got, 5, "클릭 결과")
        assert c["rect"][0] <= got[0][0] <= c["rect"][2] and c["rect"][1] <= got[0][1] <= c["rect"][3], (got, c["rect"])
        time.sleep(0.3)
        assert mock.dump()["model"] == before, "덮개 클릭이 대상 프로그램에 전달됨"
        # Esc 취소
        lp2 = LivePicker(client)
        cancelled = []
        lp2.cancelled.connect(lambda: cancelled.append(1))
        lp2.start()
        pump(lambda: lp2.overlay.isVisible(), 5)
        QTest.keyClick(lp2.overlay, Qt.Key.Key_Escape)
        pump(lambda: cancelled, 5, "취소")
    finally:
        client.close()
        mock.close()


def s_focus(tmp):
    """도구가 시작되면 칸 위치를 받아 대상 창 위에 입력 투명 강조 상자를 띄우고, 끝나면 지운다. 설정이 꺼지면 요청하지 않는다."""
    from PySide6.QtCore import Qt

    asked = []

    class Client(FakeClient):
        def control(self, method, **p):
            asked.append((method, p))
            return {"boxes": [{"rect": [100, 120, 300, 150], "label": "접수바이어"}], "frame": 1,
                    "frame_rect": [50, 50, 900, 700], "exposed": True}

    gui, ctl = make_gui(tmp)
    ctl.session.targets = [Target("mock", Client(), "시험")]
    hint = {"fields": ["접수바이어"], "program": None}
    ctl._on_tool_start({"name": "set_field", "args": {"field": "접수바이어"}, "focus": hint})
    pump(lambda: ctl._focus is not None and ctl._focus.boxes, 5, "강조 상자")
    assert asked and asked[0][0] == "focus_rects" and asked[0][1]["hint"] == {"fields": ["접수바이어"]}, asked
    f = ctl._focus
    assert f.boxes[0]["label"] == "접수바이어" and f.area == (50, 50, 900, 700)
    assert f.windowFlags() & Qt.WindowType.WindowTransparentForInput, "입력 투명이 아님(클릭을 가로챔)"
    assert f.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus
    ctl._on_tool_end({"name": "set_field", "ok": True, "elapsed": 0.1})
    pump(lambda: f.isVisible(), 1, "아직 보임")
    pump(lambda: not f.isVisible(), 3, "끝난 뒤 숨김")
    # 가려진 대상(exposed=False)이면 표시하지 않는다
    Client.control = lambda self, method, **p: {"boxes": [], "frame": 1, "exposed": False}
    ctl._on_tool_start({"name": "set_field", "args": {}, "focus": hint})
    pump(lambda: False, 0.4) if False else [QCoreApplication.processEvents() or time.sleep(0.02) for _ in range(30)]
    assert not f.isVisible()
    # 설정이 꺼지면 워커에 묻지도 않는다
    n = len(asked)
    ctl.setSetting("highlight_active", False)
    ctl._on_tool_start({"name": "set_field", "args": {}, "focus": hint})
    [QCoreApplication.processEvents() or time.sleep(0.02) for _ in range(20)]
    assert len(asked) == n
    check_qml(gui)
    ctl.shutdown()


def s_window_mode(tmp):
    """사용 중인 창 칩: 브라우저는 '웹 모드/일반 모드' 표시가 붙고, '사용 중인 창' 글자가 창이 생기면 보인다."""
    from easywinwork.agent.toolexec import Target

    gui, ctl = make_gui(tmp)
    root = gui.window.contentItem()
    client = FakeClient()
    ctl.session.targets.extend([
        Target("문서 — Chrome", client, "d", generic=True, browser="chrome", title="문서", hwnd=1),
        Target("웹 브라우저", client, "d", generic=True, web=True, title="웹"),
        Target("계산기", client, "d", generic=True, title="계산기"),
    ])
    ctl._refresh_use()
    assert [r["mode"] for r in ctl.use.items] == ["screen", "web", ""]

    def shown():
        found = []

        def walk(i):
            if i.objectName() == "chipMode" and i.isVisible():
                found.append(next(c.property("text") for c in i.childItems() if c.property("text")))
            for c in i.childItems():
                walk(c)

        walk(root)
        return found

    pump(lambda: shown() == ["일반 모드", "웹 모드"], 3, "모드 표시")
    if os.environ.get("EWW_SHOT"):
        for _ in range(30):
            QCoreApplication.processEvents(); time.sleep(0.01)
        gui.window.grabWindow().save(os.environ["EWW_SHOT"])
    asked, kept = [], []
    ctl._my_browser_flow = lambda win, force=False, access="write": asked.append(win.hwnd) or kept.append((force, access)) or True
    ctl.connectWeb("계산기")
    ctl.connectWeb("문서 — Chrome")
    assert asked == [1] and kept == [(True, "write")]  # 지금 권한 그대로, '나중에'를 골랐어도 다시 안내
    # 읽기만인 일반 모드 브라우저에서 '조작'을 고르면 권한을 바로 바꾸지 않고 웹 모드 연결로 보낸다
    ctl.session.set_access("문서 — Chrome", "read")
    ctl.setAccess("문서 — Chrome", "write")
    assert asked == [1, 1] and ctl.session.find_target("문서 — Chrome").access == "read"
    asked.pop()
    # '@'로 고른 창(useWindow)도 조작이면 '창 추가'와 같은 브라우저 연결 절차를 거친다
    ctl.openwins.append({"hwnd": 9, "title": "Jira - Chrome", "exe": "chrome.exe", "cls": "Chrome_WidgetWin_1",
                         "elevated": False, "label": "Jira"})
    attached = []
    ctl.attachWindow = lambda *a: attached.append(a)
    ctl.useWindow(9, "write")
    assert asked == [1, 9] and not attached
    ctl.useWindow(9, "read")  # 읽기는 연결 절차 없이 바로 붙인다
    assert asked == [1, 9] and len(attached) == 1
    check_qml(gui)
    ctl.session.targets.clear()
    ctl.shutdown()


def s_input_warning(tmp):
    """실제 창 플랫폼: 워커가 실제 입력 중이라고 하면 '건드리지 마세요' 띠가 뜨고, 띠는 클릭·포커스를 가로채지 않는다."""
    import ctypes
    import ctypes.wintypes as wt

    from easywinwork.automation import win32 as w

    if not ctypes.windll.user32.GetSystemMetrics(80):
        print("모니터 없음: 건너뜀")
        return

    class Worker:
        state = {"active": False, "seq": 0}

        def control(self, method, **p):
            assert method == "real_input_state"
            return dict(self.state)

        def close(self):
            pass

    gui, ctl = make_gui(tmp)
    worker = Worker()
    ctl.session.clients.append(worker)
    ctl._busy = True
    ctl.WARNING_LINGER = 0.4
    for _ in range(20):
        QCoreApplication.processEvents(); time.sleep(0.01)
    assert ctl._warning is None
    fg = w.fg()
    worker.state = {"active": True, "seq": 1}
    pump(lambda: ctl._warning is not None and ctl._warning.isVisible(), 3, "띠 표시")
    for _ in range(30):
        QCoreApplication.processEvents(); time.sleep(0.01)
    assert w.fg() == fg, "띠가 포커스를 가져갔다"
    bar = ctl._warning.bars[0]
    r = wt.RECT()
    ctypes.windll.user32.GetWindowRect(int(bar.winId()), ctypes.byref(r))
    under = w.WindowFromPoint(w.POINT((r.left + r.right) // 2, (r.top + r.bottom) // 2))
    assert w.root_of(under) != int(bar.winId()), "띠가 클릭을 가로챈다"
    if os.environ.get("EWW_SHOT"):
        bar.grab().save(os.environ["EWW_SHOT"])
    worker.state = {"active": False, "seq": 1}
    pump(lambda: ctl._warning is None, 3, "띠 사라짐")
    # 확인 사이에 짧게 끝난 입력(seq만 바뀜)도 알린다
    worker.state = {"active": False, "seq": 2}
    pump(lambda: ctl._warning is not None, 3, "짧은 입력도 표시")
    ctl.shutdown()


def s_focus_real(tmp):
    """실제 창 플랫폼: MockApp의 칸 위치를 받아 상자를 띄우고, 그 위에서도 대상 창이 가려지지 않은 것으로 보이며, 클릭이 통과한다."""
    import ctypes

    from easywinwork.automation import win32 as w

    if not ctypes.windll.user32.GetSystemMetrics(80):
        print("모니터 없음: 건너뜀")
        return
    mock, client = _real_worker(tmp, drop=())
    try:
        # '가려지지 않음' 판정은 화면 맨 위 창에 달려 있다: 시험이 띄운 모의 창이 다른 창(앞 시험이 남긴 창, 바탕 화면의 창) 아래에
        # 깔려 있으면 실패한다(전체 시험에서 실측). 활성화하지 않고 Z 순서만 맨 위로 올린다(맨 위 고정 → 해제). 모의 창만 건드린다
        u32 = ctypes.windll.user32
        u32.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
        for after in (-1, -2):  # HWND_TOPMOST, HWND_NOTOPMOST
            u32.SetWindowPos(mock.frame, after, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)  # NOSIZE|NOMOVE|NOACTIVATE
        time.sleep(0.2)
        res = client.control("focus_rects", hint={"fields": ["접수일자", "등록", "없는칸"]})
        assert res["exposed"] and {b["label"] for b in res["boxes"]} == {"접수일자", "등록"}, res
        from easywinwork.app.overlay import FocusMarker

        m = FocusMarker()
        m.show_boxes(res["frame_rect"], res["boxes"])
        pump(lambda: m.isVisible(), 5, "상자 표시")
        time.sleep(0.3)
        # 상자가 떠 있어도: 다시 물으면 여전히 가려지지 않은 것으로 보인다(깜빡임 방지)
        res2 = client.control("focus_rects", hint={"fields": ["접수일자"]})
        assert res2["exposed"], "강조 상자가 대상 창을 가린 것으로 판정됨"
        # 클릭이 통과해 대상 창이 받는다: 상자 중앙 위치의 최상위 창 아래 창이 MockApp
        b = res["boxes"][0]["rect"]
        cx, cy = (b[0] + b[2]) // 2, (b[1] + b[3]) // 2
        under = w.WindowFromPoint(w.POINT(cx, cy))
        assert w.root_of(under) == w.root_of(mock.frame), "상자가 입력을 가로챔"
        m.hide()
    finally:
        client.close()
        mock.close()


def _open_dialog(gui, name):
    from PySide6.QtCore import QMetaObject, QObject, Qt

    dlg = gui.window.findChild(QObject, name)
    assert dlg is not None, name + " 없음"
    QMetaObject.invokeMethod(dlg, "open", Qt.ConnectionType.DirectConnection)
    for _ in range(25):
        QCoreApplication.processEvents()
        time.sleep(0.01)
    return dlg


def s_rules_ui(tmp):
    """규칙 사전: 추가·수정·삭제·검색, 잘못된 입력은 이유를 돌려주고, 대화 창이 QML 오류 없이 열린다."""
    gui, ctl = make_gui(tmp)
    learn = ctl.learn
    assert learn.saveRule("", "value", "Sample Type", "옷, 의류류", "의류", "") == ""
    assert learn.saveRule("", "synonym", "", "KS K 0850,KSK0850", "KS K 0850", "") == ""
    assert learn.saveRule("", "synonym", "", "a", "", "") != ""  # 잘못된 입력은 이유를 돌려준다
    assert learn.model.rowCount() == 2
    row = next(it for it in learn.model.items if it["kind"] == "value")
    assert "직접 입력" in row["source"] and "옷" in row["matchText"], row
    assert learn.saveRule(row["id"], "value", "Sample Type", "옷", "의류", "수정함") == ""
    learn.refreshRules("옷")
    assert learn.model.rowCount() == 1 and learn.model.items[0]["note"] == "수정함"
    learn.refreshRules("없는말")
    assert learn.model.rowCount() == 0
    learn.refreshRules("")
    dlg = _open_dialog(gui, "rulesDlg")
    shot(gui, "rules")
    lv = find_item(dlg.property("contentItem"), "ruleList") or gui.window.findChild(QObject, "ruleList")
    assert lv is not None and lv.property("count") == 2, "규칙 사전 창 목록이 비어 보임"
    learn.deleteRule(learn.model.items[0]["id"])
    assert learn.model.rowCount() == 1
    # 저장 파일에 남고, 새 컨트롤러가 다시 읽는다
    from easywinwork.knowledge.rules import RuleStore
    assert len(RuleStore(tmp / "rules.json").all()) == 1
    check_qml(gui)
    ctl.shutdown()


def s_map_editor(tmp):
    """화면 지도 편집기: 실제 워커로 후보·캡처를 받아 열고, 이름 없는 칸에 이름을 붙여 저장하면 learned 파일에 남고
    새 워커 세션에서도 그 이름을 쓴다. 지우면 사라진다."""
    import yaml

    from easywinwork.automation.client import launch_worker
    from test_pick_worker import trimmed_map

    mock, client = _real_worker(tmp)
    gui, ctl = make_gui(tmp)
    client2 = None
    try:
        ctl.session.targets = [Target("mock", client, "모의")]
        got = []
        ctl.learn.editorReady.connect(lambda d: got.append(d))
        msgs = []
        ctl.learn.editorMessage.connect(msgs.append)
        ctl.learn.openEditor()
        pump(lambda: got, 25, "편집기 자료")
        d = got[-1]
        assert d["shot"]["id"] and d["candidates"], d.keys()
        assert not any(c.get("secret") for c in d["candidates"])
        unmapped = [c for c in d["candidates"] if not c["mapped"] and c["kind"] in ("edit", "text", "combo")]
        assert unmapped, "이름 없는 칸이 있어야 함"
        _open_dialog(gui, "mapEditor")
        shot(gui, "map_editor")
        tgt = unmapped[0]
        for c in unmapped:  # 지운 칸(Style No) 가까운 것을 우선
            if "style" in (c.get("label") or "").lower():
                tgt = c
        n0 = len(got)
        ctl.learn.editorSave(tgt["id"], "편집기시험칸", "text", False)
        pump(lambda: len(got) > n0 and msgs, 25, "저장 후 다시 열림")
        assert any("편집기시험칸" in m for m in msgs), msgs
        d2 = got[-1]
        assert any(x["name"] == "편집기시험칸" and x["saved"] for x in d2["learned"]), d2["learned"]
        files = list((tmp).rglob("learned/*.yaml"))
        assert files, "learned 파일이 만들어져야 함"
        assert "편집기시험칸" in yaml.safe_load(files[0].read_text(encoding="utf-8")).__repr__()
        # 현재 세션에서 AI가 그 이름으로 입력할 수 있다
        res = client.call_tool("set_field", field="편집기시험칸", value="EDIT-1")
        assert res.get("ok", True), res
        n1 = len(got)
        ctl.learn.editorForget("편집기시험칸")
        pump(lambda: len(got) > n1 and any("지웠습니다" in m for m in msgs), 25, "지우기")
        assert not any(x["name"] == "편집기시험칸" for x in got[-1]["learned"])
        check_qml(gui)
    finally:
        ctl.shutdown()
        client.close()
        mock.close()


def s_auth(tmp):
    """로그인 상태 표시: 안 돼 있으면 시작 안내가 한 번 나오고, 설정 창이 QML 오류 없이 열린다."""
    gui, ctl = make_gui(tmp)
    ctl._startup_auth = True
    ctl._authDone.emit({"logged_in": False, "method": "", "plan": "", "error": ""})
    pump(lambda: any(it["kind"] == "notice" and "로그인" in it.get("text", "") for it in ctl.chat.items), 5, "로그인 안내")
    assert not ctl.authOk and "필요" in ctl.authText
    n = len(ctl.chat.items)
    ctl._authDone.emit({"logged_in": True, "method": "claude.ai", "plan": "max", "error": ""})
    pump(lambda: ctl.authOk, 5, "로그인됨")
    assert "로그인됨" in ctl.authText and len(ctl.chat.items) == n  # 안내는 한 번만
    _open_dialog(gui, "settingsDlg")
    check_qml(gui)
    ctl.shutdown()


def s_web_open(tmp):
    """'웹 열기': 대화상자가 QML 오류 없이 열리고, 주소를 정리해 저장한 뒤 전용 브라우저 연결 안내가 나온다(브라우저는 가짜로 대체)."""
    gui, ctl = make_gui(tmp)
    calls = []

    def fake_open(url=None):
        calls.append(url)
        ctl.session._register(Target("웹 브라우저", FakeClient(), "전용 웹 브라우저", generic=True, web=True, title="전용 웹 브라우저"))
        return {"title": "웹 브라우저", "web": True, "generic": True, "adapter": "웹 모드", "name": "웹 브라우저", "access": "write"}

    ctl.session.open_web_browser = fake_open
    _open_dialog(gui, "webDlg")
    check_qml(gui)
    ctl.openWebBrowser("intranet.example.test/home")
    pump(lambda: any(it["kind"] == "notice" and "웹 모드" in it.get("text", "") for it in ctl.chat.items), 5, "연결 안내")
    assert [r["name"] for r in ctl.use.items] == ["웹 브라우저"]
    assert calls == ["https://intranet.example.test/home"]
    assert ctl.settings.web_home_url == "https://intranet.example.test/home"
    assert ctl.settingsMap["web_home_url"] == "https://intranet.example.test/home"
    check_qml(gui)
    ctl.shutdown()


def s_esc_stop(tmp):
    """Esc 비상정지: 작업 중에만 지켜보고, 한 번이면 확인 창(포커스를 가져가지 않음), 5번이면 바로 중지. Esc 상태는 가짜로 넣는다."""
    from easywinwork.app.panic import StopPrompt

    gui, ctl = make_gui(tmp)
    stops = []
    ctl.io.stop = lambda: stops.append(1) or 0
    key = [False]

    def tap():
        for v in (True, False):
            key[0] = v
            pump_for(0.08)

    def pump_for(sec):
        end = time.time() + sec
        pump(lambda: time.time() >= end, sec + 2, "잠시")

    assert ctl._esc is None
    ctl._set("_busy", True, ctl.busyChanged)
    assert ctl._esc is not None and ctl._esc.timer.isActive()
    ctl._esc.down_fn = lambda: key[0]
    ctl._esc.taps.reset(False)

    tap()
    prompt = ctl._esc.prompt
    assert isinstance(prompt, StopPrompt) and prompt.isVisible() and not stops
    assert prompt.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus
    prompt.grab().save(str(tmp / "stop_prompt.png"))
    prompt.keep_button.click()
    assert not prompt.isVisible() and not stops

    pump_for(2.2)  # 앞서 누른 것은 잊는다
    tap()
    prompt.stop_button.click()
    assert stops == [1] and not prompt.isVisible() and ctl._esc.timer.isActive()  # 중지가 안 먹으면 다시 누를 수 있게 계속 본다

    ctl._live = object()  # 화면 찍기 중: Esc는 '찍기 취소'라 세지 않는다
    for _ in range(5):
        tap()
    assert stops == [1] and (ctl._esc.prompt is None or not ctl._esc.prompt.isVisible())
    ctl._live = None

    ctl._set("_busy", False, ctl.busyChanged)
    ctl._set("_busy", True, ctl.busyChanged)
    ctl._esc.down_fn = lambda: key[0]
    ctl._esc.taps.reset(False)
    for _ in range(5):
        tap()
    assert stops == [1, 1] and not prompt.isVisible()

    ctl._set("_busy", False, ctl.busyChanged)
    assert not ctl._esc.timer.isActive()
    tap()  # 작업 중이 아니면 아무 일도 없다
    assert stops == [1, 1] and not prompt.isVisible()


def s_browser_guide(tmp):
    """내 브라우저 연결 안내(N1): Chrome 창을 조작으로 고르면 설정 필요 → 안내 → 스위치 감지 → 허용 대기 → 연결, 정책 차단, 나중에, 설정 목록.
    브라우저·워커는 가짜로 대체한다(사용자의 실제 브라우저 설정은 읽지도 않는다)."""
    import easywinwork.app.controller as C
    from PySide6.QtCore import QObject
    gui, ctl = make_gui(tmp)
    check_qml(gui)
    fake = {"state": "need_setup"}
    shown: list = []
    ctl._lister = lambda: list(shown)

    def pick(w, access="write"):  # 창 추가 팝업에서 그 창을 고른 것과 같다(팝업은 useWindow를 부른다)
        shown[:] = [w]
        pump(lambda: ctl.refreshWindows() or [r["hwnd"] for r in ctl.openwins.items] == [w.hwnd], 5, "열린 창 목록")
        ctl.useWindow(w.hwnd, access)

    def status(kind):
        base = {"kind": kind, "name": {"chrome": "Chrome", "edge": "Edge"}[kind], "address": kind + "://inspect/#remote-debugging",
                "installed": True, "version": "158.0.0.0", "state": fake["state"]}
        if fake["state"] == "ready":
            base.update(port=9222, path="/devtools/browser/x")
        return base

    ctl._browser_status_fn = status
    C.browser_kind = lambda hwnd: "chrome"
    win = FakeWin(201, "업무 포털 - Google Chrome", "chrome.exe", cls="Chrome_WidgetWin_1")
    connected = []

    def fake_connect(hwnd, title_hint="", wait=90.0, status_fn=None, access="write"):
        connected.append((hwnd, title_hint))
        t = ctl.session._register(Target("업무 포털 — Chrome", FakeClient(), "내 브라우저 창", generic=True, web=True, hwnd=hwnd, title=title_hint,
                                         program="Chrome"))
        return {"title": t.name, "web": True, "generic": True, "adapter": "내 브라우저(로그인 그대로, 고른 창의 탭만)", "name": t.name, "access": "write"}

    ctl.session.connect_my_browser = fake_connect
    attached = []
    ctl.session.add_target = lambda hwnd, app, elevated=False, name=None, title_hint="", access="write": (
        attached.append((hwnd, access)) or {"title": title_hint, "generic": True, "adapter": "가짜", "name": "x", "access": access})

    # 1) 설정이 안 된 브라우저 → 안내 대화상자가 열린다
    asked = []
    ctl.browserGuideRequested.connect(lambda *a: asked.append(a))
    pick(win)
    assert asked == [("chrome", 201, "Chrome_WidgetWin_1", "업무 포털 - Google Chrome")], asked
    guide = gui.window.findChild(QObject, "guideDlg")
    pump(lambda: guide.property("visible") is True, 5, "안내 대화상자")
    pump(lambda: any(r["kind"] == "chrome" for r in ctl.browserStatus), 5, "상태 읽기")
    st = guide.findChild(QObject, "guideState")
    assert st is not None and "설정 필요" in st.property("text"), st and st.property("text")
    addr = guide.findChild(QObject, "guideAddr")
    assert addr.property("text") == "chrome://inspect/#remote-debugging"
    assert not connected and ctl.use.items == []
    check_qml(gui)

    # 2) 사용자가 스위치를 켜면 안내가 저절로 감지해 연결 단계로 넘어간다(다시 누를 단추 없음)
    fake["state"] = "ready"
    pump(lambda: connected == [(201, "업무 포털 - Google Chrome")], 8, "자동 연결")
    pump(lambda: [r["name"] for r in ctl.use.items] == ["업무 포털 — Chrome"], 5, "대상 추가")
    pump(lambda: any(it["kind"] == "notice" and "내 브라우저" in it.get("text", "") and "탭만" in it.get("text", "") for it in ctl.chat.items), 5, "안내문")
    pump(lambda: guide.property("visible") is False, 5, "안내 닫힘")
    assert ctl.myBrowserState == ""
    check_qml(gui)

    # 3) 이미 설정돼 있으면 안내 없이 바로 연결(허용 창만 남음)
    asked.clear(); connected.clear()
    win2 = FakeWin(202, "메일 - Google Chrome", "chrome.exe", cls="Chrome_WidgetWin_1")
    pick(win2)
    assert asked == []
    pump(lambda: connected == [(202, "메일 - Google Chrome")], 5, "바로 연결")

    # 4) 정책 차단: 안내에 이유가 보이고, 전용 브라우저 단추가 기존 '웹 열기'를 부른다
    fake["state"] = "blocked"
    win3 = FakeWin(203, "문서 - Google Chrome", "chrome.exe", cls="Chrome_WidgetWin_1")
    opened = []
    ctl.session.open_web_browser = lambda url=None: opened.append(url) or {"title": "웹 브라우저", "web": True, "generic": True, "adapter": "웹 모드",
                                                                             "name": "웹 브라우저", "access": "write"}
    pick(win3)
    pump(lambda: guide.property("visible") is True, 5, "차단 안내")
    pump(lambda: "정책" in (guide.findChild(QObject, "guideState").property("text") or ""), 5, "차단 문구")
    assert guide.findChild(QObject, "guideAddr") is None or not guide.findChild(QObject, "guideAddr").property("visible")
    QMetaObject.invokeMethod(guide.findChild(QObject, "guideDedicated"), "click", Qt.ConnectionType.DirectConnection)
    pump(lambda: opened != [], 5, "전용 브라우저 열기")
    pump(lambda: guide.property("visible") is False, 5, "닫힘")

    # 5) 나중에: 기존 방식으로 더하고, 이번 실행에서는 같은 브라우저 안내를 다시 띄우지 않는다
    fake["state"] = "need_setup"
    win4 = FakeWin(204, "보고서 - Google Chrome", "chrome.exe", cls="Chrome_WidgetWin_1")
    asked.clear()
    pick(win4)
    pump(lambda: guide.property("visible") is True, 5, "안내")
    QMetaObject.invokeMethod(guide.findChild(QObject, "guideLater"), "click", Qt.ConnectionType.DirectConnection)
    pump(lambda: attached == [(204, "write")], 5, "기존 방식으로 더함")
    assert "chrome" in ctl._guide_later
    asked.clear()
    win5 = FakeWin(205, "다른 - Google Chrome", "chrome.exe", cls="Chrome_WidgetWin_1")
    pick(win5)
    assert asked == [] and attached[-1] == (205, "write")

    # 6) 참조(읽기)로 고르면 안내가 뜨지 않는다
    asked.clear()
    pick(win5, "read")
    assert asked == []

    # 7) 설정 화면의 '브라우저 연결' 목록
    ctl.refreshBrowserStatus()
    assert [r["kind"] for r in ctl.browserStatus] == ["chrome", "edge"] and "설정 필요" in ctl.browserStatus[0]["text"]
    _open_dialog(gui, "settingsDlg")
    check_qml(gui)
    ctl.shutdown()


def s_wizard(tmp):
    """첫 실행 설정 마법사(N0): 첫 실행에만 뜨고, 이미 된 단계는 자동 통과, 나중에는 설정에 남고, 새 필수 단계만 다시 뜬다.
    로그인·브라우저 상태는 가짜로 바꿔 끼운다(사용자의 실제 계정·브라우저는 건드리지 않는다)."""
    from PySide6.QtCore import QObject
    import easywinwork.app.wizard as W

    path = tmp / "s.json"
    auth = {"logged_in": False}
    browser = {"state": "need_setup"}

    def status(kind):
        return {"kind": kind, "name": "Chrome" if kind == "chrome" else "Edge", "address": kind + "://inspect/#remote-debugging",
                "installed": kind == "chrome", "version": "158.0.0.0", "state": browser["state"] if kind == "chrome" else "not_installed"}

    def build():
        ctl = ChatController(settings=Settings.load(path), store=HistoryStore(tmp / "h.db"), settings_path=path, rules_path=tmp / "rules.json")
        gui = App(controller=ctl, tray=False)
        gui.window.resize(1200, 800)
        ctl._browser_status_fn = status
        ctl.refreshAuth = lambda: ctl._authDone.emit(dict(auth))
        opened = []
        ctl.openLink = lambda url: opened.append(url)
        return gui, ctl, opened

    def click(gui, name):
        QMetaObject.invokeMethod(gui.window.findChild(QObject, "wizardDlg").findChild(QObject, name), "click", Qt.ConnectionType.DirectConnection)
        for _ in range(10):
            QCoreApplication.processEvents()

    def cur(ctl):
        return ctl.wizard.current

    # 1) 첫 실행: 로그아웃 상태 → 마법사가 AI 연결 단계로 뜬다. 목록에는 Claude와 Gemini(Antigravity)
    gui, ctl, opened = build()
    dlg = gui.window.findChild(QObject, "wizardDlg")
    assert [p["id"] for p in ctl.wizard.providers] == ["claude_cli", "antigravity_cli"]
    ctl.wizard.startupCheck()
    pump(lambda: ctl.wizard.isOpen, 5, "마법사 열림")
    pump(lambda: dlg.property("visible") is True, 5, "대화상자 보임")
    assert cur(ctl) == "ai" and [x["id"] for x in ctl.wizard.steps] == ["ai", "privacy", "browser", "finish"]
    nxt = dlg.findChild(QObject, "wizNext")
    assert nxt.property("enabled") is False  # 로그인 전에는 '다음'이 막혀 있다(나중에는 가능)
    check_qml(gui)
    # 로그인이 되면 '다음'이 켜진다(저절로 넘어가지 않는다: AI를 고르는 자리)
    auth["logged_in"] = True
    ctl.refreshAuth()
    pump(lambda: nxt.property("enabled") is True, 5, "로그인 후 다음 켜짐")
    assert cur(ctl) == "ai"
    click(gui, "wizNext")
    assert cur(ctl) == "privacy" and ctl.settings.wizard_steps == {"ai": "done"}
    # 2) 학습 끄기: 안내 문구·링크, '확인했습니다'를 눌러야 완료
    assert dlg.findChild(QObject, "wizPrivacyName").property("text").startswith("Claude")
    assert nxt.property("enabled") is False
    click(gui, "wizPrivacyOpen")
    assert opened == ["https://claude.ai/settings/data-privacy-controls"]
    click(gui, "wizAck")
    pump(lambda: cur(ctl) == "browser", 5, "확인 후 브라우저 단계")
    assert ctl.settings.training_ack == ["claude_cli"] and ctl.settings.wizard_steps["privacy"] == "done"
    # 3) 브라우저: 스위치가 켜지면 자동으로 알아채되, 넘어가는 것은 사용자가 '다음'을 눌러서
    pump(lambda: any(r["kind"] == "chrome" for r in ctl.browserStatus), 5, "브라우저 상태")
    guide = dlg.findChild(QObject, "wizBrowser")
    assert guide is not None and "설정 필요" in dlg.findChild(QObject, "guideState").property("text")
    check_qml(gui)
    browser["state"] = "ready"
    pump(lambda: "설정 필요" not in dlg.findChild(QObject, "guideState").property("text"), 8, "브라우저 감지")
    for _ in range(30):
        QCoreApplication.processEvents(); time.sleep(0.01)
    assert cur(ctl) == "browser"  # 저절로 넘어가지 않는다
    click(gui, "wizNext")
    assert cur(ctl) == "finish"
    assert ctl.settings.wizard_steps == {"ai": "done", "privacy": "done", "browser": "done"}
    check_qml(gui)
    click(gui, "wizNext")
    pump(lambda: not ctl.wizard.isOpen, 5, "닫힘")
    ctl.shutdown()

    # 4) 두 번째 실행: 기록이 있으니 뜨지 않는다
    gui, ctl, opened = build()
    ctl.wizard.startupCheck()
    for _ in range(60):
        QCoreApplication.processEvents(); time.sleep(0.01)
    assert not ctl.wizard.isOpen
    ctl.shutdown()

    # 5) 새 필수 단계가 생기면 그 단계(와 마침)만 한 번 뜬다
    W.STEPS.insert(3, W.Step("extra", "새 설정", "새로 필요한 설정입니다."))
    W.STEP_BY_ID["extra"] = W.STEPS[3]
    try:
        gui, ctl, opened = build()
        ctl.wizard.startupCheck()
        pump(lambda: ctl.wizard.isOpen, 5, "새 단계 마법사")
        assert [x["id"] for x in ctl.wizard.steps] == ["extra", "finish"]
        click(gui, "wizSkip")
        assert ctl.settings.wizard_steps["extra"] == "skipped" and cur(ctl) == "finish"
        click(gui, "wizNext")
        ctl.shutdown()
    finally:
        W.STEPS.pop(3)
        W.STEP_BY_ID.pop("extra")

    # 5-2) 로그인돼 있는 첫 실행(회사 요금제): AI 선택이 먼저 보이고, 학습 끄기 대신 회사 정책 안내 → '다음'
    path.unlink()
    auth.update(logged_in=True, plan="enterprise")
    gui, ctl, opened = build()
    dlg = gui.window.findChild(QObject, "wizardDlg")
    ctl.wizard.startupCheck()
    pump(lambda: ctl.wizard.isOpen, 5, "로그인된 첫 실행")
    assert cur(ctl) == "ai" and "이미 로그인" in ctl.wizard.steps[0]["why"]
    click(gui, "wizNext")
    assert cur(ctl) == "privacy" and ctl.wizard.steps[1]["title"] == "데이터 보안" and ctl.wizard.privacy["corporate"]
    assert dlg.findChild(QObject, "wizNext").property("enabled") is True
    check_qml(gui)
    click(gui, "wizNext")
    assert ctl.settings.corp_notice == ["claude_cli"] and ctl.settings.training_ack == []
    assert ctl.settings.wizard_steps["privacy"] == "done"
    click(gui, "wizSkip")
    click(gui, "wizNext")
    ctl.shutdown()
    auth.pop("plan")

    # 6) 처음부터 전부 '나중에': 모두 건너뜀으로 남고, 설정 '처음 설정'에 보이며, 다시 열 수 있다
    path.unlink()
    auth["logged_in"] = False
    browser["state"] = "need_setup"
    gui, ctl, opened = build()
    ctl.wizard.startupCheck()
    pump(lambda: ctl.wizard.isOpen, 5, "첫 실행 다시")
    click(gui, "wizSkip"); click(gui, "wizSkip"); click(gui, "wizSkip")
    assert cur(ctl) == "finish" and ctl.settings.wizard_steps == {"ai": "skipped", "privacy": "skipped", "browser": "skipped"}
    click(gui, "wizNext")
    pump(lambda: not ctl.wizard.isOpen, 5, "닫힘")
    assert [r["text"] for r in ctl.wizard.settingsRows] == ["건너뜀"] * 3
    ctl.shutdown()
    gui, ctl, opened = build()
    ctl.wizard.startupCheck()
    for _ in range(60):
        QCoreApplication.processEvents(); time.sleep(0.01)
    assert not ctl.wizard.isOpen  # 건너뛴 것도 다시 자동으로 묻지 않는다
    sd = _open_dialog(gui, "settingsDlg")
    check_qml(gui)
    assert sd.property("visible") is True
    ctl.wizard.reopen()
    pump(lambda: ctl.wizard.isOpen, 5, "다시 열기")
    assert [x["id"] for x in ctl.wizard.steps] == ["ai", "privacy", "browser", "finish"] and cur(ctl) == "ai"
    check_qml(gui)
    ctl.shutdown()


class FakeWin:
    def __init__(self, hwnd, title, exe, cls="Cls", elevated=False):
        self.hwnd, self.title, self.cls, self.elevated = hwnd, title, cls, elevated
        self.exe_name, self.is32, self.hung, self.minimized = exe, False, False, False

    def badges(self):
        return []


def s_window_picker(tmp):
    """R11: '@' 목록과 '창 추가' 팝업이 같은 목록(같은 순서·같은 이름, 최소화된 창 포함, 8개 넘어도 자르지 않음)을 보이고,
    팝업이 테마 토큰을 따라 열린 채로 테마를 바꿔도 바로 바뀐다. EWW_SHOT_DIR이 있으면 두 테마를 캡처한다."""
    gui, ctl = make_gui(tmp)
    wins = [FakeWin(300 + i, "문서 %d - 메모" % i, "note%d.exe" % i) for i in range(10)]
    wins[9].minimized = True  # 최소화된 창은 창 순서상 맨 뒤에 온다(예전 '@' 목록은 앞의 8개만 보여 빠졌다)
    ctl._lister = lambda: list(wins)
    pump(lambda: ctl.refreshWindows() or len(ctl.openwins.items) == 10, 5, "열린 창 목록")
    at = [g for g in ctl.mentionSearch("") if g["kind"] == "open"]
    assert [g["hwnd"] for g in at] == [r["hwnd"] for r in ctl.openwins.items] == [w.hwnd for w in wins]
    assert [g["name"] for g in at] == [r["name"] for r in ctl.openwins.items]
    assert at[9]["hwnd"] == 309 and "최소화" in at[9]["sub"] and ctl.openwins.items[9]["minimized"] is True
    assert [r["hwnd"] for r in ctl.session.window_choices(wins)] == [w.hwnd for w in wins]  # request_window 후보와 같은 함수
    dlg = gui.window.findChild(QObject, "winPickDlg")
    ctl.addWindowDialog()
    pump(lambda: dlg.property("opened") is True, 5, "창 추가 팝업")
    lst = gui.window.findChild(QObject, "winPickList")
    pump(lambda: lst.property("count") == 10, 5, "팝업 목록 %s" % lst.property("count"))
    dlg.setProperty("curHwnd", 309)
    for _ in range(10):
        QCoreApplication.processEvents()
        time.sleep(0.02)
    detail = gui.window.findChild(QObject, "winPickDetail")
    write = gui.window.findChild(QObject, "winPickWrite")
    colors = {}
    for th in ("quiet", "dark"):
        ctl.setSetting("theme", th)  # 열린 채로 테마를 바꾼다
        for _ in range(15):
            QCoreApplication.processEvents()
            time.sleep(0.02)
        colors[th] = (dlg.property("background").property("color").name(), detail.property("color").name())
        shot(gui, "window_picker_" + th)
    assert colors["quiet"] != colors["dark"], colors
    assert colors["dark"][0] == "#151a21" or colors["dark"][0] != colors["quiet"][0]
    check_qml(gui)
    dlg.setProperty("filter", "문서 9")
    for _ in range(10):
        QCoreApplication.processEvents()
        time.sleep(0.02)
    assert write.property("enabled") is True  # 최소화된 창도 고를 수 있다
    QMetaObject.invokeMethod(dlg, "close")
    pump(lambda: dlg.property("visible") is False, 5, "닫힘")



def s_window_ask(tmp):
    """T8: AI가 창을 물으면 전용 '창 고르기' 카드(세로 목록·쉬운 프로그램 이름·추천·정해진 문구)가 뜨고,
    줄을 누르거나 '미리 보며 고르기' 팝업에서 고르면 그 창이 답이 된다. 작업하던 창이 닫힌 뒤에는 문구가 바뀐다."""
    import threading
    from easywinwork.agent.toolexec import ToolExecutor

    gui, ctl = make_gui(tmp)
    wins = [FakeWin(401, "접수대장.xlsx - Excel", "EXCEL.EXE"), FakeWin(402, "제목 없음 - 메모장", "notepad.exe")]
    wins += [FakeWin(410 + i, "문서 %d" % i, "note.exe") for i in range(6)]
    ctl._lister = lambda: list(wins)
    pump(lambda: ctl.refreshWindows() or len(ctl.openwins.items) == 8, 5, "열린 창 목록")
    attached = []

    class Svc:
        def candidates(self, hint=""):
            return ctl.session.candidates.__func__(ctl.session, hint) if False else [
                {"id": r["hwnd"], "label": r["label"], "hit": bool(hint) and hint.casefold() in r["label"].casefold(),
                 "title": r["title"], "exe": r["exe"], "mapped": r["mapped"], "badges": r["badges"],
                 "minimized": r["minimized"], "elevated": r["elevated"]} for r in ctl.session.window_choices(wins)]

        def attach(self, hwnd, access):
            attached.append((hwnd, access))
            return {"name": "창%d" % hwnd, "access": access}

    ex = ToolExecutor([], ctl.io, catalogs={})
    ex.windows = Svc()
    out = {}

    def ask(key, args):
        out[key] = ex._request_window(args)

    th = threading.Thread(target=ask, args=("a", {"hint": "접수대장", "reason": "접수대장 합계를 읽으려고 " + "아주 " * 40, "mode": "read"}))
    th.start()
    pump(lambda: any(r.get("kind") == "window_ask" and r.get("state") == "active" for r in ctl.chat.items), 5, "창 고르기 카드")
    card = next(r for r in ctl.chat.items if r.get("kind") == "window_ask")
    p = card["payload"]
    assert p["question"] == "이 일을 어느 창에서 할까요?" and p["access"] == "AI가 이 창을 보기만 합니다."
    assert len(p["reason"]) <= 60 and p["reason"].endswith("…")
    assert p["rows"][0]["program"] == "엑셀" and p["rows"][0]["hit"] is True and p["rows"][1]["program"] == "메모장"
    check_qml(gui)
    names = set()

    def walk(it):
        for c in it.childItems():
            names.add(c.objectName())
            walk(c)
    walk(gui.window.contentItem())
    assert "winAskQuestion" in names and "winAskRow_4" in names and "winAskRow_5" not in names, sorted(n for n in names if n.startswith("winAsk"))  # 5개까지
    shot(gui, "window_ask")
    ctl.answerWindow(card["cardId"], "__refresh__", "")  # 새로 고침 → 같은 질문을 새 목록으로 다시
    pump(lambda: sum(1 for r in ctl.chat.items if r.get("kind") == "window_ask") == 2, 5, "새로 고친 카드")
    card2 = [r for r in ctl.chat.items if r.get("kind") == "window_ask"][-1]
    ctl.answerWindow(card2["cardId"], "401", "엑셀 — 접수대장.xlsx - Excel")
    th.join(5)
    assert attached == [(401, "read")] and out["a"].is_error is False
    pump(lambda: "고른 창: 엑셀" in ([r for r in ctl.chat.items if r.get("kind") == "window_ask"][-1].get("summary") or ""), 5, "답 요약")

    # 작업하던 창이 닫힌 뒤: 문구가 바뀌고 같은 프로그램을 추천, '미리 보며 고르기' 팝업에서 고른 창이 답이 된다
    ex.note_closed("접수대장.xlsx - Excel — 엑셀", "excel.exe")
    th = threading.Thread(target=ask, args=("b", {"reason": "계속하려고", "mode": "write"}))
    th.start()
    pump(lambda: sum(1 for r in ctl.chat.items if r.get("kind") == "window_ask" and r.get("state") == "active") == 1, 5, "둘째 카드")
    card3 = [r for r in ctl.chat.items if r.get("kind") == "window_ask"][-1]
    assert card3["payload"]["question"].startswith("작업하던 '접수대장.xlsx - Excel — 엑셀' 창이 닫혔습니다")
    assert card3["payload"]["rows"][0]["hit"] is True and "입력·클릭" in card3["payload"]["access"]
    dlg = gui.window.findChild(QObject, "winPickDlg")
    ctl.pickWindowForCard()
    pump(lambda: dlg.property("opened") is True, 5, "미리 보며 고르기 팝업")
    dlg.setProperty("curHwnd", 402)
    QMetaObject.invokeMethod(gui.window.findChild(QObject, "winPickWrite"), "click", Qt.ConnectionType.DirectConnection)
    th.join(5)
    assert attached[-1] == (402, "write") and ctl.use.items == []  # 팝업은 카드의 답으로만 쓰였다(따로 추가하지 않음)
    # 목록에 없음 → 붙지 않는다
    th = threading.Thread(target=ask, args=("c", {"reason": "x"}))
    th.start()
    pump(lambda: sum(1 for r in ctl.chat.items if r.get("kind") == "window_ask" and r.get("state") == "active") == 1, 5, "셋째 카드")
    ctl.answerWindow([r for r in ctl.chat.items if r.get("kind") == "window_ask"][-1]["cardId"], "__none__", "")
    th.join(5)
    assert "고르지 않았습니다" in out["c"].text and len(attached) == 2
    check_qml(gui)
    ctl.shutdown()


def s_wizard_cli(tmp):
    """AI 연결 설치기(N7) 화면: CLI가 없으면 설치 상자와 받는 주소가 보이고, [설치] → 진행률 → 설치됨 → 로그인 줄.
    실패하면 원인과 수동 설치 안내, 취소 단추. 실제 내려받기 대신 install()을 가짜로 바꿔 끼운다."""
    import threading as T

    from PySide6.QtCore import QObject
    import easywinwork.agent.backends.install as I
    import easywinwork.agent.backends.installers as R

    path = tmp / "s.json"
    found = {"p": None}
    R.locate = lambda pid: (found["p"], "app") if found["p"] else (None, "")
    go = T.Event()
    mode = {"fail": False}

    def fake_install(inst, progress=None, cancel=None, **kw):
        progress(5 << 20, 10 << 20)
        go.wait(10)
        if cancel.is_set():
            raise I.InstallError(I.CANCELLED)
        if mode["fail"]:
            raise I.InstallError(I.CHECKSUM)
        found["p"] = str(tmp / "claude.exe")
        return I.InstallResult(tmp / "claude.exe", "2.1.345", "2.1.345 (Claude Code)")

    I.install = fake_install
    ctl = ChatController(settings=Settings.load(path), store=HistoryStore(tmp / "h.db"), settings_path=path, rules_path=tmp / "rules.json")
    gui = App(controller=ctl, tray=False)
    gui.window.resize(1200, 800)
    ctl._browser_status_fn = lambda kind: {"kind": kind, "name": kind, "address": "", "installed": False, "version": "", "state": "not_installed"}
    auths = []
    ctl.refreshAuth = lambda: (auths.append(1), ctl._authDone.emit({"logged_in": False}))
    dlg = gui.window.findChild(QObject, "wizardDlg")

    def click(name):
        QMetaObject.invokeMethod(dlg.findChild(QObject, name), "click", Qt.ConnectionType.DirectConnection)
        for _ in range(10):
            QCoreApplication.processEvents()

    ctl.wizard.startupCheck()
    pump(lambda: ctl.wizard.isOpen, 5, "마법사 열림")
    assert ctl.wizard.cliState == "missing" and "downloads.claude.ai" in ctl.wizard.cliText
    pump(lambda: dlg.findChild(QObject, "wizCliBox").property("visible") is True, 5, "설치 상자 보임")
    check_qml(gui)
    # 1) 실패: 원인 + 수동 설치 안내, '다시 시도'
    mode["fail"] = True
    click("wizCliInstall")
    pump(lambda: ctl.wizard.cliState == "installing" and ctl.wizard.cliProgress == 0.5, 5, "진행률 50%")
    go.set()
    pump(lambda: ctl.wizard.cliState == "error", 5, "실패 표시")
    assert "체크섬" in ctl.wizard.cliText and "data\\cli\\claude_cli" in ctl.wizard.cliText
    assert dlg.findChild(QObject, "wizCliInstall").property("text") == "다시 시도"
    # 2) 취소: 설치 상자로 돌아간다(오류 아님)
    go.clear()
    mode["fail"] = False
    click("wizCliInstall")
    pump(lambda: ctl.wizard.cliState == "installing", 5, "다시 설치 중")
    click("wizCliCancel")
    go.set()
    pump(lambda: ctl.wizard.cliState == "missing", 5, "취소 후 설치 전 상태")
    # 3) 성공: 설치됨 → 로그인 상태를 다시 확인하고 로그인 줄이 보인다
    go.clear()
    n = len(auths)
    click("wizCliInstall")
    pump(lambda: ctl.wizard.cliState == "installing", 5, "설치 중")
    go.set()
    pump(lambda: ctl.wizard.cliState == "found", 5, "설치 완료")
    assert "2.1.345" in ctl.wizard.cliText and len(auths) > n
    pump(lambda: dlg.findChild(QObject, "wizCliBox").property("visible") is False, 5, "설치 상자 숨김")
    check_qml(gui)
    ctl.shutdown()


def s_provider_switch(tmp):
    """AI 제공사를 바꾸면 설정 화면의 모델 목록·안내·생각 깊이가 바뀌고, 각 제공사의 모델 설정이 섞이지 않는다."""
    from PySide6.QtCore import QObject
    import easywinwork.agent.backends.providers as P

    path = tmp / "s.json"
    asked = []
    P.auth_status = lambda pid: (asked.append(pid), {"logged_in": True, "method": "", "plan": "", "error": ""})[1]
    ctl = ChatController(settings=Settings.load(path), store=HistoryStore(tmp / "h.db"), settings_path=path, rules_path=tmp / "rules.json")
    gui = App(controller=ctl, tray=False)
    gui.window.resize(1200, 800)
    dlg = gui.window.findChild(QObject, "settingsDlg")

    def spin():
        for _ in range(20):
            QCoreApplication.processEvents(); time.sleep(0.005)

    def box(name):
        return dlg.findChild(QObject, name)

    QMetaObject.invokeMethod(dlg, "open", Qt.ConnectionType.DirectConnection)
    spin()
    assert box("setModel").property("editText") == "claude-haiku-5-5"
    QMetaObject.invokeMethod(dlg, "close", Qt.ConnectionType.DirectConnection)
    spin()
    ctl.wizard.chooseProvider("antigravity_cli")
    pump(lambda: "antigravity_cli" in asked, 5, "Gemini 로그인 확인")
    QMetaObject.invokeMethod(dlg, "open", Qt.ConnectionType.DirectConnection)
    spin()
    assert box("setModel").property("editText") == "gemini-4-hydrogen-high"
    assert box("setPreciseModel").property("editText") == "gemini-4-neon-high"
    assert "Google" in box("aiLoginHint").property("text")
    assert ctl.preciseModelLabel == "Gemini 4 Neon (High)"
    ctl.setSetting("model", "gemini-4-neon-low")
    assert ctl.settings.agy_model == "gemini-4-hydrogen-high" and ctl.settingsDirty  # 설정 창에서는 '저장'을 눌러야 반영된다
    ctl.applySettings()
    assert ctl.settings.agy_model == "gemini-4-neon-low" and ctl.settings.model == "claude-haiku-5-5"
    QMetaObject.invokeMethod(dlg, "close", Qt.ConnectionType.DirectConnection)
    ctl.wizard.chooseProvider("claude_cli")
    spin()
    QMetaObject.invokeMethod(dlg, "open", Qt.ConnectionType.DirectConnection)
    spin()
    assert box("setModel").property("editText") == "claude-haiku-5-5"
    assert ctl.settings.model == "claude-haiku-5-5" and ctl.settings.agy_model == "gemini-4-neon-low"
    check_qml(gui)
    ctl.shutdown()


def s_multi_window(tmp):
    """여러 창: 열린 창 목록이 늘 갱신되고, 칩·창 추가 목록·@ 멘션이 QML 오류 없이 동작하며, 닫힌 창은 자동으로 빠진다."""
    gui, ctl = make_gui(tmp)
    wins = [FakeWin(101, "시험관리 - 접수", "fiti.exe"), FakeWin(102, "메모장", "notepad.exe"), FakeWin(103, "계산기", "calc.exe")]
    alive = {101, 102, 103}
    ctl._lister = lambda: list(wins)
    ctl._alive = lambda h: h in alive
    ctl.refreshWindows()
    pump(lambda: len(ctl.openwins.items) == 3, 5, "열린 창 목록")
    assert [r["exe"] for r in ctl.openwins.items][:3] and ctl.use.items == []
    check_qml(gui)

    # 창 추가 = QML 팝업 하나(R11): '@' 목록과 같은 openwins를 같은 순서·같은 이름으로 보인다
    dlg = gui.window.findChild(QObject, "winPickDlg")
    ctl.addWindowDialog()
    pump(lambda: dlg.property("opened") is True, 5, "창 추가 팝업")
    check_qml(gui)
    QMetaObject.invokeMethod(dlg, "close")
    pump(lambda: dlg.property("visible") is False, 5, "닫힘")
    assert ctl.use.items == []  # 닫으면 아무 일도 없다
    web_asked = []
    ctl.webOpenRequested.connect(lambda: web_asked.append(1))
    ctl.addWindowDialog()
    pump(lambda: dlg.property("opened") is True, 5, "창 추가 팝업")
    QMetaObject.invokeMethod(gui.window.findChild(QObject, "winPickWeb"), "click", Qt.ConnectionType.DirectConnection)
    pump(lambda: web_asked == [1], 5, "웹 브라우저 열기")
    pump(lambda: dlg.property("visible") is False, 5, "닫힘")

    # 사용 창 두 개: 하나는 조작, 하나는 참조. 실제 워커 대신 가짜 연결을 쓴다.
    def fake_add(hwnd, app, elevated=False, name=None, title_hint="", access="write"):
        program = ctl.session.window_name(hwnd, app) or "프로그램"
        t = ctl.session._register(Target(name or ctl.session.display_name(title_hint, program), FakeClient(), "창 '%s'" % title_hint,
                                         generic=True, access=access, hwnd=hwnd, title=title_hint, program=program))
        return {"title": title_hint, "generic": True, "adapter": "가짜", "name": t.name, "access": t.access}

    ctl.session.add_target = fake_add
    ctl.session.window_name = staticmethod(lambda h, app=None: {101: "fiti", 102: "notepad", 103: "calc"}.get(h))
    # 선택기에서 고른 창은 참조/조작 그대로 추가되고, 이미 쓰는 창은 선택기 목록에서 빠진다
    ctl.addWindowDialog()
    pump(lambda: dlg.property("opened") is True, 5, "창 추가 팝업")
    dlg.setProperty("curHwnd", 101)  # 목록에서 그 줄을 고르고 [조작으로 추가]
    QMetaObject.invokeMethod(gui.window.findChild(QObject, "winPickWrite"), "click", Qt.ConnectionType.DirectConnection)
    pump(lambda: len(ctl.use.items) == 1, 5, "첫 창 추가(선택기)")
    pump(lambda: 101 not in [r["hwnd"] for r in ctl.openwins.items], 5, "사용 중인 창은 팝업 목록에서 빠진다")
    ctl.useWindow(102, "read")
    pump(lambda: len(ctl.use.items) == 2, 5, "둘째 창 추가")
    FITI, NOTE, CALC = "시험관리 - 접수 — fiti", "메모장 — notepad", "계산기 — calc"  # 이름 = 창 제목 — 프로그램(@ 목록에 보이는 글과 같다)
    assert [(r["name"], r["access"]) for r in ctl.use.items] == [(FITI, "write"), (NOTE, "read")]
    assert ctl.session.find_target(FITI).program == "fiti"  # 규칙 사전용 프로그램 이름은 따로 유지
    pump(lambda: [r["hwnd"] for r in ctl.openwins.items] == [103], 5, "사용 중인 창은 열린 창 목록에서 빠진다")
    assert ctl.targetTitle == FITI + ", " + NOTE
    # 같은 창을 다시 추가해도 중복되지 않고 권한만 바뀐다(실제 세션 로직)
    # 권한 전환·사용 끝
    ctl.setAccess(NOTE, "write")
    assert ctl.session.find_target(NOTE).access == "write" and ctl.use.items[1]["access"] == "write"
    # @ 멘션 후보: 사용 중인 창 → 열린 창
    got = ctl.mentionSearch("")
    assert [g["kind"] for g in got] == ["use", "use", "open"] and got[2]["name"] == CALC and got[2]["label"] == CALC
    assert got[0]["actions"] == ["write", "read", "release"] and got[2]["actions"] == ["write", "read"]
    assert got[2]["sub"].startswith("calc.exe")
    assert [g["name"] for g in ctl.mentionSearch("메모")] == [NOTE]
    check_qml(gui)

    # 입력창에 @를 치면 후보가 뜨고, 고르면 이름이 들어가고 필요하면 창이 추가된다
    bar = gui.window.findChild(QObject, "winBar")
    assert bar is not None
    inp = gui.window.findChild(QObject, "mentionPopup")
    assert inp is not None
    root_bar = inp.parent()
    inp_text = gui.window.findChild(QObject, "inputText")
    assert inp_text is not None
    inp_text.setProperty("text", "이거 @계산")
    inp_text.setProperty("cursorPosition", 6)
    pump(lambda: inp.property("opened"), 5, "멘션 팝업")
    shot(gui, "multi_mention")
    from PySide6.QtCore import Q_ARG
    QMetaObject.invokeMethod(root_bar if False else gui.window.findChild(QObject, "inputBar"), "pickMention", Qt.ConnectionType.DirectConnection, Q_ARG("QVariant", 0))
    pump(lambda: "@" + CALC + " " in inp_text.property("text"), 5, "멘션 삽입(목록에 보인 이름 그대로)")
    pump(lambda: any(r["name"] == CALC for r in ctl.use.items), 5, "멘션으로 창 추가")
    assert [r["access"] for r in ctl.use.items if r["name"] == CALC] == ["write"]

    # @ 목록의 동작 고르기: 사용 중인 창을 참조로 바꾸기, 해제하기(키보드로 ←→ 고른 값과 같은 호출)
    inp_text.setProperty("text", "@메모")
    inp_text.setProperty("cursorPosition", 3)
    pump(lambda: inp.property("opened"), 5, "멘션 팝업(사용 중인 창)")
    bar_in = gui.window.findChild(QObject, "inputBar")
    assert bar_in.property("mentionAct") == 0  # 사용 중인 창은 지금 권한(조작)이 처음 선택돼 있다
    QMetaObject.invokeMethod(bar_in, "pickMentionAct", Qt.ConnectionType.DirectConnection, Q_ARG("QVariant", 0), Q_ARG("QVariant", 1))
    pump(lambda: ctl.session.find_target(NOTE).access == "read", 5, "참조로 전환")
    inp_text.setProperty("text", "@메모")
    inp_text.setProperty("cursorPosition", 3)
    pump(lambda: inp.property("opened"), 5, "멘션 팝업 2")
    QMetaObject.invokeMethod(bar_in, "pickMentionAct", Qt.ConnectionType.DirectConnection, Q_ARG("QVariant", 0), Q_ARG("QVariant", 2))
    pump(lambda: ctl.session.find_target(NOTE) is None, 5, "@에서 해제")
    assert inp_text.property("text") == ""  # 해제하면 @글자는 입력창에서 지운다
    # 칩 줄로 키보드 이동(Ctrl+Shift+W)이 오류 없이 된다
    QMetaObject.invokeMethod(bar, "focusChips", Qt.ConnectionType.DirectConnection)
    pump(lambda: True, 0.1)
    check_qml(gui)
    ctl.setAccess(FITI, "write")

    # 창이 닫히면 사용이 끝나고 알려 준다
    alive.discard(102)
    wins[:] = [w for w in wins if w.hwnd != 102]
    ctl.refreshWindows()
    pump(lambda: all(r["name"] != "notepad" for r in ctl.use.items), 5, "닫힌 창 제거")
    shot(gui, "multi_bar")
    ctl.releaseWindow(FITI)
    assert [r["name"] for r in ctl.use.items] == [CALC]
    check_qml(gui)
    ctl.shutdown()


def s_convenience(tmp):
    """편의 기능: 글자 크기·시스템 테마, 입력 기록 ↑, 폴더 첨부, 긴 글 접기, 자주 쓰는 요청, 표·코드 복사,
    엑셀 저장, 다시 실행, 인용, 대화 고정·검색, 진행 막대, 알림, 규칙으로 저장."""
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWidgets import QFileDialog

    gui, ctl = make_gui(tmp)
    win = gui.window

    # --- 글자 크기(Ctrl+휠·단축키가 부르는 슬롯)와 시스템 테마
    assert ctl.settings.font_scale == 100
    ctl.changeFontScale(1)
    ctl.changeFontScale(1)
    assert ctl.settings.font_scale == 120 and ctl.settingsMap["font_scale"] == 120
    ctl.changeFontScale(0)
    assert ctl.settings.font_scale == 100
    ctl.quickSetting("font_scale", 999)
    assert ctl.settings.font_scale == 200  # 상한
    ctl.quickSetting("font_scale", 1)
    assert ctl.settings.font_scale == 70  # 하한
    ctl.quickSetting("font_scale", 100)
    assert isinstance(ctl.systemDark, bool)
    ctl.setSetting("theme", "system")
    ctl.setSetting("theme", "light")

    # --- 요청 보내기 + 입력 기록 + 다시 실행
    async def script(r, text, images):
        ctl.io.event(E.make(E.TEXT, text="답변: " + text + "\n\n| a | b |\n|---|---|\n| =1+1 | 2 |\n\n```py\nprint(1)\n```"))

    runner = FakeRunner(script)
    install(ctl, runner)
    ctl.send("첫 요청")
    pump(lambda: not ctl.busy, what="첫 요청 끝")
    ctl.send("둘째 요청")
    pump(lambda: not ctl.busy and len(runner.seen) == 2, what="둘째 요청 끝")
    assert ctl.historyPrev("") == "둘째 요청"
    assert ctl.historyPrev("") == "첫 요청"
    assert ctl.historyPrev("") == "첫 요청"  # 맨 앞에서 멈춘다
    assert ctl.historyNext() == "둘째 요청"
    assert ctl.historyNext() == ""  # 쓰던 글(빈칸)로 돌아온다
    ctl.historyPrev("쓰던 글")
    ctl.historyReset()
    assert ctl.historyNext() == "쓰던 글"  # reset 전의 초안은 유지된다
    last_ai = max(i for i, it in enumerate(ctl.chat.items) if it["kind"] == "ai")
    assert ctl.isLastAi(last_ai) and not ctl.isLastAi(0)
    ctl.rerunLast()
    pump(lambda: len(runner.seen) == 3 and not ctl.busy, what="다시 실행")
    assert "둘째 요청" in runner.seen[2][0]
    ai_rows = [i for i, it in enumerate(ctl.chat.items) if it["kind"] == "ai"]
    assert ctl.isLastAi(ai_rows[-1]) and not ctl.isLastAi(ai_rows[0])

    # --- 표 복사(탭 구분)·엑셀 저장(수식은 글자로 저장)·코드 복사·인용
    rows = [["이름", "값"], ["=1+1", "2"], ["줄\n바꿈", None]]
    ctl.copyTable(rows)
    assert QGuiApplication.clipboard().text() == "이름\t값\n=1+1\t2\n줄 바꿈\t"
    dest = tmp / "표.xlsx"
    QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (str(dest), ""))
    ctl.saveTableXlsx(rows)
    from openpyxl import load_workbook
    ws = load_workbook(dest).active
    assert ws["A2"].value == "=1+1" and ws["A2"].data_type == "s", (ws["A2"].value, ws["A2"].data_type)
    assert ws["A3"].value == "줄 바꿈" and ws.max_row == 3
    got = []
    ctl.quoteRequested.connect(got.append)
    ctl.quote("가나다\n\n라마바")
    assert got == ["> 가나다\n> 라마바\n\n"]

    # --- 폴더 첨부(바로 아래 지원 파일만)·긴 글 접기
    d = tmp / "묶음"
    d.mkdir()
    (d / "a.txt").write_text("가", encoding="utf-8")
    (d / "b.csv").write_text("x,y\n1,2\n", encoding="utf-8")
    (d / "c.exe").write_bytes(b"MZ")
    (d / "sub").mkdir()
    (d / "sub" / "d.txt").write_text("깊은 곳", encoding="utf-8")
    from PySide6.QtCore import QUrl
    ctl.addFiles([QUrl.fromLocalFile(str(d))])
    names = sorted(it["name"] for it in ctl.attach.items)
    assert names == ["a.txt", "b.csv"], names
    ctl.clearAttachments() if hasattr(ctl, "clearAttachments") else None
    QGuiApplication.clipboard().setText("짧은 글")
    assert ctl.pasteLongText() is False
    QGuiApplication.clipboard().setText("긴 글 " * 1500)
    assert ctl.clipboardTextLength() > 3000 and ctl.pasteLongText() is True
    assert any(it["name"].startswith("붙여넣은_글_") for it in ctl.attach.items)

    # --- 자주 쓰는 요청
    ctl.addTemplate("접수", "엑셀의 접수 건을 등록해줘")
    assert [t["name"] for t in ctl.templateSearch("")] == ["접수"] and ctl.templateSearch("없는말") == []
    tid = ctl.templateSearch("접수")[0]["id"]
    ctl.deleteTemplate(tid)
    assert ctl.templateSearch("") == []

    # --- 대화 고정·검색
    ctl.newChat()
    runner.script = lambda r, t, i: asyncio.sleep(0)
    ctl.send("파란색 보고서 만들어줘")
    pump(lambda: not ctl.busy, what="셋째 대화")
    ctl.newChat()
    ctl.send("빨간색 정리")
    pump(lambda: not ctl.busy, what="넷째 대화")
    assert ctl.convs.rowCount() >= 3
    ctl.searchConversations("파란색")
    assert [c["title"] for c in ctl.convs.items] == ["파란색 보고서 만들어줘"]
    ctl.searchConversations("")
    older = next(c for c in ctl.convs.items if c["title"] == "파란색 보고서 만들어줘")
    assert ctl.convs.items[0]["title"] != older["title"] or ctl.convs.rowCount() == 1
    ctl.togglePin(older["id"])
    assert ctl.convs.items[0]["id"] == older["id"] and ctl.convs.items[0]["pinned"] is True
    ctl.togglePin(older["id"])
    assert not any(c["pinned"] for c in ctl.convs.items)

    # --- 진행 막대·알림
    notes = []
    ctl.attentionRequested.connect(lambda t, m: notes.append(m))
    ctl._apply(E.make(E.PROGRESS, done=2, total=5, label="등록"))
    assert (ctl.progressDone, ctl.progressTotal) == (2, 5)
    ctl.send("진행 시험")
    pump(lambda: not ctl.busy, what="진행 시험 끝")
    assert (ctl.progressDone, ctl.progressTotal) == (0, 0)  # 새 요청·끝에서 비워진다
    assert any("끝났습니다" in m for m in notes)  # 컨트롤러는 항상 알림 신호를 낸다
    win.show()
    win.requestActivate()
    pump(lambda: win.isActive(), 5, "창 활성")
    n_active = len(gui.notifications)
    gui._on_attention("EasyWinWork", "앞에서 보는 중")
    assert len(gui.notifications) == n_active  # 사용자가 앞에서 보고 있으면 알리지 않는다
    win.hide()  # 트레이로 숨은 상태 = 사용자가 안 보고 있다
    n0 = len(gui.notifications)
    ctl.send("숨김 중 요청")
    pump(lambda: not ctl.busy, what="숨김 중 요청 끝")
    assert len(gui.notifications) > n0 and "끝났습니다" in gui.notifications[-1][1]
    win.show()
    ctl.setSetting("notify", False)
    k = len(gui.notifications)
    ctl.send("알림 끔")
    pump(lambda: not ctl.busy, what="알림 끔 끝")
    assert len(gui.notifications) == k
    ctl.setSetting("notify", True)

    # --- 화면 부품이 실제로 만들어졌다(답변 아래 단추·표·코드 단추·검색 칸)
    ctl.newChat()
    runner.script = script  # 표·코드가 든 답변을 다시 돌려주는 대본
    ctl.send("버튼 확인")
    pump(lambda: not ctl.busy, what="버튼 확인 요청")
    for _ in range(40):
        QCoreApplication.processEvents()
        time.sleep(0.02)
    for oname in ("btnCopyAnswer", "btnQuoteAnswer", "btnRuleFromAnswer", "btnRerun", "btnCopyTable", "btnSaveTable",
                  "btnCopyCode", "btnOnTop", "btnCompact", "btnTemplate", "convSearch", "progressBar"):
        assert find_item(win.contentItem(), oname) is not None, oname + " 없음"

    # --- 규칙으로 저장: 규칙 사전이 열리고 메모에 답변 앞부분이 미리 들어간다
    from PySide6.QtCore import QMetaObject, Q_ARG, Qt
    QMetaObject.invokeMethod(win, "addRuleFromAnswer", Qt.ConnectionType.DirectConnection, Q_ARG("QVariant", "KS K 0850은 의류 시험이다   " * 30))
    for _ in range(30):
        QCoreApplication.processEvents()
        time.sleep(0.01)
    dlg = win.findChild(QObject, "rulesDlg")
    assert dlg.property("opened") is True or dlg.property("visible") is True
    assert dlg.property("prefillNote") == ""  # 열릴 때 메모칸에 넣고 비운다
    note = dlg.findChild(QObject, "ruleNote")
    assert note is not None and note.property("text").startswith("KS K 0850은 의류 시험이다") and len(note.property("text")) <= 300
    check_qml(gui)
    ctl.shutdown()


def s_window_watch_real(tmp):
    """진짜 열린 창 조회(읽기만 한다): 감시를 켜면 열린 창 목록이 채워지고 자기 자신(앱 창)은 빠진다."""
    gui, ctl = make_gui(tmp)
    ctl.startWindowWatch()
    pump(lambda: len(ctl.openwins.items) > 0, 15, "열린 창 목록")
    r = ctl.openwins.items[0]
    assert r["title"] and r["exe"] and isinstance(r["hwnd"], int)
    assert all(x["hwnd"] != int(gui.window.winId()) for x in ctl.openwins.items)
    check_qml(gui)
    ctl.shutdown()


def s_code_changes(tmp):
    """F13: 코드 승인 카드에 '바뀌는 것'이 있으면 목록을 보이고 코드는 접는다(단추로 펼침). 요약에 빠진 동작이 있으면 경고 + 펼침.
    F19: 마지막 답변이 물음 + 번호 보기로 끝나면 단추 카드가 생기고, 누르면 그 글이 다음 요청으로 간다."""
    gui, ctl = make_gui(tmp)
    code = ["    ws.Cells(%d, 4).Value = '재시험'" % i for i in range(2, 30)]
    ch = {"summary": "불합격 행 D열에 '재시험'", "groups": [{"title": "시트 접수", "items": [
        {"effect": "바꾸기", "target": "D2:D29", "detail": "'재시험'", "count": 12}, {"effect": "날리기", "target": "모름"}]}],
          "unsure": ["불합격 행 수"], "risks": [], "warn": []}
    warn = dict(ch, risks=["삭제"], warn=["삭제"])

    async def script(r, text, images):
        io = ctl.io
        if text.startswith("해줘"):
            await asyncio.to_thread(io.approve, "코드를 실행할까요?", ["대상: 시험", "하는 일: 표시", "코드:"] + code, "action", ch)
            await asyncio.to_thread(io.approve, "코드를 실행할까요?", ["대상: 시험", "코드:"] + code, "action", warn)
            io.event(E.make(E.TEXT, text="두 방법이 있습니다.\n\n어느 쪽으로 할까요?\n1. 마크업으로 넣기\n2. 캡처해서 붙이기"))
        else:
            io.event(E.make(E.TEXT, text="알겠습니다: " + text))

    runner = FakeRunner(script)
    install(ctl, runner)
    ctl.send("해줘")
    pump(lambda: any(it["kind"] == "approve" for it in ctl.chat.items), what="승인 카드")
    for _ in range(30):
        QCoreApplication.processEvents(); time.sleep(0.01)
    root = gui.window.contentItem()
    box = _find_item(root, "approveChanges")
    assert box is not None and box.isVisible()
    assert not _find_item(root, "approveCode").isVisible()  # 코드는 접힘
    items = [x for x in _find_all(root, "changesItem")]
    assert len(items) == 2 and "(12곳)" in items[0].property("text")
    toggle = _find_item(root, "approveCodeToggle")
    assert toggle.isVisible() and "28줄" in toggle.property("text")
    shot(gui, "code_changes_folded")
    _click_item(gui, toggle)
    pump(lambda: _find_item(root, "approveCode").isVisible(), what="코드 펼침")
    card = next(it for it in ctl.chat.items if it["kind"] == "approve")
    ctl.decide(card["cardId"], True, "")
    pump(lambda: sum(1 for it in ctl.chat.items if it["kind"] == "approve") == 2, what="두 번째 카드")
    for _ in range(30):
        QCoreApplication.processEvents(); time.sleep(0.01)
    cards = [it for it in ctl.chat.items if it["kind"] == "approve"]
    warn_txt = [x for x in _find_all(root, "changesWarn") if x.isVisible()]
    assert warn_txt and "삭제" in warn_txt[-1].property("text")
    shot(gui, "code_changes_warn")
    ctl.decide(cards[1]["cardId"], True, "")
    pump(lambda: not ctl.busy, what="요청 끝")
    asks = [it for it in ctl.chat.items if it["kind"] == "ask"]
    assert len(asks) == 1 and asks[0]["payload"]["options"] == ["마크업으로 넣기", "캡처해서 붙이기"], asks
    shot(gui, "choice_card")
    ctl.answer(asks[0]["cardId"], "캡처해서 붙이기")
    pump(lambda: len(runner.seen) == 2 and not ctl.busy, what="보기 보내기")
    assert runner.seen[1][0].startswith("캡처해서 붙이기")
    assert next(it for it in ctl.chat.items if it["kind"] == "ask")["state"] == "answered"
    assert not [it for it in ctl.chat.items if it["kind"] == "ask" and it["state"] == "active"]
    check_qml(gui)
    ctl.shutdown()


def _find_all(item, name, out=None):
    out = [] if out is None else out
    if item.objectName() == name:
        out.append(item)
    for ch in item.childItems():
        _find_all(ch, name, out)
    return out

def s_guide_info(tmp):
    """F18: 비전으로만 다루는 창은 칩에 '비전' 표시, 칩 메뉴 '프로그램 정보'에 조작 방식·이유. F17: 정보 창에서 가이드 화면으로 가서
    창이 연결되지 않은 프로그램도 가이드를 쓰고, 규칙 사전에서도 같은 화면이 열린다."""
    gui, ctl = make_gui(tmp)

    class GenClient(FakeClient):
        def call_tool(self, name, **a):
            if name == "win_state":
                return {"ok": True, "adapter": "화면(비전) (주 방식 정확도: 낮음)", "class": "ThunderRT6FormDC",
                        "controls": {"std": 0, "custom": 14, "edits": 0},
                        "adapters": [{"adapter": "win32", "status": "unavailable", "accuracy": "-", "reason": "읽고 쓸 수 있는 표준 컨트롤이 없습니다(자식 창 14개)."},
                                     {"adapter": "uia", "status": "unavailable", "accuracy": "-", "reason": "접근성 요소가 거의 없습니다(2개)."},
                                     {"adapter": "vision", "status": "ready", "accuracy": "낮음", "reason": "화면 캡처를 AI가 읽고 좌표로 조작합니다."}]}
            return {"ok": True}

    ctl.session.targets = [Target("가상업무", GenClient(), "창 '가상업무' (일반 모드, 화면 지도 없음. 조작 방식: 화면(비전) (주 방식 정확도: 낮음))",
                                  generic=True, program="가상업무", title="가상업무 — 접수")]
    ctl.learn.store.touch_program("메모장", "program")
    ctl._refresh_use()
    for _ in range(20):
        QCoreApplication.processEvents(); time.sleep(0.01)
    root = gui.window.contentItem()
    vis = _find_item(root, "chipVision")
    assert vis is not None and vis.isVisible()
    ctl.windowInfo("가상업무")
    dlg = gui.window.findChild(QObject, "winInfoDlg")
    pump(lambda: dlg.property("visible"), what="프로그램 정보 창")
    for _ in range(20):
        QCoreApplication.processEvents(); time.sleep(0.01)
    vals = [x.property("text") for x in _find_all(dlg.property("contentItem"), "infoValue")]
    assert "화면 보고 좌표 클릭(비전)" in vals and "낮음" in vals, vals
    assert not any("접근성" in v for v in vals if v.startswith("입력칸")), vals  # 통로 기억이 없으면 줄이 없다
    assert not _find_item(dlg.property("contentItem"), "infoForgetChannels").property("visible")
    shot(gui, "window_info")
    QMetaObject.invokeMethod(dlg, "close")
    # 5차 G10: 통로 기억이 있으면 '입력 통로' 한 줄과 [통로 기억 지우기]
    ctl.channels.record("가상업무", "", "type", "uia:edit/WPF", [("uia", True)])
    ctl.channels.record("가상업무", "", "select", "ThunderRT6ComboBox", [("message", True)])
    ctl.windowInfo("가상업무")
    pump(lambda: dlg.property("visible") and "입력칸은 접근성, 목록·콤보는 창 메시지" in
         [x.property("text") for x in _find_all(dlg.property("contentItem"), "infoValue")], what="입력 통로 줄")
    forget = _find_item(dlg.property("contentItem"), "infoForgetChannels")
    assert forget.property("visible")
    _click_item(gui, forget)
    pump(lambda: not ctl.channels.has("가상업무") and not dlg.property("visible"), what="통로 기억 지우기")
    ctl.windowInfo("가상업무")
    pump(lambda: dlg.property("visible"), what="프로그램 정보 창(다시)")
    for _ in range(20):
        QCoreApplication.processEvents(); time.sleep(0.01)
    _click_item(gui, _find_item(dlg.property("contentItem"), "infoGuide"))
    g = gui.window.findChild(QObject, "progGuideDlg")
    pump(lambda: g.property("visible"), what="가이드 화면")
    assert g.property("app") == "가상업무"
    note = _find_item(g.property("contentItem"), "guideNote")
    note.setProperty("text", "- 접수 저장: F5 대신 [등록] 단추 → 목록 맨 아래에 새 줄")
    _click_item(gui, _find_item(g.property("contentItem"), "guideSave"))
    pump(lambda: len(ctl.learn.guideRules("가상업무")) == 1, what="가이드 저장")
    progs = [p["app"] for p in ctl.learn.programList()]
    assert "가상업무" in progs and "메모장" in progs, progs
    for _ in range(20):
        QCoreApplication.processEvents(); time.sleep(0.01)
    shot(gui, "guide_dialog")
    g.setProperty("app", "메모장")  # 창이 연결되지 않은 프로그램도 쓸 수 있다
    assert ctl.learn.saveGuide("", "메모장", "- 찾기: Ctrl+F → 찾은 곳 선택됨") == ""
    QMetaObject.invokeMethod(g, "close")
    r = gui.window.findChild(QObject, "rulesDlg")
    QMetaObject.invokeMethod(r, "open")
    pump(lambda: r.property("visible"), what="규칙 사전")
    _click_item(gui, _find_item(r.property("contentItem"), "openGuides"))
    pump(lambda: g.property("visible") and not r.property("visible"), what="규칙 사전에서 가이드 화면")
    check_qml(gui)
    ctl.shutdown()

def s_activity(tmp):
    """5차 G2: 지금 무엇을 기다리는지 한 줄로 보인다(생각 중 / 도구 실행 중 / 승인·답 대기 / AI 응답을 기다리는 중 · 흐른 시간).
    중지하면 다음 요청 앞에 알림을 붙이도록 실행층에 알리고, 무응답으로 다시 연결한 일은 파일에 남긴다."""
    import types

    gui, ctl = make_gui(tmp)
    seen, gate = {}, {}
    stops = []
    ctl.session.execu = types.SimpleNamespace(note_user_stop=lambda: stops.append(1), note_closed=lambda *a: None,
                                              reset_approvals=lambda: None)
    line = gui.window.findChild(QObject, "activityLine")
    assert line is not None and not line.property("visible") and ctl.activity == ""

    def snap(name):
        for _ in range(8):
            QCoreApplication.processEvents()
            time.sleep(0.01)
        seen[name] = (ctl.activity, bool(line.property("visible")))

    async def step(name):
        gate[name] = False
        while not gate[name]:
            await asyncio.sleep(0.01)

    async def script(r, text, images):
        io = ctl.io
        await step("think")
        io.event(E.make(E.TOOL_START, name="get_state", args={}))
        await step("tool")
        io.event(E.make(E.TOOL_END, name="get_state", ok=True, elapsed=0.1, summary="ok"))
        io.event(E.make(E.AI_WAIT, seconds=72))
        await step("wait")
        io.event(E.make(E.AI_WAIT, seconds=0))
        await step("back")
        io.event(E.make(E.AI_STALL, provider="antigravity_cli", clues=["E 00:18:13 rpc.go:77 deadline exceeded"]))
        t = asyncio.create_task(asyncio.to_thread(io.approve, "등록할까요?", ["a: 1"]))
        await step("approve")
        io.decide(io.broker.active_ids()[0], True)
        await t
        t = asyncio.create_task(asyncio.to_thread(io.ask, "어느 쪽?", ["A", "B"]))
        await step("ask")
        io.answer(io.broker.active_ids()[0], "A")
        await t
        await step("hang")

    def go(name, cond=lambda: True):
        pump(lambda: name in gate and cond(), what=name)
        snap(name)
        gate[name] = True

    runner = FakeRunner(script)
    install(ctl, runner)
    ctl.send("일해줘")
    go("think")
    go("tool", lambda: ctl.activity.startswith("도구 실행 중"))
    go("wait", lambda: ctl.activity.startswith("AI 응답"))
    go("back", lambda: ctl.activity == "AI가 생각하는 중")
    go("approve", lambda: bool(ctl.io.broker.active_ids()) and ctl.activity.startswith("승인"))
    go("ask", lambda: bool(ctl.io.broker.active_ids()) and ctl.activity.startswith("답"))
    pump(lambda: "hang" in gate, what="마지막 단계")
    assert seen["think"] == ("AI가 생각하는 중", True), seen
    assert seen["tool"][0].startswith("도구 실행 중: ") and seen["wait"] == ("AI 응답을 기다리는 중 · 1분 12초째", True), seen
    assert seen["back"][0] == "AI가 생각하는 중" and seen["approve"][0] == "승인을 기다리는 중" and seen["ask"][0] == "답을 기다리는 중", seen
    shot(gui, "activity")
    ctl.stop()
    gate["hang"] = True
    pump(lambda: not ctl.busy, what="중지 후 종료")
    assert stops == [1]  # 다음 요청 앞에 '직전 작업은 사용자가 중지했습니다'를 붙이게 실행층에 알렸다
    for _ in range(8):
        QCoreApplication.processEvents()
    assert ctl.activity == "" and not line.property("visible")
    log = (tmp / "logs" / "ai_stall.log").read_text(encoding="utf-8")
    assert "antigravity_cli 무응답으로 다시 연결" in log and "rpc.go:77 deadline exceeded" in log
    ctl.stop()  # 일하지 않을 때의 중지는 알리지 않는다
    assert stops == [1]
    check_qml(gui)
    ctl.shutdown()


def _hit_server():
    """요청을 세는 로컬 서버(이 시험만 쓴다). (주소 앞부분, 받은 경로 목록, 서버)를 돌려준다."""
    import base64
    import http.server
    import threading

    hits: list[str] = []
    png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(png)))
            self.end_headers()
            self.wfile.write(png)

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return "http://127.0.0.1:%d" % srv.server_address[1], hits, srv


def _walk(item, out=None):
    out = [] if out is None else out
    out.append(item)
    for ch in item.childItems():
        _walk(ch, out)
    return out


def s_hostile_text(tmp):
    """5차 G1: 바깥에서 온 글(AI 답·승인 카드의 코드 줄·질문·창 제목)에 그림 문법과 태그가 있어도
    화면이 스스로 요청을 보내지 않고, 글자 그대로 보이며, 부품 너비를 넘지 않는다."""
    from PySide6.QtCore import QUrl
    from PySide6.QtQml import QQmlComponent, QQmlEngine, QQmlExpression

    base, hits, srv = _hit_server()
    bad = '<img src="%s/%s.png" width="1600" height="900"> <b>굵게</b>'
    gui, ctl = make_gui(tmp)
    client = FakeClient()
    ctl.session.targets.extend([Target((bad % (base, "chip")) + " - 브라우저", client, "d", generic=True, title=bad % (base, "title"), hwnd=1)])
    ctl._refresh_use()
    ctl._title = bad % (base, "conv")
    ctl.titleChanged.emit()
    # 닫힌 태그(<img …/>)여야 화면 부품이 거르지 않았을 때 실제로 그림이 된다. 끝의 세 줄은 독립 검토에서 살아남았던 모양
    md = ("답 ![도표](%s/md.png) 과 <img src=\"%s/mdhtml.png\"/>\n\n| 칸 | 값 |\n|---|---|\n| ![c](%s/cell.png) | <img src=\"%s/cellhtml.png\"/> |\n\n"
          "- 목록 ![l](%s/list.png)\n\n> 인용 <img src=\"%s/quote.png\"/>\n\n"
          "!![겹침](%s/bang.png) ![이름 `코드` 끝](%s/span.png) \\`<img src=\"%s/esc.png\"/>\\`" % ((base,) * 9))
    for ev in [
        E.make(E.TURN_START, turn_id="t1", text=bad % (base, "user"), attachments=[{"name": bad % (base, "att")}]),
        E.make(E.TOOL_START, name="web_run", args={"description": bad % (base, "toolarg")}),
        E.make(E.TOOL_END, name="web_run", ok=True, elapsed=0.1, summary=bad % (base, "toolsum")),
        E.make(E.TEXT, text=md),
        E.make(E.ASK, card_id="c1", question=bad % (base, "ask"), options=[bad % (base, "opt1"), "보통 답"]),
        E.make(E.PICK, card_id="c2", question=bad % (base, "pick"), reason="not_found", kind="field", program="mockapp",
               candidates=[{"id": "w:1", "label": bad % (base, "cand"), "kind": "edit", "value": bad % (base, "candval")}]),
        E.make(E.APPROVE, card_id="c3", title=bad % (base, "aptitle"), danger=True,
               lines=["const html = '<img src=\"%s/card.png\">'; hid.dispatchEvent(new ClipboardEvent('paste'))" % base,
                      bad % (base, "line2"), "<img src='%s/line3.png'>" % base]),
        E.make(E.NOTICE, level="warn", text=bad % (base, "notice")),
        E.make(E.ERROR, text=bad % (base, "error")),
    ]:
        ctl._apply(ev)
    for _ in range(100):
        QCoreApplication.processEvents()
        time.sleep(0.02)
    shot(gui, "hostile_text")
    check_qml(gui)
    assert hits == [], "화면이 스스로 요청을 보냈다: %r" % hits
    # 보이는 글 부품은 모두 글자 그대로 형식이고(Text 0), 마크다운(3)은 TextEdit뿐이다. 그림 때문에 넓어진 것이 없다
    items = _walk(gui.window.contentItem())
    texts = [it for it in items if it.metaObject().className().startswith("QQuickText")
             and "Edit" not in it.metaObject().className() and "Input" not in it.metaObject().className()
             and "Field" not in it.metaObject().className() and "Area" not in it.metaObject().className()]
    assert len(texts) > 40, len(texts)
    def fmt(it):  # 열거형은 파이썬으로 바로 못 읽어 QML 식으로 숫자로 바꿔 읽는다
        v = QQmlExpression(gui.engine.rootContext(), it, "textFormat + 0").evaluate()
        return int(v[0] if isinstance(v, tuple) else v)

    wrong = [(it.objectName(), str(it.property("text"))[:40]) for it in texts if fmt(it) != 0]
    assert not wrong, wrong
    shown = [it for it in texts if "<img" in str(it.property("text") or "")]
    assert len(shown) >= 6, len(shown)  # 사용자 글·질문·카드 제목·코드 줄·알림 등에서 태그가 글자로 보인다
    win_w = gui.window.width()
    wide = [(it.metaObject().className(), round(float(it.property("paintedWidth") or 0)), str(it.property("text"))[:30])
            for it in items if it.metaObject().className().startswith("QQuickText") and float(it.property("paintedWidth") or 0) > win_w]
    assert not wide, wide
    tall = [(round(float(it.property("paintedHeight") or 0)), str(it.property("text"))[:30]) for it in shown
            if float(it.property("paintedHeight") or 0) > 400]
    assert not tall, tall
    # 툴팁의 공용 부품도 글자 그대로
    tip_fmt = QQmlExpression(QQmlEngine.contextForObject(gui.window), gui.window,
                             "inputBar.ToolTip.toolTip.contentItem.textFormat + 0").evaluate()
    tip_fmt = tip_fmt[0] if isinstance(tip_fmt, tuple) else tip_fmt
    assert int(tip_fmt) == 0, tip_fmt
    # 둘째 방어선: 서식 글 부품이 실수로 생겨도 화면 엔진은 바깥에 요청을 보내지 못한다
    qml = ('import QtQuick\nItem { width: 300; height: 100\n Text { textFormat: Text.RichText; text: "<img src=\\"%s/engine.png\\">" }\n'
           ' Image { source: "%s/image.png" } }' % (base, base))
    comp = QQmlComponent(gui.engine)
    comp.setData(qml.encode("utf-8"), QUrl("file:///probe.qml"))
    obj = comp.create()
    assert obj is not None, comp.errorString()
    for _ in range(80):
        QCoreApplication.processEvents()
        time.sleep(0.02)
    assert hits == [], "화면 엔진이 요청을 보냈다(차단이 듣지 않음): %r" % hits
    # 이 시험이 실제로 잡아내는지: 차단이 없는 새 엔진에서는 같은 부품이 요청을 보낸다
    free = QQmlEngine()
    comp2 = QQmlComponent(free)
    comp2.setData(qml.encode("utf-8"), QUrl("file:///probe.qml"))
    obj2 = comp2.create()
    assert obj2 is not None, comp2.errorString()
    pump(lambda: len(hits) >= 1, 8, "차단 없는 엔진의 요청(시험이 살아 있는지)")
    srv.shutdown()
    ctl.shutdown()


def _g8_fake_windows(ctl, wins, programs, tmp):
    """G8 시험용: 가짜 열린 창 목록과 가짜 연결. (added, gate, alive)를 돌려준다. gate를 닫아 두면 연결이 끝나지 않는다."""
    import threading

    from easywinwork.app import controller as C

    C.ATTACH_LOG = tmp / "attach.jsonl"  # 연결 시간 기록은 시험 폴더에
    alive = {w.hwnd for w in wins}
    added, gate = [], threading.Event()
    gate.set()
    ctl._lister = lambda: list(wins)
    ctl._alive = lambda h: h in alive

    def fake_add(hwnd, app, elevated=False, name=None, title_hint="", access="write"):
        gate.wait(10)
        added.append((hwnd, access))
        program = programs.get(hwnd, "notepad")
        t = ctl.session._register(Target(name or ctl.session.display_name(title_hint, program), FakeClient(), "창 '%s'" % title_hint,
                                         generic=True, access=access, hwnd=hwnd, title=title_hint, program=program))
        return {"title": title_hint, "generic": True, "adapter": "가짜", "name": t.name, "access": t.access}

    ctl.session.add_target = fake_add
    ctl.session.window_name = staticmethod(lambda h, app=None: programs.get(h, "notepad"))
    # 가짜 창의 '적어 둔 바로 그 창' 판정(결정 1, b0dfff0): 실제 판정은 진짜 창의 프로세스 번호를 읽어 가짜 창에서는 늘 거짓이다.
    # 창 번호가 같고 가짜 프로세스 번호(시험이 정한 w.pid)가 기록과 같으며 그 창이 아직 목록에 있을 때만 참(tests/test_g8_windows.py와 같은 규칙)
    ctl.session._exact = lambda hwnd, s: (bool(hwnd) and int(s.get("hwnd") or 0) == int(hwnd)
                                          and any(w.hwnd == int(hwnd) and int(getattr(w, "pid", 0) or 0) == int(s.get("pid") or -1)
                                                  for w in wins))
    return added, gate, alive


def s_conv_windows(tmp):
    """G8: 대화마다 고른 창을 기억한다. 지금 보는 대화를 다시 누르면 아무 일도 없고, 대화를 바꾸면 그 대화의 창으로 바뀐다.
    알림은 실제 상태(AI 기억·창)를 적고, 창을 다시 찾을 때 여럿이면 붙이지 않으며, 대화 전환으로 권한이 넓어지지 않는다."""
    gui, ctl = make_gui(tmp)
    wins = [FakeWin(101, "시험관리 - 접수", "fiti.exe", cls="FitiFrm"), FakeWin(102, "메모장", "notepad.exe", cls="Notepad"),
            FakeWin(103, "계산기", "calc.exe", cls="Calc")]
    for w in wins:
        w.pid = 9000 + w.hwnd
    added, gate, alive = _g8_fake_windows(ctl, wins, {101: "fiti", 103: "calc"}, tmp)
    FITI, NOTE, CALC = "시험관리 - 접수 — fiti", "메모장 — notepad", "계산기 — calc"
    toasts, runners = [], []
    ctl.toast.connect(toasts.append)

    def make_runner(stream=True, **kw):
        r = FakeRunner(lambda r, t, i: asyncio.sleep(0))
        r.session_ref, r.resume = "sess-%d" % (len(runners) + 1), kw.get("resume", "")
        runners.append(r)
        return r

    ctl.session.make_runner = make_runner
    chips = lambda: [(r["name"], r["access"]) for r in ctl.use.items]  # noqa: E731
    recs = lambda cid: [(s["exe"], s["access"]) for s in ctl._store.windows(cid)]  # noqa: E731

    def settle():
        pump(lambda: not ctl._restoring and not ctl.attachingHwnds, 8, "창 다시 연결")
        for _ in range(5):
            QCoreApplication.processEvents()
            time.sleep(0.01)

    ctl.refreshWindows()
    pump(lambda: len(ctl.openwins.items) == 3, 5, "열린 창 목록")
    ctl.useWindow(101, "write")
    pump(lambda: len(ctl.use.items) == 1, 5, "첫 창")
    ctl.useWindow(102, "read")
    pump(lambda: len(ctl.use.items) == 2, 5, "둘째 창")
    assert ctl.send("가 대화")
    pump(lambda: not ctl.busy, what="가 대화 끝")
    cid_a = ctl._conv_id
    # 기록은 다시 찾을 수 있는 정보(프로그램·클래스·제목·권한)다
    assert [(s["exe"], s["cls"], s["title"], s["access"], s["kind"]) for s in ctl._store.windows(cid_a)] == [
        ("fiti.exe", "FitiFrm", "시험관리 - 접수", "write", "generic"), ("notepad.exe", "Notepad", "메모장", "read", "generic")]

    # 지금 보고 있는 대화를 다시 누르면 아무 일도 하지 않는다(화면·AI 연결·창 그대로, 알림도 없음)
    n_items, runner_a, puts, orig_put = ctl.chat.rowCount(), ctl._runner, [], ctl.core.put
    ctl.core.put = lambda cmd: (puts.append(cmd[0]), orig_put(cmd))[1]
    ctl.openConversation(cid_a)
    for _ in range(10):
        QCoreApplication.processEvents()
        time.sleep(0.01)
    assert ctl.chat.rowCount() == n_items and puts == [] and ctl._runner is runner_a and runner_a is not None and not ctl._need_seed
    assert chips() == [(FITI, "write"), (NOTE, "read")] and added == [(101, "write"), (102, "read")]

    # 새 대화는 지금 창을 그대로 쓴다. 여기서 창을 빼고 더해도 '가 대화'의 기록은 바뀌지 않는다
    ctl.newChat()
    assert chips() == [(FITI, "write"), (NOTE, "read")]
    ctl.releaseWindow(NOTE)
    ctl.useWindow(103, "write")
    pump(lambda: chips() == [(FITI, "write"), (CALC, "write")], 5, "나 대화의 창")
    assert ctl.send("나 대화")
    pump(lambda: not ctl.busy, what="나 대화 끝")
    cid_b = ctl._conv_id
    assert recs(cid_b) == [("fiti.exe", "write"), ("calc.exe", "write")] and recs(cid_a) == [("fiti.exe", "write"), ("notepad.exe", "read")]

    # 대화를 바꾸면 그 대화의 창으로 바뀐다: 두 대화가 같이 쓰는 창은 그대로 두고, 아닌 창은 떼고, 없는 창은 찾아서 다시 붙인다
    gate.clear()  # 연결이 끝나지 않게 잡아 둔다
    ctl.openConversation(cid_a)
    first = ctl.chat.items[-1]
    assert ctl._conv_id == cid_a and ctl._restoring and first["kind"] == "notice" and first["level"] == "info", first
    assert first["text"].startswith("이전 대화를 불러왔습니다. AI 기억: 다음 요청 때 AI가 이 대화를 이어받습니다"), first["text"]
    assert "연결된 창: '%s'(조작 가능)." % FITI in first["text"] and "창 1개를 다시 연결하는 중" in first["text"], first["text"]
    assert "연결되어 있지 않으니" not in first["text"] and "첨부" not in first["text"]  # 사실과 다른 옛 문구는 없다(첨부도 없던 대화)
    assert chips() == [(FITI, "write")] and ctl.attachingHwnds == [102]  # 뼈대 칩으로 '연결 중'이 보인다
    # 다시 연결하는 동안에는 보내기·대화 바꾸기·새 대화를 막는다(창 없이 AI가 시작하거나 창이 뒤섞이지 않게)
    assert ctl.send("아직") is False and toasts[-1].startswith("이 대화의 창을 다시 연결하는 중"), toasts
    ctl.openConversation(cid_b)
    ctl.newChat()
    assert ctl._conv_id == cid_a and ctl.chat.items[-1] is first
    gate.set()
    settle()
    assert chips() == [(FITI, "write"), (NOTE, "read")] and added[3:] == [(102, "read")], (chips(), added)  # 접수 창은 다시 붙이지 않았다
    assert ctl.chat.items[-1]["text"] == "창 다시 연결이 끝났습니다. 연결된 창: '%s'(조작 가능), '%s'(참조 전용)." % (FITI, NOTE)
    assert ctl.send("이어서")
    pump(lambda: not ctl.busy, what="이어받은 요청 끝")
    assert runners[-1].resume == "sess-1"  # 알림에 적은 대로 AI 기억을 이어받았다
    shot(gui, "conv_windows")

    # 권한은 대화마다 적힌 대로다. 대화 전환으로 '보기만'이 '조작'으로 넓어지지 않는다
    ctl.setAccess(FITI, "read")
    assert recs(cid_a) == [("fiti.exe", "read"), ("notepad.exe", "read")]
    ctl.openConversation(cid_b)
    settle()
    assert chips() == [(FITI, "write"), (CALC, "write")]  # 나 대화에 적힌 권한
    ctl.openConversation(cid_a)
    settle()
    assert chips() == [(FITI, "read"), (NOTE, "read")] and added[-1] == (102, "read")

    # 다시 찾기: 조건(프로그램·클래스·제목)에 맞는 창이 여럿이면 붙이지 않고 알린다(추측 금지)
    ctl.openConversation(cid_b)
    settle()
    alive.discard(102)
    wins[:] = [w for w in wins if w.hwnd != 102] + [FakeWin(202, "메모장", "notepad.exe", cls="Notepad"),
                                                    FakeWin(203, "메모장", "notepad.exe", cls="Notepad")]
    alive.update({202, 203})
    n_added = len(added)
    ctl.openConversation(cid_a)
    settle()
    note = ctl.chat.items[-1]
    assert note["level"] == "warn" and "'%s' 창은 같은 프로그램·같은 제목의 창이 2개라" % NOTE in note["text"], note
    assert chips() == [(FITI, "read")] and len(added) == n_added
    # 정확히 하나면 그 창에 붙인다(프로그램을 다시 켜서 창 번호가 바뀐 경우). 권한은 적힌 대로
    ctl.openConversation(cid_b)
    settle()
    alive.discard(203)
    wins[:] = [w for w in wins if w.hwnd != 203]
    ctl.openConversation(cid_a)
    settle()
    assert added[-1] == (202, "read") and chips() == [(FITI, "read"), (NOTE, "read")], (added, chips())
    assert [s["hwnd"] for s in ctl._store.windows(cid_a)] == [101, 202]  # 기록의 창 번호도 새 것으로
    # 없으면(프로그램이 꺼짐) 알린다. 기록은 남아 있다(다시 켜면 찾으려고)
    ctl.openConversation(cid_b)
    settle()
    alive.discard(202)
    wins[:] = [w for w in wins if w.hwnd != 202]
    ctl.openConversation(cid_a)
    settle()
    note = ctl.chat.items[-1]
    assert note["level"] == "warn" and "'%s' 창은 지금 열려 있지 않거나 제목이 바뀌어 찾지 못했습니다." % NOTE in note["text"], note
    assert recs(cid_a) == [("fiti.exe", "read"), ("notepad.exe", "read")]
    ctl.releaseWindow(FITI)  # 사용자가 직접 뺀 창은 기록에서도 지운다
    assert recs(cid_a) == [("notepad.exe", "read")] and chips() == []

    # 창 기록이 없는 옛 대화: 지금 창을 그대로 두고 그렇게 알린다. AI 기억도 있는 그대로 적는다
    cid_c = ctl._store.new_conversation("옛 대화")
    ctl._store.append(cid_c, "user", {"text": "옛 요청", "attachments": ["접수.xlsx"]})
    assert ctl._store.windows(cid_c) is None
    ctl.openConversation(cid_b)
    settle()
    assert chips() == [(FITI, "write"), (CALC, "write")]
    ctl.openConversation(cid_c)
    text = ctl.chat.items[-1]["text"]
    assert "AI 기억: 이어받을 AI 쪽 대화 기록이 없습니다" in text and "이 대화에는 창 기록이 없어 지금 쓰던 창을 그대로 둡니다." in text, text
    assert "이전에 첨부한 파일은 연결되어 있지 않으니" in text
    assert chips() == [(FITI, "write"), (CALC, "write")] and not ctl._restoring and recs(cid_c) == [("fiti.exe", "write"), ("calc.exe", "write")]
    ctl._store.set_cli_session(cid_c, {"provider": "other_cli", "id": "zz"})
    ctl.openConversation(cid_a)
    settle()
    assert chips() == [] and "지금 연결된 창은 없습니다." in ctl.chat.items[-1]["text"]
    ctl.openConversation(cid_c)
    settle()
    assert any("다른 AI 연결로 한 것이라 이어받지 못합니다" in (it.get("text") or "") for it in ctl.chat.items if it["kind"] == "notice")
    assert chips() == [(FITI, "write"), (CALC, "write")]

    # 연결이 끝나지 않으면 한도까지만 기다리고 화면을 풀어 준다. 늦게 붙은 창은 받지 않는다(그 사이 대화가 바뀌었을 수 있다)
    ctl.openConversation(cid_a)
    settle()
    ctl.RESTORE_WAIT_MS = 300
    gate.clear()
    ctl.openConversation(cid_b)
    assert ctl._restoring
    pump(lambda: not ctl._restoring, 5, "기다림 한도")
    assert "오래 걸려 더 기다리지 않습니다" in ctl.chat.items[-1]["text"]
    gate.set()
    pump(lambda: not ctl.attachingHwnds, 8, "늦은 연결 정리")
    for _ in range(20):
        QCoreApplication.processEvents()
        time.sleep(0.01)
    assert chips() == [] and ctl.session.targets == [] and recs(cid_b) == [("fiti.exe", "write"), ("calc.exe", "write")]
    check_qml(gui)
    ctl.shutdown()


def s_hidden_windows(tmp):
    """G8: 창 추가 팝업의 '숨은 창도 보기' — 평소 목록의 규칙은 그대로이고, 켠 동안만 걸러진 창이 팝업에 보이며, 닫으면 다시 꺼진다."""
    gui, ctl = make_gui(tmp)
    wins = [FakeWin(101, "시험관리 - 접수", "fiti.exe"), FakeWin(102, "찾기", "fiti.exe"), FakeWin(103, "도구 상자", "fiti.exe")]
    wins[1].filtered = wins[2].filtered = True  # 평소 규칙에서 걸러지는 창
    added, gate, alive = _g8_fake_windows(ctl, wins, {101: "fiti", 102: "fiti", 103: "fiti"}, tmp)
    listed = lambda: [r["hwnd"] for r in ctl.openwins.items]  # noqa: E731
    ctl.refreshWindows()
    pump(lambda: listed() == [101], 5, "평소 목록")
    dlg = gui.window.findChild(QObject, "winPickDlg")
    ctl.addWindowDialog()
    pump(lambda: dlg.property("opened") is True, 5, "창 추가 팝업")
    chk = gui.window.findChild(QObject, "winPickHidden")
    assert chk is not None and chk.property("checked") is False and chk.property("text") == "숨은 창도 보기"
    QMetaObject.invokeMethod(chk, "toggle", Qt.ConnectionType.DirectConnection)
    pump(lambda: listed() == [101, 102, 103], 5, "숨은 창도 보임")
    assert ctl.showHiddenWindows and [r["hidden"] for r in ctl.openwins.items] == [False, True, True]
    assert [g["hwnd"] for g in ctl.mentionSearch("") if g["kind"] == "open"] == [101]  # '@' 목록은 평소 규칙 그대로
    lst = gui.window.findChild(QObject, "winPickList")
    pump(lambda: lst.property("count") == 3, 5, "팝업 목록")

    def marked(hwnd):  # 그 줄에 '숨은 창' 표시가 있는가(줄은 목록이 그려진 뒤에 생긴다)
        row, texts = find_item(lst, "winPickRow_%d" % hwnd), []

        def walk(it):
            for c in it.childItems():
                texts.append(str(c.property("text") or ""))
                walk(c)
        if row is not None:
            walk(row)
        return any(t.startswith("숨은 창") for t in texts)

    pump(lambda: marked(102) and marked(103), 5, "걸러진 창이라는 표시")
    assert not marked(101)
    shot(gui, "window_picker_hidden")
    check_qml(gui)
    dlg.setProperty("curHwnd", 102)
    QMetaObject.invokeMethod(gui.window.findChild(QObject, "winPickRead"), "click", Qt.ConnectionType.DirectConnection)
    pump(lambda: added == [(102, "read")] and len(ctl.use.items) == 1, 5, "숨은 창을 참조로 추가")
    pump(lambda: dlg.property("visible") is False and ctl.showHiddenWindows is False, 5, "닫으면 다시 꺼짐")
    pump(lambda: listed() == [101], 5, "평소 목록으로 돌아옴")
    ctl.addWindowDialog()
    pump(lambda: dlg.property("opened") is True, 5, "다시 열기")
    assert chk.property("checked") is False and ctl.showHiddenWindows is False  # 열 때마다 꺼진 채로 시작
    # AI가 창을 묻는 중(창 고르기 카드)에 숨은 창을 고르면, 실행층이 그 창을 답으로 받아 주게 알린다
    QMetaObject.invokeMethod(chk, "toggle", Qt.ConnectionType.DirectConnection)
    pump(lambda: listed() == [101, 103], 5, "숨은 창 다시 보임")
    answers = []
    ctl.io.window_answer = lambda card_id, value, label="": answers.append((card_id, value))
    ctl._window_cards.append("card-1")
    ctl.useWindow(103, "write")
    assert answers == [("card-1", "103")] and ctl.session.extra_hwnds == {103}
    ctl._window_cards.clear()
    QMetaObject.invokeMethod(dlg, "close")
    pump(lambda: dlg.property("visible") is False and ctl.showHiddenWindows is False, 5, "닫힘")
    check_qml(gui)
    ctl.shutdown()


def s_edit_backup(tmp):
    """4차 F9: 웹 편집기에 처음 쓰기 전에 실행층이 만든 백업이 요청 끝 줄에 '편집 전 백업 [보기]'로 한 번 붙고,
    보기 창은 걸러 낸 미리보기·[복사]·[자동 되돌리기]를 보인다. 되돌리기 단추는 AI가 작업 중이거나 탭이 닫혔으면 꺼진다."""
    import threading

    from PySide6.QtCore import QMetaObject, QObject, Qt
    from PySide6.QtGui import QGuiApplication

    from easywinwork.agent import attach_store as S
    from test_multi_window import CAT

    gui, ctl = make_gui(tmp)

    class WebClient:
        def __init__(self):
            self.tab_open, self.restored, self.backups = True, [], 0

        def request(self, method, **p):
            if method == "issue_approval":
                return {"token": "t"}
            assert method == "web_edit", method
            a = p.get("args") or {}
            if p["op"] == "backup":
                page = "4|http://wiki.test/edit"
                if page in (a.get("seen") or {}):  # 이번 요청에 이미 본 페이지(워커가 묻지 않고 넘김)
                    return {"ok": True, "skip": True, "page": page, "ref": a.get("ref")}
                self.backups += 1
                return {"ok": True, "key": "pg:3", "tab": 4, "ref": 3, "page_id": "pg", "page": page, "url": "http://wiki.test/edit", "title": "회의 기록 - 위키",
                        "html": '<h2>회의 기록</h2><p onclick="bad()">원래 글 <img src="https://x.test/a.png" alt="도표"></p><script>bad()</script>',
                        "text": "회의 기록\n원래 글", "structure": {"images": 1}}
            if p["op"] == "check":
                return {"ok": True, "ready": self.tab_open, "why": "" if self.tab_open else "그 탭이 닫혔습니다."}
            if p["op"] == "restore":
                self.restored.append(a)
                return {"ok": True, "same": True, "format_differs": False, "diffs": []}
            raise AssertionError(p["op"])

        def call_tool(self, name, **a):
            return {"ok": True, "verified": True}

    wc = WebClient()
    t = Target("위키 — chrome", wc, "웹", generic=True, web=True)
    ex = ToolExecutor([t], ctl.io, catalogs=CAT)
    ex.store = S.AttachmentStore(tmp / "work")
    ctl.session.targets = [t]
    ctl.session.execu = ex
    hold = threading.Event()

    async def script(r, text, images):
        ex.begin_request()
        await asyncio.to_thread(ex.run, "web_insert_rich", {"ref": 3, "html": "<p>AI 글</p>"})
        await asyncio.to_thread(ex.run, "web_replace_text", {"ref": 3, "block": 1, "find": "원래", "replace": "바뀐"})
        await asyncio.to_thread(hold.wait, 20)
        ex.end_request()
        ctl.io.event(Event("usage", {"turn": Usage(100, 0, 0, 10), "total": Usage(), "num_turns": 1}))

    runner = FakeRunner(script)
    ctl.session.make_runner = lambda stream=True, **kw: runner
    ctl.send("본문을 고쳐 줘")
    pump(lambda: len(ex.edit_backups()) == 1 and ctl._turn_backups, 10, "백업 하나")
    bid = ex.edit_backups()[0]["id"]
    dlg = gui.window.findChild(QObject, "editBackupDlg")
    restore = gui.window.findChild(QObject, "editBackupRestore")
    why = gui.window.findChild(QObject, "editBackupWhy")
    # AI가 작업 중: 보기는 되지만 자동 되돌리기는 꺼진다
    ctl.openEditBackup(bid)
    pump(lambda: dlg.property("opened") is True and dlg.property("checking") is False, 5, "보기 창")
    assert restore.property("enabled") is False and "AI가 작업 중" in why.property("text"), why.property("text")
    hold.set()
    pump(lambda: not ctl.busy, 10, "요청 끝")
    QMetaObject.invokeMethod(dlg, "close")
    pump(lambda: dlg.property("visible") is False, 5, "닫힘")
    foots = [it for it in ctl.chat.items if it["kind"] == "footer"]
    assert len(foots) == 1 and [b["id"] for b in foots[0]["backups"]] == [bid], foots  # 두 번 고쳤어도 백업은 하나
    assert wc.backups == 1
    for _ in range(20):
        QCoreApplication.processEvents()
        time.sleep(0.01)
    btn = _find_item(gui.window.contentItem(), "backupView")
    assert btn is not None and btn.isVisible() and btn.property("text") == "보기"
    _click_item(gui, btn)
    pump(lambda: dlg.property("opened") is True and restore.property("enabled") is True, 5, "되돌리기 단추 켜짐")
    preview = gui.window.findChild(QObject, "editBackupPreview")
    shown = preview.property("text")
    assert "원래 글" in shown and "[그림: 도표]" in shown, shown  # 바깥 주소 그림은 불러오지 않고 글로
    for bad in ("bad()", "x.test", "onclick", "<script"):
        assert bad not in shown, bad
    shot(gui, "edit_backup")
    QMetaObject.invokeMethod(gui.window.findChild(QObject, "editBackupCopy"), "click", Qt.ConnectionType.DirectConnection)
    md = QGuiApplication.clipboard().mimeData()
    assert md.hasHtml() and "<h2>회의 기록</h2>" in md.html() and "script" not in md.html() and md.text() == "회의 기록\n원래 글"
    ctl._undoing_edit = True  # 되돌리는 동안에는 새 요청을 보내지 않는다(되돌린 것을 AI가 모른 채 시작하지 않게)
    assert ctl.send("다른 일") is False
    ctl._undoing_edit = False
    QMetaObject.invokeMethod(restore, "click", Qt.ConnectionType.DirectConnection)
    res = gui.window.findChild(QObject, "editBackupResult")
    pump(lambda: res.property("visible") is True and dlg.property("restoring") is False, 10, "되돌림 결과")
    assert len(wc.restored) == 1 and wc.restored[0]["url"] == "http://wiki.test/edit" and "<h2>회의 기록</h2>" in wc.restored[0]["html"]
    assert ctl.chat.items[-1]["kind"] == "footer"  # 되돌리기는 AI를 거치지 않는다(새 요청·승인 카드 없음)
    assert not any(it["kind"] == "approve" for it in ctl.chat.items) and len(runner.seen) == 1
    # 탭이 닫혔으면 단추를 끄고 이유를 적는다(보기·복사는 그대로)
    wc.tab_open = False
    ctl.checkEditBackup(bid)
    pump(lambda: restore.property("enabled") is False and "탭이 닫혔습니다" in why.property("text"), 5, "탭 닫힘")
    assert gui.window.findChild(QObject, "editBackupCopy").property("enabled") is True
    check_qml(gui)
    ctl.shutdown()


def s_side_progress(tmp):
    """G16: 곁일의 시작·끝 사이의 도구 호출이 '곁일: …' 제목의 진행 묶음으로 보이고, 끝나면 결과 한 줄이 붙는다.
    곁일 도중 승인 카드가 떠도 같은 제목으로 잇고, 곁일 뒤의 도구는 보통 묶음으로. 기록을 다시 열어도 제목이 남는다."""
    gui, ctl = make_gui(tmp)

    def tool(io, name):
        io.event(E.make(E.TOOL_START, name=name, args={}))
        io.event(E.make(E.TOOL_END, name=name, ok=True, elapsed=0.1, summary="ok"))

    async def script(r, text, images):
        io = ctl.io
        tool(io, "web_outline")
        io.event(E.make(E.SIDE_START, name="editor-filler", label="편집기에 넣기", goal="본문을 편집기에 넣기"))
        tool(io, "web_insert_rich")
        await asyncio.to_thread(io.approve, "'게시' — 지금 진행할까요?", ["대상: 시험", "곁일: 편집기에 넣기이(가) 요청"])
        tool(io, "web_blocks")
        io.event(E.make(E.SIDE_END, name="editor-filler", label="편집기에 넣기", ok=True, result="결과: 성공"))
        tool(io, "web_snapshot")

    runner = FakeRunner(script)
    install(ctl, runner)
    ctl.send("넣어 줘")
    pump(lambda: any(it["kind"] == "approve" for it in ctl.chat.items), what="승인 카드")
    prog = [it for it in ctl.chat.items if it["kind"] == "progress"]
    assert prog[-1].get("text") == "곁일: 편집기에 넣기" and prog[-1].get("state") == "running", prog[-1]
    assert prog[-1].get("summary") == "본문을 편집기에 넣기"
    for _ in range(20):
        QCoreApplication.processEvents(); time.sleep(0.01)
    heads = []

    def walk(item):
        if item.objectName() == "progressHead":
            heads.append(item.property("text"))
        for ch in item.childItems():
            walk(ch)
    walk(gui.window.contentItem())
    assert any(h.startswith("곁일: 편집기에 넣기") for h in heads), heads
    card = next(it for it in ctl.chat.items if it["kind"] == "approve")
    ctl.decide(card["cardId"], True, "")
    pump(lambda: not ctl.busy, what="요청 끝")
    prog = [it for it in ctl.chat.items if it["kind"] == "progress"]
    got = [(it.get("text") or "", [s["name"] for s in it["steps"]], it.get("state") or "", it.get("summary") or "") for it in prog]
    assert got == [("", ["web_outline"], "", ""),
                   ("곁일: 편집기에 넣기", ["web_insert_rich"], "done", "결과: 성공"),
                   ("곁일: 편집기에 넣기", ["web_blocks"], "done", "결과: 성공"),
                   ("", ["web_snapshot"], "", "")], got
    # 기록: 곁일 묶음의 이름·맡긴 일·결과 한 줄만 남고, 다시 열면 같은 제목으로 묶인다
    cid = ctl.convs.items[0]["id"]
    ks = [i["kind"] for i in ctl._store.load(cid)]
    assert ks.count("side") == 1 and ks.count("side_end") == 1, ks
    ctl.newChat()
    ctl.openConversation(cid)
    prog = [it for it in ctl.chat.items if it["kind"] == "progress"]
    assert any(it.get("text") == "곁일: 편집기에 넣기" and [s["name"] for s in it["steps"]] == ["web_insert_rich"]
               and it.get("summary") == "결과: 성공" for it in prog), prog
    check_qml(gui)
    ctl.shutdown()


def s_side_stopped(tmp):
    """G16: 요청 끝·중지로 끈 곁일 묶음은 '중단'으로 끝난다(도는 표시가 남지 않음).
    실제 순서: 실행층이 요청 끝에서 곁일을 끄며 끝 소식(stopped)을 먼저 보낸다(검토 L1). 끝 소식이 아예 없을 때도 같다.
    기록을 다시 열면, 끝 기록 없이 끊긴 곁일 묶음은 다음 요청에서 닫힌다(검토 L2)."""
    gui, ctl = make_gui(tmp)

    async def script(r, text, images):
        io = ctl.io
        if text == "셋째":
            io.event(E.make(E.TOOL_START, name="web_snapshot", args={}))
            io.event(E.make(E.TOOL_END, name="web_snapshot", ok=True, elapsed=0.1, summary="ok"))
            return
        io.event(E.make(E.SIDE_START, name="picture-mover", label="그림 옮기기", goal="그림 3개 옮기기"))
        io.event(E.make(E.TOOL_START, name="web_grab_image", args={}))
        if text == "첫째":  # 실행층 end_request가 보내는 끝 소식
            io.event(E.make(E.SIDE_END, name="picture-mover", label="그림 옮기기", ok=False, stopped=True, result="중지됨"))

    install(ctl, FakeRunner(script))
    ctl.send("첫째")
    pump(lambda: not ctl.busy, what="요청 끝")
    prog = [it for it in ctl.chat.items if it["kind"] == "progress"]
    assert len(prog) == 1 and prog[0].get("state") == "stopped" and prog[0].get("summary") == "중지됨", prog
    assert ctl._side is None
    for _ in range(20):
        QCoreApplication.processEvents(); time.sleep(0.01)
    notes = []

    def walk(item):
        if item.objectName() == "progressNote" and item.property("visible"):
            notes.append(item.property("text"))
        for ch in item.childItems():
            walk(ch)
    walk(gui.window.contentItem())
    assert any(str(t).startswith("중단: 중지됨") for t in notes), notes
    ctl.send("둘째")  # 끝 소식이 아예 없는 경우
    pump(lambda: not ctl.busy, what="요청 끝")
    prog = [it for it in ctl.chat.items if it["kind"] == "progress"]
    assert len(prog) == 2 and prog[1].get("state") == "stopped" and prog[1]["steps"][0].get("stopped"), prog
    ctl.send("셋째")
    pump(lambda: not ctl.busy, what="요청 끝")
    cid = ctl.convs.items[0]["id"]
    ctl.newChat()
    ctl.openConversation(cid)
    prog = [it for it in ctl.chat.items if it["kind"] == "progress"]
    got = [(it.get("text") or "", [s["name"] for s in it["steps"]], it.get("state") or "") for it in prog]
    assert got[0] == ("곁일: 그림 옮기기", [], "stopped"), got  # 도구 끝 기록이 없던 첫째 묶음(제목·중단만)
    assert got[-1] == ("", ["web_snapshot"], ""), got  # 둘째의 끊긴 곁일 묶음에 셋째 요청의 도구가 섞이지 않는다
    check_qml(gui)
    ctl.shutdown()


if __name__ == "__main__":
    tmp = Path(tempfile.mkdtemp(prefix="eww-ui-"))
    globals()["s_" + SCEN](tmp)
    print("OK", SCEN, flush=True)
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0)  # Qt/스레드 정리 대기 없이 끝낸다

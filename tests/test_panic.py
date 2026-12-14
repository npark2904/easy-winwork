"""비상정지(Esc): 누름 세기, 확인 창, 화면의 연결."""
import time

from easywinwork.app.panic import EscTaps


def test_esc_taps_asks_once_and_stops_on_five_quick_presses():
    t = EscTaps()
    t.reset(True)  # 시작할 때 눌려 있던 키는 세지 않는다
    assert t.feed(True, 0.0) == ""
    seen, now = [], 1.0
    for _ in range(5):
        t.feed(False, now)
        seen.append(t.feed(True, now + 0.05))
        assert t.feed(True, now + 0.1) == ""  # 누르고 있는 것은 한 번
        now += 0.3
    assert seen == ["ask"] * 4 + ["stop"]
    for i in range(8):  # 천천히 누르면 묻기만 한다
        t.feed(False, 10.0 + i * 3)
        assert t.feed(True, 10.1 + i * 3) == "ask"


def test_worker_reports_only_escape_and_hotkey_presses():
    from easywinwork.automation.worker import Worker

    wk = Worker("generic", log_dir=None, hotkey=False)
    assert set(wk.m_esc_down()) == {"down"}
    wk.stop.presses += 1
    assert wk.m_real_input_state()["hotkey"] == 1

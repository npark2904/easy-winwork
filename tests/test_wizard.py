"""설정 마법사(N0)의 순수 규칙 시험: 단계 목록, 자동 통과, 기록, 제공사 표. 화면 흐름은 tests/ui_scenarios.py wizard."""
from __future__ import annotations

from easywinwork.agent.settings import Settings
from easywinwork.app import wizard as W


def test_first_run_shows_all_required_steps_in_order():
    assert W.pending_ids({}, {}) == ["ai", "privacy", "browser"]


def test_done_steps_pass_automatically():
    ctx = {"auth_ok": True, "provider": "claude_cli", "training_ack": ["claude_cli"], "browser_ready": False}
    assert W.pending_ids({}, ctx) == ["ai", "browser"]  # AI 연결은 로그인돼 있어도 한 번은 보인다
    ctx["training_ack"] = ["antigravity_cli"]  # 다른 제공사에서 확인한 것은 이 제공사의 확인이 아니다
    assert W.pending_ids({}, ctx) == ["ai", "privacy", "browser"]
    done = {"ai": "done", "privacy": "done", "browser": "done"}
    assert W.pending_ids(done, ctx) == ["privacy"]  # 끝낸 뒤 제공사를 바꿨으면 다시 안내
    assert W.pending_ids({**done, "privacy": "skipped"}, ctx) == []  # '나중에'는 다시 묻지 않는다


def test_corporate_plan_gets_policy_notice_without_training_ack():
    ctx = {"auth_ok": True, "provider": "claude_cli", "plan": "enterprise", "training_ack": [], "corp_notice": [], "browser_ready": True}
    done = {"ai": "done", "browser": "done"}
    assert W.pending_ids(done, ctx) == ["privacy"]  # 안내를 한 번 보여 준다
    ctx["corp_notice"] = ["claude_cli"]
    done["privacy"] = "done"
    assert W.pending_ids(done, ctx) == []
    ctx["plan"] = "max"  # 개인 계정으로 바꾸면 끄기 안내를 다시
    assert W.pending_ids(done, ctx) == ["privacy"]
    p = W.privacy_for("claude_cli", "Team")
    assert p["corporate"] and "회사 요금제" in p["text"] and not (p["doc_url"] or p["steps"] or p["commercial"])
    assert not W.privacy_for("claude_cli", "max")["corporate"] and not W.privacy_for("claude_cli", "")["corporate"]
    assert not W.privacy_for("antigravity_cli", "enterprise")["corporate"]  # Gemini는 요금제를 알 수 없다
    assert "회사와 계약한 계정" in W.privacy_for("antigravity_cli")["note"]


def test_recorded_steps_are_not_asked_again_even_if_skipped():
    assert W.pending_ids({"ai": "skipped", "privacy": "done", "browser": "skipped"}, {}) == []


def test_new_required_step_is_the_only_one_pending(monkeypatch):
    rec = {"ai": "done", "privacy": "done", "browser": "done"}
    monkeypatch.setattr(W, "STEPS", W.STEPS[:3] + [W.Step("extra", "새 설정", "설명")] + W.STEPS[3:])
    assert W.pending_ids(rec, {}) == ["extra"]


def test_provider_list_shows_both_and_can_hide_antigravity(monkeypatch):
    assert [p["id"] for p in W.provider_list()] == ["claude_cli", "antigravity_cli"]
    monkeypatch.setattr(W, "ANTIGRAVITY_READY", False)
    assert [p["id"] for p in W.provider_list()] == ["claude_cli"]


def test_privacy_table_has_both_providers_with_links():
    for pid in ("claude_cli", "antigravity_cli"):
        p = W.privacy_for(pid)
        # 웹 설정 쪽이 있으면 그 주소, 없으면(Gemini: CLI 화면에서 바꿈) 따라 할 순서와 약관 주소
        assert p["text"] and p["commercial"]
        assert p["url"].startswith("https://") or (p["terminal"] and p["steps"] and p["doc_url"].startswith("https://"))
    assert W.privacy_for("unknown")["provider"].startswith("Claude")  # 모르는 값이면 기본 제공사


def test_settings_roundtrip_keeps_wizard_records(tmp_path):
    s = Settings()
    s.wizard_steps = {"ai": "done", "browser": "skipped"}
    s.training_ack = ["claude_cli"]
    s.ai_provider = "claude_cli"
    s.save(tmp_path / "s.json")
    t = Settings.load(tmp_path / "s.json")
    assert t.wizard_steps == {"ai": "done", "browser": "skipped"} and t.training_ack == ["claude_cli"]

from easywinwork.agent.settings import Settings


def test_roundtrip_and_bad_values(tmp_path):
    p = tmp_path / "s.json"
    s = Settings(model="m", history_enabled=False, retention_days=7, allowed_apps=["mockapp"])
    s.save(p)
    t = Settings.load(p)
    assert (t.model, t.history_enabled, t.retention_days, t.allowed_apps) == ("m", False, 7, ["mockapp"])
    p.write_text('{"retention_days": "많이", "model": 5, "unknown": 1}', encoding="utf-8")
    u = Settings.load(p)
    assert u.retention_days == 30 and u.model == "claude-haiku-5-5"  # 잘못된 값은 기본값 유지
    p.write_text("깨진 파일", encoding="utf-8")
    assert Settings.load(p).retention_days == 30


def test_legacy_dark_setting_becomes_theme(tmp_path):
    import json

    p = tmp_path / "s.json"
    p.write_text(json.dumps({"dark": True, "model": "x"}), encoding="utf-8")
    assert Settings.load(p).theme == "dark"
    p.write_text(json.dumps({"dark": True, "theme": "fluent"}), encoding="utf-8")
    assert Settings.load(p).theme == "fluent"
    assert Settings.load(tmp_path / "none.json").theme == "quiet"


def test_old_hydrogen_gemini_choice_becomes_helium(tmp_path):
    import json

    p = tmp_path / "s.json"
    p.write_text(json.dumps({"agy_model": "gemini-4-hydrogen-high", "agy_model_precise": "gemini-4-hydrogen-xhigh"}), encoding="utf-8")
    t = Settings.load(p)
    assert (t.agy_model, t.agy_model_precise) == ("gemini-helium-high", "gemini-helium-xhigh")
    p.write_text(json.dumps({"agy_model": "gemini-4-neon-low"}), encoding="utf-8")
    assert Settings.load(p).agy_model == "gemini-4-neon-low"  # 다른 선택은 그대로
    assert Settings().agy_model == "gemini-helium-high"

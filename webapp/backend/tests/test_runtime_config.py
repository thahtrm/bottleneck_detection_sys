from erw.domain.types import Thresholds
from erw.kv import set_kv
from erw.runtime_config import effective_settings, risk_thresholds


def test_effective_settings_without_overrides_is_unchanged(session, settings):
    assert effective_settings(session, settings) is settings


def test_effective_settings_applies_admin_overrides(session, settings):
    set_kv(session, "delay_threshold", "0.7")
    set_kv(session, "criticality_top_pct", "0.1")
    set_kv(session, "slack_webhook_url", "https://hooks.slack.com/services/T1/B1/X1")
    set_kv(session, "slack_max_per_hour", "42")
    session.commit()
    eff = effective_settings(session, settings)
    assert eff.delay_threshold == 0.7 and eff.criticality_top_pct == 0.1
    assert eff.slack_webhook_url == "https://hooks.slack.com/services/T1/B1/X1"
    assert eff.slack_max_per_hour == 42
    assert settings.delay_threshold == 0.55  # base settings untouched
    assert settings.slack_webhook_url == ""


def test_risk_thresholds_follow_delay_threshold(settings):
    th = risk_thresholds(settings.model_copy(update={"delay_threshold": 0.45}))
    assert th.p_med == 0.45 and th.p_high == Thresholds().p_high
    th = risk_thresholds(settings.model_copy(update={"delay_threshold": 0.8}))
    assert th.p_med == 0.8 and th.p_high == 0.8  # HIGH never below MED

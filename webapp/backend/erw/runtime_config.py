"""Admin overrides saved from the Settings page (KV table) layered over the .env Settings."""
from __future__ import annotations

from dataclasses import replace

from sqlalchemy.orm import Session

from erw.domain.types import Thresholds
from erw.kv import get_kv
from erw.settings import Settings

_FLOAT_OVERRIDES = ("delay_threshold", "criticality_top_pct")
_INT_OVERRIDES = ("slack_max_per_hour",)
_STR_OVERRIDES = (
    "slack_webhook_url",
    "web_base_url",
    "slack_bot_token",
    "slack_signing_secret",
    "slack_default_project",
    "slack_default_user_email",
)


def effective_settings(session: Session, settings: Settings) -> Settings:
    update: dict[str, object] = {}
    for key in _FLOAT_OVERRIDES:
        raw = get_kv(session, key)
        if raw is not None:
            update[key] = float(raw)
    for key in _INT_OVERRIDES:
        raw = get_kv(session, key)
        if raw is not None:
            update[key] = int(raw)
    for key in _STR_OVERRIDES:
        raw = get_kv(session, key)
        if raw is not None:
            update[key] = raw
    raw_ch = get_kv(session, "slack_channel_projects")
    if raw_ch is not None:
        update["slack_channel_projects"] = Settings._parse_slack_channel_projects(raw_ch)
    return settings.model_copy(update=update) if update else settings


def risk_thresholds(settings: Settings) -> Thresholds:
    base = Thresholds()
    return replace(base, p_med=settings.delay_threshold, p_high=max(base.p_high, settings.delay_threshold))

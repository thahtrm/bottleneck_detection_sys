from __future__ import annotations

import hashlib
import hmac
import json
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from erw.db import SessionLocal, init_db, make_engine, utcnow
from erw.integrations import llm as llm_mod
from erw.integrations.slack import format_reply_for_slack, split_slack_chunks, verify_slack_signature
from erw.main import create_app
from erw.models import ChatMessage, Project, ProjectMember, User
from erw.pipeline.slack_chat import (
    clear_seen_events,
    resolve_erw_user,
    resolve_project_and_text,
)
from erw.settings import Settings

SIGNING_SECRET = "test-slack-signing-secret"


def _sign(body: bytes, secret: str = SIGNING_SECRET, ts: int | None = None) -> dict[str, str]:
    stamp = str(int(time.time()) if ts is None else ts)
    basestring = f"v0:{stamp}:{body.decode('utf-8')}".encode()
    sig = "v0=" + hmac.new(secret.encode("utf-8"), basestring, hashlib.sha256).hexdigest()
    return {
        "X-Slack-Request-Timestamp": stamp,
        "X-Slack-Signature": sig,
        "Content-Type": "application/json",
    }


def _drain_llm():
    llm_mod._llm_executor.submit(lambda: None).result(timeout=5)


class FakeSlackBot:
    def __init__(self, emails: dict[str, str] | None = None):
        self.emails = emails or {}
        self.posted: list[dict] = []
        self.updated: list[dict] = []
        self._seq = 0

    def post_message(self, channel: str, text: str, *, thread_ts: str | None = None) -> dict:
        self._seq += 1
        ts = f"1700000000.{self._seq:06d}"
        self.posted.append({"channel": channel, "text": text, "thread_ts": thread_ts, "ts": ts})
        return {"ok": True, "ts": ts, "channel": channel}

    def update_message(self, channel: str, ts: str, text: str) -> dict:
        self.updated.append({"channel": channel, "ts": ts, "text": text})
        return {"ok": True, "ts": ts, "channel": channel}

    def get_user_email(self, user_id: str) -> str | None:
        return self.emails.get(user_id)


@pytest.fixture
def slack_env():
    clear_seen_events()
    settings = Settings(
        _env_file=None,
        db_url="sqlite://",
        public_base_url="https://erw.example.com",
        slack_bot_token="xoxb-test-token",
        slack_signing_secret=SIGNING_SECRET,
        slack_default_project="DEMO",
        slack_channel_projects="C_OPS:OPS",
        slack_default_user_email="admin@example.com",
    )
    engine = make_engine(settings.db_url)
    init_db(engine)
    now = utcnow()
    with SessionLocal(bind=engine) as session:
        admin = User(email="admin@example.com", name="Admin", password_hash="x", is_admin=True, created_at=now)
        pm = User(email="pm@example.com", name="PM", password_hash="x", is_admin=False, created_at=now)
        dev = User(email="dev@example.com", name="Dev", password_hash="x", is_admin=False, created_at=now)
        session.add_all([admin, pm, dev])
        session.flush()
        session.add_all([
            Project(key="DEMO", name="Demo Project", tracked=True),
            Project(key="OPS", name="Ops Project", tracked=True),
        ])
        session.flush()
        session.add_all([
            ProjectMember(project_key="DEMO", user_id=pm.id, role="pm"),
            ProjectMember(project_key="DEMO", user_id=dev.id, role="developer"),
        ])
        session.commit()

    app = create_app(settings, engine=engine, catch_up_on_startup=False, start_scheduler_on_startup=False)
    fake_bot = FakeSlackBot(emails={"U_PM": "pm@example.com", "U_DEV": "dev@example.com"})
    app.state.slack_bot_client = fake_bot
    with TestClient(app) as client:
        yield client, engine, settings, fake_bot
    engine.dispose()
    clear_seen_events()


def test_verify_slack_signature_checks_hmac_and_freshness():
    body = b'{"type":"url_verification","challenge":"abc"}'
    now = 1_700_000_000.0
    headers = _sign(body, ts=int(now))
    assert verify_slack_signature(body, headers["X-Slack-Request-Timestamp"], headers["X-Slack-Signature"], SIGNING_SECRET, now=now)
    assert not verify_slack_signature(body, headers["X-Slack-Request-Timestamp"], "v0=bad", SIGNING_SECRET, now=now)
    assert not verify_slack_signature(body, str(int(now) - 600), headers["X-Slack-Signature"], SIGNING_SECRET, now=now)
    assert not verify_slack_signature(body, headers["X-Slack-Request-Timestamp"], headers["X-Slack-Signature"], "", now=now)


def test_slack_webhook_unconfigured_returns_503(client):
    r = client.post("/webhooks/slack/events", json={"type": "url_verification", "challenge": "hi"})
    assert r.status_code == 503


def test_slack_webhook_invalid_signature_returns_401(slack_env):
    client, _, _, _ = slack_env
    body = json.dumps({"type": "url_verification", "challenge": "xyz"}).encode()
    r = client.post(
        "/webhooks/slack/events",
        content=body,
        headers={"X-Slack-Request-Timestamp": str(int(time.time())), "X-Slack-Signature": "v0=wrong"},
    )
    assert r.status_code == 401


def test_slack_webhook_url_verification(slack_env):
    client, _, _, _ = slack_env
    body = json.dumps({"type": "url_verification", "challenge": "challenge-token-123"}).encode()
    r = client.post("/webhooks/slack/events", content=body, headers=_sign(body))
    assert r.status_code == 200
    assert r.json() == {"challenge": "challenge-token-123"}


def test_slack_app_mention_runs_agent_and_replies_in_thread(slack_env, monkeypatch):
    client, engine, _, fake_bot = slack_env
    captured = {}

    def fake_run_agent_turn(session, *, message_id, user_id, project_key, text, settings):
        captured.update(user_id=user_id, project_key=project_key, text=text)
        msg = session.get(ChatMessage, message_id)
        msg.body = "**DEMO-1** có nguy cơ trễ 78%.\n[[report:12]]"
        msg.recommendation_status = "ready"

    monkeypatch.setattr("erw.pipeline.slack_chat.run_agent_turn", fake_run_agent_turn)

    payload = {
        "type": "event_callback",
        "event_id": "Ev001",
        "authorizations": [{"user_id": "U_BOT"}],
        "event": {
            "type": "app_mention",
            "user": "U_PM",
            "channel": "C_GENERAL",
            "ts": "1700000100.000100",
            "text": "<@U_BOT> [OPS] Sprint này có gì rủi ro?",
        },
    }
    body = json.dumps(payload).encode()
    r = client.post("/webhooks/slack/events", content=body, headers=_sign(body))
    assert r.status_code == 200 and r.json() == {"ok": True}
    _drain_llm()

    # Duplicate delivery with same event_id must be ignored
    r2 = client.post("/webhooks/slack/events", content=body, headers=_sign(body))
    assert r2.status_code == 200
    _drain_llm()

    assert captured["project_key"] == "OPS"
    assert captured["text"] == "Sprint này có gì rủi ro?"
    # U_PM is PM of DEMO, not OPS -> falls back to admin@example.com
    assert len(fake_bot.posted) == 1
    assert fake_bot.posted[0]["thread_ts"] == "1700000100.000100"
    assert len(fake_bot.updated) == 1
    reply = fake_bot.updated[0]["text"]
    assert "*DEMO-1* có nguy cơ trễ 78%." in reply
    assert "<https://erw.example.com/api/chat/reports/12/download|Báo cáo sức khỏe #12>" in reply

    with SessionLocal(bind=engine) as session:
        msgs = session.scalars(select(ChatMessage).order_by(ChatMessage.id.asc())).all()
        assert len(msgs) == 2
        assert msgs[0].kind == "user" and msgs[0].project_key == "OPS"
        assert msgs[1].kind == "assistant" and msgs[1].recommendation_status == "ready"


def test_slack_dm_maps_pm_user_and_ignores_bot_messages(slack_env, monkeypatch):
    client, engine, _, fake_bot = slack_env
    calls = []

    def fake_run_agent_turn(session, *, message_id, user_id, project_key, text, settings):
        calls.append((user_id, project_key, text))
        msg = session.get(ChatMessage, message_id)
        msg.body = "Mọi thứ ổn định."
        msg.recommendation_status = "ready"

    monkeypatch.setattr("erw.pipeline.slack_chat.run_agent_turn", fake_run_agent_turn)

    # Bot message should be ignored
    bot_payload = {
        "type": "event_callback",
        "event_id": "Ev_bot",
        "event": {"type": "message", "channel_type": "im", "channel": "D1", "bot_id": "B1", "text": "hello"},
    }
    b1 = json.dumps(bot_payload).encode()
    assert client.post("/webhooks/slack/events", content=b1, headers=_sign(b1)).status_code == 200

    # Real DM from PM user
    dm_payload = {
        "type": "event_callback",
        "event_id": "Ev_dm",
        "authorizations": [{"user_id": "U_BOT"}],
        "event": {
            "type": "message",
            "channel_type": "im",
            "channel": "D1",
            "user": "U_PM",
            "ts": "1700000200.000100",
            "text": "Tóm tắt: tình hình dự án hôm nay",
        },
    }
    b2 = json.dumps(dm_payload).encode()
    assert client.post("/webhooks/slack/events", content=b2, headers=_sign(b2)).status_code == 200
    _drain_llm()

    assert len(calls) == 1
    with SessionLocal(bind=engine) as session:
        pm = session.scalar(select(User).where(User.email == "pm@example.com"))
        assert calls[0] == (pm.id, "DEMO", "Tóm tắt: tình hình dự án hôm nay")
    # DM without thread_ts replies directly (thread_ts=None)
    assert fake_bot.posted[0]["thread_ts"] is None
    assert fake_bot.updated[0]["text"] == "Mọi thứ ổn định."


def test_project_and_user_resolution_helpers(slack_env):
    _, engine, settings, _ = slack_env
    with SessionLocal(bind=engine) as session:
        proj, txt, _ = resolve_project_and_text(session, "OPS: xem task bị chặn", "C_OTHER", settings)
        assert (proj, txt) == ("OPS", "xem task bị chặn")

        proj2, txt2, _ = resolve_project_and_text(session, "câu hỏi bình thường", "C_OPS", settings)
        assert (proj2, txt2) == ("OPS", "câu hỏi bình thường")

        # Developer lacks PM chat access -> falls back to default admin
        resolved_user = resolve_erw_user(session, "DEMO", "dev@example.com", settings)
        assert resolved_user is not None and resolved_user.email == "admin@example.com"


def test_format_and_split_slack_chunks():
    settings = Settings(_env_file=None, public_base_url="https://erw.example.com")
    formatted = format_reply_for_slack("Xem **issue này** nhé\n[[report:7]]", settings)
    assert formatted == "Xem *issue này* nhé\n<https://erw.example.com/api/chat/reports/7/download|Báo cáo sức khỏe #7>"

    long_text = "\n\n".join([f"Đoạn {i}: " + ("a" * 300) for i in range(15)])
    chunks = split_slack_chunks(long_text, limit=1000)
    assert len(chunks) >= 4
    assert all(len(c) <= 1000 for c in chunks)


def test_admin_settings_kv_enables_slack_bot_without_env(client, engine, settings, monkeypatch):
    from erw.auth import create_session_token

    now = utcnow()
    with SessionLocal(bind=engine) as session:
        admin = User(email="root@example.com", name="Root", password_hash="x", is_admin=True, created_at=now)
        session.add(admin)
        session.commit()
        admin_id = admin.id

    token = create_session_token(admin_id, settings.session_secret)
    client.cookies.set(settings.session_cookie_name, token)

    # Before saving KV settings, webhook returns 503
    assert client.post("/webhooks/slack/events", json={"type": "url_verification", "challenge": "c"}).status_code == 503

    # Reject non-xoxb token
    bad = client.post("/api/admin/settings", json={"slack_bot_token": "invalid-token"})
    assert bad.status_code == 400

    # Save Slack Bot config through Admin Settings API
    resp = client.post(
        "/api/admin/settings",
        json={
            "slack_bot_token": "xoxb-runtime-token",
            "slack_signing_secret": "runtime-secret",
            "slack_default_project": "DEMO",
            "slack_channel_projects": "C111:DEMO, C222:OPS",
            "slack_default_user_email": "root@example.com",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["slack_bot_token"] == "xoxb-runtime-token"
    assert data["slack_signing_secret"] == "runtime-secret"
    assert data["slack_default_project"] == "DEMO"
    assert data["slack_channel_projects"] == "C111:DEMO, C222:OPS"
    assert data["slack_default_user_email"] == "root@example.com"
    assert data["slack_events_url"].endswith("/webhooks/slack/events")

    # Now /webhooks/slack/events immediately uses the KV signing secret!
    body = json.dumps({"type": "url_verification", "challenge": "live-challenge"}).encode()
    r = client.post("/webhooks/slack/events", content=body, headers=_sign(body, secret="runtime-secret"))
    assert r.status_code == 200 and r.json() == {"challenge": "live-challenge"}

    # Test /api/admin/slack/bot/test
    monkeypatch.setattr(
        "erw.api.admin.SlackBotClient.auth_test",
        lambda self: {"ok": True, "user": "erw_bot", "team": "Acme"},
    )
    t = client.post("/api/admin/slack/bot/test", json={})
    assert t.status_code == 200
    assert t.json()["ok"] is True
    assert "@erw_bot" in t.json()["message"]

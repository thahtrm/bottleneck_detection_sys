import hmac
import json

from fastapi import APIRouter, HTTPException, Request

from erw import jobs
from erw.db import SessionLocal
from erw.integrations.slack import verify_slack_signature
from erw.pipeline.slack_chat import (
    enqueue_slack_chat_event,
    extract_slack_chat_event,
    mark_event_seen,
)
from erw.runtime_config import effective_settings

router = APIRouter()


@router.post("/webhooks/jira/{secret}")
async def jira_webhook(secret: str, request: Request) -> dict:
    expected = request.app.state.settings.jira_webhook_secret
    if not expected or not hmac.compare_digest(secret.encode(), expected.encode()):
        raise HTTPException(status_code=404)
    try:
        payload = await request.json()
    except ValueError:
        raise HTTPException(status_code=400, detail="invalid JSON") from None
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="payload must be a JSON object")
    jobs.executor.submit(jobs.handle_webhook, payload)
    return {"accepted": True}


@router.post("/webhooks/slack/events")
async def slack_events_webhook(request: Request) -> dict:
    base_settings = request.app.state.settings
    with SessionLocal(bind=request.app.state.engine) as session:
        eff_settings = effective_settings(session, base_settings)
    signing_secret = (eff_settings.slack_signing_secret or "").strip()
    if not signing_secret:
        raise HTTPException(status_code=503, detail="Slack Events API is not configured")

    raw_body = await request.body()
    timestamp = request.headers.get("X-Slack-Request-Timestamp")
    signature = request.headers.get("X-Slack-Signature")
    if not verify_slack_signature(raw_body, timestamp, signature, signing_secret):
        raise HTTPException(status_code=401, detail="Invalid Slack signature")

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise HTTPException(status_code=400, detail="invalid JSON") from None
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="payload must be a JSON object")

    if payload.get("type") == "url_verification":
        return {"challenge": payload.get("challenge", "")}

    event = extract_slack_chat_event(payload)
    if event is not None and not mark_event_seen(event.event_id):
        bot_client = getattr(request.app.state, "slack_bot_client", None)
        enqueue_slack_chat_event(
            event,
            settings=eff_settings,
            engine=request.app.state.engine,
            bot_client=bot_client,
        )
    return {"ok": True}

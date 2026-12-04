from __future__ import annotations

import logging
import re
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from erw.auth import get_user_project_role
from erw.db import SessionLocal, utcnow
from erw.integrations.llm import submit_to_llm_executor
from erw.integrations.slack import (
    SlackBotClient,
    SlackError,
    format_reply_for_slack,
    split_slack_chunks,
)
from erw.models import ChatMessage, Project, ProjectMember, User
from erw.pipeline.chat_agent import OUT_OF_SCOPE, run_agent_turn
from erw.runtime_config import effective_settings
from erw.settings import Settings

log = logging.getLogger(__name__)

_MENTION_RE = re.compile(r"<@[A-Za-z0-9_-]+(?:\|[^>]+)?>")
_BRACKET_PROJECT_RE = re.compile(r"^\[([A-Za-z0-9_-]{1,32})\]\s*(.*)$", re.DOTALL)
_COLON_PROJECT_RE = re.compile(r"^([A-Za-z0-9_-]{1,32})\s*:\s*(.*)$", re.DOTALL)

_DEDUP_LOCK = threading.Lock()
_SEEN_EVENTS: OrderedDict[str, float] = OrderedDict()
_MAX_SEEN_EVENTS = 2048


@dataclass(frozen=True)
class SlackChatEvent:
    event_id: str | None
    channel: str
    slack_user_id: str | None
    text: str
    thread_ts: str | None
    is_dm: bool


def mark_event_seen(event_id: str | None) -> bool:
    """Return True if event_id was already seen (duplicate), else record and return False."""
    if not event_id:
        return False
    with _DEDUP_LOCK:
        if event_id in _SEEN_EVENTS:
            return True
        _SEEN_EVENTS[event_id] = time.monotonic()
        while len(_SEEN_EVENTS) > _MAX_SEEN_EVENTS:
            _SEEN_EVENTS.popitem(last=False)
        return False


def clear_seen_events() -> None:
    """Reset in-memory event deduplication cache (for tests)."""
    with _DEDUP_LOCK:
        _SEEN_EVENTS.clear()


def _bot_user_id_from_payload(payload: dict[str, Any]) -> str | None:
    auths = payload.get("authorizations")
    if isinstance(auths, list) and auths:
        first = auths[0]
        if isinstance(first, dict) and isinstance(first.get("user_id"), str):
            return first["user_id"]
    return None


def extract_slack_chat_event(payload: dict[str, Any]) -> SlackChatEvent | None:
    """Extract an actionable DM or @mention event from a Slack event_callback payload."""
    if payload.get("type") != "event_callback":
        return None
    event = payload.get("event")
    if not isinstance(event, dict):
        return None
    if event.get("bot_id") or event.get("subtype"):
        return None
    slack_user_id = event.get("user")
    bot_user_id = _bot_user_id_from_payload(payload)
    if bot_user_id and slack_user_id == bot_user_id:
        return None

    event_type = event.get("type")
    channel = event.get("channel")
    if not isinstance(channel, str) or not channel:
        return None

    if event_type == "app_mention":
        is_dm = False
    elif event_type == "message" and event.get("channel_type") == "im":
        is_dm = True
    else:
        return None

    raw_text = event.get("text") if isinstance(event.get("text"), str) else ""
    cleaned = _MENTION_RE.sub("", raw_text).strip()
    thread_ts = event.get("thread_ts") if isinstance(event.get("thread_ts"), str) else None
    ts = event.get("ts") if isinstance(event.get("ts"), str) else None
    reply_thread_ts = (thread_ts or ts) if not is_dm else thread_ts

    event_id = payload.get("event_id") if isinstance(payload.get("event_id"), str) else None
    return SlackChatEvent(
        event_id=event_id,
        channel=channel,
        slack_user_id=slack_user_id if isinstance(slack_user_id, str) else None,
        text=cleaned,
        thread_ts=reply_thread_ts,
        is_dm=is_dm,
    )


def resolve_project_and_text(
    session: Session,
    raw_text: str,
    channel_id: str,
    settings: Settings,
) -> tuple[str | None, str, list[str]]:
    """Resolve target ERW project key and stripped question text.

    Resolution priority:
    1. Explicit `[PROJECT]` or `PROJECT:` prefix matching an existing ERW Project
    2. `settings.slack_channel_projects[channel_id]`
    3. `settings.slack_default_project`
    4. First tracked project (or first project in DB)
    """
    projects = session.scalars(select(Project).order_by(Project.tracked.desc(), Project.key.asc())).all()
    project_keys = [p.key for p in projects]
    by_upper = {p.key.upper(): p.key for p in projects}

    text = (raw_text or "").strip()
    for pattern in (_BRACKET_PROJECT_RE, _COLON_PROJECT_RE):
        match = pattern.match(text)
        if match:
            candidate = match.group(1).upper()
            if candidate in by_upper:
                return by_upper[candidate], match.group(2).strip(), project_keys

    mapped = settings.slack_channel_projects.get(channel_id, "").strip().upper()
    if mapped and mapped in by_upper:
        return by_upper[mapped], text, project_keys

    default_key = (settings.slack_default_project or "").strip().upper()
    if default_key and default_key in by_upper:
        return by_upper[default_key], text, project_keys

    if project_keys:
        return project_keys[0], text, project_keys
    return None, text, project_keys


def _can_chat(session: Session, user: User | None, project_key: str) -> bool:
    if user is None or not user.is_active:
        return False
    if user.is_admin:
        return True
    return get_user_project_role(session, user, project_key) == "pm"


def _find_user_by_email(session: Session, email: str | None) -> User | None:
    clean = (email or "").strip().lower()
    if not clean:
        return None
    return session.scalar(select(User).where(func.lower(User.email) == clean, User.is_active.is_(True)))


def resolve_erw_user(
    session: Session,
    project_key: str,
    slack_email: str | None,
    settings: Settings,
) -> User | None:
    """Map Slack user email to an eligible ERW PM/Admin user, with safe fallbacks."""
    user = _find_user_by_email(session, slack_email)
    if _can_chat(session, user, project_key):
        return user

    fallback = _find_user_by_email(session, settings.slack_default_user_email)
    if _can_chat(session, fallback, project_key):
        return fallback

    project = session.get(Project, project_key)
    if project is not None and project.lead_user_id is not None:
        lead = session.get(User, project.lead_user_id)
        if _can_chat(session, lead, project_key):
            return lead

    pm_user = session.scalar(
        select(User)
        .join(ProjectMember, ProjectMember.user_id == User.id)
        .where(
            ProjectMember.project_key == project_key,
            ProjectMember.role == "pm",
            User.is_active.is_(True),
        )
        .order_by(User.id.asc())
    )
    if pm_user is not None:
        return pm_user

    return session.scalar(
        select(User)
        .where(User.is_admin.is_(True), User.is_active.is_(True))
        .order_by(User.id.asc())
    )


def _deliver_reply(
    client: SlackBotClient,
    channel: str,
    thread_ts: str | None,
    placeholder_ts: str | None,
    text: str,
) -> None:
    chunks = split_slack_chunks(text)
    first = chunks[0]
    if placeholder_ts:
        try:
            client.update_message(channel, placeholder_ts, first)
        except SlackError:
            log.warning("Slack chat.update failed; falling back to chat.postMessage", exc_info=True)
            client.post_message(channel, first, thread_ts=thread_ts)
    else:
        client.post_message(channel, first, thread_ts=thread_ts)

    for extra in chunks[1:]:
        client.post_message(channel, extra, thread_ts=thread_ts)


def _usage_hint(project_key: str, all_projects: list[str]) -> str:
    proj_list = ", ".join(f"`{k}`" for k in all_projects[:8])
    return (
        f"Xin chào! Hãy nhập câu hỏi về dự án (mặc định: `{project_key}`).\n"
        f"• Ví dụ: `Sprint này có issue nào có nguy cơ trễ không?`\n"
        f"• Chọn dự án cụ thể: `[{project_key}] Tóm tắt tình hình board`\n"
        f"• Dự án hiện có: {proj_list}"
    )


def process_slack_chat_event(
    event: SlackChatEvent,
    *,
    settings: Settings,
    engine,
    bot_client: SlackBotClient | None = None,
) -> None:
    """Run one Slack chat turn through the ERW PM chat agent and reply on Slack."""
    placeholder_ts: str | None = None
    assistant_id: int | None = None
    client: SlackBotClient | None = bot_client

    try:
        with SessionLocal(bind=engine) as session:
            eff = effective_settings(session, settings)
            if client is None:
                token = (eff.slack_bot_token or "").strip()
                if not token:
                    log.warning("SLACK_BOT_TOKEN is not configured; cannot reply to Slack channel %s", event.channel)
                    return
                client = SlackBotClient(token)
            project_key, question, all_projects = resolve_project_and_text(
                session, event.text, event.channel, eff
            )
            if project_key is None:
                client.post_message(
                    event.channel,
                    "Chưa tìm thấy dự án nào trong hệ thống ERW.",
                    thread_ts=event.thread_ts,
                )
                return

            if not question:
                client.post_message(
                    event.channel,
                    _usage_hint(project_key, all_projects),
                    thread_ts=event.thread_ts,
                )
                return

            slack_email = client.get_user_email(event.slack_user_id) if event.slack_user_id else None
            user = resolve_erw_user(session, project_key, slack_email, eff)
            if user is None:
                client.post_message(
                    event.channel,
                    "Chưa có tài khoản PM/Admin nào hợp lệ trong hệ thống ERW để xử lý chat.",
                    thread_ts=event.thread_ts,
                )
                return

            try:
                posted = client.post_message(
                    event.channel,
                    f"⏳ Đang kiểm tra dữ liệu dự án *{project_key}*...",
                    thread_ts=event.thread_ts,
                )
                ts_val = posted.get("ts")
                if isinstance(ts_val, str):
                    placeholder_ts = ts_val
            except SlackError:
                log.warning("Failed to post Slack placeholder message", exc_info=True)

            now = utcnow()
            user_row = ChatMessage(
                user_id=user.id,
                project_key=project_key,
                kind="user",
                body=question,
                recommendation_status="skipped",
                created_at=now,
                dedup_key=None,
            )
            assistant_row = ChatMessage(
                user_id=user.id,
                project_key=project_key,
                kind="assistant",
                body="",
                recommendation_status="pending",
                created_at=now,
                dedup_key=None,
            )
            session.add(user_row)
            session.add(assistant_row)
            session.commit()
            assistant_id = assistant_row.id

            run_agent_turn(
                session,
                message_id=assistant_row.id,
                user_id=user.id,
                project_key=project_key,
                text=question,
                settings=eff,
            )
            session.commit()
            reply_text = format_reply_for_slack(assistant_row.body, eff)

        _deliver_reply(client, event.channel, event.thread_ts, placeholder_ts, reply_text)
    except Exception:
        log.exception("Slack chat turn failed for channel=%s event_id=%s", event.channel, event.event_id)
        if assistant_id is not None:
            try:
                with SessionLocal(bind=engine) as session:
                    msg = session.get(ChatMessage, assistant_id)
                    if msg is not None and msg.recommendation_status == "pending":
                        msg.body = OUT_OF_SCOPE
                        msg.recommendation_status = "failed"
                        session.commit()
            except Exception:
                log.exception("Failed to mark Slack assistant message %s failed", assistant_id)
        if client is not None:
            try:
                _deliver_reply(
                    client,
                    event.channel,
                    event.thread_ts,
                    placeholder_ts,
                    "Xin lỗi, hệ thống gặp lỗi khi xử lý câu hỏi. Vui lòng thử lại sau.",
                )
            except SlackError:
                log.warning("Failed to deliver Slack error message", exc_info=True)


def enqueue_slack_chat_event(
    event: SlackChatEvent,
    *,
    settings: Settings,
    engine,
    bot_client: SlackBotClient | None = None,
) -> None:
    """Submit Slack chat handling to the background LLM executor so the webhook acks within 3s."""
    submit_to_llm_executor(
        lambda: process_slack_chat_event(event, settings=settings, engine=engine, bot_client=bot_client)
    )

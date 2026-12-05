from __future__ import annotations

import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from sqlalchemy import Engine, case, select
from sqlalchemy.orm import Session

from erw.db import SessionLocal, utcnow
from erw.ingest.sync import SyncResult, catch_up, mark_deleted, sync_issue, sync_sprint, sync_version
from erw.integrations.jira import JiraClient, JiraError
from erw.integrations.llm import generate_suggestion, get_cached_suggestion
from erw.integrations.local_jira import make_jira_client
from erw.kv import kv_get_json, kv_set, kv_set_json
from erw.models import Issue, Project, RiskState
from erw.pipeline.chat_recommend import enqueue_message_recommendation
from erw.pipeline.chat_reports import run_due_reports
from erw.pipeline.evaluate import on_synced, tracked_project_keys
from erw.settings import Settings

log = logging.getLogger(__name__)

# max_workers=1 serialises all SQLite writes
executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="erw-jobs")

_settings: Settings | None = None
_engine: Engine | None = None
_client = None

_DEBOUNCE_LOCK = threading.Lock()
_debounce_timer: threading.Timer | None = None
_last_debounced_batch_ts: float = 0.0
DEBOUNCE_DELAY_SECONDS = 60.0
DEBOUNCE_COOLDOWN_SECONDS = 600.0


def cancel_debounced_model_batch() -> None:
    global _debounce_timer
    with _DEBOUNCE_LOCK:
        if _debounce_timer is not None:
            _debounce_timer.cancel()
            _debounce_timer = None


def configure(settings: Settings, engine: Engine) -> None:
    global _settings, _engine
    cancel_debounced_model_batch()
    _settings, _engine = settings, engine


def set_client(client) -> None:
    """Install a JiraClient (or a test double); None resets to the default built from settings."""
    global _client
    _client = client


def get_client():
    if _client is not None:
        return _client
    s = _settings or Settings(_env_file=None)
    if (s.jira_base_url or "").strip():
        return JiraClient(s)
    return make_jira_client(s, engine=_engine)


def _add_pending(session: Session, key: str) -> None:
    pending = kv_get_json(session, "pending_sync", [])
    if key not in pending:
        pending.append(key)
    kv_set_json(session, "pending_sync", pending)


def _tracked_boards(session: Session, client, settings: Settings, board_id: int) -> bool:
    boards = kv_get_json(session, "tracked_boards", None)
    if boards is None or board_id not in boards:  # missing or possibly stale: refresh once
        boards = sorted({b for p in settings.jira_projects for b in client.board_ids(p)})
        kv_set_json(session, "tracked_boards", boards)
    return board_id in boards


def _tracked_project(session: Session, client, settings: Settings, project_id: int) -> str | None:
    ids = kv_get_json(session, "tracked_project_ids", None)
    if ids is None or str(project_id) not in ids:
        ids = {str(client.project_id(p)): p for p in settings.jira_projects}
        kv_set_json(session, "tracked_project_ids", ids)
    return ids.get(str(project_id))


def _sync_keys(session: Session, client, settings: Settings, keys: list[str]) -> list[SyncResult]:
    results = []
    for k in keys:
        try:
            results.append(sync_issue(session, client, k, settings))
            session.commit()  # persist each key so a later failure cannot discard it
        except JiraError as e:
            log.warning("Jira error syncing %s: %s", k, e)
            session.rollback()
            _add_pending(session, k)
            session.commit()
    return results


def _member_results(keys: list[str], field: str) -> list[SyncResult]:
    return [SyncResult("updated", k, frozenset({field})) for k in keys]


def _simulated_project(session: Session, project_key: str) -> bool:
    project = session.get(Project, project_key)
    return project is not None and project.origin == "simulate"


def dispatch_event(session: Session, payload: dict, client, settings: Settings) -> list[SyncResult]:
    event = payload.get("webhookEvent", "")
    if event in ("jira:issue_created", "jira:issue_updated", "jira:issue_deleted"):
        key = payload["issue"]["key"]
        project_key = key.split("-", 1)[0]
        if _simulated_project(session, project_key):
            log.info("ignoring webhook %s for simulated project %s", event, project_key)
            return []
        if event == "jira:issue_deleted":
            return [mark_deleted(session, key)]
        return _sync_keys(session, client, settings, [key])
    if event in ("comment_created", "comment_updated", "comment_deleted"):
        key = (payload.get("issue") or {}).get("key")
        if not key:
            return []
        project_key = key.split("-", 1)[0]
        if _simulated_project(session, project_key):
            log.info("ignoring webhook %s for simulated project %s", event, project_key)
            return []
        return _sync_keys(session, client, settings, [key])
    if event in ("issuelink_created", "issuelink_deleted"):
        link = payload["issueLink"]
        return _sync_keys(session, client, settings, [str(link["sourceIssueId"]), str(link["destinationIssueId"])])
    if event.startswith("sprint_"):
        sprint = payload["sprint"]
        board = sprint.get("originBoardId")
        if board is None or not _tracked_boards(session, client, settings, int(board)):
            return []
        return _member_results(sync_sprint(session, sprint), "sprint")
    if event.startswith("jira:version_"):
        version = payload["version"]
        project_key = _tracked_project(session, client, settings, int(version["projectId"]))
        if project_key is None:
            return []
        return _member_results(sync_version(session, version, project_key), "fix version")
    log.info("ignoring webhook event %r", event)
    return []


def handle_webhook(payload: dict) -> None:
    settings, client = _settings, get_client()
    try:
        with SessionLocal(bind=_engine) as session:
            try:
                try:
                    results = dispatch_event(session, payload, client, settings)
                except JiraError as e:
                    event = payload.get("webhookEvent", "")
                    if not (event.startswith("sprint_") or event.startswith("jira:version_")):
                        raise
                    log.warning("Jira error on %s, queued for catch-up: %s", event, e)
                    session.rollback()
                    pending = kv_get_json(session, "pending_events", [])
                    pending.append(payload)
                    kv_set_json(session, "pending_events", pending)
                    session.commit()
                    results = []
                now = utcnow()
                session.commit()
                on_synced(session, results, now, settings)
                kv_set(session, "last_webhook_at", now.isoformat())
                session.commit()
                if any(r.kind == "created" for r in results):
                    schedule_debounced_model_batch()
            except Exception:
                session.rollback()
                raise
    except Exception:
        log.exception("webhook handling failed: %s", payload.get("webhookEvent"))


def run_catch_up() -> None:
    try:
        with SessionLocal(bind=_engine) as session:
            n = catch_up(session, get_client(), _settings, utcnow())
            log.info("catch-up synced %d issues", n)
    except Exception:
        log.exception("catch-up failed")


def pregenerate_top_risky_suggestions(session: Session, settings: Settings) -> int:
    project_keys = tracked_project_keys(session, settings)

    count = 0
    for project_key in project_keys:
        stmt = (
            select(Issue)
            .join(RiskState, Issue.key == RiskState.issue_key)
            .where(
                Issue.project_key == project_key,
                Issue.status_category != "done",
                Issue.deleted_at.is_(None),
                RiskState.level.in_(["HIGH", "MED"]),
            )
            .order_by(
                case((RiskState.level == "HIGH", 2), else_=1).desc(),
                RiskState.crit_score.desc().nulls_last(),
                RiskState.delay_value.desc().nulls_last(),
                Issue.key.asc(),
            )
            .limit(5)
        )
        top_issues = session.scalars(stmt).all()
        for issue in top_issues:
            cached = get_cached_suggestion(session, issue.key, issue.updated_at)
            if cached is None:
                try:
                    generate_suggestion(session, issue.key, settings)
                    count += 1
                except Exception:
                    log.warning("failed to pregenerate suggestion for %s", issue.key, exc_info=True)

    return count


def _morning_body() -> None:
    from erw.ml.batch import BatchBusy, LibraryScorers, make_unload_llm, run_model_batch
    from erw.pipeline.alerts import dispatch
    from erw.pipeline.evaluate import evaluate_all

    run_catch_up()
    batch_ok = False
    try:
        with SessionLocal(bind=_engine) as session:
            report = run_model_batch(
                session, _settings, utcnow(), LibraryScorers(_settings), unload_llm=make_unload_llm(_settings)
            )
            log.info("morning batch done: %s", report)
            batch_ok = True
    except BatchBusy:
        log.warning("morning batch skipped: another batch is running; digest will use previous scores")
    except Exception:
        log.exception("morning batch failed; digest will use previous scores")

    if not batch_ok:
        try:
            with SessionLocal(bind=_engine) as session:
                now = utcnow()
                changes = evaluate_all(session, now, _settings)
                dispatch(session, changes, now, _settings)
                session.commit()
                log.info("fallback evaluate_all and dispatch completed after batch failure/skip")
        except Exception:
            log.exception("fallback evaluate_all failed")

    try:
        with SessionLocal(bind=_engine) as session:
            n_sugg = pregenerate_top_risky_suggestions(session, _settings)
            log.info("pregenerated %d top risky suggestions", n_sugg)
    except Exception:
        log.exception("pregenerate_top_risky_suggestions failed")



def _debounced_batch_body() -> None:
    global _last_debounced_batch_ts
    from erw.ml.batch import BatchBusy, LibraryScorers, make_unload_llm, run_model_batch

    if _engine is None or _settings is None:
        return
    try:
        with SessionLocal(bind=_engine) as session:
            report = run_model_batch(
                session, _settings, utcnow(), LibraryScorers(_settings), unload_llm=make_unload_llm(_settings)
            )
            _last_debounced_batch_ts = time.monotonic()
            log.info("debounced model batch done: %s", report)
    except BatchBusy:
        log.info("debounced model batch skipped: another batch is already running")
    except Exception:
        log.exception("debounced model batch failed")


def schedule_debounced_model_batch(
    *,
    delay_seconds: float = DEBOUNCE_DELAY_SECONDS,
    cooldown_seconds: float = DEBOUNCE_COOLDOWN_SECONDS,
    force: bool = False,
) -> bool:
    """Schedule a background ML batch after new issue creation, respecting debounce and cooldown."""
    global _debounce_timer
    if _engine is None or _settings is None:
        return False
    if not force and os.environ.get("PYTEST_CURRENT_TEST"):
        return False
    with _DEBOUNCE_LOCK:
        if _debounce_timer is not None and _debounce_timer.is_alive():
            return False
        now_mono = time.monotonic()
        wait = delay_seconds
        if _last_debounced_batch_ts > 0:
            rem = cooldown_seconds - (now_mono - _last_debounced_batch_ts)
            if rem > wait:
                wait = rem

        def _fire() -> None:
            global _debounce_timer
            with _DEBOUNCE_LOCK:
                _debounce_timer = None
            executor.submit(_debounced_batch_body)

        timer = threading.Timer(wait, _fire)
        timer.daemon = True
        timer.start()
        _debounce_timer = timer
        return True


def morning_job() -> None:
    """06:45: catch-up then model batch, run in the executor thread so writes stay serialised."""
    try:
        executor.submit(_morning_body).result()
    except Exception:
        log.exception("morning job failed")


def _digest_body(now: datetime) -> None:
    from erw.integrations.slack import SlackSender
    from erw.pipeline.alerts import AlertSpec, flush_pending, notify
    from erw.pipeline.digest import build_digest
    from erw.runtime_config import effective_settings

    with SessionLocal(bind=_engine) as session:
        eff = effective_settings(session, _settings)
        projects = tracked_project_keys(session, eff)

    sender = SlackSender(eff.slack_webhook_url) if eff.slack_webhook_url else None
    date_iso = now.astimezone(ZoneInfo(eff.tz)).date().isoformat()
    for project in projects:
        try:
            with SessionLocal(bind=_engine) as session:
                text = build_digest(session, project, now, eff)
                spec = AlertSpec("digest", None, project, None, f"digest:{project}:{date_iso}")
                status = notify(session, spec, text, sender, now, eff.slack_max_per_hour)
                session.commit()
                log.info("digest %s: %s", project, status)
        except Exception:
            log.exception("digest failed for %s", project)

    try:
        with SessionLocal(bind=_engine) as session:
            flushed = flush_pending(session, sender, now, eff.slack_max_per_hour, tz=eff.tz)
            session.commit()
            if flushed:
                log.info("flushed %d pending notifications", flushed)
    except Exception:
        log.exception("flush pending notifications failed")


def digest_job(now: datetime | None = None) -> None:
    """08:00: one Slack digest per project (deduplicated per local day)."""
    try:
        executor.submit(_digest_body, now or utcnow()).result()
    except Exception:
        log.exception("digest job failed")


def _report_body(now: datetime) -> None:
    with SessionLocal(bind=_engine) as session:
        due = run_due_reports(session, now, _settings)
        session.commit()
    for item in due:
        enqueue_message_recommendation(item.message_id, item.user_prompt, set(item.allowed_keys), _settings, _engine)


def report_job(now: datetime | None = None) -> None:
    """Each weekday minute: one pending report per PM project whose slot matches local HH:MM."""
    try:
        executor.submit(_report_body, now or utcnow()).result()
    except Exception:
        log.exception("pm report job failed")


def start_scheduler(settings: Settings) -> BackgroundScheduler:
    tz = ZoneInfo(settings.tz)
    scheduler = BackgroundScheduler(timezone=tz)
    for job_id, func, hhmm in (
        ("morning_batch", morning_job, settings.batch_time),
        ("daily_digest", digest_job, settings.digest_time),
    ):
        hour, minute = (int(x) for x in hhmm.split(":"))
        scheduler.add_job(
            func,
            CronTrigger(day_of_week="mon-fri", hour=hour, minute=minute, timezone=tz),
            id=job_id,
            coalesce=True,
            max_instances=1,
            replace_existing=True,
            misfire_grace_time=3 * 3600,
        )
    scheduler.add_job(
        report_job,
        CronTrigger(day_of_week="mon-fri", minute="*", timezone=tz),
        id="pm_chat_reports",
        coalesce=True,
        max_instances=1,
        replace_existing=True,
    )
    scheduler.start()
    return scheduler

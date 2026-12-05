from datetime import UTC, date, datetime, timedelta

from erw import jobs
from erw.domain.actions import execute_action
from erw.integrations.jira import JiraClient
from erw.integrations.local_jira import LocalJiraService
from erw.integrations.slack import SlackBotClient, SlackError
from erw.models import Action, Issue, Project, RiskState, User
from erw.pipeline.evaluate import evaluate_all, tracked_project_keys

NOW = datetime(2026, 12, 5, 10, 0, tzinfo=UTC)


def test_tracked_project_keys_includes_db_tracked_and_excludes_untracked(session, settings):
    session.add_all([
        Project(key="PAY", name="Payments", tracked=True, origin="jira"),
        Project(key="OLD", name="Archived", tracked=False, origin="jira"),
    ])
    session.flush()
    s = settings.model_copy(update={"jira_projects": ["DEMO", "OLD"]})
    assert tracked_project_keys(session, s) == ["DEMO", "PAY"]

    session.add(
        Issue(
            key="PAY-1",
            project_key="PAY",
            summary="Overdue payment task",
            status="In Progress",
            status_category="indeterminate",
            created_at=NOW - timedelta(days=10),
            duedate=(NOW - timedelta(days=1)).date(),
        )
    )
    session.flush()
    changes = evaluate_all(session, NOW, s)
    assert [c.key for c in changes] == ["PAY-1"]
    assert session.get(RiskState, "PAY-1").level == "HIGH"


def test_local_sprint_and_version_updates_reevaluate_risk(session, settings):
    session.add(Project(key="SIM", name="Sim", tracked=True, origin="simulate"))
    session.flush()
    sprint = LocalJiraService.create_sprint(
        session,
        "SIM",
        name="Sprint 1",
        start_at=NOW - timedelta(days=5),
        end_at=NOW + timedelta(days=10),
    )
    version = LocalJiraService.create_version(
        session,
        "SIM",
        name="v1.0",
        release_date=(NOW + timedelta(days=20)).date(),
    )
    issue = LocalJiraService.create_issue(
        session,
        project_key="SIM",
        summary="Task in sprint",
        sprint_ids=[sprint.id],
        fix_version_ids=[version.id],
        settings=settings,
    )
    assert session.get(RiskState, issue.key).level == "LOW"

    # Moving sprint end_at into the past immediately re-evaluates to HIGH (overdue)
    LocalJiraService.update_sprint(
        session,
        "SIM",
        sprint.id,
        {"end_at": NOW - timedelta(days=1)},
        settings=settings,
    )
    assert session.get(RiskState, issue.key).level == "HIGH"

    # Completing sprint removes open issue from sprint; falls back to fix version release_date
    LocalJiraService.complete_sprint(session, "SIM", sprint.id, settings=settings)
    LocalJiraService.update_version(
        session,
        "SIM",
        version.id,
        {"release_date": date(2020, 1, 1)},
        settings=settings,
    )
    assert session.get(RiskState, issue.key).level == "HIGH"
    assert session.get(RiskState, issue.key).deadline_type == "release"


def test_execute_action_cloud_triggers_on_synced(session, settings, monkeypatch):
    user = User(email="pm@example.com", name="PM", password_hash="x", is_admin=False, created_at=NOW)
    session.add(user)
    session.add(
        Issue(
            key="DEMO-1",
            project_key="DEMO",
            summary="Cloud issue",
            status="In Progress",
            status_category="indeterminate",
            created_at=NOW - timedelta(days=5),
            updated_at=NOW,
        )
    )
    action = Action(
        issue_key="DEMO-1",
        items=[{"action_type": "adjust_deadline", "value": "2026-12-20"}],
        status="pending",
        created_at=NOW,
    )
    session.add(action)
    session.commit()

    class StubCloudClient(JiraClient):
        def __init__(self):
            super().__init__("https://example.atlassian.net", "a@b.c", "tok")

        def get_issue_updated(self, key: str) -> datetime:
            return NOW

        def update_issue(self, key: str, fields: dict) -> None:
            return None

        def get_issue(self, key: str) -> dict:
            return {
                "key": key,
                "fields": {
                    "project": {"key": "DEMO"},
                    "summary": "Cloud issue",
                    "status": {"name": "In Progress", "statusCategory": {"key": "indeterminate"}},
                    "created": (NOW - timedelta(days=5)).isoformat(),
                    "updated": (NOW + timedelta(seconds=5)).isoformat(),
                    "duedate": "2026-12-20",
                },
                "changelog": {"histories": []},
            }

    synced_calls = []
    monkeypatch.setattr("erw.pipeline.evaluate.on_synced", lambda s, res, now, st: synced_calls.append(res) or [])
    result = execute_action(session, StubCloudClient(), action.id, NOW, user, settings)
    assert result["status"] == "applied"
    assert len(synced_calls) == 1
    assert synced_calls[0][0].key == "DEMO-1"


def test_slack_bot_client_suppresses_repeated_missing_scope(monkeypatch):
    bot = SlackBotClient("xoxb-test", backoff=0.0)
    calls = []

    def fake_call(method, api_method, **kw):
        calls.append(api_method)
        raise SlackError("Slack API users.info error: missing_scope")

    monkeypatch.setattr(bot, "_call", fake_call)
    assert bot.get_user_email("U123") is None
    assert bot.get_user_email("U456") is None
    assert len(calls) == 1


def test_schedule_debounced_model_batch_coalesces(engine, settings):
    prev_settings, prev_engine = jobs._settings, jobs._engine
    try:
        jobs.configure(settings, engine)
        assert jobs.schedule_debounced_model_batch(delay_seconds=60.0, force=True) is True
        assert jobs.schedule_debounced_model_batch(delay_seconds=60.0, force=True) is False
    finally:
        jobs.cancel_debounced_model_batch()
        jobs._settings, jobs._engine = prev_settings, prev_engine

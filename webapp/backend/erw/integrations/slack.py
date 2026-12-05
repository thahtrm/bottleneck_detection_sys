from __future__ import annotations

import hashlib
import hmac
import logging
import re
import time
from typing import TYPE_CHECKING, Any

import httpx

from erw.domain.types import Level

if TYPE_CHECKING:
    from erw.models import Issue, RiskState
    from erw.pipeline.alerts import AlertSpec
    from erw.settings import Settings

log = logging.getLogger(__name__)

PREFIX = {
    "risk_new": "[Nguy cơ trễ]",
    "risk_up": "[Tăng rủi ro]",
    "blocked": "[Bị block]",
    "critical": "[Quan trọng]",
    "handled": "[Đã xử lý]",
    "digest": "[Tổng hợp ngày]",
}
PM_KINDS = frozenset({"risk_up", "critical"})
MAX_ATTEMPTS = 3
MAX_FACTORS = 3


class SlackError(Exception):
    pass


def escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


class SlackSender:
    def __init__(self, url: str, *, http: httpx.Client | None = None, backoff: float = 1.0):
        self.url = url
        self._http = http or httpx.Client(timeout=10)
        self._backoff = backoff

    def post(self, text: str) -> None:
        last = ""
        for attempt in range(MAX_ATTEMPTS):
            try:
                resp = self._http.post(self.url, json={"text": text})
            except httpx.TransportError as e:
                last = f"transport error: {e}"
            else:
                if resp.status_code < 300:
                    return
                last = f"HTTP {resp.status_code}: {resp.text[:200]}"
                if resp.status_code != 429 and resp.status_code < 500:
                    raise SlackError(last)
            if attempt < MAX_ATTEMPTS - 1 and self._backoff:
                time.sleep(self._backoff * (attempt + 1))
        raise SlackError(f"Slack post failed after {MAX_ATTEMPTS} attempts: {last}")


def format_alert(spec: AlertSpec, issue: Issue, rs: RiskState, settings: Settings) -> str:
    level = spec.level if spec.level is not None else (Level[rs.level] if rs.level else None)
    jira = settings.jira_base_url.rstrip("/")
    web = settings.web_base_url.rstrip("/")
    parts = [f"<{jira}/browse/{issue.key}|{issue.key}> {escape(issue.summary or '')}"]
    if level is not None:
        pct = f" {round(rs.delay_value * 100)}%" if rs.delay_value is not None else ""
        parts.append(f"{level.label_vi}{pct}")
    if rs.deadline_label:
        parts.append(escape(rs.deadline_label))
    if spec.kind in PM_KINDS:
        pm = settings.pm_name_by_project.get(issue.project_key)
        if pm:
            parts.append(f"@{escape(pm)}")
    else:
        who = issue.assignee_name or issue.assignee_id or "chưa giao"
        parts.append(f"@{escape(who)}")
    lines = [f"{PREFIX[spec.kind]}[{issue.project_key}] " + " · ".join(parts)]
    factors = [f for f in (rs.factors or [])][:MAX_FACTORS]
    if factors:
        reasons = "; ".join(escape(f"{(f.get('label') or '')} {(f.get('value') or '')}".strip()) for f in factors)
        lines.append(f"Lý do: {reasons}")
    lines.append(f"<{web}/issues/{issue.key}|Mở trên Early Risk>")
    return "\n".join(lines)


SLACK_API_BASE = "https://slack.com/api"
SLACK_MAX_CHUNK_CHARS = 3500
_REPORT_MARKER_RE = re.compile(r"\[\[report:(\d+)\]\]")
_BOLD_MD_RE = re.compile(r"\*\*(.+?)\*\*")


def verify_slack_signature(
    body: bytes,
    timestamp: str | None,
    signature: str | None,
    signing_secret: str,
    *,
    now: float | None = None,
    max_age_seconds: int = 300,
) -> bool:
    """Verify Slack Events API v0 HMAC-SHA256 signature and timestamp freshness."""
    if not signing_secret or not timestamp or not signature:
        return False
    try:
        ts = int(timestamp)
    except (TypeError, ValueError):
        return False
    current = time.time() if now is None else now
    if abs(current - ts) > max_age_seconds:
        return False
    basestring = f"v0:{timestamp}:{body.decode('utf-8', errors='replace')}".encode()
    expected = "v0=" + hmac.new(signing_secret.encode("utf-8"), basestring, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


def format_reply_for_slack(body: str, settings: Settings) -> str:
    """Convert ERW chat assistant reply into clean Slack mrkdwn."""
    text = (body or "").strip()
    if not text:
        return "Chưa có phản hồi từ hệ thống."
    web = (settings.public_base_url or settings.web_base_url or "").rstrip("/")

    def _replace_report(match: re.Match[str]) -> str:
        rid = match.group(1)
        if web:
            return f"<{web}/api/chat/reports/{rid}/download|Báo cáo sức khỏe #{rid}>"
        return f"Báo cáo sức khỏe #{rid}"

    text = _REPORT_MARKER_RE.sub(_replace_report, text)
    text = _BOLD_MD_RE.sub(r"*\1*", text)
    return text


def split_slack_chunks(text: str, limit: int = SLACK_MAX_CHUNK_CHARS) -> list[str]:
    """Split long replies on paragraph/line boundaries to stay under Slack message limits."""
    clean = (text or "").strip()
    if len(clean) <= limit:
        return [clean] if clean else [""]
    chunks: list[str] = []
    remaining = clean
    while len(remaining) > limit:
        cut = remaining.rfind("\n\n", 0, limit)
        if cut < limit // 3:
            cut = remaining.rfind("\n", 0, limit)
        if cut < limit // 3:
            cut = remaining.rfind(" ", 0, limit)
        if cut <= 0:
            cut = limit
        chunks.append(remaining[:cut].rstrip())
        remaining = remaining[cut:].lstrip()
    if remaining:
        chunks.append(remaining)
    return chunks


class SlackBotClient:
    """Minimal Slack Web API client using a Bot User OAuth Token (xoxb-...)."""

    def __init__(
        self,
        bot_token: str,
        *,
        http: httpx.Client | None = None,
        backoff: float = 1.0,
        api_base: str = SLACK_API_BASE,
    ) -> None:
        self.bot_token = bot_token
        self._http = http or httpx.Client(timeout=15)
        self._backoff = backoff
        self._api_base = api_base.rstrip("/")
        self._email_cache: dict[str, tuple[float, str | None]] = {}
        self._users_info_missing_scope = False

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.bot_token}"}

    def _call(
        self,
        http_method: str,
        api_method: str,
        *,
        json_body: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        url = f"{self._api_base}/{api_method}"
        last = ""
        for attempt in range(MAX_ATTEMPTS):
            try:
                resp = self._http.request(
                    http_method,
                    url,
                    headers=self._headers(),
                    json=json_body,
                    params=params,
                )
            except httpx.TransportError as exc:
                last = f"transport error: {exc}"
                delay = self._backoff * (attempt + 1)
            else:
                if resp.status_code == 429:
                    retry_after = float(resp.headers.get("Retry-After", "1") or "1")
                    last = f"HTTP 429 rate limited (Retry-After={retry_after}s)"
                    delay = retry_after if self._backoff else 0.0
                elif resp.status_code >= 500:
                    last = f"HTTP {resp.status_code}: {resp.text[:200]}"
                    delay = self._backoff * (attempt + 1)
                elif resp.status_code >= 400:
                    raise SlackError(f"Slack API {api_method} HTTP {resp.status_code}: {resp.text[:200]}")
                else:
                    try:
                        data = resp.json()
                    except ValueError as exc:
                        raise SlackError(f"Slack API {api_method} invalid JSON") from exc
                    if not isinstance(data, dict):
                        raise SlackError(f"Slack API {api_method} unexpected response")
                    if not data.get("ok"):
                        raise SlackError(f"Slack API {api_method} error: {data.get('error', 'unknown')}")
                    return data
            if attempt < MAX_ATTEMPTS - 1 and delay:
                time.sleep(delay)
        raise SlackError(f"Slack API {api_method} failed after {MAX_ATTEMPTS} attempts: {last}")

    def post_message(
        self,
        channel: str,
        text: str,
        *,
        thread_ts: str | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"channel": channel, "text": text}
        if thread_ts:
            payload["thread_ts"] = thread_ts
        return self._call("POST", "chat.postMessage", json_body=payload)

    def update_message(self, channel: str, ts: str, text: str) -> dict[str, Any]:
        return self._call("POST", "chat.update", json_body={"channel": channel, "ts": ts, "text": text})

    def auth_test(self) -> dict[str, Any]:
        return self._call("POST", "auth.test")

    def get_user_email(self, user_id: str, *, cache_ttl: float = 600.0) -> str | None:
        if not user_id or self._users_info_missing_scope:
            return None
        now = time.monotonic()
        cached = self._email_cache.get(user_id)
        if cached is not None and (now - cached[0]) < cache_ttl:
            return cached[1]
        try:
            data = self._call("GET", "users.info", params={"user": user_id})
        except SlackError as exc:
            if "missing_scope" in str(exc):
                self._users_info_missing_scope = True
                log.warning(
                    "Slack users.info missing_scope (add users:read & users:read.email to Slack App); "
                    "suppressing further warnings"
                )
            else:
                log.warning("Slack users.info failed for %s: %s", user_id, exc)
            return None
        user_obj = data.get("user") if isinstance(data.get("user"), dict) else {}
        profile = user_obj.get("profile") if isinstance(user_obj.get("profile"), dict) else {}
        email = profile.get("email")
        result = email.strip() if isinstance(email, str) and email.strip() else None
        self._email_cache[user_id] = (now, result)
        return result

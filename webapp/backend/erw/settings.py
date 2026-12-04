from functools import lru_cache
from typing import Annotated, Literal

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    db_url: str = "sqlite:///var/erw.db"

    jira_mode: Literal["local", "jira_cloud"] = "local"
    jira_base_url: str = ""
    jira_email: str = ""
    jira_api_token: str = ""
    jira_projects: Annotated[list[str], NoDecode] = []
    jira_webhook_secret: str = ""
    jira_sprint_field: str = "customfield_10020"
    jira_story_points_field: str = "customfield_10016"
    public_base_url: str = ""
    attachments_dir: str = "var/attachments"

    slack_webhook_url: str = ""
    slack_max_per_hour: int = 20
    slack_bot_token: str = ""
    slack_signing_secret: str = ""
    slack_default_project: str = ""
    slack_channel_projects: Annotated[dict[str, str], NoDecode] = {}
    slack_default_user_email: str = ""

    ollama_url: str = "http://localhost:11434"
    embed_model: str = "nomic-embed-text"
    rag_seed_dir: str = "var/rag/seed"
    rag_index_path: str = "var/rag/faiss.index"
    reports_dir: str = "var/reports"
    agent_max_steps: int = 4
    agent_session_limit: int = 16

    base_duckdb: str = "data/jira.duckdb"
    work_duckdb: str = "var/erw_scoring.duckdb"
    bundles_dir: str = "bundles"
    default_bundle: str = "tgn_dual_head"
    emb_dir: str = "data"
    stream_dir: str = "var/stream"

    erw_instance: str = "ERW"
    tz: str = "Asia/Ho_Chi_Minh"
    batch_time: str = "06:45"
    digest_time: str = "08:00"
    model_mode: Literal["shadow", "active"] = "shadow"
    llm_model: str = "gemma4:e4b"
    delay_threshold: float = 0.55  # Dual-Head High-Recall cut-off (Val recall >= 0.80)
    criticality_top_pct: float = 0.05

    session_secret: str = "erw-secret-key-change-in-production"
    session_cookie_name: str = "erw_session"
    session_max_age_seconds: int = 86400 * 7

    pm_name_by_project: dict[str, str] = {}
    status_category_overrides: dict[str, str] = {}
    web_base_url: str = "http://localhost:8000"

    @field_validator("jira_projects", mode="before")
    @classmethod
    def _split_projects(cls, v):
        if isinstance(v, str):
            return [p.strip() for p in v.split(",") if p.strip()]
        return v

    @field_validator("slack_channel_projects", mode="before")
    @classmethod
    def _parse_slack_channel_projects(cls, v):
        if isinstance(v, str):
            raw = v.strip()
            if not raw:
                return {}
            if raw.startswith("{"):
                import json

                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    return {str(k).strip(): str(val).strip() for k, val in parsed.items() if str(k).strip() and str(val).strip()}
                return {}
            out: dict[str, str] = {}
            for pair in raw.split(","):
                if ":" in pair:
                    ch, proj = pair.split(":", 1)
                    if ch.strip() and proj.strip():
                        out[ch.strip()] = proj.strip()
            return out
        return v

    @model_validator(mode="after")
    def _resolve_jira_mode(self) -> "Settings":
        if "jira_mode" not in self.model_fields_set:
            self.jira_mode = "jira_cloud" if (self.jira_base_url or "").strip() else "local"
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()

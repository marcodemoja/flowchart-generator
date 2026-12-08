import json
from functools import lru_cache
from typing import Annotated

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    # An empty variable (as Render creates for a blank value) means "use the default".
    model_config = SettingsConfigDict(env_ignore_empty=True)

    database_url: str = ""  # empty -> MemoryStore (local dev only)
    anthropic_api_key: str = ""
    interview_model: str = "claude-haiku-5-5"
    map_model: str = "claude-sonnet-5-5"
    session_secret: str
    allowed_origins: Annotated[list[str], NoDecode] = []  # plain, comma-separated or JSON list
    public_base_url: str  # this service, for private report links
    site_base_url: str  # the static site
    notify_email: str  # where report requests are sent
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    mail_from: str = ""
    audits_per_email: int = 2
    partners: Annotated[dict[str, dict], NoDecode] = {}  # JSON: {"2m": {"name": "2M Edizioni", "audits": 5}}
    max_questions: int = 10
    audit_call_budget: int = 30
    audit_token_budget: int = 120_000
    map_call_budget: int = 16  # separate from the interview so it can never make a map unbuildable
    map_token_budget: int = 80_000
    daily_token_budget: int = 3_000_000
    admin_token: str
    jobs_token: str

    @field_validator("allowed_origins", mode="before")
    @classmethod
    def _origins(cls, v):
        if isinstance(v, str):
            v = v.strip()
            items = json.loads(v) if v.startswith("[") else v.split(",")
        else:
            items = v
        return [str(o).strip().rstrip("/") for o in items if str(o).strip()]

    @field_validator("partners", mode="before")
    @classmethod
    def _partners(cls, v):
        if isinstance(v, str):
            try:
                v = json.loads(v)
            except json.JSONDecodeError:
                raise ValueError(
                    'PARTNERS must be JSON, e.g. {"2m": {"name": "2M Edizioni", "audits": 5}}'
                ) from None
        return v


@lru_cache
def get_settings() -> Settings:
    return Settings()

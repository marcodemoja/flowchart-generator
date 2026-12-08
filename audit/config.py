"""Settings read from the environment.

`load_settings()` is the one entry point for the running service: it reads every variable, collects
every problem at once and raises `ConfigError` with one short line per variable (name, problem, an
example of the right format). Values never appear in a message: they may be secrets.

Run `python -m audit.config --check` to print the same report without starting the service.
"""
import json
import logging
import sys
from email.utils import parseaddr
from typing import Annotated

from pydantic import AliasChoices, Field, ValidationError, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

log = logging.getLogger("audit.config")

MIN_SECRET = 32  # characters, for SESSION_SECRET, ADMIN_TOKEN and JOBS_TOKEN
SECRET_HINT = 'at least 32 random characters, e.g. the output of: python -c "import secrets; print(secrets.token_urlsafe(32))"'

# Shown next to a problem: what a correct value looks like. Never derived from the actual value.
HINTS = {
    "database_url": "a Postgres connection string, e.g. postgresql://user:password@host/dbname",
    "anthropic_api_key": "the key from the Anthropic Console (starts with sk-ant-)",
    "session_secret": SECRET_HINT,
    "admin_token": SECRET_HINT,
    "jobs_token": SECRET_HINT,
    "allowed_origins": "the site origin, e.g. https://www.example.com (comma-separated for more)",
    "public_base_url": "this service's own URL, e.g. https://dove-serve-ai-api.onrender.com",
    "notify_email": "the address that receives report requests, e.g. team@example.com",
    "smtp_host": "the mail server, e.g. smtp.example.com",
    "smtp_port": "a port number, e.g. 587 (STARTTLS) or 465 (TLS)",
    "smtp_user": "the login name, for Gmail the full Gmail address",
    "smtp_password": "the login password, for Gmail an app password (Google account > Security > App passwords)",
    "mail_from": "the sender address, e.g. Dove serve l'AI <audit@example.com>",
    "brand_name": "the provider's name, signed under the emails and named in the report, e.g. DM Solutions",
    "partners": 'JSON, e.g. {"2m": {"name": "2M Edizioni", "audits": 5}}',
    "proxy_hops": "a whole number, 1 when only Render's proxy is in front of the service",
}
POSITIVE_INT_HINT = "a whole number of at least 1, or leave it unset for the default"

# Optional variables: when unset the default is used and a warning is logged.
OPTIONAL = (
    "interview_model", "map_model", "smtp_port", "smtp_user", "smtp_password", "audits_per_email",
    "partners", "max_questions", "audit_call_budget", "audit_token_budget", "map_call_budget",
    "map_token_budget", "daily_token_budget", "proxy_hops", "brand_name",
)

Positive = Annotated[int, Field(ge=1)]


class Settings(BaseSettings):
    # An empty variable (as Render creates for a blank value) means "use the default".
    # hide_input_in_errors: a validation error never echoes a value (it may be a secret).
    model_config = SettingsConfigDict(env_ignore_empty=True, hide_input_in_errors=True,
                                      populate_by_name=True)

    database_url: str = ""  # required unless ALLOW_MEMORY_STORE is set (local development)
    allow_memory_store: bool = False  # dev only: no database, data lost on restart
    anthropic_api_key: str = ""
    interview_model: str = "claude-haiku-5-5"
    map_model: str = "claude-sonnet-5-5"
    session_secret: str = Field(min_length=MIN_SECRET)
    allowed_origins: Annotated[list[str], NoDecode] = []  # plain, comma-separated or JSON list
    # This service's URL, for the private report links in the report email. Render sets
    # RENDER_EXTERNAL_URL by itself, so PUBLIC_BASE_URL is only needed to use another domain.
    public_base_url: str = Field("", validation_alias=AliasChoices("PUBLIC_BASE_URL", "RENDER_EXTERNAL_URL"))
    notify_email: str  # where report requests are sent
    smtp_host: str = ""
    smtp_port: int = Field(587, ge=1, le=65535)
    smtp_user: str = ""
    smtp_password: str = ""
    mail_from: str = ""
    brand_name: str = ""  # the provider named in emails and the report; empty = no name
    audits_per_email: Positive = 2
    partners: Annotated[dict[str, dict], NoDecode] = {}  # JSON: {"2m": {"name": "2M Edizioni", "audits": 5}}
    max_questions: Positive = 10
    audit_call_budget: Positive = 30
    audit_token_budget: Positive = 120_000
    map_call_budget: Positive = 16  # separate from the interview so it can never make a map unbuildable
    map_token_budget: Positive = 80_000
    daily_token_budget: Positive = 3_000_000
    proxy_hops: Positive = 1  # proxies in front of the service that append to X-Forwarded-For
    admin_token: str = Field(min_length=MIN_SECRET)
    jobs_token: str = Field(min_length=MIN_SECRET)

    @field_validator("allowed_origins", mode="before")
    @classmethod
    def _origins(cls, v):
        if isinstance(v, str):
            v = v.strip()
            try:
                items = json.loads(v) if v.startswith("[") else v.split(",")
            except json.JSONDecodeError:
                raise ValueError("not a valid list") from None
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
                raise ValueError("not valid JSON") from None
        return v

    @field_validator("database_url")
    @classmethod
    def _database_url(cls, v: str) -> str:
        v = v.strip()
        if not v:
            return v
        if not v.startswith(("postgres://", "postgresql://")):
            raise ValueError("not a Postgres connection string")
        try:  # the driver's own message may quote the string: it is never shown
            from psycopg.conninfo import conninfo_to_dict
            parts = conninfo_to_dict(v)
        except Exception:
            raise ValueError("is malformed") from None
        if not parts.get("host"):
            raise ValueError("has no host")
        return v

    @field_validator("public_base_url")
    @classmethod
    def _url(cls, v: str) -> str:
        v = v.strip()
        if v and not v.startswith(("http://", "https://")):
            raise ValueError("must start with https://")
        return v

    @field_validator("notify_email")
    @classmethod
    def _email(cls, v: str) -> str:
        v = v.strip()
        if "@" not in v:
            raise ValueError("not an email address")
        return v


class ConfigError(RuntimeError):
    """The configuration cannot run the service. `problems` holds one line per variable."""

    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__(self.report())

    def report(self) -> str:
        lines = [f"The service cannot start: {len(self.problems)} environment variable(s) to fix."]
        lines += [f"  - {p}" for p in self.problems]
        return "\n".join(lines)


def _problem(field: str, what: str) -> str:
    hint = HINTS.get(field)
    if hint is None and field in OPTIONAL:
        hint = POSITIVE_INT_HINT
    return f"{field.upper()}: {what}" + (f". Expected {hint}." if hint else ".")


def _describe(err: dict) -> str:
    """One line for one pydantic error, built from the error type only (never from the input)."""
    field = str(err["loc"][0]) if err.get("loc") else "?"
    kind = err["type"]
    ctx = err.get("ctx") or {}
    if kind == "missing":
        what = "is not set"
    elif kind == "string_too_short":
        what = f"is too short (at least {ctx.get('min_length')} characters)"
    elif kind in ("int_parsing", "int_type", "int_from_float"):
        what = "is not a whole number"
    elif kind in ("greater_than_equal", "less_than_equal"):
        what = "is out of range"
    elif kind in ("bool_parsing", "bool_type"):
        what = "must be true or false"
    elif kind == "value_error":
        what = str(ctx.get("error") or "has a wrong format")
    else:
        what = "has a wrong format"
    return _problem(field, what)


def service_problems(
    s: Settings, *, need_db: bool = True, need_llm: bool = True, need_mailer: bool = True,
) -> list[str]:
    """What a running service needs beyond the field types: a database, the AI key, a mail server.
    The `need_*` flags are false when tests inject that part."""
    problems = []
    if not s.public_base_url:
        problems.append(_problem("public_base_url", "is not set (on Render it defaults to the service URL, "
                                                    "RENDER_EXTERNAL_URL)"))
    if need_db and not s.database_url and not s.allow_memory_store:
        problems.append(_problem("database_url", "is not set (set ALLOW_MEMORY_STORE=true only for "
                                                 "local development: data is lost on restart)"))
    if need_llm and not s.anthropic_api_key.strip():
        problems.append(_problem("anthropic_api_key", "is not set"))
    if need_mailer and not s.smtp_host.strip():
        problems.append(_problem("smtp_host", "is not set"))
    if (need_mailer or s.smtp_host.strip()) and not s.mail_from.strip():
        problems.append(_problem("mail_from", "is not set (required with SMTP_HOST)"))
    problems += _smtp_login_problems(s)
    return problems


GMAIL_HOSTS = ("smtp.gmail.com", "smtp.googlemail.com")


def is_gmail(s: Settings) -> bool:
    return s.smtp_host.strip().lower() in GMAIL_HOSTS


def _smtp_login_problems(s: Settings) -> list[str]:
    """The login pair: both or neither, and both with Gmail (without a login Gmail refuses the
    sender: SMTPSenderRefused, 530 Authentication Required)."""
    if not s.smtp_host.strip():
        return []
    user, password = bool(s.smtp_user.strip()), bool(s.smtp_password.strip())
    if user and not password:
        return [_problem("smtp_password", "is not set but SMTP_USER is (set both, or neither)")]
    if password and not user:
        return [_problem("smtp_user", "is not set but SMTP_PASSWORD is (set both, or neither)")]
    if not user and is_gmail(s):
        return [
            _problem("smtp_user", "is not set: Gmail refuses mail sent without a login"),
            _problem("smtp_password", "is not set: Gmail refuses mail sent without a login"),
        ]
    return []


def _address(value: str) -> str:
    return parseaddr(value)[1].strip().lower()


def warnings(s: Settings) -> list[str]:
    """Things that do not stop the service but are probably wrong or worth knowing."""
    out = []
    if not s.allowed_origins:
        out.append("ALLOWED_ORIGINS is not set: the site pages cannot call the service. "
                   f"Expected {HINTS['allowed_origins']}.")
    if s.allow_memory_store and not s.database_url:
        out.append("ALLOW_MEMORY_STORE is on and DATABASE_URL is not set: audits, quotas and budgets "
                   "are kept in memory and lost on every restart.")
    if s.smtp_host.strip() and not s.smtp_user.strip() and not is_gmail(s):
        out.append("SMTP_HOST is set without SMTP_USER and SMTP_PASSWORD: mail is sent without a login, "
                   "which most providers refuse (SMTPSenderRefused).")
    if is_gmail(s) and s.smtp_user.strip() and _address(s.mail_from) != _address(s.smtp_user):
        out.append("MAIL_FROM is not the SMTP_USER address: Gmail sends it only if it is a verified "
                   "\"Send mail as\" alias of that account, otherwise it replaces it with SMTP_USER.")
    defaults = sorted(f.upper() for f in OPTIONAL if f not in s.model_fields_set)
    if defaults:
        out.append("Using the default for: " + ", ".join(defaults) + ".")
    return out


def load_settings(**need) -> Settings:
    """Read the environment, raise ConfigError listing every problem, log the warnings."""
    try:
        s = Settings()
    except ValidationError as exc:
        raise ConfigError([_describe(e) for e in exc.errors()]) from None
    problems = service_problems(s, **need)
    if problems:
        raise ConfigError(problems)
    for w in warnings(s):
        log.warning(w)
    return s


def main(argv: list[str]) -> int:
    if argv != ["--check"]:
        print("usage: python -m audit.config --check", file=sys.stderr)
        return 2
    try:
        s = Settings()
    except ValidationError as exc:
        print(ConfigError([_describe(e) for e in exc.errors()]).report())
        return 1
    problems = service_problems(s)
    if problems:
        print(ConfigError(problems).report())
        return 1
    for w in warnings(s):
        print(f"warning: {w}")
    print("Configuration OK.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

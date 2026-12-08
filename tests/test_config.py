import pytest
from pydantic_settings import SettingsError

from audit.config import Settings

REQUIRED = {
    "SESSION_SECRET": "x",
    "PUBLIC_BASE_URL": "https://api.example.com",
    "SITE_BASE_URL": "https://site.example.com",
    "NOTIFY_EMAIL": "team@example.com",
    "ADMIN_TOKEN": "a",
    "JOBS_TOKEN": "j",
}


@pytest.fixture
def env(monkeypatch):
    for k, v in REQUIRED.items():
        monkeypatch.setenv(k, v)
    return monkeypatch


@pytest.mark.parametrize("raw,expected", [
    ("https://marcodemoja.github.io", ["https://marcodemoja.github.io"]),
    ("https://a.it, https://b.it", ["https://a.it", "https://b.it"]),
    ('["https://a.it", "https://b.it"]', ["https://a.it", "https://b.it"]),
    ("https://a.it/", ["https://a.it"]),
])
def test_allowed_origins_plain_comma_or_json(env, raw, expected):
    env.setenv("ALLOWED_ORIGINS", raw)
    assert Settings().allowed_origins == expected


@pytest.mark.parametrize("key", ["ALLOWED_ORIGINS", "PARTNERS", "SMTP_PORT", "AUDITS_PER_EMAIL",
                                 "DAILY_TOKEN_BUDGET", "INTERVIEW_MODEL"])
def test_empty_values_fall_back_to_defaults(env, key):
    env.setenv(key, "")
    s = Settings()
    default = Settings.model_fields[key.lower()].default
    assert getattr(s, key.lower()) == default


def test_partners_json(env):
    env.setenv("PARTNERS", '{"2m": {"name": "2M Edizioni", "audits": 5}}')
    assert Settings().partners == {"2m": {"name": "2M Edizioni", "audits": 5}}


def test_partners_not_json_names_the_variable(env):
    env.setenv("PARTNERS", "2m")
    with pytest.raises((SettingsError, ValueError), match="PARTNERS"):
        Settings()

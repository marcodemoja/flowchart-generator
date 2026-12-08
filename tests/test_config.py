import logging

import pytest

from audit import config
from audit.config import ConfigError, Settings, load_settings

SECRET = "s" * 32
DB = "postgresql://user:hunter2-db-password@db.example.com/audit"
REQUIRED = {
    "SESSION_SECRET": SECRET,
    "NOTIFY_EMAIL": "team@example.com",
    "ADMIN_TOKEN": "a" * 32,
    "JOBS_TOKEN": "j" * 32,
}
SERVICE = {
    "DATABASE_URL": DB,
    "PUBLIC_BASE_URL": "https://api.example.com",
    "ANTHROPIC_API_KEY": "sk-ant-very-secret-key",
    "SMTP_HOST": "smtp.example.com",
    "MAIL_FROM": "audit@example.com",
    "ALLOWED_ORIGINS": "https://marcodemoja.github.io",
}
ALL = [*REQUIRED, *SERVICE, *(f.upper() for f in Settings.model_fields), "RENDER_EXTERNAL_URL"]


@pytest.fixture
def env(monkeypatch):
    for k in ALL:
        monkeypatch.delenv(k, raising=False)
    for k, v in REQUIRED.items():
        monkeypatch.setenv(k, v)
    return monkeypatch


@pytest.fixture
def full_env(env):
    for k, v in SERVICE.items():
        env.setenv(k, v)
    return env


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
                                 "DAILY_TOKEN_BUDGET", "INTERVIEW_MODEL", "PROXY_HOPS", "DATABASE_URL"])
def test_empty_values_fall_back_to_defaults(env, key):
    env.setenv(key, "")
    s = Settings()
    default = Settings.model_fields[key.lower()].default
    assert getattr(s, key.lower()) == default


def test_partners_json(env):
    env.setenv("PARTNERS", '{"2m": {"name": "2M Edizioni", "audits": 5}}')
    assert Settings().partners == {"2m": {"name": "2M Edizioni", "audits": 5}}


def test_full_configuration_loads(full_env):
    s = load_settings()
    assert s.database_url == DB and s.proxy_hops == 1


def test_every_problem_listed_at_once_one_line_each(full_env):
    full_env.setenv("PARTNERS", "2m")
    full_env.setenv("SMTP_PORT", "abc")
    full_env.setenv("MAX_QUESTIONS", "0")
    full_env.delenv("NOTIFY_EMAIL")
    full_env.delenv("PUBLIC_BASE_URL")
    full_env.setenv("SESSION_SECRET", "short")
    with pytest.raises(ConfigError) as info:
        load_settings()
    problems = info.value.problems
    assert len(problems) == 5  # field problems first; PUBLIC_BASE_URL comes once these are fixed
    names = [p.split(":")[0] for p in problems]
    assert sorted(names) == ["MAX_QUESTIONS", "NOTIFY_EMAIL", "PARTNERS", "SESSION_SECRET", "SMTP_PORT"]
    by_name = dict(zip(names, problems))
    assert "not valid JSON" in by_name["PARTNERS"] and '{"2m"' in by_name["PARTNERS"]
    assert "not a whole number" in by_name["SMTP_PORT"]
    assert "out of range" in by_name["MAX_QUESTIONS"]
    assert "is not set" in by_name["NOTIFY_EMAIL"]
    assert "at least 32 characters" in by_name["SESSION_SECRET"]
    assert all("\n" not in p for p in problems)
    assert info.value.report().startswith("The service cannot start: 5 environment variable(s) to fix.")


def test_messages_never_show_values(full_env):
    full_env.setenv("SMTP_PORT", "secret-port-value")
    full_env.setenv("SESSION_SECRET", "tooshort-secret")
    full_env.setenv("DATABASE_URL", "postgresql://u:hunter2@h/db?bogus=hunter2")
    full_env.delenv("JOBS_TOKEN")
    with pytest.raises(ConfigError) as info:
        load_settings()
    text = info.value.report() + str(info.value)
    for secret in ("secret-port-value", "tooshort-secret", "hunter2", "sk-ant-very-secret-key", "a" * 32):
        assert secret not in text
    assert "DATABASE_URL: is malformed" in text


@pytest.mark.parametrize("key,needle", [
    ("DATABASE_URL", "ALLOW_MEMORY_STORE"),
    ("ANTHROPIC_API_KEY", "ANTHROPIC_API_KEY: is not set"),
    ("SMTP_HOST", "SMTP_HOST: is not set"),
    ("MAIL_FROM", "MAIL_FROM: is not set"),
])
def test_service_variables_required(full_env, key, needle):
    full_env.delenv(key)
    with pytest.raises(ConfigError, match=needle):
        load_settings()


@pytest.mark.parametrize("key", ["SESSION_SECRET", "ADMIN_TOKEN", "JOBS_TOKEN"])
def test_secrets_need_32_characters(full_env, key):
    full_env.setenv(key, "x" * 31)
    with pytest.raises(ConfigError, match=f"{key}: is too short"):
        load_settings()


def test_database_url_not_postgres(full_env):
    full_env.setenv("DATABASE_URL", "mysql://h/db")
    with pytest.raises(ConfigError, match="DATABASE_URL: not a Postgres connection string"):
        load_settings()


def test_memory_store_only_when_asked(full_env, caplog):
    full_env.delenv("DATABASE_URL")
    full_env.setenv("ALLOW_MEMORY_STORE", "true")
    with caplog.at_level(logging.WARNING, logger="audit.config"):
        s = load_settings()
    assert s.allow_memory_store and s.database_url == ""
    assert any("lost on every restart" in r.message for r in caplog.records)


def test_warnings_for_defaults_and_missing_origins(full_env, caplog):
    full_env.delenv("ALLOWED_ORIGINS")
    full_env.setenv("MAP_MODEL", "claude-sonnet-5-5")
    with caplog.at_level(logging.WARNING, logger="audit.config"):
        load_settings()
    text = "\n".join(r.message for r in caplog.records)
    assert "ALLOWED_ORIGINS is not set" in text
    assert "Using the default for:" in text and "SMTP_PORT" in text and "MAP_MODEL" not in text


def test_site_base_url_is_ignored(full_env):
    full_env.setenv("SITE_BASE_URL", "https://site.example.com")  # left over on Render: harmless
    assert not hasattr(load_settings(), "site_base_url")


def test_check_command(full_env, capsys):
    assert config.main(["--check"]) == 0
    assert "Configuration OK." in capsys.readouterr().out
    full_env.setenv("SMTP_PORT", "x")
    full_env.delenv("ADMIN_TOKEN")
    assert config.main(["--check"]) == 1
    out = capsys.readouterr().out
    assert "SMTP_PORT: is not a whole number" in out and "ADMIN_TOKEN: is not set" in out
    assert config.main([]) == 2


def test_public_base_url_defaults_to_render_url(full_env):
    full_env.delenv("PUBLIC_BASE_URL")
    with pytest.raises(ConfigError, match="PUBLIC_BASE_URL: is not set"):
        load_settings()
    full_env.setenv("RENDER_EXTERNAL_URL", "https://dove-serve-ai-api.onrender.com")
    assert load_settings().public_base_url == "https://dove-serve-ai-api.onrender.com"
    full_env.setenv("PUBLIC_BASE_URL", "https://audit.example.com")  # an explicit value wins
    assert load_settings().public_base_url == "https://audit.example.com"


def _problems(env) -> list[str]:
    with pytest.raises(ConfigError) as exc:
        load_settings()
    return exc.value.problems


def test_gmail_without_login_fails_fast(full_env):
    full_env.setenv("SMTP_HOST", "smtp.gmail.com")
    text = "\n".join(_problems(full_env))
    assert "SMTP_USER: is not set: Gmail refuses mail sent without a login" in text
    assert "SMTP_PASSWORD: is not set" in text and "app password" in text


@pytest.mark.parametrize("given,missing", [("SMTP_USER", "SMTP_PASSWORD"), ("SMTP_PASSWORD", "SMTP_USER")])
def test_smtp_login_needs_both_halves(full_env, given, missing):
    full_env.setenv(given, "secret-value-123")
    problems = _problems(full_env)
    assert [p for p in problems if p.startswith(missing + ": is not set but " + given)]
    assert "secret-value-123" not in "\n".join(problems)


def test_smtp_warnings(full_env, caplog):
    with caplog.at_level(logging.WARNING, logger="audit.config"):
        load_settings()  # smtp.example.com without a login: allowed, with a warning
    assert "mail is sent without a login" in caplog.text
    caplog.clear()
    full_env.setenv("SMTP_HOST", "smtp.gmail.com")
    full_env.setenv("SMTP_USER", "me@gmail.com")
    full_env.setenv("SMTP_PASSWORD", "abcd efgh ijkl mnop")
    full_env.setenv("MAIL_FROM", "Dove serve l'AI <other@example.com>")
    with caplog.at_level(logging.WARNING, logger="audit.config"):
        load_settings()
    assert "MAIL_FROM is not the SMTP_USER address" in caplog.text
    assert "other@example.com" not in caplog.text and "abcd" not in caplog.text
    caplog.clear()
    full_env.setenv("MAIL_FROM", "Dove serve l'AI <Me@Gmail.com>")
    with caplog.at_level(logging.WARNING, logger="audit.config"):
        load_settings()
    assert "MAIL_FROM" not in caplog.text and "without a login" not in caplog.text

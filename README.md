# audit

A small FastAPI service that interviews a visitor about one business process and builds an AI process map.
Roles come from a fixed rule table and numbers from code; the AI only reads and writes text.

## Tests

    .venv/bin/pytest -q

## Environment variables (`audit/config.py`)

Required: `SESSION_SECRET`, `PUBLIC_BASE_URL`, `SITE_BASE_URL`, `NOTIFY_EMAIL`, `ADMIN_TOKEN`, `JOBS_TOKEN`.

Optional: `DATABASE_URL` (empty = in-memory store, dev only), `ANTHROPIC_API_KEY`, `AUDIT_MODEL`
(default `claude-sonnet-5-5`), `ALLOWED_ORIGINS` (JSON list), `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`,
`SMTP_PASSWORD`, `MAIL_FROM`, `AUDITS_PER_EMAIL`, `PARTNERS` (JSON dict), `MAX_QUESTIONS`,
`AUDIT_CALL_BUDGET`, `AUDIT_TOKEN_BUDGET`, `DAILY_TOKEN_BUDGET`.

## Operations notes

- Private report links carry their token in the URL path (`/reports/<token>`), so it lands in access logs.
  Run uvicorn with `--no-access-log` in production:

      uvicorn --factory audit.api:create_app --no-access-log

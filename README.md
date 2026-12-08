# audit

A small FastAPI service that interviews a visitor about one business process and builds an AI process map.
Roles come from a fixed rule table and numbers from code; the AI only reads and writes text.

## Run locally

    python3.12 -m venv .venv && .venv/bin/pip install -e '.[dev]'
    SESSION_SECRET=dev ADMIN_TOKEN=dev JOBS_TOKEN=dev PUBLIC_BASE_URL=http://localhost:8000 \
      SITE_BASE_URL=http://localhost:5173 NOTIFY_EMAIL=owner@example.com ANTHROPIC_API_KEY=... \
      .venv/bin/uvicorn audit.api:create_app --factory --reload --port 8000

With `DATABASE_URL` empty the service uses an in-memory store (data is lost on restart).

## Tests

    .venv/bin/pytest -q
    TEST_DATABASE_URL=postgresql://... .venv/bin/pytest -q    # also runs the Postgres variants (throwaway database)
    node --test web/tests/*.js                                # browser smoke and layout tests (needs Playwright)

The smoke test loads three.js from the site repository, which is not in this repo. It looks for
`../marcodemoja.github.io/assets/js/three.min.js` by default (in this environment
`/home/user/marcodemoja.github.io/assets/js/three.min.js`); set `SITE_THREE=/path/to/three.min.js` to use another file.

## Environment variables (`audit/config.py`)

Required: `SESSION_SECRET`, `PUBLIC_BASE_URL`, `SITE_BASE_URL`, `NOTIFY_EMAIL`, `ADMIN_TOKEN`, `JOBS_TOKEN`.

Optional: `DATABASE_URL` (empty = in-memory store, dev only), `ANTHROPIC_API_KEY`, `INTERVIEW_MODEL`
(default `claude-haiku-5-5`), `MAP_MODEL` (default `claude-sonnet-5-5`), `ALLOWED_ORIGINS` (one origin, comma-separated, or a JSON list), `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`,
`SMTP_PASSWORD`, `MAIL_FROM`, `AUDITS_PER_EMAIL`, `PARTNERS` (JSON dict), `MAX_QUESTIONS`,
`AUDIT_CALL_BUDGET`, `AUDIT_TOKEN_BUDGET`, `MAP_CALL_BUDGET`, `MAP_TOKEN_BUDGET`, `DAILY_TOKEN_BUDGET`. Empty variables count as unset.
`MAIL_FROM` is required as soon as `SMTP_HOST` is set (the service refuses to start without it).

## Measuring cost

Every model call logs one line without personal data:
`llm_call kind=<schema> model=<model> in=<n> out=<n> cache_read=<n> cache_write=<n> audit=<audit_id>`
(map calls use `audit=<audit_id>:map`). To price one audit, grep the lines for its id, add up the tokens per
model and multiply by the price per million tokens. Prices as of 2026-11 (check the Anthropic pricing page):

| Model | Input | Output | Cache read |
|---|---|---|---|
| `claude-haiku-5-5` (interview) | $0.10 | $0.50 | |
| `claude-sonnet-5-5` (map) | $2 | $10 | $0.10 |

Run about 10 real audits and average. Also set a monthly spend limit in the Anthropic Console.

## Operations notes

- Private report links carry their token in the URL path (`/reports/<token>`), so it lands in access logs.
  Run uvicorn with `--no-access-log` in production:

      uvicorn --factory audit.api:create_app --no-access-log

## Deploy (Marco)

The Docker image is described by `Dockerfile` (not yet built or run in the environment where it was written:
build it once with `docker build -t audit .` before the first deploy).

1. Create a Neon database and copy its connection string. The schema (`audit/schema.sql`) is applied
   automatically on startup by `PgStore.apply_schema`; there is nothing to run by hand.
2. In Render, create a Blueprint from `render.yaml`: one Docker web service `dove-serve-ai-api`, region Frankfurt,
   health check `/health`. The plan is `starter`: the free plan sleeps after about 15 minutes without traffic,
   which would break a live interview.
3. Set the variables (all are `sync: false`: they are typed in Render, never committed). Required:
   `SESSION_SECRET`, `PUBLIC_BASE_URL` (the service's own URL), `SITE_BASE_URL`, `NOTIFY_EMAIL`, `ADMIN_TOKEN`,
   `JOBS_TOKEN`. Needed in practice: `DATABASE_URL`, `ANTHROPIC_API_KEY`, `ALLOWED_ORIGINS` (comma-separated origins that
   includes the site origin), the `SMTP_*` variables and `MAIL_FROM`. Optional: `INTERVIEW_MODEL`, `MAP_MODEL`, `PARTNERS`,
   `AUDITS_PER_EMAIL`, `MAX_QUESTIONS` and the budgets (`AUDIT_CALL_BUDGET`, `AUDIT_TOKEN_BUDGET`,
   `MAP_CALL_BUDGET`, `MAP_TOKEN_BUDGET`, `DAILY_TOKEN_BUDGET`).
4. Turn on the daily cleanup. `.github/workflows/cleanup.yml` calls `POST /jobs/cleanup` every day (and on demand
   from the Actions tab). In the GitHub repository settings add two repository secrets: `AUDIT_API_URL` (the
   service URL, no trailing slash) and `JOBS_TOKEN` (the same value as on Render). Until both are set the workflow
   skips with a notice. The cleanup deletes audits without a report request after 90 days and audits with one
   (and their report links) after 12 months, as the page promises.
5. Check `GET /health` returns `{"ok":true}`.
6. Check the client address once on the live service. The per-network limits (codes and audits) use the
   **rightmost** `X-Forwarded-For` entry, because Render's proxy appends the real client address there and
   anything to its left is written by the client. Send a request with a made-up `X-Forwarded-For: 1.2.3.4` and
   confirm (for example with a temporary log line) that the address used is your own, not `1.2.3.4`. If Render
   ever sits behind another proxy (such as Cloudflare), the rightmost entry is that proxy and the rule must change.

## Site hand-off

The visitor pages live in this repo under `web/` and are copied into the site repository. This is a separate
branch in the site repository and is done only when Marco asks.

1. Copy `web/it/dove-serve-ai`, `web/en/where-ai-helps` and `web/assets/audit` into the site's source.
2. Set `AUDIT_CONFIG.apiBase` to the Render service URL.
3. Add the site origin to `ALLOWED_ORIGINS` on the service.
4. Add the menu link and the Portfolio plate.

## Open points before launch

- Italian and English copy review (Marco).
- Privacy notice and consent wording, to be checked by a qualified person. Retention of 12 months with a report
  and 90 days without is a proposal, not a decision (the cleanup job implements it; change
  `RETENTION`/`RETENTION_REPORTED` in `audit/api.py` together with the page copy).
- The English page name (`where-ai-helps` is provisional).
- A real process for the third paper-test map.
- SMTP sender: which address and domain send the report mail.
- Partner codes: which partners and how many audits each (`PARTNERS`).
- Budgets (`MAP_CALL_BUDGET`, `MAP_TOKEN_BUDGET`, `AUDIT_*`, `DAILY_TOKEN_BUDGET`) to tune after the first real audits.

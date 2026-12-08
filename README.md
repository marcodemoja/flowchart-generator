# audit

A small FastAPI service that interviews a visitor about one business process and builds an AI process map.
Roles come from a fixed rule table and numbers from code; the AI only reads and writes text.

## Run locally

    python3.12 -m venv .venv && .venv/bin/pip install -e '.[dev]'
    export DEV=dev-secret-dev-secret-dev-secret-0  # 32+ characters
    SESSION_SECRET=$DEV ADMIN_TOKEN=$DEV JOBS_TOKEN=$DEV PUBLIC_BASE_URL=http://localhost:8000 \
      NOTIFY_EMAIL=owner@example.com ANTHROPIC_API_KEY=... SMTP_HOST=localhost MAIL_FROM=dev@example.com \
      ALLOW_MEMORY_STORE=true .venv/bin/uvicorn audit.api:app_from_env --factory --reload --port 8000

`ALLOW_MEMORY_STORE=true` lets the service run without `DATABASE_URL` (in-memory store, data lost on
restart). Without it, a missing `DATABASE_URL` stops the service.

## Tests

    .venv/bin/pytest -q
    TEST_DATABASE_URL=postgresql://... .venv/bin/pytest -q    # also runs the Postgres variants (throwaway database)
    node --test web/tests/*.js                                # browser smoke and layout tests (needs Playwright)

CI (`.github/workflows/ci.yml`) runs the Python tests on Python 3.12 with Postgres, the page unit tests and a
Docker build on every push. The Docker image and CI install the exact versions in `requirements.lock`;
regenerate it after changing the dependencies in `pyproject.toml`.

The smoke test loads three.js from the site repository, which is not in this repo. It looks for
`../marcodemoja.github.io/assets/js/three.min.js` by default (in this environment
`/home/user/marcodemoja.github.io/assets/js/three.min.js`); set `SITE_THREE=/path/to/three.min.js` to use another file.

## Environment variables (`audit/config.py`)

With a wrong configuration the service does not start: it prints one line per variable to fix (name,
problem, an example of the right format) and never the value. On Render a failed start keeps the previous
version online. Optional variables that are unset or empty use their default, listed in one warning line.
Check a configuration without starting the service: `python -m audit.config --check`.

| Variable | Required | Format and example |
|---|---|---|
| `DATABASE_URL` | yes (unless `ALLOW_MEMORY_STORE=true`) | `postgresql://user:password@host/dbname` |
| `ANTHROPIC_API_KEY` | yes | `sk-ant-...` |
| `SESSION_SECRET` | yes | 32+ random characters: `python -c "import secrets; print(secrets.token_urlsafe(32))"` |
| `ADMIN_TOKEN`, `JOBS_TOKEN` | yes | 32+ random characters, as above |
| `PUBLIC_BASE_URL` | no on Render | this service's URL, used in the report links. On Render it defaults to `RENDER_EXTERNAL_URL` (the `onrender.com` address, set by Render); set it only for another domain |
| `NOTIFY_EMAIL` | yes | `team@example.com` |
| `SMTP_HOST`, `MAIL_FROM` | yes | `smtp.example.com`, `Dove serve l'AI <audit@example.com>` |
| `ALLOWED_ORIGINS` | in practice (warning if unset) | `https://marcodemoja.github.io`, comma-separated or a JSON list |
| `SMTP_PORT` | no, 587 | 587 (STARTTLS) or 465 (TLS); the certificate is always verified |
| `SMTP_USER`, `SMTP_PASSWORD` | both or neither; both with Gmail | the login. Without one most providers refuse the sender (`SMTPSenderRefused`) |
| `PARTNERS` | no, none | JSON: `{"2m": {"name": "2M Edizioni", "audits": 5}}` |
| `INTERVIEW_MODEL`, `MAP_MODEL` | no | `claude-haiku-5-5`, `claude-sonnet-5-5` |
| `AUDITS_PER_EMAIL`, `MAX_QUESTIONS` | no, 2 and 10 | whole number, at least 1 |
| `AUDIT_CALL_BUDGET`, `AUDIT_TOKEN_BUDGET`, `MAP_CALL_BUDGET`, `MAP_TOKEN_BUDGET`, `DAILY_TOKEN_BUDGET` | no, 30 / 120000 / 16 / 80000 / 3000000 | whole number, at least 1 |
| `PROXY_HOPS` | no, 1 | proxies in front of the service that append to `X-Forwarded-For` (see Deploy, step 6) |
| `ALLOW_MEMORY_STORE` | no, false | `true` only for local development |

Sending with Gmail: `SMTP_HOST=smtp.gmail.com`, `SMTP_PORT=587`, `SMTP_USER` = the full Gmail address,
`SMTP_PASSWORD` = an app password (Google account > Security > 2-Step Verification on > App passwords; the
16 letters, spaces optional), `MAIL_FROM` = `Dove serve l'AI <the same Gmail address>` or a verified
"Send mail as" alias of it. A failed send is logged with the server's reply code and text, addresses masked.

`SITE_BASE_URL` is no longer read; if it is still set on Render it is ignored.

Request bodies over 64 kB are refused with `413 {"error": "too_large"}`.

## Database changes

The schema lives in numbered files, `audit/migrations/0001_initial.sql`, `0002_...sql`. On startup the service
applies the files not yet listed in the `schema_migrations` table, in order, each in one transaction. To change
the schema add a new file; never edit one that has already run. `0001` uses `IF NOT EXISTS`, so a database
created before the migrations existed is picked up as it is.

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

      uvicorn --factory audit.api:app_from_env --no-access-log

## Deploy (Marco)

The Docker image is described by `Dockerfile` (not yet built or run in the environment where it was written:
build it once with `docker build -t audit .` before the first deploy).

1. Create a Neon database and copy its connection string. The schema is applied
   automatically on startup by `PgStore.apply_schema`; there is nothing to run by hand.
2. In Render, create a Blueprint from `render.yaml`: one Docker web service `dove-serve-ai-api`, region Frankfurt,
   health check `/health`. The plan is `starter`: the free plan sleeps after about 15 minutes without traffic,
   which would break a live interview.
3. Fill in the variables `render.yaml` lists (see the table above; Render generates `SESSION_SECRET`,
   `ADMIN_TOKEN` and `JOBS_TOKEN` for a new service). Leave `PARTNERS` empty if not
   needed; leave `SMTP_USER` and `SMTP_PASSWORD` empty only if the mail server takes mail without a login (Gmail does not). The other optional variables need not exist at all; if you add one, an empty value means
   "default". If the deploy fails, the log lists every variable to fix.
4. Turn on the daily cleanup. `.github/workflows/cleanup.yml` calls `POST /jobs/cleanup` every day (and on demand
   from the Actions tab). In the GitHub repository settings add two repository secrets: `AUDIT_API_URL` (the
   service URL, no trailing slash) and `JOBS_TOKEN` (the same value as on Render). Until both are set the workflow
   fails (red run), because no data is deleted. The cleanup deletes audits without a report request after 90 days and audits with one
   (and their report links) after 12 months, as the page promises.
5. Check `GET /health` returns `{"ok":true}`.
6. Check the client address once on the live service. The per-network limits (codes and audits) use the
   `X-Forwarded-For` entry `PROXY_HOPS` places from the right (default 1, the rightmost): each proxy appends the
   address it saw, and anything further left is written by the client. Find your own address (for example on
   a "what is my IP" page), then run

       curl -s https://<service>/admin/client-ip -H "X-Admin-Token: <ADMIN_TOKEN>" -H "X-Forwarded-For: 1.2.3.4"

   `chosen` must be your own address. If it is a proxy address instead, look at `x_forwarded_for`: count
   from the right to your address and set `PROXY_HOPS` to that number. It must never be `1.2.3.4`.

## Testing a change to the rules or the prompts

On your own machine, with the code of the working tree and no deploy:

    python -m audit.replay <audit id>           # the audit's state is read from DATABASE_URL (read only)
    python -m audit.replay --state state.json   # or from a file with the audit's `state` JSON

It needs `ANTHROPIC_API_KEY` (and `DATABASE_URL` for the first form) in the environment or in `.env`. It
writes nothing to the database and prints the map log lines and one line per step. Add `--json` for the
whole map.

On the live service: build the map of a stored audit again from the same description
and answers. Nothing is saved: the stored map, the audit's status and the visitor's quota stay as they are.
It costs one map build and counts towards the daily token budget.

    curl -s -X POST https://<service>/admin/audits/<audit id>/rebuild -H "X-Admin-Token: <ADMIN_TOKEN>"

The answer holds the stored map (`before`) and the new one (`after`). The audit id is in `GET /admin/audits`
or in the `audits` table. Each build also writes log lines with no visitor text: `map_quotes` (quotes kept
and rejected), `map_check` (steps flagged by each check, the claim rejected for each, and what was wrong
with the main finding), `map_step` (the five answers, the rule that fired
and how the step ended: `ok`, `rejudged`, `reason_removed`, `not_judged`, `dropped_flagged_twice`, `dropped_not_rejudged`) and
`map_systems`.

## Site hand-off

`web/assets/audit/` is the service's widget: the visitor flow, the map (3D and list), the strings and a
base style. It knows nothing of the site that hosts it. `web/it/` and `web/en/` are reference pages that show
the widget plainly and that the browser tests run against. A host site owns its own pages and look: on
marcodemoja.github.io those are `it/dove-serve-ai/`, `en/where-ai-helps/`, `assets/css/audit-site.css` and
`assets/js/audit-sky.js`, edited there, never here.

1. Copy `web/assets/audit` into the site (all but `config.js`, which holds the site's `apiBase`).
2. If a screen's markup changed in the reference pages, bring the same change into the site's two pages.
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

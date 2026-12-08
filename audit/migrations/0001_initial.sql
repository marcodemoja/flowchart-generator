CREATE TABLE IF NOT EXISTS contacts (
    email       TEXT PRIMARY KEY,
    partner     TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS codes (
    id          BIGSERIAL PRIMARY KEY,
    email       TEXT NOT NULL,
    code_hash   TEXT NOT NULL,
    expires_at  TIMESTAMPTZ NOT NULL,
    ip          TEXT NOT NULL,
    attempts    INTEGER NOT NULL DEFAULT 0,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS codes_email_created ON codes (email, created_at);
CREATE INDEX IF NOT EXISTS codes_ip_created ON codes (ip, created_at);

CREATE TABLE IF NOT EXISTS audits (
    id          TEXT PRIMARY KEY,
    email       TEXT NOT NULL,
    partner     TEXT,
    state       JSONB NOT NULL,
    map         JSONB,
    status      TEXT NOT NULL DEFAULT 'interview'
                CHECK (status IN ('interview', 'building', 'done')),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE audits ADD COLUMN IF NOT EXISTS building_since TIMESTAMPTZ;
ALTER TABLE audits ADD COLUMN IF NOT EXISTS ip TEXT;  -- network address that started it
CREATE INDEX IF NOT EXISTS audits_email ON audits (email);
CREATE INDEX IF NOT EXISTS audits_ip_created ON audits (ip, created_at);

CREATE TABLE IF NOT EXISTS report_requests (
    id          BIGSERIAL PRIMARY KEY,
    audit_id    TEXT NOT NULL,
    name        TEXT NOT NULL,
    company     TEXT NOT NULL,
    token       TEXT NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE report_requests ADD COLUMN IF NOT EXISTS sends INTEGER NOT NULL DEFAULT 0;
ALTER TABLE report_requests ADD COLUMN IF NOT EXISTS notified BOOLEAN NOT NULL DEFAULT FALSE;
CREATE UNIQUE INDEX IF NOT EXISTS report_requests_token ON report_requests (token);
CREATE INDEX IF NOT EXISTS report_requests_audit ON report_requests (audit_id);

-- No personal data here, so rows outlive deleted audits and keep the daily budget honest.
CREATE TABLE IF NOT EXISTS usage (
    id          BIGSERIAL PRIMARY KEY,
    audit_id    TEXT NOT NULL,
    tokens      INTEGER NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS usage_audit ON usage (audit_id);
CREATE INDEX IF NOT EXISTS usage_created ON usage (created_at);  -- tokens_today runs before every AI call

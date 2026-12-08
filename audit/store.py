"""Persistence: one Store protocol, an in-memory implementation (tests) and Postgres (production).

Emails are lowercased and trimmed inside the store. "Today" is the current UTC date, taken
from the `clock` passed to the constructor so tests control it.
"""

import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from typing import Protocol

import psycopg.errors
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from audit.interview import AuditState
from audit.llm import Usage
from audit.schemas import ProcessMap

Clock = Callable[[], datetime]

BUILD_STALE_AFTER = timedelta(minutes=20)  # > worst-case build: 6 calls x 2 tries x 90 s = 18 min
CODE_RETENTION = timedelta(days=2)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _norm(email: str) -> str:
    return email.strip().lower()


def _today_bounds(now: datetime) -> tuple[datetime, datetime]:
    day = now.astimezone(timezone.utc).date()
    start = datetime.combine(day, time.min, tzinfo=timezone.utc)
    return start, start + timedelta(days=1)


@dataclass
class CodeRow:
    code_hash: str
    expires_at: datetime
    attempts: int


@dataclass
class AuditRow:
    state: AuditState
    email: str
    partner: str | None
    map: ProcessMap | None
    status: str
    created_at: datetime


@dataclass
class ReportRequest:
    audit_id: str
    name: str
    company: str
    token: str
    notified: bool = False  # the owner has been mailed about this audit's report request


@dataclass
class AuditSummary:
    audit_id: str
    email: str
    partner: str | None
    status: str
    created_at: datetime
    has_report: bool
    main_finding: str | None


class Store(Protocol):
    def save_code(self, email: str, code_hash: str, expires_at: datetime, ip: str) -> None: ...
    def get_code(self, email: str) -> CodeRow | None: ...
    def bump_attempts(self, email: str) -> int: ...
    def delete_code(self, email: str, code_hash: str) -> None: ...
    def exhaust_code(self, email: str, attempts: int) -> None: ...  # raise attempts to at least `attempts`
    def codes_sent_today(self, *, email: str | None = None, ip: str | None = None) -> int: ...
    def upsert_contact(self, email: str, partner: str | None) -> None: ...
    def contact_exists(self, email: str) -> bool: ...  # for tests
    def contact_partner(self, email: str) -> str | None: ...  # for tests
    def contact_count(self) -> int: ...  # for tests
    def audits_used(self, email: str) -> int: ...
    def audits_started(self, email: str) -> int: ...
    def create_audit(self, state: AuditState, email: str, partner: str | None,
                     ip: str | None = None) -> None: ...
    def audits_started_today_by_ip(self, ip: str) -> int: ...
    def load_audit(self, audit_id: str) -> AuditRow | None: ...
    def save_state(self, state: AuditState) -> None: ...
    def claim_map_build(self, audit_id: str, limit: int | None = None) -> bool: ...
    # limit: refuse when the same email already has `limit` maps built or being built (atomic,
    # so parallel builds cannot pass the quota together)
    def save_map(self, audit_id: str, m: ProcessMap) -> None: ...
    def release_map_build(self, audit_id: str) -> None: ...
    def save_report_request(self, audit_id: str, name: str, company: str, token: str) -> None: ...
    def audit_by_report_token(self, token: str) -> AuditRow | None: ...
    def report_request_by_token(self, token: str) -> ReportRequest | None: ...
    def report_request_for_audit(self, audit_id: str) -> ReportRequest | None: ...  # the first one
    def bump_report_sends(self, audit_id: str) -> int: ...  # +1 on the first request; 0 if none
    def unbump_report_sends(self, audit_id: str) -> None: ...  # undo one failed send
    def mark_report_notified(self, audit_id: str) -> None: ...
    def add_usage(self, audit_id: str, tokens: int) -> None: ...
    def get_usage(self, audit_id: str) -> Usage: ...
    def tokens_today(self) -> int: ...
    def list_audits(self, limit: int = 200) -> list[AuditSummary]: ...
    def delete_stale(self, older_than: datetime, *,
                     reported_older_than: datetime | None = None) -> int: ...


class MemoryStore:
    def __init__(self, clock: Clock = _utc_now):
        self.clock = clock
        self._lock = threading.Lock()
        self._codes: list[dict] = []
        self._contacts: dict[str, dict] = {}
        self._audits: dict[str, dict] = {}
        self._reports: list[dict] = []
        self._usage: list[dict] = []

    # access
    def save_code(self, email, code_hash, expires_at, ip):
        with self._lock:
            self._codes.append(
                {"email": _norm(email), "code_hash": code_hash, "expires_at": expires_at,
                 "ip": ip, "attempts": 0, "created_at": self.clock()}
            )

    def _latest_code(self, email: str) -> dict | None:
        rows = [c for c in self._codes if c["email"] == _norm(email)]
        return rows[-1] if rows else None

    def get_code(self, email):
        with self._lock:
            row = self._latest_code(email)
            return CodeRow(row["code_hash"], row["expires_at"], row["attempts"]) if row else None

    def bump_attempts(self, email):
        with self._lock:
            row = self._latest_code(email)
            if row is None:
                return 0
            row["attempts"] += 1
            return row["attempts"]

    def delete_code(self, email, code_hash):
        with self._lock:
            e = _norm(email)
            self._codes = [
                c for c in self._codes if not (c["email"] == e and c["code_hash"] == code_hash)
            ]

    def exhaust_code(self, email, attempts):
        with self._lock:
            row = self._latest_code(email)
            if row is not None:
                row["attempts"] = max(row["attempts"], attempts)

    def codes_sent_today(self, *, email=None, ip=None):
        start, end = _today_bounds(self.clock())
        e = _norm(email) if email is not None else None
        with self._lock:
            return sum(
                1 for c in self._codes
                if start <= c["created_at"] < end
                and (e is None or c["email"] == e)
                and (ip is None or c["ip"] == ip)
            )

    def upsert_contact(self, email, partner):
        with self._lock:
            e = _norm(email)
            row = self._contacts.get(e)
            if row is None:
                self._contacts[e] = {"partner": partner, "created_at": self.clock()}
            elif partner is not None:
                row["partner"] = partner

    def contact_exists(self, email):
        with self._lock:
            return _norm(email) in self._contacts

    def contact_partner(self, email):
        with self._lock:
            row = self._contacts.get(_norm(email))
            return row["partner"] if row else None

    def contact_count(self):
        with self._lock:
            return len(self._contacts)

    def audits_used(self, email):
        e = _norm(email)
        with self._lock:
            return sum(1 for a in self._audits.values() if a["email"] == e and a["status"] == "done")

    def audits_started(self, email):
        e = _norm(email)
        with self._lock:
            return sum(1 for a in self._audits.values() if a["email"] == e)

    def audits_started_today_by_ip(self, ip):
        start, end = _today_bounds(self.clock())
        with self._lock:
            return sum(1 for a in self._audits.values()
                       if a["ip"] == ip and start <= a["created_at"] < end)

    # audits
    def create_audit(self, state, email, partner, ip=None):
        with self._lock:
            if state.audit_id in self._audits:
                raise ValueError(f"duplicate audit id {state.audit_id}")
            self._audits[state.audit_id] = {
                "email": _norm(email), "partner": partner,
                "state": state.model_dump(mode="json"), "map": None,
                "status": "interview", "created_at": self.clock(),
                "building_since": None, "ip": ip,
            }

    def _row(self, a: dict) -> AuditRow:
        return AuditRow(
            state=AuditState.model_validate(a["state"]),
            email=a["email"], partner=a["partner"],
            map=ProcessMap.model_validate(a["map"]) if a["map"] is not None else None,
            status=a["status"], created_at=a["created_at"],
        )

    def load_audit(self, audit_id):
        with self._lock:
            a = self._audits.get(audit_id)
            return self._row(a) if a else None

    def save_state(self, state):
        with self._lock:
            a = self._audits.get(state.audit_id)
            if a:
                a["state"] = state.model_dump(mode="json")

    def claim_map_build(self, audit_id, limit=None):
        with self._lock:
            a = self._audits.get(audit_id)
            if not a:
                return False
            now = self.clock()

            def stale(x):
                return x["status"] == "building" and (
                    x["building_since"] is None or x["building_since"] < now - BUILD_STALE_AFTER)

            if limit is not None:
                used = sum(
                    1 for k, x in self._audits.items()
                    if k != audit_id and x["email"] == a["email"]
                    and (x["status"] == "done" or (x["status"] == "building" and not stale(x)))
                )
                if used >= limit:
                    return False
            if a["status"] == "interview" or stale(a):
                a["status"] = "building"
                a["building_since"] = now
                return True
            return False

    def save_map(self, audit_id, m):
        with self._lock:
            a = self._audits.get(audit_id)
            if a:
                a["map"] = m.model_dump(mode="json")
                a["status"] = "done"
                a["building_since"] = None

    def release_map_build(self, audit_id):
        with self._lock:
            a = self._audits.get(audit_id)
            if a and a["status"] == "building":
                a["status"] = "interview"
                a["building_since"] = None

    # reports
    def save_report_request(self, audit_id, name, company, token):
        with self._lock:
            if any(r["token"] == token for r in self._reports):
                raise ValueError("duplicate report token")
            self._reports.append(
                {"audit_id": audit_id, "name": name, "company": company, "token": token,
                 "sends": 0, "created_at": self.clock()}
            )

    def audit_by_report_token(self, token):
        with self._lock:
            for r in self._reports:
                if r["token"] == token:
                    a = self._audits.get(r["audit_id"])
                    return self._row(a) if a else None
            return None

    @staticmethod
    def _request(r: dict) -> ReportRequest:
        return ReportRequest(r["audit_id"], r["name"], r["company"], r["token"], r.get("notified", False))

    def report_request_by_token(self, token):
        with self._lock:
            return next((self._request(r) for r in self._reports if r["token"] == token), None)

    def report_request_for_audit(self, audit_id):
        with self._lock:
            return next((self._request(r) for r in self._reports if r["audit_id"] == audit_id), None)

    def bump_report_sends(self, audit_id):
        with self._lock:
            r = next((r for r in self._reports if r["audit_id"] == audit_id), None)
            if r is None:
                return 0
            r["sends"] += 1
            return r["sends"]

    def unbump_report_sends(self, audit_id):
        with self._lock:
            r = next((r for r in self._reports if r["audit_id"] == audit_id), None)
            if r is not None and r["sends"] > 0:
                r["sends"] -= 1

    def mark_report_notified(self, audit_id):
        with self._lock:
            r = next((r for r in self._reports if r["audit_id"] == audit_id), None)
            if r is not None:
                r["notified"] = True

    # usage
    def add_usage(self, audit_id, tokens):
        with self._lock:
            self._usage.append({"audit_id": audit_id, "tokens": tokens, "created_at": self.clock()})

    def get_usage(self, audit_id):
        with self._lock:
            rows = [u for u in self._usage if u["audit_id"] == audit_id]
            return Usage(calls=len(rows), tokens=sum(u["tokens"] for u in rows))

    def tokens_today(self):
        start, end = _today_bounds(self.clock())
        with self._lock:
            return sum(u["tokens"] for u in self._usage if start <= u["created_at"] < end)

    # admin and retention
    def list_audits(self, limit=200):
        with self._lock:
            with_report = {r["audit_id"] for r in self._reports}
            items = sorted(
                self._audits.items(), key=lambda kv: (kv[1]["created_at"], kv[0]), reverse=True
            )
            return [
                AuditSummary(
                    audit_id=i, email=a["email"], partner=a["partner"], status=a["status"],
                    created_at=a["created_at"], has_report=i in with_report,
                    main_finding=a["map"]["main_finding"] if a["map"] else None,
                )
                for i, a in items[:limit]
            ]

    def delete_stale(self, older_than, *, reported_older_than=None):
        with self._lock:
            with_report = {r["audit_id"] for r in self._reports}
            stale = [
                i for i, a in self._audits.items()
                if (a["created_at"] < older_than and i not in with_report)
                or (reported_older_than is not None and i in with_report
                    and a["created_at"] < reported_older_than)
            ]
            for i in stale:
                del self._audits[i]
            self._reports = [r for r in self._reports if r["audit_id"] in self._audits]
            code_cutoff = self.clock() - CODE_RETENTION
            self._codes = [c for c in self._codes if c["created_at"] >= code_cutoff]
            with_audit = {a["email"] for a in self._audits.values()}
            self._contacts = {
                e: c for e, c in self._contacts.items()
                if e in with_audit or c["created_at"] >= older_than
            }
            return len(stale)


class PgStore:
    def __init__(self, database_url: str, clock: Clock = _utc_now):
        self.clock = clock
        self.pool = ConnectionPool(
            database_url, min_size=1, max_size=5, open=True,
            check=ConnectionPool.check_connection,
        )

    def close(self) -> None:
        self.pool.close()

    def apply_schema(self) -> list[str]:
        """Apply the migrations in audit/migrations/ not applied yet, in name order, in one
        transaction: all or nothing. Returns the names applied. Safe with several instances
        starting together (advisory lock)."""
        files = sorted((Path(__file__).parent / "migrations").glob("[0-9][0-9][0-9][0-9]_*.sql"))
        applied: list[str] = []
        with self.pool.connection() as conn, conn.transaction():
            conn.execute("SELECT pg_advisory_xact_lock(hashtext('audit_migrations'))")
            conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations ("
                " name TEXT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT now())"
            )
            done = {r[0] for r in conn.execute("SELECT name FROM schema_migrations").fetchall()}
            for f in files:
                if f.name not in done:
                    conn.execute(f.read_text())
                    conn.execute("INSERT INTO schema_migrations (name) VALUES (%s)", (f.name,))
                    applied.append(f.name)
        return applied

    def _one(self, sql: str, params=()):
        with self.pool.connection() as conn:
            return conn.execute(sql, params).fetchone()

    def _all(self, sql: str, params=()):
        with self.pool.connection() as conn:
            return conn.execute(sql, params).fetchall()

    def _exec(self, sql: str, params=()) -> int:
        with self.pool.connection() as conn:
            return conn.execute(sql, params).rowcount

    # access
    def save_code(self, email, code_hash, expires_at, ip):
        self._exec(
            "INSERT INTO codes (email, code_hash, expires_at, ip, created_at)"
            " VALUES (%s, %s, %s, %s, %s)",
            (_norm(email), code_hash, expires_at, ip, self.clock()),
        )

    def get_code(self, email):
        row = self._one(
            "SELECT code_hash, expires_at, attempts FROM codes WHERE email = %s"
            " ORDER BY created_at DESC, id DESC LIMIT 1",
            (_norm(email),),
        )
        return CodeRow(*row) if row else None

    def bump_attempts(self, email):
        row = self._one(
            "UPDATE codes SET attempts = attempts + 1 WHERE id = ("
            " SELECT id FROM codes WHERE email = %s ORDER BY created_at DESC, id DESC LIMIT 1)"
            " RETURNING attempts",
            (_norm(email),),
        )
        return row[0] if row else 0

    def delete_code(self, email, code_hash):
        self._exec(
            "DELETE FROM codes WHERE email = %s AND code_hash = %s", (_norm(email), code_hash)
        )

    def exhaust_code(self, email, attempts):
        self._exec(
            "UPDATE codes SET attempts = GREATEST(attempts, %s) WHERE id = ("
            " SELECT id FROM codes WHERE email = %s ORDER BY created_at DESC, id DESC LIMIT 1)",
            (attempts, _norm(email)),
        )

    def codes_sent_today(self, *, email=None, ip=None):
        start, end = _today_bounds(self.clock())
        sql = "SELECT count(*) FROM codes WHERE created_at >= %s AND created_at < %s"
        params: list = [start, end]
        if email is not None:
            sql += " AND email = %s"
            params.append(_norm(email))
        if ip is not None:
            sql += " AND ip = %s"
            params.append(ip)
        return self._one(sql, params)[0]

    def upsert_contact(self, email, partner):
        self._exec(
            "INSERT INTO contacts (email, partner, created_at) VALUES (%s, %s, %s)"
            " ON CONFLICT (email) DO UPDATE SET partner = COALESCE(EXCLUDED.partner, contacts.partner)",
            (_norm(email), partner, self.clock()),
        )

    def contact_exists(self, email):
        return self._one("SELECT 1 FROM contacts WHERE email = %s", (_norm(email),)) is not None

    def contact_partner(self, email):
        row = self._one("SELECT partner FROM contacts WHERE email = %s", (_norm(email),))
        return row[0] if row else None

    def contact_count(self):
        return self._one("SELECT count(*) FROM contacts")[0]

    def audits_used(self, email):
        return self._one(
            "SELECT count(*) FROM audits WHERE email = %s AND status = 'done'", (_norm(email),)
        )[0]

    def audits_started(self, email):
        return self._one("SELECT count(*) FROM audits WHERE email = %s", (_norm(email),))[0]

    def audits_started_today_by_ip(self, ip):
        start, end = _today_bounds(self.clock())
        return self._one(
            "SELECT count(*) FROM audits WHERE ip = %s AND created_at >= %s AND created_at < %s",
            (ip, start, end),
        )[0]

    # audits
    def create_audit(self, state, email, partner, ip=None):
        try:
            self._exec(
                "INSERT INTO audits (id, email, partner, state, created_at, ip)"
                " VALUES (%s, %s, %s, %s, %s, %s)",
                (state.audit_id, _norm(email), partner, Jsonb(state.model_dump(mode="json")),
                 self.clock(), ip),
            )
        except psycopg.errors.UniqueViolation as e:
            raise ValueError(f"duplicate audit id {state.audit_id}") from e

    @staticmethod
    def _audit_row(r) -> AuditRow:
        state, email, partner, m, status, created_at = r
        return AuditRow(
            state=AuditState.model_validate(state), email=email, partner=partner,
            map=ProcessMap.model_validate(m) if m is not None else None,
            status=status, created_at=created_at,
        )

    _AUDIT_COLS = "a.state, a.email, a.partner, a.map, a.status, a.created_at"

    def load_audit(self, audit_id):
        r = self._one(f"SELECT {self._AUDIT_COLS} FROM audits a WHERE a.id = %s", (audit_id,))
        return self._audit_row(r) if r else None

    def save_state(self, state):
        self._exec(
            "UPDATE audits SET state = %s WHERE id = %s",
            (Jsonb(state.model_dump(mode="json")), state.audit_id),
        )

    def claim_map_build(self, audit_id, limit=None):
        now = self.clock()
        stale_before = now - BUILD_STALE_AFTER
        with self.pool.connection() as conn, conn.transaction():
            owner = conn.execute("SELECT email FROM audits WHERE id = %s", (audit_id,)).fetchone()
            if owner is None:
                return False
            if limit is not None:
                # One claim at a time per email, so two parallel builds cannot both pass the count.
                conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (owner[0],))
                used = conn.execute(
                    "SELECT count(*) FROM audits WHERE email = %s AND id <> %s AND (status = 'done'"
                    " OR (status = 'building' AND building_since >= %s))",
                    (owner[0], audit_id, stale_before),
                ).fetchone()[0]
                if used >= limit:
                    return False
            row = conn.execute(
                "UPDATE audits SET status = 'building', building_since = %s WHERE id = %s"
                " AND (status = 'interview' OR (status = 'building'"
                " AND (building_since IS NULL OR building_since < %s)))"
                " RETURNING id",
                (now, audit_id, stale_before),
            ).fetchone()
            return row is not None

    def save_map(self, audit_id, m):
        self._exec(
            "UPDATE audits SET map = %s, status = 'done', building_since = NULL WHERE id = %s",
            (Jsonb(m.model_dump(mode="json")), audit_id),
        )

    def release_map_build(self, audit_id):
        self._exec(
            "UPDATE audits SET status = 'interview', building_since = NULL"
            " WHERE id = %s AND status = 'building'",
            (audit_id,),
        )

    # reports
    def save_report_request(self, audit_id, name, company, token):
        try:
            self._exec(
                "INSERT INTO report_requests (audit_id, name, company, token, created_at)"
                " VALUES (%s, %s, %s, %s, %s)",
                (audit_id, name, company, token, self.clock()),
            )
        except psycopg.errors.UniqueViolation as e:
            raise ValueError("duplicate report token") from e

    def audit_by_report_token(self, token):
        r = self._one(
            f"SELECT {self._AUDIT_COLS} FROM audits a"
            " JOIN report_requests r ON r.audit_id = a.id WHERE r.token = %s",
            (token,),
        )
        return self._audit_row(r) if r else None

    def report_request_by_token(self, token):
        r = self._one(
            "SELECT audit_id, name, company, token, notified FROM report_requests WHERE token = %s", (token,)
        )
        return ReportRequest(*r) if r else None

    def bump_report_sends(self, audit_id):
        row = self._one(
            "UPDATE report_requests SET sends = sends + 1 WHERE id = ("
            " SELECT id FROM report_requests WHERE audit_id = %s ORDER BY created_at, id LIMIT 1)"
            " RETURNING sends",
            (audit_id,),
        )
        return row[0] if row else 0

    def unbump_report_sends(self, audit_id):
        self._exec(
            "UPDATE report_requests SET sends = GREATEST(sends - 1, 0) WHERE id = ("
            " SELECT id FROM report_requests WHERE audit_id = %s ORDER BY created_at, id LIMIT 1)",
            (audit_id,),
        )

    def mark_report_notified(self, audit_id):
        self._exec(
            "UPDATE report_requests SET notified = TRUE WHERE id = ("
            " SELECT id FROM report_requests WHERE audit_id = %s ORDER BY created_at, id LIMIT 1)",
            (audit_id,),
        )

    def report_request_for_audit(self, audit_id):
        r = self._one(
            "SELECT audit_id, name, company, token, notified FROM report_requests WHERE audit_id = %s"
            " ORDER BY created_at, id LIMIT 1",
            (audit_id,),
        )
        return ReportRequest(*r) if r else None

    # usage
    def add_usage(self, audit_id, tokens):
        self._exec(
            "INSERT INTO usage (audit_id, tokens, created_at) VALUES (%s, %s, %s)",
            (audit_id, tokens, self.clock()),
        )

    def get_usage(self, audit_id):
        calls, tokens = self._one(
            "SELECT count(*), COALESCE(sum(tokens), 0) FROM usage WHERE audit_id = %s", (audit_id,)
        )
        return Usage(calls=calls, tokens=int(tokens))

    def tokens_today(self):
        start, end = _today_bounds(self.clock())
        return int(self._one(
            "SELECT COALESCE(sum(tokens), 0) FROM usage WHERE created_at >= %s AND created_at < %s",
            (start, end),
        )[0])

    # admin and retention
    def list_audits(self, limit=200):
        rows = self._all(
            "SELECT a.id, a.email, a.partner, a.status, a.created_at,"
            " EXISTS (SELECT 1 FROM report_requests r WHERE r.audit_id = a.id),"
            " a.map ->> 'main_finding'"
            " FROM audits a ORDER BY a.created_at DESC, a.id DESC LIMIT %s",
            (limit,),
        )
        return [AuditSummary(*r) for r in rows]

    def delete_stale(self, older_than, *, reported_older_than=None):
        with self.pool.connection() as conn:
            n = conn.execute(
                "DELETE FROM audits a WHERE a.created_at < %s"
                " AND NOT EXISTS (SELECT 1 FROM report_requests r WHERE r.audit_id = a.id)",
                (older_than,),
            ).rowcount
            if reported_older_than is not None:
                n += conn.execute(
                    "DELETE FROM audits a WHERE a.created_at < %s"
                    " AND EXISTS (SELECT 1 FROM report_requests r WHERE r.audit_id = a.id)",
                    (reported_older_than,),
                ).rowcount
            conn.execute(
                "DELETE FROM report_requests r"
                " WHERE NOT EXISTS (SELECT 1 FROM audits a WHERE a.id = r.audit_id)"
            )
            conn.execute("DELETE FROM codes WHERE created_at < %s", (self.clock() - CODE_RETENTION,))
            conn.execute(
                "DELETE FROM contacts c WHERE c.created_at < %s"
                " AND NOT EXISTS (SELECT 1 FROM audits a WHERE a.email = c.email)",
                (older_than,),
            )
        return n

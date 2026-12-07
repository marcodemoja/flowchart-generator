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

from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from audit.interview import AuditState
from audit.llm import Usage
from audit.schemas import ProcessMap

Clock = Callable[[], datetime]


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
    def codes_sent_today(self, *, email: str | None = None, ip: str | None = None) -> int: ...
    def upsert_contact(self, email: str, partner: str | None) -> None: ...
    def audits_used(self, email: str) -> int: ...
    def audits_started(self, email: str) -> int: ...
    def create_audit(self, state: AuditState, email: str, partner: str | None) -> None: ...
    def load_audit(self, audit_id: str) -> AuditRow | None: ...
    def save_state(self, state: AuditState) -> None: ...
    def claim_map_build(self, audit_id: str) -> bool: ...
    def save_map(self, audit_id: str, m: ProcessMap) -> None: ...
    def release_map_build(self, audit_id: str) -> None: ...
    def save_report_request(self, audit_id: str, name: str, company: str, token: str) -> None: ...
    def audit_by_report_token(self, token: str) -> AuditRow | None: ...
    def add_usage(self, audit_id: str, tokens: int) -> None: ...
    def get_usage(self, audit_id: str) -> Usage: ...
    def tokens_today(self) -> int: ...
    def list_audits(self, limit: int = 200) -> list[AuditSummary]: ...
    def delete_stale(self, older_than: datetime) -> int: ...


class MemoryStore:
    def __init__(self, clock: Clock = _utc_now):
        self.clock = clock
        self._lock = threading.Lock()
        self._codes: list[dict] = []
        self._contacts: dict[str, str | None] = {}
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
            self._contacts[_norm(email)] = partner

    def audits_used(self, email):
        e = _norm(email)
        with self._lock:
            return sum(1 for a in self._audits.values() if a["email"] == e and a["status"] == "done")

    def audits_started(self, email):
        e = _norm(email)
        with self._lock:
            return sum(1 for a in self._audits.values() if a["email"] == e)

    # audits
    def create_audit(self, state, email, partner):
        with self._lock:
            self._audits[state.audit_id] = {
                "email": _norm(email), "partner": partner,
                "state": state.model_dump(mode="json"), "map": None,
                "status": "interview", "created_at": self.clock(),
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

    def claim_map_build(self, audit_id):
        with self._lock:
            a = self._audits.get(audit_id)
            if a and a["status"] == "interview":
                a["status"] = "building"
                return True
            return False

    def save_map(self, audit_id, m):
        with self._lock:
            a = self._audits.get(audit_id)
            if a:
                a["map"] = m.model_dump(mode="json")
                a["status"] = "done"

    def release_map_build(self, audit_id):
        with self._lock:
            a = self._audits.get(audit_id)
            if a and a["status"] == "building":
                a["status"] = "interview"

    # reports
    def save_report_request(self, audit_id, name, company, token):
        with self._lock:
            if any(r["token"] == token for r in self._reports):
                raise ValueError("duplicate report token")
            self._reports.append(
                {"audit_id": audit_id, "name": name, "company": company, "token": token}
            )

    def audit_by_report_token(self, token):
        with self._lock:
            for r in self._reports:
                if r["token"] == token:
                    a = self._audits.get(r["audit_id"])
                    return self._row(a) if a else None
            return None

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
            items = sorted(self._audits.items(), key=lambda kv: kv[1]["created_at"], reverse=True)
            return [
                AuditSummary(
                    audit_id=i, email=a["email"], partner=a["partner"], status=a["status"],
                    created_at=a["created_at"], has_report=i in with_report,
                    main_finding=a["map"]["main_finding"] if a["map"] else None,
                )
                for i, a in items[:limit]
            ]

    def delete_stale(self, older_than):
        with self._lock:
            with_report = {r["audit_id"] for r in self._reports}
            stale = [
                i for i, a in self._audits.items()
                if a["created_at"] < older_than and i not in with_report
            ]
            for i in stale:
                del self._audits[i]
            return len(stale)


class PgStore:
    def __init__(self, database_url: str, clock: Clock = _utc_now):
        self.clock = clock
        self.pool = ConnectionPool(database_url, min_size=1, max_size=5, open=True)

    def close(self) -> None:
        self.pool.close()

    def apply_schema(self) -> None:
        sql = (Path(__file__).parent / "schema.sql").read_text()
        with self.pool.connection() as conn:
            conn.execute(sql)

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
            " ON CONFLICT (email) DO UPDATE SET partner = EXCLUDED.partner",
            (_norm(email), partner, self.clock()),
        )

    def audits_used(self, email):
        return self._one(
            "SELECT count(*) FROM audits WHERE email = %s AND status = 'done'", (_norm(email),)
        )[0]

    def audits_started(self, email):
        return self._one("SELECT count(*) FROM audits WHERE email = %s", (_norm(email),))[0]

    # audits
    def create_audit(self, state, email, partner):
        self._exec(
            "INSERT INTO audits (id, email, partner, state, created_at) VALUES (%s, %s, %s, %s, %s)",
            (state.audit_id, _norm(email), partner, Jsonb(state.model_dump(mode="json")), self.clock()),
        )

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

    def claim_map_build(self, audit_id):
        row = self._one(
            "UPDATE audits SET status = 'building' WHERE id = %s AND status = 'interview'"
            " RETURNING id",
            (audit_id,),
        )
        return row is not None

    def save_map(self, audit_id, m):
        self._exec(
            "UPDATE audits SET map = %s, status = 'done' WHERE id = %s",
            (Jsonb(m.model_dump(mode="json")), audit_id),
        )

    def release_map_build(self, audit_id):
        self._exec(
            "UPDATE audits SET status = 'interview' WHERE id = %s AND status = 'building'",
            (audit_id,),
        )

    # reports
    def save_report_request(self, audit_id, name, company, token):
        self._exec(
            "INSERT INTO report_requests (audit_id, name, company, token, created_at)"
            " VALUES (%s, %s, %s, %s, %s)",
            (audit_id, name, company, token, self.clock()),
        )

    def audit_by_report_token(self, token):
        r = self._one(
            f"SELECT {self._AUDIT_COLS} FROM audits a"
            " JOIN report_requests r ON r.audit_id = a.id WHERE r.token = %s",
            (token,),
        )
        return self._audit_row(r) if r else None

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
            " FROM audits a ORDER BY a.created_at DESC LIMIT %s",
            (limit,),
        )
        return [AuditSummary(*r) for r in rows]

    def delete_stale(self, older_than):
        return self._exec(
            "DELETE FROM audits a WHERE a.created_at < %s"
            " AND NOT EXISTS (SELECT 1 FROM report_requests r WHERE r.audit_id = a.id)",
            (older_than,),
        )

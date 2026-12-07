import os
from datetime import datetime, timedelta, timezone

import pytest

from audit.interview import AuditState
from audit.schemas import Build, ProcessMap
from audit.store import MemoryStore, PgStore

PG_URL = os.environ.get("TEST_DATABASE_URL")
NOW = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)


class Clock:
    def __init__(self, now=NOW):
        self.now = now

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture(params=["memory", "pg"])
def store(request, clock):
    if request.param == "memory":
        yield MemoryStore(clock=clock)
        return
    if not PG_URL:
        pytest.skip("TEST_DATABASE_URL not set")
    s = PgStore(PG_URL, clock=clock)
    s.apply_schema()
    s.apply_schema()  # idempotent
    with s.pool.connection() as conn:
        conn.execute("TRUNCATE contacts, codes, audits, report_requests, usage")
    yield s
    s.close()


def make_state(audit_id="a1") -> AuditState:
    return AuditState(
        audit_id=audit_id, lang="it", process_text="Fatturazione mensile",
        sector="studio", size="small",
    )


def make_map(audit_id="a1", finding="Troppo lavoro a mano") -> ProcessMap:
    return ProcessMap(
        audit_id=audit_id, lang="it", main_finding=finding, steps=[], numbers=None,
        build=Build(points=0, size="small", buy_step_ids=[], build_step_ids=[]),
        missing=[], partner=None,
    )


def later(clock, **kw):
    clock.now = clock.now + timedelta(**kw)


def test_audit_round_trip(store):
    state = make_state()
    state.asked = 3
    state.transcript.append(("Q?", "A"))
    store.create_audit(state, "Ana@Example.com", "partner-x")
    row = store.load_audit("a1")
    assert row.state == state
    assert row.email == "ana@example.com"
    assert row.partner == "partner-x"
    assert row.map is None
    assert row.status == "interview"
    assert row.created_at == NOW
    assert store.load_audit("missing") is None


def test_save_state_keeps_status(store):
    store.create_audit(make_state(), "a@b.it", None)
    assert store.claim_map_build("a1")
    state = make_state()
    state.asked = 5
    store.save_state(state)
    row = store.load_audit("a1")
    assert row.state.asked == 5
    assert row.status == "building"


def test_claim_once_release_and_save_map(store):
    store.create_audit(make_state(), "a@b.it", None)
    assert store.claim_map_build("a1") is True
    assert store.claim_map_build("a1") is False
    store.release_map_build("a1")
    assert store.load_audit("a1").status == "interview"
    assert store.claim_map_build("a1") is True
    store.save_map("a1", make_map())
    row = store.load_audit("a1")
    assert row.status == "done"
    assert row.map == make_map()
    assert store.claim_map_build("a1") is False
    store.release_map_build("a1")  # no effect unless building
    assert store.load_audit("a1").status == "done"
    assert store.claim_map_build("missing") is False


def test_audits_used_counts_done_only_and_started_counts_all(store):
    store.create_audit(make_state("a1"), "A@b.it", None)
    store.create_audit(make_state("a2"), " a@b.it ", None)
    store.create_audit(make_state("a3"), "other@b.it", None)
    store.claim_map_build("a1")
    store.save_map("a1", make_map("a1"))
    store.claim_map_build("a2")
    assert store.audits_used("a@b.it") == 1
    assert store.audits_started("A@B.IT") == 2
    assert store.audits_used("other@b.it") == 0
    assert store.audits_started("nobody@b.it") == 0


def test_codes_latest_and_attempts(store):
    assert store.get_code("a@b.it") is None
    assert store.bump_attempts("a@b.it") == 0
    exp = NOW + timedelta(minutes=10)
    store.save_code(" A@b.it", "h1", exp, "1.1.1.1")
    assert store.bump_attempts("a@b.it") == 1
    assert store.bump_attempts("A@b.it") == 2
    later(store.clock, seconds=5)
    store.save_code("a@b.it", "h2", exp, "1.1.1.1")
    row = store.get_code("a@B.it")
    assert (row.code_hash, row.attempts, row.expires_at) == ("h2", 0, exp)
    assert store.bump_attempts("a@b.it") == 1


def test_codes_sent_today_by_email_and_ip(store, clock):
    exp = NOW + timedelta(minutes=10)
    store.save_code("a@b.it", "h", exp, "1.1.1.1")
    store.save_code("A@b.it", "h", exp, "2.2.2.2")
    store.save_code("c@b.it", "h", exp, "1.1.1.1")
    assert store.codes_sent_today(email="a@b.it") == 2
    assert store.codes_sent_today(ip="1.1.1.1") == 2
    assert store.codes_sent_today(email="a@b.it", ip="1.1.1.1") == 1
    assert store.codes_sent_today() == 3
    later(clock, days=1)
    assert store.codes_sent_today(email="a@b.it") == 0
    assert store.codes_sent_today(ip="1.1.1.1") == 0


def test_upsert_contact_is_idempotent(store):
    store.upsert_contact("A@b.it", None)
    store.upsert_contact(" a@b.it", "p")
    store.upsert_contact("a@b.it", "p")


def test_report_request_and_token_lookup(store):
    store.create_audit(make_state(), "a@b.it", None)
    store.save_report_request("a1", "Ana", "Acme", "tok")
    assert store.audit_by_report_token("tok").state.audit_id == "a1"
    assert store.audit_by_report_token("nope") is None
    with pytest.raises(Exception):
        store.save_report_request("a1", "Ana", "Acme", "tok")
    assert store.audit_by_report_token("tok") is not None  # still usable after the error


def test_delete_stale_keeps_audits_with_report(store, clock):
    store.create_audit(make_state("old"), "a@b.it", None)
    store.create_audit(make_state("old-report"), "a@b.it", None)
    store.save_report_request("old-report", "Ana", "Acme", "tok")
    later(clock, days=40)
    store.create_audit(make_state("new"), "a@b.it", None)
    assert store.delete_stale(clock.now - timedelta(days=30)) == 1
    assert store.load_audit("old") is None
    assert store.load_audit("old-report") is not None
    assert store.load_audit("new") is not None


def test_usage_and_tokens_today(store, clock):
    store.add_usage("a1", 100)
    store.add_usage("a1", 50)
    store.add_usage("a2", 10)
    assert store.get_usage("a1").calls == 2
    assert store.get_usage("a1").tokens == 150
    assert store.get_usage("none").model_dump() == {"calls": 0, "tokens": 0}
    assert store.tokens_today() == 160
    later(clock, days=1)
    store.add_usage("a1", 7)
    assert store.tokens_today() == 7
    assert store.get_usage("a1").tokens == 157


def test_tokens_today_uses_utc_midnight(store, clock):
    clock.now = datetime(2026, 12, 7, 23, 59, tzinfo=timezone.utc)
    store.add_usage("a1", 5)
    clock.now = datetime(2026, 12, 8, 0, 1, tzinfo=timezone.utc)
    assert store.tokens_today() == 0


def test_list_audits(store, clock):
    store.create_audit(make_state("a1"), "a@b.it", "p")
    later(clock, minutes=1)
    store.create_audit(make_state("a2"), "c@b.it", None)
    store.claim_map_build("a1")
    store.save_map("a1", make_map("a1", "Finding uno"))
    store.save_report_request("a1", "Ana", "Acme", "tok")
    rows = store.list_audits()
    assert [r.audit_id for r in rows] == ["a2", "a1"]
    a2, a1 = rows
    assert (a1.email, a1.partner, a1.status, a1.has_report, a1.main_finding) == (
        "a@b.it", "p", "done", True, "Finding uno")
    assert (a2.status, a2.has_report, a2.main_finding) == ("interview", False, None)
    assert len(store.list_audits(limit=1)) == 1


def test_store_satisfies_budget_meter(store, settings):
    from audit.llm import BudgetMeter

    meter = BudgetMeter(store, settings)
    meter.check("a1")
    meter.record("a1", 10)
    assert store.get_usage("a1").calls == 1

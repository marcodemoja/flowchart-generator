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
    try:
        s.apply_schema()
        s.apply_schema()  # idempotent
        with s.pool.connection() as conn:
            conn.execute("TRUNCATE contacts, codes, audits, report_requests, usage")
        yield s
    finally:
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


def test_create_audit_duplicate_id_raises_value_error(store):
    store.create_audit(make_state(), "a@b.it", None)
    with pytest.raises(ValueError):
        store.create_audit(make_state(), "a@b.it", None)
    assert store.audits_started("a@b.it") == 1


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


def test_exhaust_code_raises_attempts_never_lowers(store, clock):
    exp = clock.now + timedelta(minutes=15)
    store.exhaust_code("a@b.it", 5)  # no code: no error
    store.save_code("a@b.it", "h1", exp, "1.1.1.1")
    store.exhaust_code("A@b.it", 5)
    assert store.get_code("a@b.it").attempts == 5
    store.exhaust_code("a@b.it", 2)
    assert store.get_code("a@b.it").attempts == 5
    assert store.codes_sent_today(email="a@b.it") == 1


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


def test_upsert_contact_keeps_one_row_and_latest_non_null_partner(store):
    assert not store.contact_exists("a@b.it")
    store.upsert_contact("A@b.it", None)
    assert store.contact_exists("a@b.it")
    assert store.contact_partner("a@b.it") is None
    store.upsert_contact(" a@b.it", "p1")
    assert store.contact_partner("a@b.it") == "p1"
    store.upsert_contact("a@b.it", None)  # None keeps the existing partner
    assert store.contact_partner("a@b.it") == "p1"
    store.upsert_contact("a@b.it", "p2")  # a new value overwrites
    assert store.contact_partner("a@b.it") == "p2"
    assert store.contact_count() == 1


def test_report_request_and_token_lookup(store):
    store.create_audit(make_state(), "a@b.it", None)
    store.save_report_request("a1", "Ana", "Acme", "tok")
    assert store.audit_by_report_token("tok").state.audit_id == "a1"
    assert store.audit_by_report_token("nope") is None
    with pytest.raises(ValueError):
        store.save_report_request("a1", "Ana", "Acme", "tok")
    assert store.audit_by_report_token("tok") is not None  # still usable after the error


def test_report_notified_flag_and_unbump(store):
    store.create_audit(make_state(), "a@b.it", None)
    assert store.bump_report_sends("a1") == 0  # no request yet
    store.unbump_report_sends("a1")  # harmless without a request
    store.save_report_request("a1", "Ana", "Acme", "tok")
    assert store.report_request_for_audit("a1").notified is False
    assert store.bump_report_sends("a1") == 1
    assert store.bump_report_sends("a1") == 2
    store.unbump_report_sends("a1")
    assert store.bump_report_sends("a1") == 2
    store.mark_report_notified("a1")
    assert store.report_request_for_audit("a1").notified is True
    assert store.report_request_by_token("tok").notified is True


def test_report_request_lookup_by_token_and_audit(store, clock):
    store.create_audit(make_state(), "a@b.it", None)
    assert store.report_request_for_audit("a1") is None
    assert store.report_request_by_token("tok") is None
    store.save_report_request("a1", "Ana", "Acme", "tok")
    later(clock, minutes=1)
    store.save_report_request("a1", "Bea", "Beta", "tok2")
    r = store.report_request_by_token("tok")
    assert (r.audit_id, r.name, r.company, r.token) == ("a1", "Ana", "Acme", "tok")
    assert store.report_request_for_audit("a1").token == "tok"  # the first one is reused
    assert store.report_request_for_audit("other") is None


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


def test_delete_stale_removes_old_codes_and_orphan_contacts(store, clock):
    exp = NOW + timedelta(minutes=10)
    store.save_code("old@b.it", "h", exp, "1.1.1.1")
    store.upsert_contact("old@b.it", None)  # no audit: goes
    store.upsert_contact("kept@b.it", None)  # audit with a report survives: stays
    store.create_audit(make_state("kept"), "kept@b.it", None)
    store.save_report_request("kept", "Ana", "Acme", "tok")
    store.upsert_contact("gone@b.it", None)  # its only audit is deleted: goes
    store.create_audit(make_state("gone"), "gone@b.it", None)
    later(clock, days=40)
    store.save_code("new@b.it", "h", clock.now + timedelta(minutes=10), "1.1.1.1")
    store.upsert_contact("new@b.it", None)  # fresh contact without audit yet: stays
    assert store.delete_stale(clock.now - timedelta(days=30)) == 1  # audits only
    assert store.get_code("old@b.it") is None
    assert store.get_code("new@b.it") is not None
    assert not store.contact_exists("old@b.it")
    assert not store.contact_exists("gone@b.it")
    assert store.contact_exists("kept@b.it")
    assert store.contact_exists("new@b.it")


def test_codes_kept_until_two_days_old(store, clock):
    store.save_code("a@b.it", "h", NOW + timedelta(minutes=10), "1.1.1.1")
    later(clock, days=1, hours=23)
    store.delete_stale(clock.now - timedelta(days=30))
    assert store.get_code("a@b.it") is not None
    later(clock, hours=2)
    store.delete_stale(clock.now - timedelta(days=30))
    assert store.get_code("a@b.it") is None


def test_stale_building_claim_can_be_taken_over(store, clock):
    store.create_audit(make_state(), "a@b.it", None)
    assert store.claim_map_build("a1") is True
    later(clock, minutes=19)
    assert store.claim_map_build("a1") is False  # still fresh
    later(clock, minutes=2)  # 21 minutes since the claim
    assert store.claim_map_build("a1") is True  # takeover
    later(clock, minutes=19)
    assert store.claim_map_build("a1") is False  # takeover restarted the timer
    store.save_map("a1", make_map())
    later(clock, minutes=30)
    assert store.claim_map_build("a1") is False  # done is never re-claimed


def test_release_clears_building_timer(store, clock):
    store.create_audit(make_state(), "a@b.it", None)
    store.claim_map_build("a1")
    store.release_map_build("a1")
    assert store.claim_map_build("a1") is True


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


def test_list_audits_same_timestamp_is_deterministic(store):
    for i in ("a1", "a3", "a2"):
        store.create_audit(make_state(i), "a@b.it", None)
    assert [r.audit_id for r in store.list_audits()] == ["a3", "a2", "a1"]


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


def test_delete_code_removes_only_that_code(store, clock):
    exp = clock.now + timedelta(minutes=15)
    store.delete_code("a@b.it", "h1")  # nothing there: no error
    store.save_code("a@b.it", "h1", exp, "1.1.1.1")
    store.save_code("a@b.it", "h2", exp, "1.1.1.1")
    store.delete_code("A@b.it", "h2")
    assert store.get_code("a@b.it").code_hash == "h1"
    assert store.codes_sent_today(email="a@b.it") == 1


def test_audits_started_today_by_ip(store, clock):
    clock.now = NOW - timedelta(days=1)
    store.create_audit(make_state("y1"), "a@b.it", None, ip="1.1.1.1")  # yesterday
    clock.now = NOW
    store.create_audit(make_state("a1"), "a@b.it", None, ip="1.1.1.1")
    store.create_audit(make_state("a2"), "c@b.it", None, ip="1.1.1.1")
    store.create_audit(make_state("a3"), "c@b.it", None, ip="2.2.2.2")
    store.create_audit(make_state("a4"), "c@b.it", None)  # no address recorded
    assert store.audits_started_today_by_ip("1.1.1.1") == 2
    assert store.audits_started_today_by_ip("2.2.2.2") == 1
    assert store.audits_started_today_by_ip("9.9.9.9") == 0
    later(clock, days=1)
    assert store.audits_started_today_by_ip("1.1.1.1") == 0


def test_report_sends_counted_on_first_request_row(store):
    store.create_audit(make_state(), "a@b.it", None)
    assert store.bump_report_sends("a1") == 0  # no request yet: nothing counted
    store.save_report_request("a1", "Ana", "Acme", "tok")
    assert store.bump_report_sends("a1") == 1
    assert store.bump_report_sends("a1") == 2
    assert store.bump_report_sends("other") == 0


def test_delete_stale_removes_reported_audits_after_a_year(store, clock):
    store.create_audit(make_state("old-report"), "old@b.it", None)
    store.save_report_request("old-report", "Ana", "Acme", "tok-old")
    store.upsert_contact("old@b.it", None)
    later(clock, days=200)
    store.create_audit(make_state("mid-report"), "mid@b.it", None)
    store.save_report_request("mid-report", "Bea", "Beta", "tok-mid")
    later(clock, days=170)  # old-report is 370 days old, mid-report 170
    n = store.delete_stale(clock.now - timedelta(days=90), reported_older_than=clock.now - timedelta(days=365))
    assert n == 1
    assert store.load_audit("old-report") is None
    assert store.report_request_by_token("tok-old") is None
    assert store.audit_by_report_token("tok-old") is None
    assert store.load_audit("mid-report") is not None
    assert store.report_request_by_token("tok-mid") is not None
    assert not store.contact_exists("old@b.it")


def test_claim_with_limit_counts_done_and_fresh_builds(store):
    for i in (1, 2, 3):
        store.create_audit(make_state(f"a{i}"), "a@b.it", None)
    store.create_audit(make_state("o1"), "other@b.it", None)
    assert store.claim_map_build("a1", limit=2) is True  # building
    assert store.claim_map_build("a2", limit=2) is True  # building, in parallel
    assert store.claim_map_build("a3", limit=2) is False  # two already used or in progress
    assert store.load_audit("a3").status == "interview"
    assert store.claim_map_build("o1", limit=2) is True  # another email is not affected
    store.release_map_build("a2")  # a failed build frees its place
    assert store.claim_map_build("a3", limit=2) is True
    store.save_map("a1", make_map("a1"))
    store.release_map_build("a3")
    assert store.claim_map_build("a3", limit=1) is False  # a1 is done


def test_migrations_recorded_and_applied_once():
    if not PG_URL:
        pytest.skip("TEST_DATABASE_URL not set")
    s = PgStore(PG_URL)
    try:
        with s.pool.connection() as conn:
            conn.execute("DROP TABLE IF EXISTS schema_migrations")
        assert s.apply_schema() == ["0001_initial.sql"]  # existing tables: IF NOT EXISTS keeps them
        assert s.apply_schema() == []
    finally:
        s.close()

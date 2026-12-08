import random
import re
from datetime import datetime, timedelta, timezone

import pytest

from audit.access import (
    AccessError, audits_left, read_session, request_code, verify_code,
)
from audit.interview import AuditState
from audit.mailer import build_message
from fakes import FakeMailer
from audit.schemas import Build, ProcessMap
from audit.store import MemoryStore

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)


class Clock:
    def __init__(self, now=NOW):
        self.now = now

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def store(clock):
    return MemoryStore(clock=clock)


@pytest.fixture
def mailer():
    return FakeMailer()


def ask(store, mailer, settings, email="mario@x.it", lang="it", ip="1.1.1.1", now=NOW):
    request_code(email, lang, ip, store=store, mailer=mailer, settings=settings, now=now,
                 rng=random.Random(1))


def last_code(mailer) -> str:
    return re.search(r"\b(\d{6})\b", mailer.sent[-1]["text"]).group(1)


def verify(store, settings, code, email="mario@x.it", partner=None, now=NOW):
    return verify_code(email, code, partner, store=store, settings=settings, now=now)


def err(fn, *a, **kw) -> str:
    with pytest.raises(AccessError) as e:
        fn(*a, **kw)
    return e.value.code


def test_code_is_six_digits_and_mailed_in_visitor_language(store, mailer, settings):
    ask(store, mailer, settings, lang="en")
    ask(store, mailer, settings, email="anna@x.it", lang="it")
    en, it = mailer.sent
    assert en["to"] == "mario@x.it" and re.search(r"\b\d{6}\b", en["text"])
    assert "15 minutes" in en["text"] and "Where does AI help?" in en["subject"]
    assert "15 minuti" in it["text"] and "Dove serve l'AI?" in it["subject"]


def test_code_stored_hashed(store, mailer, settings):
    ask(store, mailer, settings)
    code = last_code(mailer)
    row = store.get_code("mario@x.it")
    assert code not in row.code_hash and row.code_hash != code
    assert len(row.code_hash) == 64


@pytest.mark.parametrize("email", ["x@mailinator.com", "x@sub.mailinator.com", "X@MAILINATOR.COM",
                                   "x@yopmail.fr", "x@guerrillamailblock.com", "x@temp-mail.io"])
def test_disposable_domain_refused(store, mailer, settings, email):
    assert err(ask, store, mailer, settings, email=email) == "disposable"
    assert mailer.sent == []


@pytest.mark.parametrize(
    "email",
    ["a@b", "no-at-sign", "a" * 300 + "@x.it", "@x.it", "a@@x.it", "a@x..it", "a@-.it", "a b@x.it",
     "a@x_y.it", "a@x\n.it", "a,b@x.it", "a<b@x.it"],
)
def test_invalid_email_refused(store, mailer, settings, email):
    assert err(ask, store, mailer, settings, email=email) == "invalid_email"


def test_fourth_code_same_day_refused(store, mailer, settings):
    for _ in range(3):
        ask(store, mailer, settings)
    assert err(ask, store, mailer, settings) == "too_many_codes"
    assert len(mailer.sent) == 3


def test_eleventh_code_from_same_ip_refused(store, mailer, settings):
    for i in range(10):
        ask(store, mailer, settings, email=f"u{i}@x.it")
    assert err(ask, store, mailer, settings, email="u10@x.it") == "too_many_codes"
    ask(store, mailer, settings, email="u10@x.it", ip="2.2.2.2")


def test_never_seen_address_is_accepted(store, mailer, settings):
    ask(store, mailer, settings, email="new.person@example.org")
    assert len(mailer.sent) == 1


def test_wrong_code_counts_attempt_and_sixth_is_locked(store, mailer, settings):
    ask(store, mailer, settings)
    good = last_code(mailer)
    bad = "000000" if good != "000000" else "111111"
    for _ in range(4):
        assert err(verify, store, settings, bad) == "wrong_code"
    assert err(verify, store, settings, bad) == "too_many_attempts"  # 5th wrong reports locked
    assert err(verify, store, settings, good) == "too_many_attempts"  # even the right one now


def test_no_code_is_wrong_code(store, settings):
    assert err(verify, store, settings, "123456") == "wrong_code"


def test_expired_code_refused(store, mailer, settings):
    ask(store, mailer, settings)
    code = last_code(mailer)
    assert err(verify, store, settings, code, now=NOW + timedelta(minutes=16)) == "expired"
    verify(store, settings, code, now=NOW + timedelta(minutes=14))


def test_code_works_once(store, mailer, settings):
    ask(store, mailer, settings)
    code = last_code(mailer)
    verify(store, settings, code)
    assert err(verify, store, settings, code) == "too_many_attempts"


def test_verify_returns_session_readable_for_seven_days(store, mailer, settings):
    ask(store, mailer, settings)
    token = verify(store, settings, last_code(mailer))
    s = read_session(token, settings=settings, now=NOW + timedelta(days=6, hours=23))
    assert (s.email, s.partner) == ("mario@x.it", None)
    assert err(read_session, token, settings=settings, now=NOW + timedelta(days=7, minutes=1)) == "session"
    assert store.contact_exists("mario@x.it")


def test_session_tampered_refused(store, mailer, settings):
    ask(store, mailer, settings)
    token = verify(store, settings, last_code(mailer))
    flipped = token[:-2] + ("AA" if not token.endswith("AA") else "BB")
    assert err(read_session, flipped, settings=settings, now=NOW) == "session"
    assert err(read_session, "garbage", settings=settings, now=NOW) == "session"
    other = settings.model_copy(update={"session_secret": "other"})
    assert err(read_session, token, settings=other, now=NOW) == "session"


def test_unknown_partner_code_is_ignored_not_an_error(store, mailer, settings):
    ask(store, mailer, settings)
    token = verify(store, settings, last_code(mailer), partner="nope")
    assert read_session(token, settings=settings, now=NOW).partner is None
    assert store.contact_partner("mario@x.it") is None


def test_partner_raises_quota(store, mailer, settings):
    settings = settings.model_copy(update={"partners": {"2m": {"name": "2M Edizioni", "audits": 5}}})
    ask(store, mailer, settings)
    token = verify(store, settings, last_code(mailer), partner="2m")
    s = read_session(token, settings=settings, now=NOW)
    assert s.partner == "2m" and store.contact_partner("mario@x.it") == "2m"
    assert audits_left(s.email, s.partner, store=store, settings=settings) == 5
    assert audits_left(s.email, None, store=store, settings=settings) == 2


def test_audits_left_zero_after_two_done_audits(store, settings):
    for i in range(2):
        state = AuditState(audit_id=f"a{i}", lang="it", process_text="x", sector="s", size="small")
        store.create_audit(state, "mario@x.it", None)
        store.save_map(f"a{i}", ProcessMap(
            audit_id=f"a{i}", lang="it", main_finding="f", steps=[], numbers=None,
            build=Build(points=0, size="small", buy_step_ids=[], build_step_ids=[]),
            missing=[], partner=None,
        ))
    assert audits_left("mario@x.it", None, store=store, settings=settings) == 0
    assert audits_left("Mario@X.it", "unknown", store=store, settings=settings) == 0


def test_email_case_insensitive(store, mailer, settings):
    ask(store, mailer, settings, email="Mario@X.it")
    token = verify(store, settings, last_code(mailer), email="mario@x.it")
    verify_other = read_session(token, settings=settings, now=NOW)
    assert verify_other.email == "mario@x.it"
    ask(store, mailer, settings, email="mario@x.it")
    token2 = verify(store, settings, last_code(mailer), email=" MARIO@x.it ")
    assert store.contact_count() == 1 and token2


def test_build_message_with_attachment():
    msg = build_message(
        sender="a@x.it", to="b@y.it", subject="S", text="plain",
        attachments=[("r.pdf", b"%PDF", "application/pdf")],
    )
    assert msg["To"] == "b@y.it" and msg["From"] == "a@x.it" and msg["Subject"] == "S"
    parts = list(msg.walk())
    types = [p.get_content_type() for p in parts]
    assert "text/plain" in types and "application/pdf" in types
    pdf = next(p for p in parts if p.get_content_type() == "application/pdf")
    assert pdf.get_filename() == "r.pdf" and pdf.get_payload(decode=True) == b"%PDF"


def test_build_message_plain_only():
    msg = build_message(sender="a@x.it", to="b@y.it", subject="S", text="plain")
    assert not msg.is_multipart()


def test_failed_send_frees_the_daily_code(store, settings):
    class Boom:
        def send(self, **kw):
            raise RuntimeError("smtp down")

    for _ in range(4):
        with pytest.raises(RuntimeError):
            request_code("mario@x.it", "it", "1.1.1.1", store=store, mailer=Boom(),
                         settings=settings, now=NOW)
    assert store.codes_sent_today(email="mario@x.it") == 0
    assert store.get_code("mario@x.it") is None


def test_at_most_five_comparisons_per_code(store, mailer, settings, monkeypatch):
    import audit.access as access

    ask(store, mailer, settings)
    good = last_code(mailer)
    calls = []
    real = access.hmac.compare_digest
    monkeypatch.setattr(access.hmac, "compare_digest", lambda a, b: calls.append(1) or real(a, b))
    for _ in range(10):
        err(verify, store, settings, "000000" if good != "000000" else "111111")
    assert len(calls) == 5
    assert err(verify, store, settings, good) == "too_many_attempts"
    assert len(calls) == 5


def test_smtp_ssl_on_465_and_starttls_on_587(settings, monkeypatch):
    import smtplib
    import ssl

    from audit.mailer import SmtpMailer

    made = []

    class FakeSmtp:
        def __init__(self, kind, context=None):
            self.kind, self.calls, self.context = kind, [], context
            made.append(self)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self, context=None):
            self.calls.append("starttls")
            self.context = context

        def login(self, u, p):
            self.calls.append(("login", u, p))

        def send_message(self, msg):
            self.calls.append("send")

    monkeypatch.setattr(smtplib, "SMTP_SSL", lambda *a, **k: FakeSmtp("ssl", k.get("context")))
    monkeypatch.setattr(smtplib, "SMTP", lambda *a, **k: FakeSmtp("plain"))
    base = dict(smtp_host="h", smtp_user="u", smtp_password="p", mail_from="f@x.it")
    SmtpMailer(settings.model_copy(update=dict(smtp_port=465, **base))).send(to="a@x.it", subject="s", text="t")
    SmtpMailer(settings.model_copy(update=dict(smtp_port=587, **base))).send(to="a@x.it", subject="s", text="t")
    assert (made[0].kind, made[0].calls) == ("ssl", [("login", "u", "p"), "send"])
    assert (made[1].kind, made[1].calls) == ("plain", ["starttls", ("login", "u", "p"), "send"])
    for server in made:  # the certificate and the host name are verified on both ports
        assert server.context.verify_mode == ssl.CERT_REQUIRED and server.context.check_hostname


def test_gmail_app_password_spaces_are_removed(settings, monkeypatch):
    import smtplib

    logins = []

    class FakeSmtp:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self, context=None):
            pass

        def login(self, u, p):
            logins.append((u, p))

        def send_message(self, msg):
            pass

    from audit.mailer import SmtpMailer

    monkeypatch.setattr(smtplib, "SMTP", FakeSmtp)
    s = settings.model_copy(update=dict(smtp_host="smtp.gmail.com", smtp_port=587, smtp_user="me@gmail.com",
                                        smtp_password="abcd efgh ijkl mnop", mail_from="me@gmail.com"))
    SmtpMailer(s).send(to="a@x.it", subject="s", text="t")
    assert logins == [("me@gmail.com", "abcdefghijklmnop")]


@pytest.mark.parametrize("exc,expected", [
    (__import__("smtplib").SMTPSenderRefused(530, b"5.7.0 Authentication Required", "me@gmail.com"),
     "SMTPSenderRefused 530 5.7.0 Authentication Required"),
    (__import__("smtplib").SMTPSenderRefused(553, b"5.7.1 <x@y.it>: Sender address rejected", "x@y.it"),
     "SMTPSenderRefused 553 5.7.1 <[address]>: Sender address rejected"),
    (__import__("smtplib").SMTPAuthenticationError(535, b"5.7.8 Username and Password not accepted"),
     "SMTPAuthenticationError 535 5.7.8 Username and Password not accepted"),
    (__import__("smtplib").SMTPRecipientsRefused({"a@x.it": (550, b"no such user")}),
     "SMTPRecipientsRefused 550"),
    (OSError("connection refused to a@x.it"), "OSError"),
])
def test_describe_error(exc, expected):
    from audit.mailer import describe_error

    assert describe_error(exc) == expected


def test_disposable_list_is_clean_and_not_tiny():
    from audit.access import _disposable

    domains = _disposable()
    assert len(domains) >= 60
    assert all("." in d and d == d.strip().lower() and not d.startswith("#") for d in domains)


@pytest.mark.parametrize("raw,expected", [
    ("Ana+audit1@Acme.it", "ana@acme.it"),
    ("ana+x+y@acme.it", "ana@acme.it"),
    ("a.n.a+z@gmail.com", "ana@gmail.com"),
    ("a.n.a@acme.it", "a.n.a@acme.it"),  # dots matter outside Gmail
])
def test_aliases_count_as_one_mailbox(raw, expected):
    from audit.access import normalize_email

    assert normalize_email(raw) == expected


def test_plus_only_local_part_is_invalid():
    from audit.access import AccessError, normalize_email

    with pytest.raises(AccessError):
        normalize_email("+tag@acme.it")


def test_daily_cap_on_all_codes(settings, monkeypatch):
    from datetime import datetime, timezone

    from audit import access
    from fakes import FakeMailer
    from audit.store import MemoryStore

    now = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
    store, mailer = MemoryStore(clock=lambda: now), FakeMailer()
    monkeypatch.setattr(access, "CODES_PER_DAY", 3)
    for i in range(3):
        access.request_code(f"u{i}@acme.it", "it", f"10.0.0.{i}", store=store, mailer=mailer,
                            settings=settings, now=now)
    with pytest.raises(access.AccessError, match="too_many_codes"):
        access.request_code("u9@acme.it", "it", "10.0.0.9", store=store, mailer=mailer,
                            settings=settings, now=now)
    assert len(mailer.sent) == 3

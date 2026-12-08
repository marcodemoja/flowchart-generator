"""Email one-time codes, signed sessions and quotas (spec §9)."""

import hmac
import re
import random
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from typing import Literal

from itsdangerous import BadSignature, URLSafeTimedSerializer

from audit.config import Settings
from audit.i18n import signed, t
from audit.mailer import Mailer
from audit.schemas import Lang
from audit.store import Store

CODE_TTL = timedelta(minutes=15)
MAX_ATTEMPTS = 5
CODES_PER_EMAIL_PER_DAY = 3
CODES_PER_IP_PER_DAY = 10
CODES_PER_DAY = 300  # all addresses together: caps the mail the service can be made to send
DOTLESS_DOMAINS = {"gmail.com", "googlemail.com"}  # dots in the local part are ignored there
SESSION_MAX_AGE = timedelta(days=7)
MAX_EMAIL_LENGTH = 254

_LABEL = re.compile(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?")
_EMAIL = re.compile(r"[a-z0-9._%+'-]+@[a-z0-9-]+(\.[a-z0-9-]+)+")


class AccessError(Exception):
    def __init__(
        self,
        code: Literal[
            "invalid_email", "disposable", "too_many_codes", "wrong_code", "expired",
            "too_many_attempts", "quota", "session",
        ],
    ):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Session:
    email: str
    partner: str | None


@lru_cache
def _disposable() -> frozenset[str]:
    path = Path(__file__).parent / "data" / "disposable_domains.txt"
    return frozenset(
        line.strip().lower() for line in path.read_text().splitlines()
        if line.strip() and not line.startswith("#")
    )


def normalize_email(email: str) -> str:
    """Strip, lowercase and validate; raises AccessError("invalid_email"). The "+tag" of an alias is
    dropped (and dots for Gmail), so one mailbox counts as one address for the quotas: codes and
    reports go to the mailbox itself."""
    e = email.strip().lower()
    if len(e) > MAX_EMAIL_LENGTH or not _EMAIL.fullmatch(e):
        raise AccessError("invalid_email")
    local, domain = e.split("@")
    if not all(_LABEL.fullmatch(label) for label in domain.split(".")):
        raise AccessError("invalid_email")
    local = local.split("+", 1)[0]
    if domain in DOTLESS_DOMAINS:
        local = local.replace(".", "")
    if not local:
        raise AccessError("invalid_email")
    return f"{local}@{domain}"


def _is_disposable(email: str) -> bool:
    labels = email.split("@")[1].split(".")
    blocked = _disposable()
    return any(".".join(labels[i:]) in blocked for i in range(len(labels) - 1))


def _hash_code(email: str, code: str, secret: str) -> str:
    return hmac.new(secret.encode(), f"{email}:{code}".encode(), sha256).hexdigest()


def request_code(
    email: str, lang: Lang, ip: str, *, store: Store, mailer: Mailer, settings: Settings,
    now: datetime, rng: random.Random | None = None,
) -> None:
    e = normalize_email(email)
    if _is_disposable(e):
        raise AccessError("disposable")
    if store.codes_sent_today(email=e) >= CODES_PER_EMAIL_PER_DAY:
        raise AccessError("too_many_codes")
    if store.codes_sent_today(ip=ip) >= CODES_PER_IP_PER_DAY:
        raise AccessError("too_many_codes")
    if store.codes_sent_today() >= CODES_PER_DAY:
        raise AccessError("too_many_codes")
    rng = rng or secrets.SystemRandom()
    code = f"{rng.randrange(10**6):06d}"
    code_hash = _hash_code(e, code, settings.session_secret)
    store.save_code(e, code_hash, now + CODE_TTL, ip)
    try:
        mailer.send(
            to=e, subject=t(lang, "code_subject", code=code),
            text=signed(t(lang, "code_body", code=code), settings.brand_name),
        )
    except Exception:
        store.delete_code(e, code_hash)  # a failed send must not use up a daily code
        raise


def _serializer(settings: Settings) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(settings.session_secret, salt="audit-session")


def verify_code(
    email: str, code: str, partner: str | None, *, store: Store, settings: Settings,
    now: datetime,
) -> str:
    e = normalize_email(email)
    row = store.get_code(e)
    if row is None:
        raise AccessError("wrong_code")
    if now >= row.expires_at:
        raise AccessError("expired")
    count = store.bump_attempts(e)  # atomic: at most MAX_ATTEMPTS comparisons per code
    if count > MAX_ATTEMPTS:
        raise AccessError("too_many_attempts")
    given = _hash_code(e, code.strip(), settings.session_secret)
    if not hmac.compare_digest(row.code_hash, given):
        raise AccessError("too_many_attempts" if count == MAX_ATTEMPTS else "wrong_code")
    store.exhaust_code(e, MAX_ATTEMPTS)  # a code works once
    p = partner if partner in settings.partners else None
    store.upsert_contact(e, p)
    return _serializer(settings).dumps({"e": e, "p": p, "iat": now.timestamp()})


def read_session(token: str, *, settings: Settings, now: datetime) -> Session:
    try:
        data = _serializer(settings).loads(token)
        email, partner, iat = data["e"], data["p"], float(data["iat"])
    except (BadSignature, KeyError, TypeError, ValueError):
        raise AccessError("session") from None
    if now.timestamp() - iat > SESSION_MAX_AGE.total_seconds() or iat > now.timestamp() + 60:
        raise AccessError("session")
    return Session(email=email, partner=partner)


def quota_for(partner: str | None, settings: Settings) -> int:
    """Built maps allowed: the partner's "audits", else AUDITS_PER_EMAIL (also for a partner entry
    without "audits")."""
    entry = settings.partners.get(partner) if partner is not None else None
    if isinstance(entry, dict) and isinstance(entry.get("audits"), int):
        return entry["audits"]
    return settings.audits_per_email


def audits_left(email: str, partner: str | None, *, store: Store, settings: Settings) -> int:
    return max(0, quota_for(partner, settings) - store.audits_used(email))

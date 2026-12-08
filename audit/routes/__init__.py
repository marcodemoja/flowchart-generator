"""The routes, one module per area. Each module has `register(app, deps)`."""
from dataclasses import dataclass

from fastapi import Depends, Request

from audit import access
from audit.access import AccessError, Session
from audit.config import Settings
from audit.http import ApiError
from audit.llm import LLM
from audit.mailer import Mailer
from audit.store import AuditRow, Clock, Store


@dataclass
class Deps:
    settings: Settings
    store: Store
    llm: LLM
    map_llm: LLM
    mailer: Mailer
    clock: Clock

    def session_dependency(self):
        settings, clock = self.settings, self.clock

        def session(request: Request) -> Session:
            scheme, _, token = request.headers.get("authorization", "").partition(" ")
            if scheme.lower() != "bearer" or not token.strip():
                raise AccessError("session")
            return access.read_session(token.strip(), settings=settings, now=clock())

        return session

    def own_audit_dependency(self):
        store, session = self.store, self.session_dependency()

        def own_audit(audit_id: str, s: Session = Depends(session)) -> AuditRow:
            row = store.load_audit(audit_id)
            if row is None or row.email != s.email:
                raise ApiError(404, "not_found")
            return row

        return own_audit


def partner_name(code: str | None, settings: Settings) -> str | None:
    if code is None or code not in settings.partners:
        return None
    return settings.partners[code].get("name") or code

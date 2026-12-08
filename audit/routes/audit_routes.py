"""The interview and the map: /audits, /audits/{id}, answers, example, map."""
import uuid

from fastapi import Depends, FastAPI, Request, Response
from pydantic import BaseModel, Field

from audit import access
from audit.access import Session
from audit.config import Settings
from audit.http import AI_ERRORS, ApiError, client_ip, log
from audit.interview import AuditState, absorb_answer, absorb_example, start
from audit.llm import MAP_SUFFIX, BudgetExceeded
from audit.mapper import Insufficient, build_map
from audit.routes import Deps, partner_name
from audit.schemas import Lang
from audit.store import AuditRow

UNBUILT_EXTRA = 1  # interviews a visitor may leave unbuilt on top of the quota
AUDITS_PER_IP_PER_DAY = 6  # POST /audits from one network address per UTC day


class AuditBody(BaseModel):
    process_text: str = Field(min_length=20, max_length=4000)
    sector: str = Field(max_length=120)
    size: str = Field(max_length=60)
    lang: Lang
    example_text: str = Field(default="", max_length=6000)


class AnswerBody(BaseModel):
    answer: str = Field(max_length=2000)


class ExampleBody(BaseModel):
    example_text: str = Field(max_length=6000)


def _question(state: AuditState) -> dict | None:
    return state.pending.model_dump(mode="json") if state.pending else None


def _quota(session: Session, settings: Settings) -> int:
    return access.quota_for(session.partner, settings)


def register(app: FastAPI, d: Deps) -> None:
    settings, store, llm, map_llm = d.settings, d.store, d.llm, d.map_llm
    session, own_audit = d.session_dependency(), d.own_audit_dependency()

    def daily_ceiling() -> None:
        if store.tokens_today() >= settings.daily_token_budget:
            raise ApiError(503, "daily_limit")

    @app.post("/audits")
    def create_audit(body: AuditBody, request: Request, s: Session = Depends(session)):
        daily_ceiling()
        if access.audits_left(s.email, s.partner, store=store, settings=settings) == 0:
            raise ApiError(403, "quota")
        if store.audits_started(s.email) >= _quota(s, settings) + UNBUILT_EXTRA:
            raise ApiError(403, "quota")
        ip = client_ip(request, settings.proxy_hops)
        if store.audits_started_today_by_ip(ip) >= AUDITS_PER_IP_PER_DAY:
            raise ApiError(429, "too_many_audits")
        state = AuditState(
            audit_id=uuid.uuid4().hex, lang=body.lang, process_text=body.process_text,
            sector=body.sector, size=body.size, example_text=body.example_text,
        )
        try:
            question = start(state, llm, max_questions=settings.max_questions)
        except BudgetExceeded as exc:
            raise ApiError(503, "daily_limit") if exc.scope == "day" else ApiError(502, "ai_unavailable")
        except AI_ERRORS:
            log.warning("AI failure while starting an audit")
            raise ApiError(502, "ai_unavailable") from None
        # Created only once the first question exists: a failed start leaves nothing behind.
        store.create_audit(state, s.email, s.partner, ip=ip)
        return {"audit_id": state.audit_id,
                "question": question.model_dump(mode="json") if question else None}

    @app.get("/audits/{audit_id}")
    def get_audit(row: AuditRow = Depends(own_audit)):
        return {"status": row.status, "question": _question(row.state),
                "map": row.map.model_dump(mode="json") if row.map else None}

    def _close_interview(state: AuditState, answer: str) -> dict:
        """End the interview keeping the last answer as material for the map."""
        if state.pending is not None:
            state.transcript = [*state.transcript, (state.pending.text, answer)]
        state.pending = None
        store.save_state(state)
        return {"question": None}

    @app.post("/audits/{audit_id}/answers")
    def answer(audit_id: str, body: AnswerBody, row: AuditRow = Depends(own_audit)):
        state = row.state
        if row.status != "interview" or state.pending is None:
            raise ApiError(409, "no_question")
        try:
            question = absorb_answer(state, body.answer, llm, max_questions=settings.max_questions)
        except BudgetExceeded as exc:
            if exc.scope == "day":
                raise ApiError(503, "daily_limit") from None
            return _close_interview(state, body.answer)  # absorb_answer left state unchanged
        except AI_ERRORS:
            log.warning("AI failure on an answer, audit %s", audit_id)
            raise ApiError(502, "ai_unavailable") from None
        store.save_state(state)
        return {"question": question.model_dump(mode="json") if question else None}

    @app.post("/audits/{audit_id}/example", status_code=204)
    def example(body: ExampleBody, row: AuditRow = Depends(own_audit)):
        if row.status != "interview":
            raise ApiError(409, "map_built")
        state = row.state
        if body.example_text.strip():
            try:  # read facts (such as document types) from it, as from the description
                absorb_example(state, body.example_text, llm)
            except (BudgetExceeded, *AI_ERRORS) as exc:  # the text still reaches the map
                log.warning("no facts read from the example, audit %s: %s", row.state.audit_id,
                            type(exc).__name__)  # absorb_example left the facts unchanged
        state.example_text = body.example_text
        store.save_state(state)
        return Response(status_code=204)

    def _stored_map(audit_id: str) -> dict | None:
        current = store.load_audit(audit_id)
        if current is not None and current.status == "done" and current.map is not None:
            return current.map.model_dump(mode="json")
        return None

    @app.post("/audits/{audit_id}/map")
    def make_map(audit_id: str, row: AuditRow = Depends(own_audit), s: Session = Depends(session)):
        if row.status == "done" and row.map is not None:
            return row.map.model_dump(mode="json")
        if access.audits_left(s.email, s.partner, store=store, settings=settings) == 0:
            stored = _stored_map(audit_id)  # a finished audit stays readable
            if stored is not None:
                return stored
            raise ApiError(403, "quota")
        daily_ceiling()
        if not store.claim_map_build(audit_id, limit=_quota(s, settings)):
            stored = _stored_map(audit_id)
            if stored is not None:
                return stored
            current = store.load_audit(audit_id)
            if current is not None and current.status == "interview":  # refused by the quota
                raise ApiError(403, "quota")
            raise ApiError(409, "building")
        saved = False
        try:
            current = store.load_audit(audit_id)  # the state as it was when the claim was taken
            m = build_map(current.state, map_llm, partner_name(current.partner, settings),
                          budget_key=f"{audit_id}{MAP_SUFFIX}")
            store.save_map(audit_id, m)
            saved = True
        except Insufficient:
            raise ApiError(422, "insufficient") from None
        except BudgetExceeded as exc:
            if exc.scope == "day":
                raise ApiError(503, "daily_limit") from None
            log.warning("map budget hit while building map %s", audit_id)
            raise ApiError(502, "ai_unavailable") from None
        except AI_ERRORS as exc:
            log.warning("AI failure while building map %s: %s", audit_id, type(exc).__name__)
            raise ApiError(502, "ai_unavailable") from None
        finally:
            if not saved:
                store.release_map_build(audit_id)
        return m.model_dump(mode="json")

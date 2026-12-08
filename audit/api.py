"""HTTP API (spec §2, §9, §10). Run with `uvicorn --factory audit.api:create_app`.

Every error body is `{"error": "<code>"}`. Audits are visible only to the session of the email
that created them; anything else answers 404.
"""
import hmac
import logging
import secrets
import sys
import traceback
import unicodedata
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

import anthropic
from fastapi import Depends, FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import BaseModel, Field, field_validator
from starlette.exceptions import HTTPException as StarletteHTTPException

from audit import access
from audit.access import AccessError, Session
from audit.config import ConfigError, Settings, load_settings, service_problems
from audit.i18n import t
from audit.interview import AuditState, absorb_answer, absorb_example, start
from audit.llm import LLM, MAP_SUFFIX, AnthropicLLM, BudgetExceeded, BudgetMeter, LLMOutputError
from audit.mailer import Mailer, SmtpMailer
from audit.mapper import Insufficient, build_map
from audit.report import report_html, report_pdf
from audit.schemas import Lang, ProcessMap
from audit.store import AuditRow, Clock, MemoryStore, PgStore, Store

log = logging.getLogger("audit.api")

RETENTION = timedelta(days=90)  # audits without a report request
RETENTION_REPORTED = timedelta(days=365)  # audits with one (the page promises 12 months)
MAX_REPORT_SENDS = 3  # report mails per audit, the first one included
UNBUILT_EXTRA = 1  # interviews a visitor may leave unbuilt on top of the quota
AUDITS_PER_IP_PER_DAY = 6  # POST /audits from one network address per UTC day
REPORT_HEADERS = {
    "Cache-Control": "private, no-store",
    "X-Robots-Tag": "noindex",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; img-src data:; "
                               "frame-ancestors 'none'",
    "Referrer-Policy": "no-referrer",  # the private token is in the URL
}
ACCESS_STATUS = {
    "invalid_email": 422, "disposable": 422, "too_many_codes": 429, "wrong_code": 400,
    "expired": 400, "too_many_attempts": 429, "quota": 403, "session": 401,
}
AI_ERRORS = (LLMOutputError, anthropic.APIError)
MAX_BODY = 64 * 1024  # bytes: the largest valid body is about 25 kB (6000 characters, all 4-byte)
BODY_METHODS = {"POST", "PUT", "PATCH"}


class ApiError(Exception):
    def __init__(self, status: int, code: str):
        super().__init__(code)
        self.status = status
        self.code = code


# --- request bodies -----------------------------------------------------------------------------

class CodeBody(BaseModel):
    email: str = Field(max_length=320)
    lang: Lang


class VerifyBody(BaseModel):
    email: str = Field(max_length=320)
    code: str = Field(max_length=12)
    partner: str | None = Field(default=None, max_length=64)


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


def _has_control(text: str) -> bool:
    return any(unicodedata.category(ch) == "Cc" for ch in text)


def one_line(text: str) -> str:
    """Control characters (CR/LF included) replaced by spaces: safe for a mail header."""
    return " ".join("".join(" " if unicodedata.category(ch) == "Cc" else ch for ch in text).split())


class ReportBody(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    company: str = Field(min_length=1, max_length=120)
    consent: Literal[True]

    @field_validator("name", "company")
    @classmethod
    def _one_line(cls, v: str) -> str:
        if _has_control(v):  # CR/LF would break the notification's Subject header
            raise ValueError("control characters are not allowed")
        return v


# --- helpers ------------------------------------------------------------------------------------

def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def client_ip(request: Request, hops: int = 1) -> str:
    """The X-Forwarded-For entry written by the outermost proxy we trust: `hops` entries from the right.
    Each proxy in front of the service appends the address it saw; entries further left are written
    by the client and can be anything. With one proxy (Render) the rightmost entry is the client."""
    entries = [e.strip() for e in request.headers.get("x-forwarded-for", "").split(",")]
    if len(entries) >= hops and entries[-hops]:
        return entries[-hops]
    return request.client.host if request.client else "unknown"


class BodyLimit:
    """Refuse request bodies over `limit` bytes with 413, whether or not Content-Length is sent.
    The body (at most `limit` bytes) is buffered and then replayed to the app."""

    def __init__(self, app, limit: int = MAX_BODY):
        self.app = app
        self.limit = limit

    @staticmethod
    async def _too_large(scope, receive, send) -> None:
        await JSONResponse({"error": "too_large"}, status_code=413)(scope, receive, send)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in BODY_METHODS:
            return await self.app(scope, receive, send)
        length = dict(scope["headers"]).get(b"content-length")
        if length is not None and (not length.isdigit() or int(length) > self.limit):
            return await self._too_large(scope, receive, send)
        body, more = b"", True
        while more:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            body += message.get("body", b"")
            more = message.get("more_body", False)
            if len(body) > self.limit:
                return await self._too_large(scope, receive, send)
        replayed = False

        async def replay():
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self.app(scope, replay, send)


def where(exc: BaseException) -> str:
    """The call stack of an exception as file:line in function, innermost last: no source lines and
    no message, so no visitor text reaches the log."""
    frames = traceback.extract_tb(exc.__traceback__)
    return " > ".join(f"{Path(f.filename).name}:{f.lineno} in {f.name}" for f in frames[-8:])


def _token_ok(given: str | None, expected: str) -> bool:
    return bool(given) and bool(expected) and hmac.compare_digest(given.encode(), expected.encode())


def _question(state: AuditState) -> dict | None:
    return state.pending.model_dump(mode="json") if state.pending else None


def _quota(session: Session, settings: Settings) -> int:
    return access.quota_for(session.partner, settings)


def _partner_name(code: str | None, settings: Settings) -> str | None:
    if code is None or code not in settings.partners:
        return None
    return settings.partners[code].get("name") or code


def create_app(
    settings: Settings | None = None,
    store: Store | None = None,
    llm: LLM | None = None,
    map_llm: LLM | None = None,
    mailer: Mailer | None = None,
    clock: Clock | None = None,
) -> FastAPI:
    need = dict(need_db=store is None, need_llm=llm is None, need_mailer=mailer is None)
    if settings is None:
        settings = load_settings(**need)  # raises ConfigError listing every problem
    else:
        problems = service_problems(settings, **need)
        if problems:
            raise ConfigError(problems)
    clock = clock or _utc_now
    owned_pg: PgStore | None = None
    if store is None:
        if settings.database_url:
            store = owned_pg = PgStore(settings.database_url, clock=clock)
        else:  # only with ALLOW_MEMORY_STORE (service_problems checked it)
            store = MemoryStore(clock=clock)
    if llm is None:
        meter = BudgetMeter(store, settings)
        client = anthropic.Anthropic(
            api_key=settings.anthropic_api_key, timeout=90.0, max_retries=1,
        )
        llm = AnthropicLLM(settings, meter, settings.interview_model, client=client)
        if map_llm is None:
            map_llm = AnthropicLLM(settings, meter, settings.map_model, client=client)
    if map_llm is None:
        map_llm = llm  # an injected llm serves both
    if mailer is None:
        mailer = SmtpMailer(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if owned_pg is not None:
            try:
                owned_pg.apply_schema()
            except Exception as exc:  # the driver's message may quote the connection string
                owned_pg.close()
                log.error("DATABASE_URL: cannot reach the database or apply the schema (%s)",
                          type(exc).__name__)
                raise ConfigError([f"DATABASE_URL: cannot reach the database ({type(exc).__name__})"]
                                  ) from None
        yield
        if owned_pg is not None:
            owned_pg.close()

    app = FastAPI(title="audit", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(BodyLimit, limit=MAX_BODY)  # inside CORS, so a 413 still carries CORS headers
    app.add_middleware(
        CORSMiddleware, allow_origins=settings.allowed_origins, allow_methods=["GET", "POST"],
        allow_headers=["Authorization", "Content-Type"],
    )

    # --- error bodies ---------------------------------------------------------------------------

    @app.exception_handler(ApiError)
    async def _api_error(request: Request, exc: ApiError):
        return JSONResponse({"error": exc.code}, status_code=exc.status)

    @app.exception_handler(AccessError)
    async def _access_error(request: Request, exc: AccessError):
        return JSONResponse({"error": exc.code}, status_code=ACCESS_STATUS[exc.code])

    @app.exception_handler(RequestValidationError)
    async def _invalid(request: Request, exc: RequestValidationError):
        return JSONResponse({"error": "invalid_request"}, status_code=422)

    @app.exception_handler(Exception)
    async def _internal(request: Request, exc: Exception):
        # The type and where it happened, never the message (it can quote visitor text).
        # The route pattern, not the path: report paths carry their private token.
        route = getattr(request.scope.get("route"), "path", "?")
        log.error("unhandled error %s on %s %s, at %s", type(exc).__name__, request.method,
                  route, where(exc))
        return JSONResponse({"error": "internal"}, status_code=500)

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException):
        code = {404: "not_found", 405: "method_not_allowed"}.get(exc.status_code, "http_error")
        return JSONResponse({"error": code}, status_code=exc.status_code)

    # --- dependencies ---------------------------------------------------------------------------

    def session(request: Request) -> Session:
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            raise AccessError("session")
        return access.read_session(token.strip(), settings=settings, now=clock())

    def own_audit(audit_id: str, s: Session = Depends(session)) -> AuditRow:
        row = store.load_audit(audit_id)
        if row is None or row.email != s.email:
            raise ApiError(404, "not_found")
        return row

    def daily_ceiling() -> None:
        if store.tokens_today() >= settings.daily_token_budget:
            raise ApiError(503, "daily_limit")

    # --- access ---------------------------------------------------------------------------------

    @app.get("/health")
    def health():
        return {"ok": True}

    @app.post("/access/code", status_code=204)
    def access_code(body: CodeBody, request: Request):
        try:
            access.request_code(body.email, body.lang, client_ip(request, settings.proxy_hops),
                                store=store, mailer=mailer, settings=settings, now=clock())
        except AccessError:
            raise
        except Exception as exc:  # the type only: SMTP errors can carry the address
            log.error("code mail failed: %s", type(exc).__name__)
            raise ApiError(502, "mail_failed") from None
        return Response(status_code=204)

    @app.post("/access/verify")
    def access_verify(body: VerifyBody):
        token = access.verify_code(body.email, body.code, body.partner, store=store,
                                   settings=settings, now=clock())
        s = access.read_session(token, settings=settings, now=clock())
        return {"token": token,
                "audits_left": access.audits_left(s.email, s.partner, store=store, settings=settings)}

    # --- audits ---------------------------------------------------------------------------------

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
            m = build_map(current.state, map_llm, _partner_name(current.partner, settings),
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

    # --- report ---------------------------------------------------------------------------------

    def _render(m: ProcessMap, row: AuditRow, name: str, company: str) -> str:
        return report_html(m, name=name, company=company, settings=settings, facts=row.state.facts)

    @app.post("/audits/{audit_id}/report", status_code=202)
    def report(audit_id: str, body: ReportBody, row: AuditRow = Depends(own_audit)):
        if row.status != "done" or row.map is None:
            raise ApiError(409, "no_map")
        req = store.report_request_for_audit(audit_id)
        first = req is None
        if first:
            token = secrets.token_urlsafe(24)
            store.save_report_request(audit_id, body.name, body.company, token)
            name, company = body.name, body.company
        else:  # a repeated request mails the same private link again
            token, name, company = req.token, req.name, req.company
        if store.bump_report_sends(audit_id) > MAX_REPORT_SENDS:
            raise ApiError(429, "too_many_reports")
        m = row.map
        html = _render(m, row, name, company)
        pdf = report_pdf(html)
        link = f"{settings.public_base_url.rstrip('/')}/reports/{token}"
        try:
            mailer.send(
                to=row.email, subject=t(m.lang, "report_mail_subject"),
                text=t(m.lang, "report_mail_body", name=name, company=company, link=link,
                       email=settings.notify_email),
                attachments=[("report.pdf", pdf, "application/pdf")],
            )
        except Exception as exc:
            store.unbump_report_sends(audit_id)  # the counter counts successful sends only
            log.error("report mail failed, audit %s: %s", audit_id, type(exc).__name__)
            raise ApiError(502, "mail_failed") from None
        if req is not None and req.notified:  # the owner hears about a report request once
            return Response(status_code=202)
        try:
            mailer.send(
                to=settings.notify_email, subject=t("it", "notify_subject", company=one_line(company)),
                text=t("it", "notify_body", email=row.email, name=name, company=company,
                       partner=_partner_name(row.partner, settings) or t("it", "no_partner"),
                       link=link, finding=m.main_finding),
                attachments=[("report.pdf", pdf, "application/pdf")],
            )
            store.mark_report_notified(audit_id)
        except Exception as exc:  # the visitor has the report; the request is in the admin list
            log.error("report notification failed, audit %s: %s", audit_id, type(exc).__name__)
        return Response(status_code=202)

    def _report_row(token: str):
        req = store.report_request_by_token(token)
        row = store.audit_by_report_token(token) if req else None
        if req is None or row is None or row.map is None:
            raise ApiError(404, "not_found")
        return req, row

    # Declared before /reports/{token}: that pattern would also match "<token>.pdf".
    @app.get("/reports/{token}.pdf")
    def report_pdf_page(token: str):
        req, row = _report_row(token)
        pdf = report_pdf(_render(row.map, row, req.name, req.company))
        return Response(pdf, media_type="application/pdf", headers=REPORT_HEADERS)

    @app.get("/reports/{token}")
    def report_page(token: str):
        req, row = _report_row(token)
        return HTMLResponse(_render(row.map, row, req.name, req.company), headers=REPORT_HEADERS)

    # --- admin and jobs -------------------------------------------------------------------------

    @app.get("/admin/audits")
    def admin_audits(request: Request):
        if not _token_ok(request.headers.get("x-admin-token"), settings.admin_token):
            raise ApiError(401, "unauthorized")
        return jsonable_encoder(store.list_audits())

    @app.get("/admin/client-ip")
    def admin_client_ip(request: Request):
        """What the service receives, to check PROXY_HOPS once on the live service: call it from a
        known network with a made-up X-Forwarded-For and compare "chosen" with your own address."""
        if not _token_ok(request.headers.get("x-admin-token"), settings.admin_token):
            raise ApiError(401, "unauthorized")
        return {"x_forwarded_for": request.headers.get("x-forwarded-for"),
                "peer": request.client.host if request.client else None,
                "proxy_hops": settings.proxy_hops,
                "chosen": client_ip(request, settings.proxy_hops)}

    @app.post("/jobs/cleanup")
    def cleanup(request: Request):
        if not _token_ok(request.headers.get("x-jobs-token"), settings.jobs_token):
            raise ApiError(401, "unauthorized")
        now = clock()
        return {"deleted": store.delete_stale(now - RETENTION,
                                              reported_older_than=now - RETENTION_REPORTED)}

    return app


def configure_logging() -> None:
    """Send the service's own log lines (cost lines, warnings, errors) to stderr, which Render shows."""
    logger = logging.getLogger("audit")
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False


def app_from_env() -> FastAPI:
    """The production entry point (`uvicorn --factory audit.api:app_from_env`). A wrong configuration
    stops the process with a short list of what to fix, instead of a long traceback."""
    configure_logging()
    try:
        return create_app()
    except ConfigError as exc:
        print(exc.report(), file=sys.stderr, flush=True)
        raise SystemExit(1) from None

"""HTTP API (spec §2, §9, §10). Production: `uvicorn --factory audit.api:app_from_env`.

`create_app` wires settings, store, AI and mail (all injectable for tests) and registers the routes
from audit/routes/. Every error body is `{"error": "<code>"}`. Audits are visible only to the session
of the email that created them; anything else answers 404.
"""
import logging
import sys
from contextlib import asynccontextmanager

import anthropic
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from audit.config import ConfigError, Settings, load_settings, service_problems
from audit.http import MAX_BODY, BodyLimit, _utc_now, install_error_handlers
from audit.llm import LLM, AnthropicLLM, BudgetMeter
from audit.mailer import Mailer, SmtpMailer
from audit.routes import Deps, access_routes, admin_routes, audit_routes, report_routes
from audit.store import Clock, MemoryStore, PgStore, Store

log = logging.getLogger("audit.api")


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

    install_error_handlers(app)
    deps = Deps(settings=settings, store=store, llm=llm, map_llm=map_llm, mailer=mailer, clock=clock)
    for module in (access_routes, audit_routes, report_routes, admin_routes):
        module.register(app, deps)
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

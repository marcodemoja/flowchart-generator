"""Admin and scheduled jobs, protected by ADMIN_TOKEN and JOBS_TOKEN."""
from datetime import timedelta

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder

from audit.http import AI_ERRORS, ApiError, client_ip, log, token_ok
from audit.llm import MAP_SUFFIX, BudgetExceeded
from audit.mapper import Insufficient, build_map
from audit.routes import Deps, partner_name

RETENTION = timedelta(days=90)  # audits without a report request
RETENTION_REPORTED = timedelta(days=365)  # audits with one (the page promises 12 months)


def register(app: FastAPI, d: Deps) -> None:
    settings, store, clock, map_llm = d.settings, d.store, d.clock, d.map_llm

    @app.get("/admin/audits")
    def admin_audits(request: Request):
        if not token_ok(request.headers.get("x-admin-token"), settings.admin_token):
            raise ApiError(401, "unauthorized")
        return jsonable_encoder(store.list_audits())

    @app.post("/admin/audits/{audit_id}/rebuild")
    def admin_rebuild(audit_id: str, request: Request):
        """Build the map of a stored audit again, from the same description and answers, with the
        rules and prompts of the running version. Nothing is saved: the stored map, the audit's
        status and the visitor's quota stay as they are. Returns the stored map and the new one.
        It costs one map build and counts towards the daily token budget; each call has its own
        usage key, so the first build's map budget does not block it. The map log lines
        (map_quotes, map_check, map_step, map_systems) are written as for any build."""
        if not token_ok(request.headers.get("x-admin-token"), settings.admin_token):
            raise ApiError(401, "unauthorized")
        row = store.load_audit(audit_id)
        if row is None:
            raise ApiError(404, "not_found")
        key = f"{audit_id}:rebuild-{int(clock().timestamp() * 1000)}{MAP_SUFFIX}"
        log.info("map_rebuild audit=%s", audit_id)
        try:
            m = build_map(row.state, map_llm, partner_name(row.partner, settings), budget_key=key)
        except Insufficient:
            raise ApiError(422, "insufficient") from None
        except BudgetExceeded as exc:
            raise ApiError(503 if exc.scope == "day" else 502,
                           "daily_limit" if exc.scope == "day" else "ai_unavailable") from None
        except AI_ERRORS as exc:
            log.warning("AI failure while rebuilding map %s: %s", audit_id, type(exc).__name__)
            raise ApiError(502, "ai_unavailable") from None
        return {"before": row.map.model_dump(mode="json") if row.map is not None else None,
                "after": m.model_dump(mode="json")}

    @app.get("/admin/client-ip")
    def admin_client_ip(request: Request):
        """What the service receives, to check PROXY_HOPS once on the live service: call it from a
        known network with a made-up X-Forwarded-For and compare "chosen" with your own address."""
        if not token_ok(request.headers.get("x-admin-token"), settings.admin_token):
            raise ApiError(401, "unauthorized")
        return {"x_forwarded_for": request.headers.get("x-forwarded-for"),
                "peer": request.client.host if request.client else None,
                "proxy_hops": settings.proxy_hops,
                "chosen": client_ip(request, settings.proxy_hops)}

    @app.post("/jobs/cleanup")
    def cleanup(request: Request):
        if not token_ok(request.headers.get("x-jobs-token"), settings.jobs_token):
            raise ApiError(401, "unauthorized")
        now = clock()
        return {"deleted": store.delete_stale(now - RETENTION,
                                              reported_older_than=now - RETENTION_REPORTED)}

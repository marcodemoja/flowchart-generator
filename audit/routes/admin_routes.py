"""Admin and scheduled jobs, protected by ADMIN_TOKEN and JOBS_TOKEN."""
from datetime import timedelta

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder

from audit.http import ApiError, client_ip, token_ok
from audit.routes import Deps

RETENTION = timedelta(days=90)  # audits without a report request
RETENTION_REPORTED = timedelta(days=365)  # audits with one (the page promises 12 months)


def register(app: FastAPI, d: Deps) -> None:
    settings, store, clock = d.settings, d.store, d.clock

    @app.get("/admin/audits")
    def admin_audits(request: Request):
        if not token_ok(request.headers.get("x-admin-token"), settings.admin_token):
            raise ApiError(401, "unauthorized")
        return jsonable_encoder(store.list_audits())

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

"""Email codes and sessions: /access/code, /access/verify, and /health."""
from fastapi import FastAPI, Request, Response
from pydantic import BaseModel, Field

from audit import access
from audit.access import AccessError
from audit.http import ApiError, client_ip, log
from audit.mailer import describe_error
from audit.routes import Deps
from audit.schemas import Lang


class CodeBody(BaseModel):
    email: str = Field(max_length=320)
    lang: Lang


class VerifyBody(BaseModel):
    email: str = Field(max_length=320)
    code: str = Field(max_length=12)
    partner: str | None = Field(default=None, max_length=64)


def register(app: FastAPI, d: Deps) -> None:
    settings, store, mailer, clock = d.settings, d.store, d.mailer, d.clock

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
        except Exception as exc:  # describe_error masks addresses: SMTP replies can carry them
            log.error("code mail failed: %s", describe_error(exc))
            raise ApiError(502, "mail_failed") from None
        return Response(status_code=204)

    @app.post("/access/verify")
    def access_verify(body: VerifyBody):
        token = access.verify_code(body.email, body.code, body.partner, store=store,
                                   settings=settings, now=clock())
        s = access.read_session(token, settings=settings, now=clock())
        return {"token": token,
                "audits_left": access.audits_left(s.email, s.partner, store=store, settings=settings)}

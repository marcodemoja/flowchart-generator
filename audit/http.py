"""HTTP plumbing shared by the routes: the error type and bodies, the body-size limit, the client
address, and log-safe helpers. Every error body is `{"error": "<code>"}`."""
import hmac
import logging
import traceback
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

import anthropic
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from audit.access import AccessError
from audit.llm import LLMOutputError

log = logging.getLogger("audit.api")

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


def has_control(text: str) -> bool:
    return any(unicodedata.category(ch) == "Cc" for ch in text)


def one_line(text: str) -> str:
    """Control characters (CR/LF included) replaced by spaces: safe for a mail header."""
    return " ".join("".join(" " if unicodedata.category(ch) == "Cc" else ch for ch in text).split())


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


def token_ok(given: str | None, expected: str) -> bool:
    return bool(given) and bool(expected) and hmac.compare_digest(given.encode(), expected.encode())


def install_error_handlers(app: FastAPI) -> None:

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

"""FastAPI application: routers under /api/v1, OpenAPI at /api/docs (Section 10)."""

import logging
import uuid
from http.cookies import SimpleCookie

from fastapi import APIRouter, FastAPI
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.v1 import (
    accounts,
    ai,
    analytics,
    assist,
    audit,
    auth,
    contacts,
    content,
    files,
    health,
    inbound,
    jobs,
    kb,
    notifications,
    pilot,
    pipeline,
    product_lane,
    regulatory,
    reports,
    sectors,
    settings,
    signals,
    sources,
    tenders,
    users,
)
from app.core.config import admin_password_problem, get_settings
from app.core.errors import error_body, install_error_handlers
from app.core.logging import client_ip_var, configure_logging, request_id_var
from app.core.security import CSRF_COOKIE, CSRF_HEADER, SESSION_COOKIE

log = logging.getLogger("app.request")

UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
# Endpoints that cannot carry a CSRF token: login (no session yet) and server-to-server hooks.
CSRF_EXEMPT_PREFIXES = ("/api/v1/auth/login", "/api/v1/inbound/")


class RequestContextMiddleware:
    """Pure ASGI middleware: request ID, client IP, CSRF check and security headers."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {k.decode().lower(): v.decode() for k, v in scope["headers"]}
        rid = headers.get("x-request-id") or uuid.uuid4().hex
        request_id_var.set(rid)
        forwarded = headers.get("x-forwarded-for", "").split(",")[0].strip()
        client = scope.get("client")
        client_ip_var.set(forwarded or (client[0] if client else None))

        if not self._csrf_ok(scope, headers):
            await _send_json(
                send, 403, error_body("csrf_failed", "Missing or invalid CSRF token"), rid
            )
            return

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                hdrs = list(message.get("headers", []))
                present = {k.lower() for k, _ in hdrs}
                defaults = [
                    (b"x-request-id", rid.encode()),
                    (b"x-content-type-options", b"nosniff"),
                    (b"x-frame-options", b"DENY"),
                    (b"referrer-policy", b"same-origin"),
                ]
                hdrs += [(k, v) for k, v in defaults if k not in present]
                message["headers"] = hdrs
            await send(message)

        await self.app(scope, receive, send_wrapper)

    @staticmethod
    def _csrf_ok(scope: Scope, headers: dict[str, str]) -> bool:
        path: str = scope["path"]
        if scope["method"] not in UNSAFE_METHODS or not path.startswith("/api/"):
            return True
        if path.startswith(CSRF_EXEMPT_PREFIXES):
            return True
        cookie = SimpleCookie()
        cookie.load(headers.get("cookie", ""))
        if SESSION_COOKIE not in cookie:
            return True  # not cookie-authenticated: the endpoint will return 401
        expected = cookie[CSRF_COOKIE].value if CSRF_COOKIE in cookie else None
        return bool(expected) and headers.get(CSRF_HEADER.lower()) == expected


async def _send_json(send: Send, status: int, body: dict[str, object], rid: str) -> None:
    import json

    payload = json.dumps(body).encode()
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [(b"content-type", b"application/json"), (b"x-request-id", rid.encode())],
        }
    )
    await send({"type": "http.response.body", "body": payload})


def create_app() -> FastAPI:
    config = get_settings()
    configure_logging()
    if config.is_production and config.app_secret_key.startswith("change-me"):
        raise RuntimeError("APP_SECRET_KEY must be set in production")
    if config.is_production and (problem := admin_password_problem(config.admin_password)):
        raise RuntimeError(problem)

    app = FastAPI(
        title="Novu Deal Radar API",
        version="0.1.0",
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        redoc_url=None,
    )
    install_error_handlers(app)
    app.add_middleware(RequestContextMiddleware)

    api = APIRouter(prefix="/api/v1")
    for module in (
        auth,
        users,
        settings,
        kb,
        files,
        jobs,
        notifications,
        audit,
        ai,
        health,
        sources,
        tenders,
        accounts,
        contacts,
        pipeline,
        regulatory,
        sectors,
        reports,
        signals,
        inbound,
        assist,
        product_lane,
        content,
        analytics,
        pilot,
    ):
        api.include_router(module.router)
    app.include_router(api)
    app.include_router(health.router)  # also at /health for container health checks
    return app


app = create_app()

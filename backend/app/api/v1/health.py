"""GET /health: DB, Redis, AI providers and workers (Phase 0 acceptance, NFR-11).

Public (no login) so Docker and Caddy can use it; it reveals only up/down states.
Provider and worker checks are cached briefly so the endpoint stays cheap.
"""

import json
import logging
from collections.abc import Callable
from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.ai.providers import default_providers
from app.core.db import get_sessionmaker
from app.core.redis import get_redis

router = APIRouter(tags=["health"])
log = logging.getLogger(__name__)

CACHE_SECONDS = {"ai": 300, "workers": 30}


def _cached(key: str, ttl: int, fn: Callable[[], Any]) -> Any:
    r = get_redis()
    try:
        raw = r.get(f"health:{key}")
        if raw:
            return json.loads(raw)
    except Exception:  # Redis down: compute directly
        return fn()
    value = fn()
    r.setex(f"health:{key}", ttl, json.dumps(value))
    return value


def check_db() -> dict[str, Any]:
    try:
        with get_sessionmaker()() as db:
            db.execute(text("SELECT 1"))
            ext = db.execute(text("SELECT extversion FROM pg_extension WHERE extname='vector'"))
            return {"ok": True, "pgvector": ext.scalar()}
    except Exception as exc:
        return {"ok": False, "error": type(exc).__name__}


def check_redis() -> dict[str, Any]:
    try:
        return {"ok": bool(get_redis().ping())}
    except Exception as exc:
        return {"ok": False, "error": type(exc).__name__}


def check_ai() -> dict[str, Any]:
    out: dict[str, Any] = {}
    for name, provider in default_providers().items():
        if not provider.is_configured():
            out[name] = {"ok": False, "configured": False}
        else:
            out[name] = {"ok": provider.ping(), "configured": True}
    return out


def check_workers() -> dict[str, Any]:
    from app.workers.celery_app import celery_app

    try:
        replies = celery_app.control.ping(timeout=1.0) or []
    except Exception as exc:
        return {"ok": False, "error": type(exc).__name__, "workers": []}
    names = sorted(name for reply in replies for name in reply)
    return {"ok": bool(names), "workers": names}


@router.get("/health")
def health() -> JSONResponse:
    db = check_db()
    redis = check_redis()
    ai = _cached("ai", CACHE_SECONDS["ai"], check_ai) if redis["ok"] else check_ai()
    workers = (
        _cached("workers", CACHE_SECONDS["workers"], check_workers)
        if redis["ok"]
        else {"ok": False, "workers": []}
    )
    # Healthy needs the DB, Redis, workers, and at least one working AI provider.
    ok = db["ok"] and redis["ok"] and workers["ok"] and any(p["ok"] for p in ai.values())
    body = {
        "status": "ok" if ok else "degraded",
        "db": db,
        "redis": redis,
        "ai": ai,
        "workers": workers,
    }
    return JSONResponse(body, status_code=200 if ok else 503)

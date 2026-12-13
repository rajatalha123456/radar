"""AI administration (Section 7, rule 11): daily usage per provider, limiter status, test run."""

from datetime import date, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from sqlalchemy import select

from app.ai.llm_service import AIUnavailable, LLMService, QuotaWait
from app.ai.prompts import TASK_SCHEMAS
from app.ai.rate_limiter import Limits, RateLimiter
from app.api.deps import DB, require
from app.core.errors import AppError
from app.core.permissions import Area, Level
from app.core.redis import get_redis
from app.models.core import AIUsage, User
from app.schemas.system import AIRunIn, AIRunOut, AIUsageOut
from app.services import settings_service

router = APIRouter(prefix="/ai", tags=["ai"])

Reader = Annotated[User, Depends(require(Area.SETTINGS, Level.R))]
Writer = Annotated[User, Depends(require(Area.SETTINGS, Level.W))]


@router.get("/usage", response_model=list[AIUsageOut])
def usage(_: Reader, db: DB, days: int = 14) -> list[AIUsageOut]:
    since = date.today() - timedelta(days=max(1, min(days, 90)))
    rows = db.scalars(
        select(AIUsage)
        .where(AIUsage.date >= since)
        .order_by(AIUsage.date.desc(), AIUsage.provider, AIUsage.model)
    )
    return [AIUsageOut.model_validate(r) for r in rows]


@router.get("/limits")
def limits(_: Reader, db: DB) -> list[dict[str, Any]]:
    """Configured free-tier limits, enforced caps (80%) and requests used today."""
    config = settings_service.get(db, "ai")
    limiter = RateLimiter(get_redis(), float(config["limit_fraction"]))
    out = []
    for key, raw in config["limits"].items():
        provider, model = key.split(":", 1)
        lim = Limits(int(raw["rpm"]), int(raw["tpm"]), int(raw["rpd"]))
        cap = limiter.capacity(lim)
        out.append(
            {
                "provider": provider,
                "model": model,
                "limits": raw,
                "enforced": cap.__dict__,
                "used_today": limiter.used_today(provider, model),
            }
        )
    return out


@router.get("/tasks")
def tasks(_: Reader) -> list[str]:
    return sorted(TASK_SCHEMAS)


@router.post("/run", response_model=AIRunOut)
def run_task(body: AIRunIn, _: Writer, db: DB) -> AIRunOut:
    """Run an AI task once from the Admin screen to check providers and keys."""
    if body.task_id not in TASK_SCHEMAS:
        raise AppError(f"Unknown task '{body.task_id}'", code="unknown_task")
    try:
        result = LLMService(db).run(body.task_id, body.inputs, data_level=body.data_level)  # type: ignore[arg-type]
    except AIUnavailable as exc:
        raise AppError(str(exc), code="ai_unavailable", status_code=503) from exc
    except QuotaWait as exc:
        raise AppError(str(exc), code="waiting_quota", status_code=429) from exc
    except KeyError as exc:
        raise AppError(f"Missing input: {exc}", code="validation_error") from exc
    return AIRunOut.model_validate(result, from_attributes=True)

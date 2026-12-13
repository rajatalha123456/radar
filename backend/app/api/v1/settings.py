"""Settings screen API (CORE-03). Secrets are env-only; the response shows which are set."""

from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends

from app.api.deps import DB, require
from app.core.config import get_settings
from app.core.permissions import Area, Level
from app.models.core import User
from app.services import settings_service

router = APIRouter(prefix="/settings", tags=["settings"])

Reader = Annotated[User, Depends(require(Area.SETTINGS, Level.R))]
Writer = Annotated[User, Depends(require(Area.SETTINGS, Level.W))]


def _secrets_status() -> dict[str, bool]:
    s = get_settings()
    return {
        "GEMINI_API_KEY": bool(s.gemini_api_key),
        "GROQ_API_KEY": bool(s.groq_api_key),
        "SMTP_HOST": bool(s.smtp_host),
        "TELEGRAM_BOT_TOKEN": bool(s.telegram_bot_token),
        "SLACK_WEBHOOK_URL": bool(s.slack_webhook_url),
    }


@router.get("")
def read_settings(_: Reader, db: DB) -> dict[str, Any]:
    return {"values": settings_service.get_all(db), "secrets_configured": _secrets_status()}


@router.patch("")
def update_settings(
    _: Writer, db: DB, changes: Annotated[dict[str, Any], Body()]
) -> dict[str, Any]:
    return {"values": settings_service.update(db, changes), "secrets_configured": _secrets_status()}

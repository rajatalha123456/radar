import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, EmailStr, Field, field_validator

from app.core.permissions import Area, Role, levels_for
from app.schemas.common import ORMModel

MIN_PASSWORD = 12


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)
    totp_code: str | None = Field(default=None, max_length=10)


class TotpSetupOut(BaseModel):
    secret: str
    otpauth_uri: str


class TotpCodeIn(BaseModel):
    code: str = Field(min_length=6, max_length=10)


class PasswordChangeIn(BaseModel):
    current_password: str
    new_password: str = Field(min_length=MIN_PASSWORD, max_length=256)


def _check_roles(roles: list[str]) -> list[str]:
    valid = {r.value for r in Role}
    bad = [r for r in roles if r not in valid]
    if bad:
        raise ValueError(f"Unknown roles: {', '.join(bad)}")
    return sorted(set(roles))


class UserCreate(BaseModel):
    email: EmailStr
    name: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=MIN_PASSWORD, max_length=256)
    roles: list[str] = Field(default_factory=list)

    @field_validator("roles")
    @classmethod
    def _roles(cls, v: list[str]) -> list[str]:
        return _check_roles(v)


class UserUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    roles: list[str] | None = None
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=MIN_PASSWORD, max_length=256)
    notification_prefs: dict[str, Any] | None = None

    @field_validator("roles")
    @classmethod
    def _roles(cls, v: list[str] | None) -> list[str] | None:
        return _check_roles(v) if v is not None else None


class NotificationPrefsIn(BaseModel):
    telegram_chat_id: str | None = Field(default=None, max_length=64)
    events: dict[str, list[str]] = Field(default_factory=dict)

    @field_validator("events")
    @classmethod
    def _events(cls, v: dict[str, list[str]]) -> dict[str, list[str]]:
        from app.services.notification_service import CHANNELS

        for event, channels in v.items():
            bad = [c for c in channels if c not in CHANNELS]
            if bad:
                raise ValueError(f"Unknown channels for {event}: {', '.join(bad)}")
        return v


class BookingLinkIn(BaseModel):
    """AA-03: the architect's own booking page (e.g. Cal.com free plan), or none."""

    booking_url: str | None = Field(default=None, max_length=500)

    @field_validator("booking_url")
    @classmethod
    def _https(cls, v: str | None) -> str | None:
        v = (v or "").strip() or None
        if v is not None and not v.lower().startswith("https://"):
            raise ValueError("The booking link must start with https://")
        return v


class UserOut(ORMModel):
    id: uuid.UUID
    email: str
    name: str
    roles: list[str]
    is_active: bool
    totp_enabled: bool
    must_change_password: bool = False
    notification_prefs: dict[str, Any]
    booking_url: str | None = None
    last_login_at: datetime | None
    created_at: datetime


class MeOut(UserOut):
    permissions: dict[str, list[str]]

    @classmethod
    def build(cls, user: Any) -> "MeOut":
        base = UserOut.model_validate(user).model_dump()
        perms = {
            a.value: sorted(lv.name for lv in levels_for(user.roles, a) if lv.name != "NONE")
            for a in Area
        }
        return cls(**base, permissions=perms)


class UserBrief(ORMModel):
    id: uuid.UUID
    name: str
    email: str

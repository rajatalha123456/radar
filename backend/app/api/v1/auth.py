"""Auth endpoints (CORE-01, NFR-01): login, logout, me, TOTP, password change."""

from datetime import UTC, datetime

from fastapi import APIRouter, Request, Response
from sqlalchemy import func, select

from app.api.deps import DB, REVOKED_PREFIX, CurrentUser
from app.core import audit
from app.core.config import admin_password_problem, get_settings
from app.core.db import utcnow
from app.core.errors import AppError, TooManyRequests, Unauthorized
from app.core.logging import client_ip_var
from app.core.redis import get_redis
from app.core.security import (
    CSRF_COOKIE,
    SESSION_COOKIE,
    create_session_token,
    decrypt_secret,
    encrypt_secret,
    hash_password,
    new_csrf_token,
    new_totp_secret,
    totp_uri,
    verify_password,
    verify_totp,
)
from app.models.core import User
from app.schemas.users import LoginIn, MeOut, PasswordChangeIn, TotpCodeIn, TotpSetupOut

router = APIRouter(prefix="/auth", tags=["auth"])

# Hash used when the email is unknown, so timing does not reveal which emails exist.
_DUMMY_HASH = hash_password("dummy-password-for-timing")


def _attempts_key(email: str) -> str:
    return f"auth:attempts:{client_ip_var.get() or 'unknown'}:{email.lower()}"


def _check_rate_limit(email: str) -> None:
    attempts = int(get_redis().get(_attempts_key(email)) or 0)
    if attempts >= get_settings().login_max_attempts:
        raise TooManyRequests("Too many login attempts. Try again in 15 minutes.")


def _register_failure(email: str) -> None:
    r = get_redis()
    key = _attempts_key(email)
    if r.incr(key) == 1:
        r.expire(key, get_settings().login_window_seconds)


def _set_session_cookies(response: Response, token: str, expires: datetime) -> None:
    secure = get_settings().cookie_secure
    max_age = int((expires - datetime.now(UTC)).total_seconds())
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=max_age,
        httponly=True,
        secure=secure,
        samesite="lax",
        path="/",
    )
    # Double-submit CSRF token: readable by the frontend, echoed in X-CSRF-Token.
    response.set_cookie(
        CSRF_COOKIE,
        new_csrf_token(),
        max_age=max_age,
        httponly=False,
        secure=secure,
        samesite="lax",
        path="/",
    )


@router.post("/login", response_model=MeOut)
def login(body: LoginIn, response: Response, db: DB) -> MeOut:
    email = body.email.lower()
    _check_rate_limit(email)
    user = db.scalar(select(User).where(func.lower(User.email) == email))
    ok = verify_password(user.password_hash if user else _DUMMY_HASH, body.password)
    if not user or not ok or not user.is_active:
        _register_failure(email)
        audit.record(
            db,
            "login_failed",
            entity_type="users",
            entity_id=user.id if user else None,
            after={"email": email},
            user_id=user.id if user else None,
        )
        db.commit()
        raise Unauthorized("Invalid email or password", code="invalid_credentials")

    if user.totp_enabled:
        if not body.totp_code:
            raise Unauthorized("Two-factor code required", code="totp_required")
        secret = decrypt_secret(user.totp_secret or "")
        if not secret or not verify_totp(secret, body.totp_code):
            _register_failure(email)
            audit.record(
                db,
                "login_failed",
                entity_type="users",
                entity_id=user.id,
                after={"reason": "totp"},
                user_id=user.id,
            )
            db.commit()
            raise Unauthorized("Invalid two-factor code", code="invalid_totp")

    get_redis().delete(_attempts_key(email))
    token, _jti, expires = create_session_token(user.id)
    db.info["user_id"] = user.id
    user.last_login_at = utcnow()
    audit.record(db, "login", entity_type="users", entity_id=user.id, user_id=user.id)
    db.commit()
    _set_session_cookies(response, token, expires)
    return MeOut.build(user)


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response, user: CurrentUser, db: DB) -> None:
    payload = request.state.session
    ttl = max(1, int(payload["exp"] - datetime.now(UTC).timestamp()))
    get_redis().setex(REVOKED_PREFIX + str(payload["jti"]), ttl, "1")
    audit.record(db, "logout", entity_type="users", entity_id=user.id)
    db.commit()
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")


@router.get("/me", response_model=MeOut)
def me(user: CurrentUser) -> MeOut:
    return MeOut.build(user)


@router.post("/totp/setup", response_model=TotpSetupOut)
def totp_setup(user: CurrentUser, db: DB) -> TotpSetupOut:
    """Start TOTP enrolment. 2FA is switched on only after /totp/enable verifies a code."""
    if user.totp_enabled:
        raise AppError("Two-factor authentication is already enabled", code="totp_enabled")
    secret = new_totp_secret()
    user.totp_secret = encrypt_secret(secret)
    db.commit()
    return TotpSetupOut(secret=secret, otpauth_uri=totp_uri(secret, user.email))


@router.post("/totp/enable", status_code=204)
def totp_enable(body: TotpCodeIn, user: CurrentUser, db: DB) -> None:
    secret = decrypt_secret(user.totp_secret or "")
    if not secret or not verify_totp(secret, body.code):
        raise AppError("Invalid code", code="invalid_totp")
    user.totp_enabled = True
    db.commit()


@router.post("/totp/disable", status_code=204)
def totp_disable(body: TotpCodeIn, user: CurrentUser, db: DB) -> None:
    secret = decrypt_secret(user.totp_secret or "")
    if not user.totp_enabled or not secret or not verify_totp(secret, body.code):
        raise AppError("Invalid code", code="invalid_totp")
    user.totp_enabled = False
    user.totp_secret = None
    db.commit()


@router.post("/password", status_code=204)
def change_password(body: PasswordChangeIn, user: CurrentUser, db: DB) -> None:
    if not verify_password(user.password_hash, body.current_password):
        raise AppError("Current password is wrong", code="invalid_credentials")
    if body.new_password == body.current_password:
        raise AppError("Choose a password different from the current one", code="same_password")
    if admin_password_problem(body.new_password):
        raise AppError("This password is too common; choose another", code="weak_password")
    user.password_hash = hash_password(body.new_password)
    user.must_change_password = False
    audit.record(db, "password_changed", entity_type="users", entity_id=user.id)
    db.commit()

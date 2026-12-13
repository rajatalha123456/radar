"""FastAPI dependencies: DB session, current user and role checks (NFR-03)."""

import uuid
from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, Query, Request
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.errors import Forbidden, Unauthorized
from app.core.logging import current_user_id_var
from app.core.permissions import Area, Level, has_permission
from app.core.redis import get_redis
from app.core.security import SESSION_COOKIE, decode_session_token
from app.models.core import User

DB = Annotated[Session, Depends(get_db)]

REVOKED_PREFIX = "auth:revoked:"
# What a user who must change their password may still do.
PASSWORD_CHANGE_PATHS = frozenset(
    {"/api/v1/auth/me", "/api/v1/auth/password", "/api/v1/auth/logout"}
)


def get_current_user(request: Request, db: DB) -> User:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        raise Unauthorized("Not logged in")
    payload = decode_session_token(token)
    if not payload or get_redis().exists(REVOKED_PREFIX + str(payload.get("jti"))):
        raise Unauthorized("Session expired")
    user = db.get(User, _uuid(payload.get("sub")))
    if user is None or not user.is_active:
        raise Unauthorized("Session expired")
    if user.must_change_password and request.url.path not in PASSWORD_CHANGE_PATHS:
        raise Forbidden("Choose a new password before continuing", code="password_change_required")
    # The audit hook reads the acting user from the session (contextvars set in a threadpool
    # dependency do not reach the endpoint).
    db.info["user_id"] = user.id
    current_user_id_var.set(user.id)
    request.state.session = payload
    return user


def _uuid(value: object) -> uuid.UUID:
    try:
        return uuid.UUID(str(value))
    except ValueError as exc:
        raise Unauthorized("Session expired") from exc


CurrentUser = Annotated[User, Depends(get_current_user)]


def require(area: Area, level: Level) -> Callable[[User], User]:
    """Dependency factory: `user: User = Depends(require(Area.KNOWLEDGE_BASE, Level.W))`."""

    def checker(user: CurrentUser) -> User:
        if not has_permission(user.roles, area, level):
            raise Forbidden(f"Requires {level.name} on {area.value}")
        return user

    return checker


class PageParams:
    """List conventions (Section 10): page, page_size (max 100), sort, q."""

    def __init__(
        self,
        page: Annotated[int, Query(ge=1)] = 1,
        page_size: Annotated[int, Query(ge=1, le=100)] = 25,
        sort: Annotated[str | None, Query(max_length=60)] = None,
        q: Annotated[str | None, Query(max_length=200)] = None,
    ) -> None:
        self.page = page
        self.page_size = page_size
        self.sort = sort
        self.q = q

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size


Paging = Annotated[PageParams, Depends()]

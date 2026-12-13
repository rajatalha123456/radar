"""User management and role assignment (CORE-02). Area: Settings, users, sources."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import func, or_, select

from app.api.deps import DB, CurrentUser, Paging, require
from app.core.errors import AppError, Conflict, NotFound
from app.core.permissions import Area, Level, Role
from app.core.security import hash_password
from app.models.core import User
from app.schemas.common import Page
from app.schemas.users import (
    BookingLinkIn,
    NotificationPrefsIn,
    UserBrief,
    UserCreate,
    UserOut,
    UserUpdate,
)

router = APIRouter(prefix="/users", tags=["users"])

Reader = Annotated[User, Depends(require(Area.SETTINGS, Level.R))]
Writer = Annotated[User, Depends(require(Area.SETTINGS, Level.W))]

_SORTS = {"name": User.name, "email": User.email, "created_at": User.created_at}


@router.get("", response_model=Page[UserOut])
def list_users(
    _: Reader, db: DB, paging: Paging, role: str | None = None, is_active: bool | None = None
) -> Page[UserOut]:
    q = select(User)
    if paging.q:
        like = f"%{paging.q}%"
        q = q.where(or_(User.name.ilike(like), User.email.ilike(like)))
    if role:
        q = q.where(User.roles.contains([role]))
    if is_active is not None:
        q = q.where(User.is_active.is_(is_active))
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    sort_key = (paging.sort or "name").lstrip("-")
    col = _SORTS.get(sort_key, User.name)
    order = col.desc() if (paging.sort or "").startswith("-") else col.asc()
    rows = db.scalars(q.order_by(order).offset(paging.offset).limit(paging.page_size)).all()
    return Page(
        items=[UserOut.model_validate(u) for u in rows],
        total=total,
        page=paging.page,
        page_size=paging.page_size,
    )


@router.get("/directory", response_model=list[UserBrief])
def directory(_: CurrentUser, db: DB) -> list[UserBrief]:
    """Active colleagues for owner and assignee pickers; any logged-in user (no roles shown)."""
    rows = db.scalars(select(User).where(User.is_active.is_(True)).order_by(User.name))
    return [UserBrief.model_validate(u) for u in rows]


@router.post("", response_model=UserOut, status_code=201)
def create_user(body: UserCreate, _: Writer, db: DB) -> UserOut:
    email = body.email.lower()
    if db.scalar(select(User.id).where(func.lower(User.email) == email)):
        raise Conflict("A user with this email already exists")
    # The Admin chose this password, so the user replaces it at first login.
    user = User(
        email=email,
        name=body.name,
        password_hash=hash_password(body.password),
        roles=body.roles,
        must_change_password=True,
    )
    db.add(user)
    db.commit()
    return UserOut.model_validate(user)


@router.patch("/me/notification-prefs", response_model=UserOut)
def update_my_prefs(body: NotificationPrefsIn, user: CurrentUser, db: DB) -> UserOut:
    """Every user chooses their own channels per event type (CORE-04)."""
    user.notification_prefs = body.model_dump()
    db.commit()
    return UserOut.model_validate(user)


@router.patch("/me/booking-link", response_model=UserOut)
def update_my_booking_link(body: BookingLinkIn, user: CurrentUser, db: DB) -> UserOut:
    """AA-03: the link put in inquiry reply drafts so clients can pick a call time."""
    user.booking_url = body.booking_url
    db.commit()
    return UserOut.model_validate(user)


@router.get("/{user_id}", response_model=UserOut)
def get_user(user_id: uuid.UUID, _: Reader, db: DB) -> UserOut:
    user = db.get(User, user_id)
    if user is None:
        raise NotFound("User not found")
    return UserOut.model_validate(user)


@router.patch("/{user_id}", response_model=UserOut)
def update_user(user_id: uuid.UUID, body: UserUpdate, actor: Writer, db: DB) -> UserOut:
    user = db.get(User, user_id)
    if user is None:
        raise NotFound("User not found")
    changes = body.model_dump(exclude_unset=True)
    if user.id == actor.id:
        # Prevent an Admin from locking everyone out by mistake.
        if changes.get("is_active") is False:
            raise AppError("You cannot deactivate yourself", code="self_lockout")
        if "roles" in changes and Role.ADMIN.value not in (changes["roles"] or []):
            raise AppError("You cannot remove your own Admin role", code="self_lockout")
    if password := changes.pop("password", None):
        user.password_hash = hash_password(password)
        # A reset by an Admin is a temporary password; one's own stays one's own.
        user.must_change_password = user.id != actor.id
    for key, value in changes.items():
        setattr(user, key, value)
    db.commit()
    return UserOut.model_validate(user)

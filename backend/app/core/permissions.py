"""Role-based permission matrix (BRD Section 4). R = read, W = create/edit, A = approve."""

from enum import IntEnum, StrEnum


class Role(StrEnum):
    ADMIN = "admin"
    DIRECTOR = "director"
    ARCHITECT = "architect"
    BD_EXECUTIVE = "bd_executive"
    BID_COORDINATOR = "bid_coordinator"
    MARKETING = "marketing"


class Area(StrEnum):
    SETTINGS = "settings"  # settings, users, sources
    KNOWLEDGE_BASE = "knowledge_base"
    TENDERS = "tenders"
    REGULATORY = "regulatory"
    ACCOUNTS = "accounts"
    ARCHITECT_ASSIST = "architect_assist"
    PRODUCT_LANE = "product_lane"
    CONTENT = "content"
    ANALYTICS = "analytics"
    AUDIT = "audit"


class Level(IntEnum):
    """Access levels. 'A' (approve) implies read but not write: an approver acts through
    approval endpoints only. Admin ('W' everywhere) may also approve (see docs/DECISIONS.md).
    """

    NONE = 0
    R = 1
    W = 2
    A = 3


_ = Level.NONE
R, W, A = Level.R, Level.W, Level.A

#                    Admin Director Architect BD   BidCoord Marketing
_MATRIX: dict[Area, tuple[Level, Level, Level, Level, Level, Level]] = {
    Area.SETTINGS: (W, R, _, _, _, _),
    Area.KNOWLEDGE_BASE: (W, W, W, R, W, R),
    Area.TENDERS: (W, A, W, W, W, R),
    Area.REGULATORY: (W, R, W, W, R, W),
    Area.ACCOUNTS: (W, W, W, W, R, R),
    Area.ARCHITECT_ASSIST: (W, A, W, R, R, _),
    Area.PRODUCT_LANE: (W, A, _, W, _, W),
    Area.CONTENT: (W, A, R, R, _, W),
    Area.ANALYTICS: (R, R, R, R, R, R),
    Area.AUDIT: (R, R, _, _, _, _),
}
_ROLE_ORDER = (
    Role.ADMIN,
    Role.DIRECTOR,
    Role.ARCHITECT,
    Role.BD_EXECUTIVE,
    Role.BID_COORDINATOR,
    Role.MARKETING,
)

PERMISSIONS: dict[Area, dict[Role, Level]] = {
    area: dict(zip(_ROLE_ORDER, levels, strict=True)) for area, levels in _MATRIX.items()
}


def levels_for(roles: list[str], area: Area) -> set[Level]:
    """Every level the user's roles grant on an area (a user may hold several roles)."""
    granted: set[Level] = set()
    for raw in roles:
        try:
            granted.add(PERMISSIONS[area][Role(raw)])
        except ValueError:
            continue
    return granted


def has_permission(roles: list[str], area: Area, needed: Level) -> bool:
    granted = levels_for(roles, area)
    if needed == Level.W:
        return Level.W in granted
    if needed == Level.A:
        # Approval: explicit A, or Admin (W on every area acts as superuser for approvals).
        return Level.A in granted or Role.ADMIN.value in roles
    return any(level >= needed for level in granted)

"""Permission matrix (BRD Section 4) as code (CORE-02, NFR-03)."""

import pytest

from app.core.permissions import Area, Level, Role, has_permission

R, W, A = Level.R, Level.W, Level.A

# Expected matrix copied from BRD Section 4; "-" means no access.
EXPECTED = {
    Area.SETTINGS: "W R - - - -",
    Area.KNOWLEDGE_BASE: "W W W R W R",
    Area.TENDERS: "W A W W W R",
    Area.REGULATORY: "W R W W R W",
    Area.ACCOUNTS: "W W W W R R",
    Area.ARCHITECT_ASSIST: "W A W R R -",
    Area.PRODUCT_LANE: "W A - W - W",
    Area.CONTENT: "W A R R - W",
    Area.ANALYTICS: "R R R R R R",
    Area.AUDIT: "R R - - - -",
}
ROLES = [
    Role.ADMIN,
    Role.DIRECTOR,
    Role.ARCHITECT,
    Role.BD_EXECUTIVE,
    Role.BID_COORDINATOR,
    Role.MARKETING,
]
CASES = [
    (area, role, cell)
    for area, row in EXPECTED.items()
    for role, cell in zip(ROLES, row.split(), strict=True)
]


@pytest.mark.parametrize(("area", "role", "cell"), CASES)
def test_matrix_matches_brd(area: Area, role: Role, cell: str) -> None:
    roles = [role.value]
    assert has_permission(roles, area, R) == (cell != "-")
    assert has_permission(roles, area, W) == (cell == "W")
    assert has_permission(roles, area, A) == (cell == "A" or role == Role.ADMIN)


def test_multiple_roles_combine() -> None:
    # Director (A on tenders) + Architect (W on tenders) can both write and approve.
    roles = ["director", "architect"]
    assert has_permission(roles, Area.TENDERS, W)
    assert has_permission(roles, Area.TENDERS, A)


def test_unknown_role_grants_nothing() -> None:
    assert not has_permission(["superuser"], Area.ANALYTICS, R)
    assert not has_permission([], Area.ANALYTICS, R)

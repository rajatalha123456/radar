"""NFR-03 hardening: every API endpoint checks login and role, found by walking the routes.

A new endpoint that forgets its role check fails here, without anyone writing a test for it.
"""

from app.core.route_audit import (
    HIDDEN_FROM_OPENAPI,
    PUBLIC,
    SELF_SERVICE,
    fill_path,
    list_routes,
    open_doors,
)
from app.main import app

ROUTES = list_routes(app)
_url = fill_path


def test_route_list_is_complete_and_allow_lists_are_real() -> None:
    assert len(ROUTES) > 150
    assert ("GET", "/api/v1/analytics/overview") in ROUTES
    assert set(ROUTES) >= (PUBLIC - HIDDEN_FROM_OPENAPI), PUBLIC - HIDDEN_FROM_OPENAPI - set(ROUTES)
    assert set(ROUTES) >= SELF_SERVICE, SELF_SERVICE - set(ROUTES)


def test_every_endpoint_needs_login(client) -> None:
    doors = open_doors(client, ROUTES)
    assert not doors, "\n".join(doors)


def test_role_less_user_is_refused_everywhere(make_user, login) -> None:
    """A user with no role may log in but reaches nothing except their own self-service."""
    client = login(make_user())
    leaks = []
    for method, path in ROUTES:
        if (method, path) in PUBLIC or (method, path) in SELF_SERVICE:
            continue
        resp = client.request(method, _url(path), json={})
        if resp.status_code != 403:
            leaks.append(f"{method} {path} -> {resp.status_code}")
    assert not leaks, "\n".join(leaks)


def test_file_download_needs_a_role(db, make_user, login) -> None:
    from app.services import file_service

    stored = file_service.save_generated(db, b"tender advert", "advert.txt", "text/plain")
    db.commit()
    nobody = login(make_user())
    assert nobody.get(f"/api/v1/files/{stored.id}").status_code == 403
    nobody.post("/api/v1/auth/logout")
    staff = login(make_user("marketing"))
    resp = staff.get(f"/api/v1/files/{stored.id}")
    assert resp.status_code == 200 and resp.content == b"tender advert"
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["content-disposition"].startswith("attachment")

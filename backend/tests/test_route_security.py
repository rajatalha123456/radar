"""NFR-03 hardening: every API endpoint checks login and role, found by walking the routes.

A new endpoint that forgets its role check fails here, without anyone writing a test for it.
"""

import re
import uuid

from app.main import app

# Endpoints that are public on purpose.
PUBLIC = {
    ("GET", "/health"),
    ("GET", "/api/v1/health"),
    ("POST", "/api/v1/auth/login"),
    ("POST", "/api/v1/auth/logout"),  # clears cookies; harmless without a session
    ("POST", "/api/v1/inbound/inquiry"),  # same, for e-mail and WhatsApp forwarders
    ("GET", "/api/v1/inbound/unsubscribe/{token}"),  # link in every outreach e-mail
    ("POST", "/api/v1/inbound/unsubscribe/{token}"),
}
# Endpoints any logged-in user may call, whatever their roles, each for a reason.
SELF_SERVICE = {
    ("GET", "/api/v1/auth/me"),
    ("POST", "/api/v1/auth/totp/setup"),
    ("POST", "/api/v1/auth/totp/enable"),
    ("POST", "/api/v1/auth/totp/disable"),
    ("POST", "/api/v1/auth/password"),
    ("PATCH", "/api/v1/users/me/booking-link"),
    ("PATCH", "/api/v1/users/me/notification-prefs"),
    ("GET", "/api/v1/notifications"),  # only the user's own
    ("GET", "/api/v1/notifications/unread-count"),
    ("POST", "/api/v1/notifications/{notification_id}/read"),
    ("POST", "/api/v1/notifications/read-all"),
    ("GET", "/api/v1/tasks"),  # without Accounts R: only tasks assigned to the user
    ("PATCH", "/api/v1/tasks/{task_id}"),  # the service refuses others' tasks
    # Reference data for pickers (no business records):
    ("GET", "/api/v1/users/directory"),
    ("GET", "/api/v1/sectors"),
    ("GET", "/api/v1/sectors/{sector_id}/owners"),
    ("GET", "/api/v1/account-types"),
    ("GET", "/api/v1/export/entities"),  # each export then checks its own area
}


def _routes() -> list[tuple[str, str]]:
    # FastAPI 0.16x includes routers lazily, so app.routes does not list them; the OpenAPI
    # document does. Only the two unsubscribe pages are hidden from it (public, see PUBLIC).
    paths = app.openapi()["paths"]
    return sorted(
        (method.upper(), path)
        for path, ops in paths.items()
        for method in ops
        if method in {"get", "post", "put", "patch", "delete"}
    )


def _url(path: str) -> str:
    def fill(match: re.Match[str]) -> str:
        name = match.group(1)
        return "tenders" if name == "entity" else str(uuid.uuid4())

    return re.sub(r"\{(\w+)(?::\w+)?\}", fill, path)


ROUTES = _routes()


def test_route_list_is_complete_and_allow_lists_are_real() -> None:
    assert len(ROUTES) > 150
    assert ("GET", "/api/v1/analytics/overview") in ROUTES
    hidden = {
        ("GET", "/api/v1/inbound/unsubscribe/{token}"),
        ("POST", "/api/v1/inbound/unsubscribe/{token}"),
    }
    assert (PUBLIC - hidden) <= set(ROUTES), PUBLIC - hidden - set(ROUTES)
    assert set(ROUTES) >= SELF_SERVICE, SELF_SERVICE - set(ROUTES)


def test_every_endpoint_needs_login(client) -> None:
    open_doors = []
    for method, path in ROUTES:
        if (method, path) in PUBLIC:
            continue
        resp = client.request(method, _url(path), json={})
        if resp.status_code != 401:
            open_doors.append(f"{method} {path} -> {resp.status_code}")
    assert not open_doors, "\n".join(open_doors)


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

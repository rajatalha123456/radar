"""The list of API routes and which of them are open on purpose (NFR-03, ENG-08).

Shared by the route security test and the pilot data-safety report, so both judge the same
rules. A new endpoint that is not listed here must check login and role.
"""

import re
import uuid
from typing import Any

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
    ("POST", "/api/v1/notifications/test-me"),  # ENG-06: a test alert to the user themselves
    ("POST", "/api/v1/feedback"),  # ENG-03: any user reports a problem
    ("POST", "/api/v1/usage/views"),  # ENG-04: the app reports the screen the user opened
    ("GET", "/api/v1/tasks"),  # without Accounts R: only tasks assigned to the user
    ("PATCH", "/api/v1/tasks/{task_id}"),  # the service refuses others' tasks
    # Reference data for pickers (no business records):
    ("GET", "/api/v1/users/directory"),
    ("GET", "/api/v1/sectors"),
    ("GET", "/api/v1/sectors/{sector_id}/owners"),
    ("GET", "/api/v1/account-types"),
    ("GET", "/api/v1/export/entities"),  # each export then checks its own area
}
HIDDEN_FROM_OPENAPI = {
    ("GET", "/api/v1/inbound/unsubscribe/{token}"),
    ("POST", "/api/v1/inbound/unsubscribe/{token}"),
}


def list_routes(app: Any) -> list[tuple[str, str]]:
    # FastAPI includes routers lazily, so app.routes does not list them; the OpenAPI
    # document does. Only the two unsubscribe pages are hidden from it (public, see PUBLIC).
    paths = app.openapi()["paths"]
    return sorted(
        (method.upper(), path)
        for path, ops in paths.items()
        for method in ops
        if method in {"get", "post", "put", "patch", "delete"}
    )


def fill_path(path: str) -> str:
    def fill(match: re.Match[str]) -> str:
        name = match.group(1)
        return "tenders" if name == "entity" else str(uuid.uuid4())

    return re.sub(r"\{(\w+)(?::\w+)?\}", fill, path)


def open_doors(client: Any, routes: list[tuple[str, str]]) -> list[str]:
    """Calls every non-public route without a login; returns those that did not answer 401."""
    found = []
    for method, path in routes:
        if (method, path) in PUBLIC:
            continue
        resp = client.request(method, fill_path(path), json={})
        if resp.status_code != 401:
            found.append(f"{method} {path} -> {resp.status_code}")
    return found

"""User management and role assignment with per-role API tests (CORE-02, NFR-03)."""

import pytest

ALL_ROLES = ["admin", "director", "architect", "bd_executive", "bid_coordinator", "marketing"]
NEW_USER = {
    "email": "new.person@novulabs.net",
    "name": "New Person",
    "password": "Strong-Password-123",
    "roles": ["bd_executive"],
}


def test_admin_creates_user_and_assigns_roles(as_role, client) -> None:
    as_role("admin")
    resp = client.post("/api/v1/users", json=NEW_USER)
    assert resp.status_code == 201, resp.text
    user_id = resp.json()["id"]
    patched = client.patch(
        f"/api/v1/users/{user_id}", json={"roles": ["architect", "bid_coordinator"]}
    )
    assert patched.status_code == 200
    assert patched.json()["roles"] == ["architect", "bid_coordinator"]
    listed = client.get("/api/v1/users", params={"role": "architect"}).json()
    assert [u["email"] for u in listed["items"]] == [NEW_USER["email"]]

    # The new user can log in with the assigned password.
    client.post("/api/v1/auth/logout")
    login = client.post(
        "/api/v1/auth/login", json={"email": NEW_USER["email"], "password": NEW_USER["password"]}
    )
    assert login.status_code == 200


@pytest.mark.parametrize("role", ALL_ROLES)
def test_create_user_permission_per_role(as_role, client, role: str) -> None:
    as_role(role)
    resp = client.post("/api/v1/users", json=NEW_USER)
    assert resp.status_code == (201 if role == "admin" else 403)


@pytest.mark.parametrize("role", ALL_ROLES)
def test_list_users_permission_per_role(as_role, client, role: str) -> None:
    as_role(role)
    expected = 200 if role in ("admin", "director") else 403
    assert client.get("/api/v1/users").status_code == expected


def test_duplicate_email_conflict(as_role, client) -> None:
    as_role("admin")
    client.post("/api/v1/users", json=NEW_USER)
    dup = client.post("/api/v1/users", json={**NEW_USER, "email": NEW_USER["email"].upper()})
    assert dup.status_code == 409


def test_invalid_role_rejected(as_role, client) -> None:
    as_role("admin")
    resp = client.post("/api/v1/users", json={**NEW_USER, "roles": ["king"]})
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "validation_error"


def test_weak_password_rejected(as_role, client) -> None:
    as_role("admin")
    assert client.post("/api/v1/users", json={**NEW_USER, "password": "short"}).status_code == 422


def test_admin_cannot_lock_self_out(as_role, client) -> None:
    _, admin = as_role("admin")
    r1 = client.patch(f"/api/v1/users/{admin.id}", json={"is_active": False})
    r2 = client.patch(f"/api/v1/users/{admin.id}", json={"roles": ["director"]})
    assert r1.status_code == r2.status_code == 400


def test_deactivated_user_session_stops_working(as_role, client, make_user, login, db) -> None:
    target = make_user("marketing")
    as_role("admin")
    client.patch(f"/api/v1/users/{target.id}", json={"is_active": False})
    client.post("/api/v1/auth/logout")
    resp = client.post(
        "/api/v1/auth/login", json={"email": target.email, "password": "Correct-Horse-Battery-9"}
    )
    assert resp.status_code == 401


def test_user_sets_own_notification_prefs(as_role, client) -> None:
    as_role("marketing")
    resp = client.patch(
        "/api/v1/users/me/notification-prefs",
        json={"telegram_chat_id": "42", "events": {"kb_doc_expiry": ["in_app", "telegram"]}},
    )
    assert resp.status_code == 200
    assert resp.json()["notification_prefs"]["telegram_chat_id"] == "42"
    bad = client.patch("/api/v1/users/me/notification-prefs", json={"events": {"x": ["pigeon"]}})
    assert bad.status_code == 422

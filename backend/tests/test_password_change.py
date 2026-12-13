"""Forced password change and no default password in production (review fix 2; CORE-02, NFR-01).

- The first admin (seed) and every user whose password an Admin set must choose their own at
  first login; until then the API answers only /auth/me, /auth/password and /auth/logout.
- The new password must differ from the current one and may not be a known default.
- In production, a known default or short ADMIN_PASSWORD stops the seed and the API start.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.core.config import admin_password_problem, get_settings
from app.models.core import User
from tests.conftest import PASSWORD

NEW = "My-Own-Password-2027"


def change(client, current: str, new: str):  # type: ignore[no-untyped-def]
    return client.post(
        "/api/v1/auth/password", json={"current_password": current, "new_password": new}
    )


def test_flagged_user_can_only_change_password_then_everything_works(
    client, make_user, login
) -> None:
    user = make_user("bd_executive", must_change_password=True)
    login(user)
    me = client.get("/api/v1/auth/me")
    assert me.status_code == 200 and me.json()["must_change_password"] is True
    for path in ("/api/v1/tenders", "/api/v1/accounts", "/api/v1/notifications/unread-count"):
        blocked = client.get(path)
        assert blocked.status_code == 403, path
        assert blocked.json()["error"]["code"] == "password_change_required"
    # Writes are refused too, not only reads.
    assert client.post("/api/v1/tasks", json={"title": "x"}).status_code == 403

    same = change(client, PASSWORD, PASSWORD)
    assert same.status_code == 400 and same.json()["error"]["code"] == "same_password"
    weak = change(client, PASSWORD, "Admin-Local-12345")
    assert weak.status_code == 400 and weak.json()["error"]["code"] == "weak_password"
    assert change(client, PASSWORD, NEW).status_code == 204

    assert client.get("/api/v1/auth/me").json()["must_change_password"] is False
    assert client.get("/api/v1/tenders").status_code == 200
    client.post("/api/v1/auth/logout")
    assert (
        client.post("/api/v1/auth/login", json={"email": user.email, "password": NEW}).status_code
        == 200
    )


def test_logout_works_while_flagged(client, make_user, login) -> None:
    login(make_user("architect", must_change_password=True))
    assert client.post("/api/v1/auth/logout").status_code == 204
    assert client.get("/api/v1/auth/me").status_code == 401


def test_admin_set_passwords_must_be_changed(as_role, client, db) -> None:
    _, admin = as_role("admin")
    created = client.post(
        "/api/v1/users",
        json={
            "email": "new.hire@novulabs.net",
            "name": "New Hire",
            "password": "Temp-Password-123",
            "roles": ["architect"],
        },
    )
    assert created.status_code == 201 and created.json()["must_change_password"] is True
    other = db.scalar(select(User).where(User.email == "new.hire@novulabs.net"))
    other.must_change_password = False
    db.commit()
    # A reset by the Admin is temporary again ...
    reset = client.patch(f"/api/v1/users/{other.id}", json={"password": "Another-Temp-123"})
    assert reset.json()["must_change_password"] is True
    # ... other changes leave the flag alone ...
    db.refresh(other)
    other.must_change_password = False
    db.commit()
    renamed = client.patch(f"/api/v1/users/{other.id}", json={"name": "New Name"})
    assert renamed.json()["must_change_password"] is False
    # ... and the Admin's own new password is their own.
    own = client.patch(f"/api/v1/users/{admin.id}", json={"password": "Admin-Own-Choice-99"})
    assert own.status_code == 200 and own.json()["must_change_password"] is False


def test_seeded_admin_must_change_password(db, monkeypatch, client) -> None:
    from app import seed

    settings = get_settings()
    monkeypatch.setattr(settings, "admin_email", "first.admin@novulabs.net")
    monkeypatch.setattr(settings, "admin_password", "Setup-Password-2027")
    assert seed.seed_admin(db) is None  # a set password is not printed
    admin = db.scalar(select(User).where(User.email == "first.admin@novulabs.net"))
    assert admin.must_change_password is True and admin.roles == ["admin"]
    login = client.post(
        "/api/v1/auth/login",
        json={"email": "first.admin@novulabs.net", "password": "Setup-Password-2027"},
    )
    assert login.status_code == 200 and login.json()["must_change_password"] is True
    assert client.get("/api/v1/users").status_code == 403


@pytest.mark.parametrize(
    ("password", "ok"),
    [
        (None, True),  # empty: the seed makes a random one and prints it once
        ("", True),
        ("Admin-Local-12345", False),  # the development default
        ("admin-local-12345", False),
        ("E2e-Password-12345", False),
        ("change-me-please-now", False),
        ("Short-1", False),
        ("A-Long-And-Unusual-Passphrase-7", True),
    ],
)
def test_admin_password_rules(password, ok) -> None:
    assert (admin_password_problem(password) is None) is ok


def test_production_refuses_a_default_admin_password(db, monkeypatch) -> None:
    from app import seed
    from app.main import create_app

    settings = get_settings()
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "app_secret_key", "x" * 48)
    monkeypatch.setattr(settings, "admin_email", "prod.admin@novulabs.net")
    monkeypatch.setattr(settings, "admin_password", "Admin-Local-12345")
    with pytest.raises(RuntimeError, match="known default"):
        create_app()
    with pytest.raises(SystemExit, match="known default"):
        seed.seed_admin(db)
    assert db.scalar(select(User).where(User.email == "prod.admin@novulabs.net")) is None
    # A strong one is accepted (and must still be changed at first login).
    monkeypatch.setattr(settings, "admin_password", "A-Long-And-Unusual-Passphrase-7")
    create_app()
    seed.seed_admin(db)
    admin = db.scalar(select(User).where(User.email == "prod.admin@novulabs.net"))
    assert admin is not None and admin.must_change_password is True

"""Login, sessions, TOTP, CSRF and login rate limiting (CORE-01, NFR-01)."""

import pyotp
from sqlalchemy import select

from app.core.security import CSRF_COOKIE, SESSION_COOKIE
from app.models.core import AuditLog
from tests.conftest import PASSWORD


def test_login_sets_httponly_cookie_and_me_works(client, make_user, db) -> None:
    user = make_user("admin")
    resp = client.post("/api/v1/auth/login", json={"email": user.email, "password": PASSWORD})
    assert resp.status_code == 200
    assert resp.json()["permissions"]["settings"] == ["W"]
    set_cookie = resp.headers.get_list("set-cookie")
    session_cookie = next(c for c in set_cookie if c.startswith(SESSION_COOKIE))
    assert "HttpOnly" in session_cookie and "SameSite=lax" in session_cookie
    csrf_cookie = next(c for c in set_cookie if c.startswith(CSRF_COOKIE))
    assert "HttpOnly" not in csrf_cookie

    me = client.get("/api/v1/auth/me")
    assert me.status_code == 200 and me.json()["email"] == user.email
    assert db.scalar(select(AuditLog).where(AuditLog.action == "login")) is not None


def test_password_is_argon2(make_user) -> None:
    assert make_user().password_hash.startswith("$argon2")


def test_wrong_password_rejected_with_error_format(client, make_user) -> None:
    user = make_user()
    resp = client.post("/api/v1/auth/login", json={"email": user.email, "password": "nope"})
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "invalid_credentials"


def test_inactive_user_cannot_login(client, make_user) -> None:
    user = make_user(is_active=False)
    resp = client.post("/api/v1/auth/login", json={"email": user.email, "password": PASSWORD})
    assert resp.status_code == 401


def test_rate_limit_five_attempts(client, make_user) -> None:
    user = make_user()
    for _ in range(5):
        r = client.post("/api/v1/auth/login", json={"email": user.email, "password": "bad"})
        assert r.status_code == 401
    r = client.post("/api/v1/auth/login", json={"email": user.email, "password": PASSWORD})
    assert r.status_code == 429
    assert r.json()["error"]["code"] == "too_many_requests"


def test_unauthenticated_requests_rejected(client) -> None:
    assert client.get("/api/v1/auth/me").status_code == 401
    assert client.get("/api/v1/users").status_code == 401


def test_logout_revokes_token(client, make_user, login) -> None:
    login(make_user())
    token = client.cookies.get(SESSION_COOKIE)
    assert client.post("/api/v1/auth/logout").status_code == 204
    client.cookies.set(SESSION_COOKIE, token)  # replaying the old cookie must fail
    assert client.get("/api/v1/auth/me").status_code == 401


def test_csrf_required_for_unsafe_methods(client, make_user, login) -> None:
    login(make_user("admin"))
    resp = client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": "wrong"})
    assert resp.status_code == 403
    assert resp.json()["error"]["code"] == "csrf_failed"


def test_totp_flow(client, make_user, login) -> None:
    user = make_user()
    login(user)
    setup = client.post("/api/v1/auth/totp/setup").json()
    totp = pyotp.TOTP(setup["secret"])
    assert client.post("/api/v1/auth/totp/enable", json={"code": "000000"}).status_code == 400
    assert client.post("/api/v1/auth/totp/enable", json={"code": totp.now()}).status_code == 204
    client.post("/api/v1/auth/logout")

    no_code = client.post("/api/v1/auth/login", json={"email": user.email, "password": PASSWORD})
    assert no_code.status_code == 401 and no_code.json()["error"]["code"] == "totp_required"
    ok = client.post(
        "/api/v1/auth/login",
        json={"email": user.email, "password": PASSWORD, "totp_code": totp.now()},
    )
    assert ok.status_code == 200 and ok.json()["totp_enabled"] is True


def test_totp_secret_not_stored_in_plain_text(client, make_user, login, db) -> None:
    user = make_user()
    login(user)
    secret = client.post("/api/v1/auth/totp/setup").json()["secret"]
    db.refresh(user)
    assert user.totp_secret and secret not in user.totp_secret


def test_change_password(client, make_user, login) -> None:
    user = make_user()
    login(user)
    bad = client.post(
        "/api/v1/auth/password",
        json={"current_password": "x", "new_password": "A-new-password-123"},
    )
    assert bad.status_code == 400
    ok = client.post(
        "/api/v1/auth/password",
        json={"current_password": PASSWORD, "new_password": "A-new-password-123"},
    )
    assert ok.status_code == 204
    client.post("/api/v1/auth/logout")
    assert (
        client.post(
            "/api/v1/auth/login", json={"email": user.email, "password": "A-new-password-123"}
        ).status_code
        == 200
    )

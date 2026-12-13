"""Settings (CORE-03) and audit log (CORE-05)."""

import pytest
from sqlalchemy import select

from app.models.core import AuditLog


def test_settings_defaults_and_update(as_role, client) -> None:
    as_role("admin")
    body = client.get("/api/v1/settings").json()
    assert body["values"]["thresholds"]["tender_alert_score"] == 70
    assert body["values"]["ai"]["provider_order"] == ["gemini", "groq"]
    assert body["secrets_configured"]["GEMINI_API_KEY"] is True

    resp = client.patch("/api/v1/settings", json={"thresholds": {"tender_alert_score": 75}})
    assert resp.status_code == 200
    values = resp.json()["values"]
    assert values["thresholds"]["tender_alert_score"] == 75
    assert values["thresholds"]["tender_digest_score"] == 40  # merged, not replaced


@pytest.mark.parametrize(
    "bad",
    [
        {"ai": {"gemini_api_key": "abc"}},
        {"notification_channels": {"telegram_token": "x"}},
        {"company_profile": {"smtp": {"password": "x"}}},
    ],
)
def test_secrets_rejected(as_role, client, bad) -> None:
    as_role("admin")
    resp = client.patch("/api/v1/settings", json=bad)
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "secret_in_settings"


def test_unknown_setting_rejected(as_role, client) -> None:
    as_role("admin")
    assert client.patch("/api/v1/settings", json={"nope": 1}).status_code == 400


@pytest.mark.parametrize(
    ("role", "read", "write"),
    [
        ("admin", 200, 200),
        ("director", 200, 403),
        ("architect", 403, 403),
        ("bd_executive", 403, 403),
        ("bid_coordinator", 403, 403),
        ("marketing", 403, 403),
    ],
)
def test_settings_permissions(as_role, client, role, read, write) -> None:
    as_role(role)
    assert client.get("/api/v1/settings").status_code == read
    assert client.patch("/api/v1/settings", json={"thresholds": {}}).status_code == write


def test_writes_are_audited_with_before_and_after(as_role, client, db) -> None:
    _, admin = as_role("admin")
    created = client.post(
        "/api/v1/users",
        json={
            "email": "audited@novulabs.net",
            "name": "Before",
            "password": "Strong-Password-123",
            "roles": [],
        },
    ).json()
    client.patch(f"/api/v1/users/{created['id']}", json={"name": "After"})

    rows = db.scalars(
        select(AuditLog).where(AuditLog.entity_id == created["id"]).order_by(AuditLog.at)
    ).all()
    assert [r.action for r in rows] == ["create", "update"]
    assert all(r.user_id == admin.id for r in rows)
    assert rows[0].after["password_hash"] == "***"  # secrets never copied into the log
    assert rows[1].before == {"name": "Before"} and rows[1].after == {"name": "After"}


def test_soft_delete_audited_as_delete(as_role, client, db) -> None:
    as_role("admin")
    item = client.post("/api/v1/kb/items", json={"type": "text_block", "title": "Temp"}).json()
    client.delete(f"/api/v1/kb/items/{item['id']}")
    actions = db.scalars(select(AuditLog.action).where(AuditLog.entity_id == item["id"])).all()
    assert "delete" in actions


@pytest.mark.parametrize(
    ("role", "status"),
    [
        ("admin", 200),
        ("director", 200),
        ("architect", 403),
        ("bd_executive", 403),
        ("bid_coordinator", 403),
        ("marketing", 403),
    ],
)
def test_audit_endpoint_permissions(as_role, client, role, status) -> None:
    as_role(role)
    resp = client.get("/api/v1/audit", params={"action": "login"})
    assert resp.status_code == status
    if status == 200:
        assert resp.json()["total"] >= 1

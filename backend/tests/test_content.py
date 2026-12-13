"""Content Studio (CS-01..CS-03): drafts from a regulatory item, an anonymised case study, a
product or an angle; the calendar idea -> draft -> approved -> published; approval by a
Director or Admin; "published" set by hand. Nothing is posted anywhere by the system.
"""

import json

from sqlalchemy import select

from app.models.content import ContentItem
from app.models.core import Notification
from app.models.kb import KBItem
from app.services import account_service, regulatory_service


def answer(fake_providers, *responses: str) -> None:
    for provider in fake_providers.values():
        provider.responses = list(responses)


def draft_json(**over: object) -> str:
    out = {
        "title": "SBP raises the CTR threshold",
        "body": "The State Bank has raised the CTR threshold. Banks must update their "
        "reporting rules before the deadline.",
        "hashtags": ["AML", "#Banking"],
        "call_to_action": "Talk to us about goAML reporting.",
    }
    out.update(over)
    return json.dumps(out)


def reg_item(db):  # type: ignore[no-untyped-def]
    item = regulatory_service.create_item(
        db,
        fields={"regulator": "SBP", "title": "CTR threshold raised", "ref_no": "BPRD CL 24"},
        raw_text="The CTR threshold is increased to rupees three million from 1 March.",
        source=None,
        hash_value=regulatory_service.dedupe_hash("t", None, "BPRD CL 24", "CTR"),
        origin="test",
    )
    db.commit()
    return item


def test_draft_from_regulatory_item_moves_through_calendar(
    db, fake_providers, as_role, make_user
) -> None:
    director = make_user("director")
    reg = reg_item(db)
    client, marketing = as_role("marketing")
    answer(fake_providers, draft_json())
    resp = client.post(
        "/api/v1/content",
        json={
            "type": "linkedin",
            "source_type": "regulatory",
            "source_id": str(reg.id),
            "planned_for": "2027-01-11",
            "generate": True,
        },
    )
    assert resp.status_code == 201, resp.text
    item_id = resp.json()["id"]
    item = client.get(f"/api/v1/content/{item_id}").json()
    assert item["status"] == "draft" and item["ai_status"] == "done"
    assert item["title"] == "CTR threshold raised"
    assert "Talk to us about goAML reporting." in item["body"]
    assert item["body"].endswith("#AML #Banking")
    prompt = json.dumps(fake_providers["gemini"].calls[-1]["prompt"])
    assert "BPRD CL 24" in prompt
    # Calendar
    cal = client.get("/api/v1/content/calendar?start=2027-01-01").json()
    assert [c["id"] for c in cal] == [item_id]
    # Marketing cannot approve; it asks a Director.
    assert client.post(f"/api/v1/content/{item_id}/approve").status_code == 403
    assert client.post(f"/api/v1/content/{item_id}/published", json={}).status_code == 409
    assert client.post(f"/api/v1/content/{item_id}/submit").status_code == 200
    assert db.scalar(
        select(Notification).where(
            Notification.user_id == director.id, Notification.type == "content_review"
        )
    )
    # A second browser session for the Director (as_role reuses one client).
    from app.main import app
    from tests.conftest import PASSWORD, ApiClient

    director_client = ApiClient(app)
    login_resp = director_client.post(
        "/api/v1/auth/login", json={"email": director.email, "password": PASSWORD}
    )
    assert login_resp.status_code == 200
    approved = director_client.post(f"/api/v1/content/{item_id}/approve").json()
    assert approved["status"] == "approved"
    # Editing approved text needs approval again.
    edited = client.patch(f"/api/v1/content/{item_id}", json={"body": approved["body"] + " "})
    assert edited.json()["status"] == "draft"
    director_client.post(f"/api/v1/content/{item_id}/approve")
    assert (
        client.post(
            f"/api/v1/content/{item_id}/published", json={"url": "http://insecure"}
        ).status_code
        == 400
    )
    done = client.post(
        f"/api/v1/content/{item_id}/published",
        json={"url": "https://www.linkedin.com/posts/x", "published_on": "2027-01-11"},
    ).json()
    assert done["status"] == "published"
    assert done["published_at"].startswith("2027-01-11")
    # Published content is kept as posted.
    assert client.patch(f"/api/v1/content/{item_id}", json={"body": "x"}).status_code == 409
    assert client.delete(f"/api/v1/content/{item_id}").status_code == 409


def test_case_study_is_anonymised_and_nda_refused(db, fake_providers, as_role) -> None:
    account_service.find_or_create(db, "Meezan Example Bank", type_slug="bank")
    case = KBItem(
        type="case_study",
        title="goAML for Meezan Example Bank",
        body="Meezan Example Bank went live with goAML reporting in 8 weeks.",
        attributes={"client": "Meezan Example Bank"},
    )
    nda = KBItem(type="case_study", title="Secret project", body="x", is_nda=True)
    db.add_all([case, nda])
    db.commit()
    client, _ = as_role("marketing")
    answer(fake_providers, draft_json(title="goAML in 8 weeks"))
    resp = client.post(
        "/api/v1/content",
        json={
            "type": "newsletter",
            "source_type": "case_study",
            "source_id": str(case.id),
            "generate": True,
        },
    )
    assert resp.status_code == 201, resp.text
    prompt = json.dumps(fake_providers["gemini"].calls[-1]["prompt"])
    assert "Meezan" not in prompt and "[CLIENT]" in prompt
    blocked = client.post(
        "/api/v1/content",
        json={"type": "newsletter", "source_type": "case_study", "source_id": str(nda.id)},
    )
    assert blocked.status_code == 409
    sources = client.get("/api/v1/content/sources?kind=case_study").json()
    assert [s["title"] for s in sources] == ["goAML for Meezan Example Bank"]


def test_manual_idea_needs_an_angle_and_waits_without_ai(db, as_role) -> None:
    client, _ = as_role("marketing")
    idea = client.post(
        "/api/v1/content", json={"type": "advisory", "title": "Budget 2027 tax changes"}
    ).json()
    assert idea["status"] == "idea"
    assert client.post(f"/api/v1/content/{idea['id']}/generate").status_code == 400
    client.patch(f"/api/v1/content/{idea['id']}", json={"brief": "What changes for IT firms"})
    # No AI answer scripted: the provider fails and the item records it instead of crashing.
    resp = client.post(f"/api/v1/content/{idea['id']}/generate")
    assert resp.status_code == 200
    item = db.scalar(select(ContentItem))
    db.refresh(item)
    assert item.ai_status in ("needs_review", "ai_unavailable", "pending")
    assert item.status == "idea"


def test_content_permissions(db, as_role) -> None:
    reader, _ = as_role("architect")
    assert reader.get("/api/v1/content").status_code == 200
    assert (
        reader.post("/api/v1/content", json={"type": "linkedin", "title": "x"}).status_code == 403
    )
    nobody, _ = as_role("bid_coordinator")
    assert nobody.get("/api/v1/content").status_code == 403
    director, _ = as_role("director")
    assert (
        director.post("/api/v1/content", json={"type": "linkedin", "title": "x"}).status_code == 403
    )

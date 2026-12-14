"""Account Map (AM-01..AM-11): accounts, CSV import and duplicates, merge, contacts, timeline,
pipeline with stage changes, tasks, warmth, next best action, mailbox logging and imports from
public lists of licensed institutions."""

import json
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from typing import Any

import httpx
import pytest
import respx
from sqlalchemy import func, select

from app.ai.providers import ProviderUnavailable
from app.models.accounts import Account, Contact, Interaction, Opportunity, Signal, Task
from app.models.core import Notification, Source
from app.models.mail import Mailbox
from app.services import (
    account_service,
    mailbox_service,
    pipeline_service,
    reg_crawl_service,
    sector_service,
    warmth_service,
)

ROLES = ["admin", "director", "architect", "bd_executive", "bid_coordinator", "marketing"]
WRITERS = {"admin", "director", "architect", "bd_executive"}


@pytest.mark.parametrize("role", ROLES)
def test_account_permissions(as_role, role) -> None:
    client, _ = as_role(role)
    assert client.get("/api/v1/accounts").status_code == 200
    resp = client.post("/api/v1/accounts", json={"name": f"Bank of {role}", "type": "bank"})
    assert resp.status_code == (201 if role in WRITERS else 403), resp.text


def test_account_crud_types_sectors_and_filters(as_role) -> None:
    client, user = as_role("bd_executive")
    resp = client.post(
        "/api/v1/accounts",
        json={
            "name": "Alpha Microfinance Bank",
            "type": "microfinance-bank",
            "sectors": ["banking-fintech"],
            "city": "Lahore",
            "tier": "A",
        },
    )
    assert resp.status_code == 201, resp.text
    account = resp.json()
    assert account["type"] == "microfinance-bank" and account["type_name"] == "Microfinance Bank"
    assert account["sectors"] == ["banking-fintech"] and account["owner_id"] == str(user.id)
    assert (
        client.post("/api/v1/accounts", json={"name": "alpha microfinance bank."}).status_code
        == 409
    )
    bad = client.post("/api/v1/accounts", json={"name": "X Co", "type": "unicorn"})
    assert bad.status_code == 400
    client.post(
        "/api/v1/accounts",
        json={"name": "City Hospital", "type": "hospital", "sectors": ["healthcare-pharma"]},
    )
    by_type = client.get("/api/v1/accounts", params={"type": "hospital"}).json()
    assert [a["name"] for a in by_type["items"]] == ["City Hospital"]
    by_sector = client.get("/api/v1/accounts", params={"sector": "banking-fintech"}).json()
    assert [a["name"] for a in by_sector["items"]] == ["Alpha Microfinance Bank"]
    patched = client.patch(f"/api/v1/accounts/{account['id']}", json={"type": "bank"}).json()
    assert patched["type"] == "bank"


def test_csv_import_fills_and_flags_duplicates(as_role, db) -> None:
    client, _ = as_role("director")
    account_service.find_or_create(db, "National Bank of Pakistan", type_slug="bank")
    db.commit()
    csv_text = (
        "Name,Type,City,Website,Sectors\n"
        "National Bank of Pakistan,bank,Karachi,https://www.nbp.com.pk,Banking and Fintech\n"
        "Nationall Bank of Pakistan,bank,Karachi,,\n"
        "Gamma Hospital,Hospital,Lahore,https://gamma.example,healthcare-pharma\n"
        ",bank,Quetta,,\n"
        "Delta Traders,Spaceship,Multan,,\n"
    )
    resp = client.post(
        "/api/v1/accounts/import", files={"file": ("a.csv", csv_text.encode(), "text/csv")}
    )
    assert resp.status_code == 200, resp.text
    report = resp.json()
    assert report["updated"] == 1  # NBP: city and website filled
    assert report["created"] == 3 and report["skipped"] == 1
    assert any("Unknown account type" in e["error"] for e in report["errors"])
    assert any("Nationall" in json.dumps(d) for d in report["possible_duplicates"]), report
    nbp = account_service.find_by_name(db, "National Bank of Pakistan")
    db.refresh(nbp)
    assert nbp.city == "Karachi" and nbp.website == "https://www.nbp.com.pk"
    pairs = client.get("/api/v1/accounts/duplicates").json()
    assert any(
        {p["a"]["name"], p["b"]["name"]}
        == {"National Bank of Pakistan", "Nationall Bank of Pakistan"}
        for p in pairs
    )


def test_merge_accounts_moves_everything(as_role, db) -> None:
    client, user = as_role("bd_executive")
    a = account_service.find_or_create(db, "Bank Alpha", type_slug="bank")
    b = account_service.find_or_create(db, "Bank Alpha Ltd", type_slug="bank")
    db.commit()
    contact = client.post(
        "/api/v1/contacts",
        json={
            "account_id": str(b.id),
            "name": "Sara Khan",
            "data_source": "Business card",
        },
    ).json()
    client.post("/api/v1/opportunities", json={"account_id": str(b.id), "title": "AML upgrade"})
    resp = client.post(
        "/api/v1/accounts/merge", json={"target_id": str(a.id), "source_ids": [str(b.id)]}
    )
    assert resp.status_code == 200, resp.text
    db.expire_all()
    assert db.get(Contact, contact["id"]).account_id == a.id
    assert db.scalar(select(Opportunity.account_id)) == a.id
    gone = db.get(Account, b.id)
    assert gone.deleted_at is not None and gone.merged_into_id == a.id
    # A tender from the merged agency name now links to the survivor.
    assert account_service.find_or_create(db, "Bank Alpha Ltd").id == a.id


def test_contacts_require_data_source_and_unique_email(as_role, db) -> None:
    client, _ = as_role("architect")
    acc = account_service.find_or_create(db, "Bank Beta", type_slug="bank")
    db.commit()
    base = {"account_id": str(acc.id), "name": "Ali Raza", "email": "Ali@Beta.example"}
    assert client.post("/api/v1/contacts", json=base).status_code == 422  # no data source
    ok = client.post(
        "/api/v1/contacts", json={**base, "data_source": "Website", "consent_status": "opted_out"}
    )
    assert ok.status_code == 201, ok.text
    assert ok.json()["email"] == "ali@beta.example" and ok.json()["do_not_contact"] is True
    dup = client.post("/api/v1/contacts", json={**base, "name": "A R", "data_source": "x y"})
    assert dup.status_code == 409


def test_contact_import(as_role, db) -> None:
    client, _ = as_role("director")
    account_service.find_or_create(db, "Bank Gamma", type_slug="bank")
    db.commit()
    csv_text = (
        "Name,Company,Email,Designation,Source\n"
        "Hina Ali,Bank Gamma,hina@gamma.example,CFO,LinkedIn (public profile)\n"
        "No Source,Bank Gamma,ns@gamma.example,CTO,\n"
    )
    report = client.post(
        "/api/v1/contacts/import", files={"file": ("c.csv", csv_text.encode(), "text/csv")}
    ).json()
    # A row without a source records the file it came from (NFR-04).
    assert report["created"] == 2 and report["errors"] == []
    no_source = db.scalar(select(Contact).where(Contact.email == "ns@gamma.example"))
    assert no_source.data_source == "csv import: c.csv"


def test_timeline_and_detail_show_interactions_and_signals(as_role, db) -> None:
    client, _ = as_role("bd_executive")
    acc = account_service.find_or_create(db, "Bank Delta", type_slug="bank")
    account_service.add_signal(
        db,
        acc,
        signal_type="tender",
        ref_type="tender",
        ref_id=acc.id,
        summary="Tender: AML system",
        score=80,
    )
    db.commit()
    contact = client.post(
        "/api/v1/contacts",
        json={
            "account_id": str(acc.id),
            "name": "Omar Sheikh",
            "data_source": "Event",
        },
    ).json()
    resp = client.post(
        "/api/v1/interactions",
        json={
            "account_id": str(acc.id),
            "contact_id": contact["id"],
            "type": "call",
            "subject": "Intro call",
            "body": "Discussed goAML.",
        },
    )
    assert resp.status_code == 201, resp.text
    items = client.get(f"/api/v1/accounts/{acc.id}/timeline").json()
    assert [i["kind"] for i in items] == ["interaction", "signal"]
    assert items[0]["contact_name"] == "Omar Sheikh" and items[1]["score"] == 80
    only_contact = client.get(
        f"/api/v1/accounts/{acc.id}/timeline", params={"contact_id": contact["id"]}
    ).json()
    assert len(only_contact) == 1
    detail = client.get(f"/api/v1/accounts/{acc.id}").json()
    assert detail["signals"][0]["signal_type"] == "tender" and detail["contact_count"] == 1


def test_pipeline_stages_totals_and_lost_reason(as_role, db) -> None:
    client, user = as_role("bd_executive")
    acc = account_service.find_or_create(db, "Bank Epsilon", type_slug="bank")
    db.commit()
    sector_service.set_sectors(db, "account", acc.id, ["banking-fintech"])
    db.commit()
    opp = client.post(
        "/api/v1/opportunities",
        json={
            "account_id": str(acc.id),
            "title": "CTR automation",
            "value": "1000000",
            "currency": "PKR",
            "source": "regulatory",
        },
    ).json()
    assert opp["probability"] == 10 and opp["sectors"] == ["banking-fintech"]
    moved = client.post(
        f"/api/v1/opportunities/{opp['id']}/stage", json={"stage": "proposal", "position": 1}
    ).json()
    assert moved["stage"] == "proposal" and moved["probability"] == 50
    lost = client.post(f"/api/v1/opportunities/{opp['id']}/stage", json={"stage": "lost"})
    assert lost.status_code == 400
    board = client.get("/api/v1/opportunities", params={"sector": "banking-fintech"}).json()
    assert board["totals"]["proposal"]["count"] == 1
    assert float(board["totals"]["proposal"]["weighted_PKR"]) == 500000
    # The move is on the account timeline (who moved it).
    notes = db.scalars(select(Interaction).where(Interaction.type == "note")).all()
    assert any("proposal" in (n.subject or "") for n in notes)


def test_tasks_assignee_edits_and_overdue_notice(as_role, make_user, login, db) -> None:
    client, boss = as_role("director")
    marketer = make_user("marketing")
    acc = account_service.find_or_create(db, "Bank Zeta", type_slug="bank")
    db.commit()
    task = client.post(
        "/api/v1/tasks",
        json={
            "title": "Prepare proposal",
            "assignee_id": str(marketer.id),
            "due_at": (datetime.now(UTC) - timedelta(hours=2)).isoformat(),
            "entity_type": "account",
            "entity_id": str(acc.id),
        },
    ).json()
    assert task["entity_label"] == "Bank Zeta" and task["overdue"] is True
    assert db.scalar(
        select(Notification).where(
            Notification.user_id == marketer.id, Notification.type == "task_assigned"
        )
    )
    sent = pipeline_service.notify_overdue(db)
    assert sent[0] == 1
    assert pipeline_service.notify_overdue(db)[1] == 0  # once per task and due date
    other = make_user("marketing")
    c2 = login(other)
    assert c2.patch(f"/api/v1/tasks/{task['id']}", json={"status": "done"}).status_code == 403
    c3 = login(marketer)  # the assignee may close it without Accounts W (D-87)
    mine = c3.get("/api/v1/tasks", params={"mine": True}).json()
    assert [t["id"] for t in mine["items"]] == [task["id"]]
    done = c3.patch(f"/api/v1/tasks/{task['id']}", json={"status": "done"}).json()
    assert done["status"] == "done" and done["completed_at"]


def test_warmth_score(db) -> None:
    acc = account_service.find_or_create(db, "Bank Eta", type_slug="bank")
    db.commit()
    now = datetime.now(UTC)
    for days in (1, 10):
        db.add(Interaction(account_id=acc.id, type="call", occurred_at=now - timedelta(days=days)))
    db.add(Opportunity(account_id=acc.id, title="Deal", stage="proposal"))
    db.add(Signal(account_id=acc.id, signal_type="tender", summary="x"))
    db.commit()
    parts = warmth_service.breakdown(db, acc, now)
    assert parts == {"recency": 40, "activity": 8, "pipeline": 10, "signals": 5}
    warmth_service.recalculate(db, now)
    db.refresh(acc)
    assert acc.warmth_score == 63


def test_next_best_action(as_role, db, fake_providers) -> None:
    client, _ = as_role("bd_executive")
    acc = account_service.find_or_create(db, "Bank Theta", type_slug="bank")
    secret = account_service.find_or_create(db, "Secret Bank", type_slug="bank")
    secret.confidential = True
    db.commit()
    client.post(
        "/api/v1/contacts",
        json={"account_id": str(acc.id), "name": "Farah Naz", "data_source": "Event"},
    )
    client.post(
        "/api/v1/interactions",
        json={
            "account_id": str(acc.id),
            "type": "meeting",
            "subject": "Met Farah Naz at the conference",
        },
    )
    fake_providers["gemini"].responses = [
        json.dumps(
            {
                "action": "Send the CTR automation note",
                "reason": "Recent meeting.",
                "channel": "email",
                "due_in_days": 2,
                "confidence": 0.7,
            }
        )
    ]
    assert client.post(f"/api/v1/accounts/{acc.id}/next-best-action").status_code == 202
    detail = client.get(f"/api/v1/accounts/{acc.id}").json()
    assert detail["next_best_action"]["action"] == "Send the CTR automation note"
    prompt = fake_providers["gemini"].calls[-1]["prompt"]
    assert "Farah Naz" not in prompt  # contact names are redacted before the AI call
    blocked = client.post(f"/api/v1/accounts/{secret.id}/next-best-action")
    assert blocked.status_code == 409


def test_next_best_action_reports_ai_failure(as_role, db, fake_providers) -> None:
    """Pilot bug: when every provider failed, the card only said "No suggestion yet"."""
    client, _ = as_role("bd_executive")
    acc = account_service.find_or_create(db, "Bank Iota", type_slug="bank")
    db.commit()
    fake_providers["gemini"].responses = [ProviderUnavailable("503")] * 3
    fake_providers["groq"].responses = [ProviderUnavailable("503")] * 3
    assert client.post(f"/api/v1/accounts/{acc.id}/next-best-action").status_code == 202
    detail = client.get(f"/api/v1/accounts/{acc.id}").json()
    assert detail["next_best_action"] is None
    problem = detail["next_best_action_problem"]
    assert problem["status"] == "waiting_quota"
    assert problem["error"].startswith("Re-queued until ")
    # A later suggestion hides the old failure.
    fake_providers["gemini"].responses = [
        json.dumps(
            {
                "action": "Call the CTO",
                "reason": "New tender.",
                "channel": "call",
                "due_in_days": 1,
                "confidence": 0.6,
            }
        )
    ]
    client.post(f"/api/v1/accounts/{acc.id}/next-best-action")
    detail = client.get(f"/api/v1/accounts/{acc.id}").json()
    assert detail["next_best_action"]["action"] == "Call the CTO"
    assert detail["next_best_action_problem"] is None


# ------------------------------------------------------------------ mailbox logging (AM-09)
def message(sender: str, to: str, subject: str, msg_id: str) -> bytes:
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = sender, to, subject
    msg["Message-ID"] = msg_id
    msg["Date"] = "Fri, 11 Dec 2026 10:00:00 +0500"
    msg.set_content("Please share the proposal.")
    return msg.as_bytes()


class FakeImap:
    def __init__(self, messages: dict[int, bytes]) -> None:
        self.messages = messages
        self.logins: list[tuple[str, str]] = []

    def login(self, user: str, password: str) -> Any:
        self.logins.append((user, password))
        return "OK", [b"Logged in"]

    def select(self, mailbox: str = "INBOX", readonly: bool = False) -> Any:
        return "OK", [str(len(self.messages)).encode()]

    def response(self, code: str) -> Any:
        return code, [b"7"]

    def uid(self, command: str, *args: Any) -> Any:
        if command == "search":
            criteria = args[-1]
            low = int(criteria.split()[1].split(":")[0]) if criteria.startswith("UID") else 1
            return "OK", [" ".join(str(u) for u in self.messages if u >= low).encode()]
        uid = int(args[0])
        return "OK", [(f"{uid} (BODY[] {{1}}".encode(), self.messages[uid]), b")"]

    def logout(self) -> Any:
        return "BYE", []


def test_mailbox_logs_known_contacts_once(db, monkeypatch, as_role) -> None:
    client, _ = as_role("admin")
    acc = account_service.find_or_create(db, "Bank Iota", type_slug="bank")
    db.add(
        Contact(account_id=acc.id, name="Nadia", email="nadia@iota.example", data_source="Email")
    )
    db.commit()
    resp = client.post(
        "/api/v1/mailboxes",
        json={
            "email": "info@novulabs.net",
            "imap_host": "imap.test",
            "secret_ref": "MAILBOX_INFO_PASSWORD",
        },
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["password_set"] is False
    assert (
        client.post(
            "/api/v1/mailboxes", json={"email": "x@novulabs.net", "secret_ref": "lower-case"}
        ).status_code
        == 400
    )
    box = db.get(Mailbox, resp.json()["id"])
    fake = FakeImap({5: message("old@iota.example", "info@novulabs.net", "Old", "<old@x>")})
    monkeypatch.setattr(mailbox_service, "connect", lambda host, port: fake)
    monkeypatch.setenv("MAILBOX_INFO_PASSWORD", "app-password")
    # First poll only records where to start: old mail is not imported in bulk.
    assert mailbox_service.poll_mailbox(db, box) == (0, 0)
    fake.messages.update(
        {
            6: message("Nadia <nadia@iota.example>", "info@novulabs.net", "Proposal?", "<m6@x>"),
            7: message("info@novulabs.net", "nadia@iota.example", "Re: Proposal?", "<m7@x>"),
            8: message("stranger@else.example", "info@novulabs.net", "Personal", "<m8@x>"),
        }
    )
    assert mailbox_service.poll_mailbox(db, box) == (3, 2)
    assert fake.logins[-1] == ("info@novulabs.net", "app-password")
    rows = db.scalars(select(Interaction).order_by(Interaction.subject)).all()
    assert [(r.subject, r.direction) for r in rows] == [
        ("Proposal?", "in"),
        ("Re: Proposal?", "out"),
    ]
    assert all(r.account_id == acc.id and r.type == "email" for r in rows)
    # Polling again logs nothing new; the same Message-ID is never stored twice.
    assert mailbox_service.poll_mailbox(db, box) == (0, 0)
    assert mailbox_service.log_message(db, box, fake.messages[6]) == []
    assert db.scalar(select(func.count()).select_from(Interaction)) == 2


def test_mailbox_errors_alert_admin_once(db, make_user, monkeypatch) -> None:
    admin = make_user("admin")
    db.add(
        Mailbox(
            email="sales@novulabs.net",
            imap_host="imap.test",
            username="sales",
            secret_ref="MAILBOX_SALES_PASSWORD",
        )
    )
    db.commit()
    monkeypatch.delenv("MAILBOX_SALES_PASSWORD", raising=False)
    mailbox_service.poll_all(db)
    mailbox_service.poll_all(db)
    box = db.scalar(select(Mailbox))
    assert "MAILBOX_SALES_PASSWORD" in box.last_error
    alerts = db.scalars(
        select(Notification).where(
            Notification.user_id == admin.id,
            Notification.type == "mailbox_error",
            Notification.channel == "in_app",
        )
    ).all()
    assert len(alerts) == 1


# ------------------------------------------------------------------ account lists (AM-02)
LIST_HTML = """
<table class="inst"><tr><th>#</th><th>Name</th><th>Website</th><th>City</th></tr>
<tr><td>1</td><td>Kappa Microfinance Bank Ltd</td><td><a href="https://kappa.example">site</a></td>
<td>Karachi</td></tr>
<tr><td>2</td><td>Lambda Microfinance Bank</td><td></td><td>Lahore</td></tr>
<tr><td>3</td><td>Kappa Microfinance Bank Ltd</td><td></td><td>Karachi</td></tr>
</table>
"""


@respx.mock
def test_account_list_source_imports_accounts(db) -> None:
    source = Source(
        module="account_list",
        name="Licensed MFBs",
        adapter_key="generic_account_list:mfb",
        base_url="https://regulator.example",
        config={
            "list_url": "/mfbs",
            "row_selector": "table.inst tr",
            "required_pattern": "[A-Za-z]",
            "regulator": "SBP",
            "fields": {
                "name": "td:nth-child(2)",
                "website": "td:nth-child(3) a::attr(href)",
                "city": "td:nth-child(4)",
            },
        },
        account_type_slugs=["microfinance-bank"],
    )
    db.add(source)
    db.flush()
    sector_service.set_sectors(db, "source", source.id, ["banking-fintech"])
    db.commit()
    respx.get("https://regulator.example/robots.txt").mock(return_value=httpx.Response(404))
    respx.get("https://regulator.example/mfbs").mock(
        return_value=httpx.Response(200, text=LIST_HTML, headers={"content-type": "text/html"})
    )
    assert reg_crawl_service.import_account_list(db, source) == (2, 2)
    kappa = account_service.find_by_name(db, "Kappa Microfinance Bank Ltd")
    account_service.decorate(db, [kappa])
    assert kappa.type == "microfinance-bank" and kappa.website == "https://kappa.example"
    assert kappa.regulator == "SBP" and kappa.sectors == ["banking-fintech"]
    assert reg_crawl_service.import_account_list(db, source) == (2, 0)


def test_tasks_are_listed_for_the_account(as_role, db) -> None:
    client, _ = as_role("bd_executive")
    acc = account_service.find_or_create(db, "Bank Mu", type_slug="bank")
    db.commit()
    client.post(
        "/api/v1/tasks",
        json={"title": "Call back", "entity_type": "account", "entity_id": str(acc.id)},
    )
    tasks = client.get(f"/api/v1/accounts/{acc.id}/tasks").json()
    assert [t["title"] for t in tasks] == ["Call back"]
    assert db.scalar(select(func.count()).select_from(Task)) == 1


def test_user_directory_for_pickers(as_role) -> None:
    client, user = as_role("marketing")
    people = client.get("/api/v1/users/directory").json()
    assert people == [{"id": str(user.id), "name": user.name, "email": user.email}]

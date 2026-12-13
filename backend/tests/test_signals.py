"""Private-sector signals (SG-01..SG-07), regulators for other sectors (RW-08) and KB coverage
(SEC-05). Page and feed fixtures were saved from the real sites; HTTP is mocked with respx and
AI answers come from scripted fake providers.
"""

import asyncio
import json
from datetime import date
from pathlib import Path

import httpx
import pytest
import respx
from sqlalchemy import func, select

from app.adapters.base import load_adapters
from app.adapters.http import Fetcher
from app.adapters.regulatory.generic_list import GenericRegulatoryAdapter
from app.adapters.signals.generic_list import GenericSignalListAdapter
from app.adapters.signals.rss import FeedError, GenericRssAdapter, keyword_match
from app.models.accounts import Account, Opportunity, ProductLead, Signal, Task
from app.models.core import Notification, Source
from app.models.kb import KBItem
from app.seed import REGULATORY_SOURCES, SIGNAL_SOURCES, seed_sources
from app.services import (
    account_service,
    sector_service,
    signal_crawl_service,
    signal_service,
    website_service,
)

FIXTURES = Path(__file__).parent / "fixtures"
FEED = "https://feeds.example.pk"
SITE = "acme.example.pk"


def score(**over) -> str:
    out = {
        "is_signal": True,
        "company": "Acme Foods",
        "city": "Lahore",
        "sector": "manufacturing",
        "account_type": None,
        "likely_need": "ERP",
        "opportunity_score": 82,
        "reason": "The company is opening two new plants and will need one system for them.",
        "opening_line": "Congratulations on the new plants.",
        "matched_capabilities": ["kb:invented:1"],
        "confidence": 0.8,
    }
    out.update(over)
    return json.dumps(out)


def answer(fake_providers, *responses: str) -> None:
    for provider in fake_providers.values():
        provider.responses = list(responses)


def calls(fake_providers) -> int:
    return sum(len(p.calls) for p in fake_providers.values())


def own_sector(db, slug: str, user) -> None:
    sector = sector_service.by_slug(db, [slug])[slug]
    sector_service.add_owner(db, sector, user.id)


# ------------------------------------------------------------------ RW-08 adapters
def _regulator(key: str) -> GenericRegulatoryAdapter:
    cfg = next(s for s in REGULATORY_SOURCES if s["adapter_key"] == f"generic_regulatory:{key}")
    return GenericRegulatoryAdapter(cfg["base_url"], cfg["config"], None)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("key", "fixture", "count", "title", "published"),
    [
        (
            "drap",
            "drap/list.html",
            10,
            "Registration of Products Containing Common Molecules",
            date(2026, 12, 11),
        ),
        ("pmdc", "pmdc/announcements.html", 167, "Admission Deadlines 2026-27", date(2026, 12, 7)),
        ("hec", "hec/announcements.html", 48, "Answer Keys", None),
        ("nepra", "nepra/news.html", 110, "Notice regarding Public Hearing", date(2026, 12, 11)),
        ("ogra", "ogra/hearings.html", 83, "Rescheduling of Public Hearing", date(2026, 5, 4)),
    ],
)
def test_other_regulator_pages_parse(
    key: str, fixture: str, count: int, title: str, published: date | None
) -> None:
    items = _regulator(key).parse_list(FIXTURES.joinpath(fixture).read_bytes())
    assert len(items) == count
    first = items[0]
    assert first.title is not None and first.title.startswith(title)
    assert first.url.startswith("https://")
    if published is None:
        assert first.published_at is None
    else:
        assert first.published_at is not None and first.published_at.date() == published


def test_drap_and_hec_detail_pages() -> None:
    drap = _regulator("drap")
    html = FIXTURES.joinpath("drap/detail.html").read_bytes()
    assert "Common Molecule" in drap.detail_text(html)
    assert drap.detail_attachments(html, "https://www.dra.gov.pk")[0].url.endswith(".pdf")
    hec = _regulator("hec").detail_text(FIXTURES.joinpath("hec/detail.html").read_bytes())
    assert "Answer Keys" in hec


def test_blocked_regulators_stay_disabled() -> None:
    by_key = {s["adapter_key"].split(":")[1]: s for s in REGULATORY_SOURCES}
    for key in ("drap", "pmdc", "hec", "nepra", "ogra"):
        assert by_key[key]["enabled"] and by_key[key]["sectors"]
    for key in ("pta", "moitt", "fbr", "secp", "fatf"):
        assert not by_key[key]["enabled"]


# ------------------------------------------------------------------ signal adapters (SG-01)
def _feed_adapter(config: dict | None = None, fetcher: Fetcher | None = None) -> GenericRssAdapter:
    return GenericRssAdapter(FEED, {"feed_url": "/feed/", **(config or {})}, fetcher)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("fixture", "count"), [("signals/propakistani.xml", 10), ("signals/techjuice.xml", 15)]
)
def test_real_feeds_parse(fixture: str, count: int) -> None:
    items = _feed_adapter().items_from(FIXTURES.joinpath(fixture).read_bytes())
    assert len(items) == count
    assert all(i.title and i.url.startswith("https://") and i.published_at for i in items)
    assert all("<" not in i.extra["summary"] for i in items)


def test_feed_keywords_and_word_boundaries() -> None:
    assert keyword_match("Bank launches an app", ["app"])
    assert not keyword_match("Apple harvest", ["app"])
    assert keyword_match("Expansion plans", ["expan*"])
    data = FIXTURES.joinpath("signals/techjuice.xml").read_bytes()
    assert _feed_adapter({"include_keywords": ["zzz-none"]}).items_from(data) == []


@pytest.mark.parametrize(
    "payload",
    [
        b'<?xml version="1.0"?><!DOCTYPE rss [<!ENTITY a "aaaa">]><rss/>',
        b'<?xml version="1.0"?>' + b" " * 5000 + b'<!ENTITY x SYSTEM "file:///etc/passwd">',
        b"<html>not a feed",
    ],
)
def test_feed_refuses_dtds_and_broken_xml(payload: bytes) -> None:
    with pytest.raises(FeedError):
        GenericRssAdapter.parse_feed(payload)


def test_signal_list_adapter_reads_company_and_city() -> None:
    config = {
        "signal_type": "hiring",
        "row_selector": "div.job",
        "fields": {
            "title": "h3",
            "url": "h3 a::attr(href)",
            "company": ".company",
            "city": ".city",
        },
        "include_keywords": ["developer"],
    }
    html = b"""<div class="job"><h3><a href="/j/1">Senior .NET developer</a></h3>
      <span class="company">Acme Foods</span><span class="city">Lahore</span></div>
      <div class="job"><h3><a href="/j/2">Driver</a></h3><span class="company">Beta</span></div>"""
    adapter = GenericSignalListAdapter("https://jobs.example.pk", config, None)  # type: ignore[arg-type]
    items = adapter.parse_list(html)
    assert [i.title for i in items] == ["Senior .NET developer"]
    assert "generic_signal_list" in load_adapters() and "generic_rss" in load_adapters()
    from app.adapters.base import RawDocument

    parsed = adapter.parse(RawDocument(item=items[0], content=b"", content_type="text/plain"))
    assert parsed.fields["company"] == "Acme Foods" and parsed.fields["city"] == "Lahore"
    assert parsed.fields["signal_type"] == "hiring"


# ---------------------------------------------------- crawl, score, alert (SG-02, SG-04, SG-05)
RSS = b"""<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Acme Foods announces two new plants</title><link>https://feeds.example.pk/a</link>
<pubDate>Fri, 11 Dec 2026 10:00:00 +0500</pubDate>
<description>The manufacturer is expanding its factory network.</description></item>
</channel></rss>"""


def signal_source(db) -> Source:
    source = Source(
        module="signal",
        name="Business feed",
        adapter_key="generic_rss:test",
        base_url=FEED,
        config={"feed_url": "/feed/", "signal_type": "growth"},
    )
    db.add(source)
    db.commit()
    return source


@respx.mock
def test_crawl_scores_links_and_alerts_once(db, fake_providers, make_user) -> None:
    owner = make_user("bd_executive")
    own_sector(db, "manufacturing", owner)
    respx.get(f"{FEED}/robots.txt").mock(return_value=httpx.Response(404))
    respx.get(f"{FEED}/feed/").mock(
        return_value=httpx.Response(200, content=RSS, headers={"content-type": "text/xml"})
    )
    source = signal_source(db)
    answer(fake_providers, score())

    assert signal_crawl_service.crawl_signal_source(db, source) == (1, 1)
    db.expire_all()
    signal = db.scalars(select(Signal)).one()
    assert signal.ai_status == "done" and signal.opportunity_score == 82
    assert signal.ai_details["dropped_citations"] == ["kb:invented:1"]
    account = db.get(Account, signal.account_id)
    assert account is not None and account.name == "Acme Foods" and account.city == "Lahore"
    assert sector_service.get_sectors(db, "account", account.id) == ["manufacturing"]
    task = db.scalars(select(Task).where(Task.entity_type == "signal")).one()
    assert task.assignee_id == owner.id and "Acme Foods" in task.title
    alerts = select(Notification).where(
        Notification.type == "signal_alert", Notification.channel == "in_app"
    )
    assert [n.user_id for n in db.scalars(alerts)] == [owner.id]

    # A second crawl stores nothing new and calls no AI.
    before = calls(fake_providers)
    assert signal_crawl_service.crawl_signal_source(db, source) == (1, 0)
    assert calls(fake_providers) == before
    assert db.scalar(select(func.count()).select_from(Signal)) == 1
    assert source.last_status == "ok"


def manual(db, **over) -> Signal:
    data = {"signal_type": "manual", "title": "Heard at an expo", "text": "New ERP needed"}
    data.update(over)
    signal = signal_service.create_signal(db, **data)
    signal_service.enqueue_ai(signal.id)
    db.refresh(signal)
    return signal


def test_low_score_and_non_signal(db, fake_providers, make_user) -> None:
    own_sector(db, "manufacturing", make_user("bd_executive"))
    answer(fake_providers, score(opportunity_score=45))
    low = manual(db, company="Acme Foods", title="Acme Foods visit")
    assert low.opportunity_score == 45 and low.alerted_at is None
    assert db.scalar(select(func.count()).select_from(Task)) == 0

    # A crawled item the AI rejects is kept, hidden, and creates no account.
    answer(fake_providers, score(is_signal=False, company="Ignored Ltd", opportunity_score=5))
    other = signal_service.create_signal(
        db, signal_type="news", title="Petrol prices change", text="Prices", origin="generic_rss"
    )
    signal_service.enqueue_ai(other.id)
    db.refresh(other)
    assert other.ai_status == "filtered_out" and other.account_id is None
    assert account_service.find_by_name(db, "Ignored Ltd") is None


def test_confidential_account_is_not_sent_to_ai(db, fake_providers) -> None:
    account = account_service.find_or_create(db, "Secret Bank", origin="manual")
    account.confidential = True
    db.commit()
    signal = manual(db, account=account)
    assert signal.ai_status == "needs_review" and calls(fake_providers) == 0


def test_invalid_ai_output_needs_review(db, fake_providers) -> None:
    answer(fake_providers, "not json", "not json", "not json", "not json")
    signal = manual(db)
    assert signal.ai_status == "needs_review" and signal.opportunity_score is None


# ------------------------------------------------------------------ inbox API (SG-06, SG-07)
def test_inbox_actions_end_to_end(db, fake_providers, as_role, make_user) -> None:
    own_sector(db, "manufacturing", make_user("bd_executive"))
    client, _ = as_role("bd_executive")
    answer(fake_providers, score())
    created = client.post(
        "/api/v1/signals",
        json={"title": "Acme Foods wants an ERP", "company_name": "Acme Foods", "city": "Lahore"},
    )
    assert created.status_code == 201, created.text
    first = created.json()
    assert first["opportunity_score"] == 82 and first["account_name"] == "Acme Foods"
    assert first["sectors"] == ["manufacturing"]
    duplicate = client.post(
        "/api/v1/signals",
        json={"title": "Acme Foods wants an ERP", "company_name": "Acme Foods", "city": "Lahore"},
    )
    assert duplicate.status_code == 409

    # Filters: sector, type, score, city and date.
    def total(query: str) -> int:
        return client.get(f"/api/v1/signals?{query}").json()["total"]

    assert total("sector=manufacturing&type=manual&min_score=80&city=lah") == 1
    assert total("sector=education") == 0
    assert total("min_score=90") == 0
    assert total("date_from=2030-01-01") == 0
    assert total("type=hiring") == 0

    opp = client.post(f"/api/v1/signals/{first['id']}/opportunity", json={"value": "900000"})
    assert opp.status_code == 201, opp.text
    assert opp.json()["status"] == "actioned" and opp.json()["opportunity_id"]
    stored = db.scalars(select(Opportunity)).one()
    assert stored.source == "signal" and stored.ref_type == "signal"
    again = client.post(f"/api/v1/signals/{first['id']}/opportunity", json={})
    assert again.status_code == 409

    product = KBItem(type="product", title="Novu ERP", body="ERP for factories")
    db.add(product)
    db.commit()
    assert client.get("/api/v1/signals/products").json()[0]["title"] == "Novu ERP"
    answer(fake_providers, score())
    second = client.post(
        "/api/v1/signals", json={"title": "Acme hiring", "company_name": "Acme Foods"}
    ).json()
    lane = client.post(
        f"/api/v1/signals/{second['id']}/product-lead", json={"product_kb_id": str(product.id)}
    )
    assert lane.status_code == 201, lane.text
    lead = db.scalars(select(ProductLead)).one()
    assert lead.fit_score == 82 and lead.account_id == stored.account_id

    answer(fake_providers, score())
    third = client.post(
        "/api/v1/signals", json={"title": "Acme again", "company_name": "Acme Foods"}
    ).json()
    on_list = client.post(
        f"/api/v1/signals/{third['id']}/product-lead", json={"product_kb_id": str(product.id)}
    )
    assert on_list.status_code == 409
    assert (
        client.post(f"/api/v1/signals/{third['id']}/dismiss", json={"reason": ""}).status_code
        == 422
    )
    dismissed = client.post(
        f"/api/v1/signals/{third['id']}/dismiss", json={"reason": "Already a client"}
    ).json()
    assert dismissed["status"] == "dismissed" and dismissed["dismiss_reason"] == "Already a client"
    assert total("status=dismissed") == 1
    assert total("status=new") == 0
    assert total("status=all") == 3
    assert client.post(f"/api/v1/signals/{third['id']}/reopen").json()["status"] == "new"

    # Every signal is on the account timeline (SG-05).
    timeline = client.get(f"/api/v1/accounts/{stored.account_id}/timeline").json()
    assert json.dumps(timeline).count("/signals?id=") >= 3


def test_link_account_is_required_before_actions(db, fake_providers, as_role) -> None:
    client, _ = as_role("bd_executive")
    answer(fake_providers, score(company=None, opportunity_score=50))
    signal = client.post("/api/v1/signals", json={"title": "A factory needs software"}).json()
    assert signal["account_id"] is None
    refused = client.post(f"/api/v1/signals/{signal['id']}/opportunity", json={})
    assert refused.status_code == 400 and "account" in refused.text.lower()
    linked = client.patch(
        f"/api/v1/signals/{signal['id']}/account", json={"company_name": "Gamma Mills"}
    ).json()
    assert linked["account_name"] == "Gamma Mills"


def test_signal_permissions(db, fake_providers, as_role) -> None:
    signal = signal_service.create_signal(db, signal_type="manual", title="A note", text="x")
    marketing, _ = as_role("marketing")
    assert marketing.get("/api/v1/signals").status_code == 200
    assert marketing.post("/api/v1/signals", json={"title": "Nope"}).status_code == 403
    assert (
        marketing.post(f"/api/v1/signals/{signal.id}/dismiss", json={"reason": "no"}).status_code
        == 403
    )
    coordinator, _ = as_role("bid_coordinator")
    refused = coordinator.post(
        f"/api/v1/signals/{signal.id}/product-lead", json={"product_kb_id": str(signal.id)}
    )
    assert refused.status_code == 403


# ------------------------------------------------------------------ website checker (SG-03)
GOOD = (
    b'<html><head><meta name="viewport" content="width=device-width"></head>'
    b"<body>&copy; 2026 Acme</body></html>"
)
OLD = (
    b'<html><head><meta name="generator" content="WordPress 4.9">'
    b'<script src="/js/jquery-1.8.3.min.js"></script></head>'
    b"<body>Copyright 2016 - 2019 Acme</body></html>"
)


def page(content: bytes) -> httpx.Response:
    return httpx.Response(200, content=content, headers={"content-type": "text/html"})


def check(website: str = SITE) -> dict:
    return asyncio.run(website_service.check(Fetcher(), website, date(2026, 12, 12)))


@respx.mock
def test_website_check_of_a_good_site() -> None:
    respx.get(f"https://{SITE}/robots.txt").mock(return_value=httpx.Response(404))
    respx.get(f"https://{SITE}/").mock(return_value=page(GOOD))
    result = check()
    assert result["issues"] == [] and result["https"] and result["viewport"]
    assert result["last_updated_year"] == 2026


@respx.mock
def test_website_check_finds_problems() -> None:
    respx.get(f"https://{SITE}/robots.txt").mock(return_value=httpx.Response(404))
    respx.get(f"http://{SITE}/robots.txt").mock(return_value=httpx.Response(404))
    respx.get(f"https://{SITE}/").mock(side_effect=httpx.ConnectError("refused"))
    respx.get(f"http://{SITE}/").mock(return_value=page(OLD))
    result = check(f"http://{SITE}")
    assert result["issues"] == ["no_https", "not_mobile", "stale", "outdated_tech"]
    assert result["last_updated_year"] == 2019
    assert "jQuery 1.x" in result["technologies"] and "WordPress 4.9" in result["technologies"]


@respx.mock
def test_website_check_respects_robots() -> None:
    respx.get(f"https://{SITE}/robots.txt").mock(
        return_value=httpx.Response(200, text="User-agent: *\nDisallow: /")
    )
    home = respx.get(f"https://{SITE}/").mock(return_value=page(OLD))
    result = check()
    assert result["skipped"] == "robots" and result["issues"] == [] and not home.called


@respx.mock
def test_monthly_job_creates_one_signal_per_account(db, fake_providers) -> None:
    respx.get(f"https://{SITE}/robots.txt").mock(return_value=httpx.Response(404))
    respx.get(f"https://{SITE}/").mock(return_value=page(OLD))
    account = account_service.find_or_create(db, "Acme Foods", origin="manual")
    account.website = SITE
    db.commit()
    answer(fake_providers, score(likely_need="website redesign", opportunity_score=55))

    assert website_service.run_all(db) == (1, 1)
    db.refresh(account)
    assert account.website_check["issues"] == ["not_mobile", "stale", "outdated_tech"]
    signal = db.scalars(select(Signal)).one()
    assert signal.signal_type == "website" and signal.account_id == account.id
    assert signal.opportunity_score == 55
    # Checked recently: skipped. Checked again by hand: no second signal this month.
    assert website_service.run_all(db) == (0, 0)
    website_service.check_account(db, account)
    assert db.scalar(select(func.count()).select_from(Signal)) == 1


def test_website_check_endpoint_needs_a_website(db, as_role) -> None:
    client, _ = as_role("bd_executive")
    account = account_service.find_or_create(db, "No Site Ltd", origin="manual")
    db.commit()
    response = client.post(f"/api/v1/accounts/{account.id}/website-check")
    assert response.status_code == 400


# ------------------------------------------------------------------ KB coverage (SEC-05)
def test_kb_coverage_warns_about_gaps(db, as_role) -> None:
    for item_type, slug in (("capability", "education"), ("product", "education")):
        item = KBItem(type=item_type, title=f"{slug} {item_type}", body="x")
        db.add(item)
        db.flush()
        sector_service.set_sectors(db, "kb_item", item.id, [slug])
    db.commit()
    client, _ = as_role("director")
    report = client.get("/api/v1/reports/kb-coverage").json()
    rows = {r["slug"]: r for r in report["sectors"]}
    assert rows["education"]["capabilities"] == 1 and rows["education"]["products"] == 1
    assert rows["education"]["warnings"] == ["No case study"]
    assert rows["banking-fintech"]["warnings"][0].startswith("No content")
    assert report["with_warnings"] == len(report["sectors"])


def test_seed_adds_signal_sources(db) -> None:
    seed_sources(db)
    sources = list(db.scalars(select(Source).where(Source.module == "signal")))
    assert {s.adapter_key for s in sources} == {s["adapter_key"] for s in SIGNAL_SOURCES}
    assert seed_sources(db) == 0

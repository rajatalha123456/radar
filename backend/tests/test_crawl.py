"""Crawling a source end to end with the real-page fixtures (TR-01..TR-03, TR-11, TR-13,
TR-14). HTTP is mocked with respx; no live website is called."""

from datetime import datetime
from pathlib import Path

import httpx
import pytest
import respx
from sqlalchemy import func, select

from app.adapters.tenders.common import PKT
from app.models.accounts import Account, Signal
from app.models.core import JobRun, Notification, Source, StoredFile
from app.models.tenders import Tender, TenderEvent, TenderFile
from app.services import crawl_service, job_service, tender_service

FIXTURES = Path(__file__).parent / "fixtures"
PPRA = "https://epms.ppra.gov.pk"
KP = "https://kppra.gov.pk"
LIST = FIXTURES.joinpath("ppra_epms/list_page1.html").read_text(encoding="utf-8")
DETAIL = FIXTURES.joinpath("ppra_epms/detail_TS0000082373E.html").read_text(encoding="utf-8")
ADVERT = FIXTURES.joinpath("ppra_epms/advert_TS0000082373E.pdf").read_bytes()
KP_LIST = FIXTURES.joinpath("kppra/list_page1.html").read_bytes()
KP_SCAN = FIXTURES.joinpath("kppra/advert_33681_scanned.pdf").read_bytes()

TITLES = {
    "TS0000082373E": "Solar System",
    "TS0000082413E": "Development of HRMIS software and web portal",
    "TS0000082368E": "NADRA SITE Office ( Acquiring the Rental Office Space )",
}


def detail_for(ref: str) -> str:
    return DETAIL.replace("TS0000082373E", ref).replace("Solar System", TITLES[ref])


@pytest.fixture
def queued_ai(monkeypatch) -> list:
    ids: list = []
    monkeypatch.setattr(tender_service, "enqueue_ai", ids.append)
    return ids


@pytest.fixture
def ppra_source(db) -> Source:
    source = Source(
        module="tender",
        name="Federal PPRA (EPMS)",
        adapter_key="ppra_epms",
        base_url=PPRA,
        config={"max_pages": 2},
    )
    db.add(source)
    db.commit()
    return source


def mock_ppra(list_html: str = LIST) -> dict:
    respx.get(f"{PPRA}/robots.txt").mock(return_value=httpx.Response(404))
    routes = {
        "page1": respx.get(f"{PPRA}/public/tenders/active-tenders", params={"page": "1"}).mock(
            return_value=httpx.Response(200, text=list_html, headers={"content-type": "text/html"})
        ),
        "page2": respx.get(f"{PPRA}/public/tenders/active-tenders", params={"page": "2"}).mock(
            return_value=httpx.Response(200, text="<html></html>")
        ),
        "pdf": respx.get(url__startswith=f"{PPRA}/pdf").mock(
            return_value=httpx.Response(
                200, content=ADVERT, headers={"content-type": "application/pdf"}
            )
        ),
    }
    for ref in TITLES:
        routes[ref] = respx.get(f"{PPRA}/public/tenders/tender-details/{ref}").mock(
            return_value=httpx.Response(
                200, text=detail_for(ref), headers={"content-type": "text/html"}
            )
        )
    return routes


@respx.mock
def test_crawl_creates_tenders_documents_and_accounts(db, ppra_source, queued_ai) -> None:
    routes = mock_ppra()
    found, new = crawl_service.crawl_source(db, ppra_source)

    assert (found, new) == (3, 3)
    tenders = {t.external_ref: t for t in db.scalars(select(Tender))}
    assert set(tenders) == set(TITLES)
    hr = tenders["TS0000082413E"]
    assert hr.title == TITLES["TS0000082413E"]
    assert hr.closing_at == datetime(2027, 1, 18, 13, 0, tzinfo=PKT)
    assert hr.origin == "ppra_epms" and hr.source_id == ppra_source.id
    assert hr.ai_status == "pending"
    # TR-03: documents of an IT tender are downloaded and their text extracted.
    files = db.scalars(select(TenderFile).where(TenderFile.tender_id == hr.id)).all()
    assert {f.kind for f in files} == {"advert", "document"}
    stored = db.get(StoredFile, files[0].file_id)
    assert stored.mime_type == "application/pdf" and stored.extracted_text
    assert "TENDER NOTICE" in hr.raw_text
    # The free keyword pre-filter skips document downloads for non-IT tenders.
    solar = tenders["TS0000082373E"]
    assert db.scalar(select(func.count()).where(TenderFile.tender_id == solar.id)) == 0
    # TR-13: the agency is linked to an account with a tender signal.
    account = db.get(Account, hr.account_id)
    assert account.name.startswith("Higher Education Commission (HEC)")
    assert account.origin == "tender_agency"
    assert db.scalar(select(Signal).where(Signal.ref_id == hr.id)).signal_type == "tender"
    # AI pipeline queued for every new tender; source health recorded.
    assert set(queued_ai) == {t.id for t in tenders.values()}
    assert ppra_source.last_status == "ok" and ppra_source.last_success_at is not None
    assert routes["page1"].called


@respx.mock
def test_second_crawl_deduplicates(db, ppra_source, queued_ai) -> None:
    routes = mock_ppra()
    crawl_service.crawl_source(db, ppra_source)
    detail_calls = routes["TS0000082413E"].call_count
    found, new = crawl_service.crawl_source(db, ppra_source)
    assert (found, new) == (3, 0)
    assert db.scalar(select(func.count()).select_from(Tender)) == 3
    assert routes["TS0000082413E"].call_count == detail_calls  # known tenders not re-fetched


def test_dedupe_hash_without_reference_uses_title_agency_and_date() -> None:
    closing = datetime(2027, 1, 18, 13, 0, tzinfo=PKT)
    a = tender_service.dedupe_hash(
        source_key="x", external_ref=None, title="ERP System", agency="HEC", closing_at=closing
    )
    b = tender_service.dedupe_hash(
        source_key="y", external_ref=None, title="ERP  system.", agency="hec", closing_at=closing
    )
    c = tender_service.dedupe_hash(
        source_key="x", external_ref="R-1", title="ERP System", agency="HEC", closing_at=closing
    )
    assert a == b != c


@respx.mock
def test_changed_closing_date_is_recorded_as_corrigendum(
    db, ppra_source, queued_ai, make_user, fake_channels
) -> None:
    mock_ppra()
    crawl_service.crawl_source(db, ppra_source)
    owner = make_user("bd_executive")
    tender = db.scalar(select(Tender).where(Tender.external_ref == "TS0000082413E"))
    tender.stage, tender.owner_id = "reviewing", owner.id
    db.commit()

    respx.clear()
    changed_list = LIST.replace("Jan 12, 2027", "Jan 25, 2027")  # its listing row
    changed_detail = detail_for("TS0000082413E").replace("January 18, 2027", "January 25, 2027")
    mock_ppra(changed_list)
    # Same pattern as mock_ppra's route: respx updates that route's response.
    respx.get(f"{PPRA}/public/tenders/tender-details/TS0000082413E").mock(
        return_value=httpx.Response(200, text=changed_detail, headers={"content-type": "text/html"})
    )
    crawl_service.crawl_source(db, ppra_source)

    db.refresh(tender)
    assert ppra_source.last_error is None
    assert tender.closing_at == datetime(2027, 1, 25, 13, 0, tzinfo=PKT)
    event = db.scalar(select(TenderEvent).where(TenderEvent.type == "corrigendum"))
    assert event.tender_id == tender.id
    assert event.data["changes"]["closing_at"]["new"].startswith("2027-01-25")
    titles = [
        n.title for n in db.scalars(select(Notification).where(Notification.user_id == owner.id))
    ]
    assert any(t.startswith("Corrigendum:") for t in titles)
    assert (owner.email, titles[0]) in fake_channels["email"]


@respx.mock
def test_source_failure_alerts_admin_and_records_health(
    db, ppra_source, make_user, queued_ai
) -> None:
    admin = make_user("admin")
    respx.get(f"{PPRA}/robots.txt").mock(return_value=httpx.Response(404))
    respx.get(f"{PPRA}/public/tenders/active-tenders").mock(return_value=httpx.Response(503))

    run = job_service.start_run(
        db, "tender_crawl", trigger="manual", params={"source_id": str(ppra_source.id)}
    )
    db.expire_all()
    run = db.get(JobRun, run.id)
    assert run.status == "failed" and "503" in run.error
    assert run.source_id == ppra_source.id
    source = db.get(Source, ppra_source.id)
    assert source.last_status == "failed"
    alerts = db.scalars(
        select(Notification).where(
            Notification.user_id == admin.id, Notification.type == "source_health"
        )
    ).all()
    assert alerts and alerts[0].title.startswith("Source crawl failed")


@respx.mock
def test_three_empty_runs_alert_admin_once(db, ppra_source, make_user, queued_ai) -> None:
    admin = make_user("admin")
    respx.get(f"{PPRA}/robots.txt").mock(return_value=httpx.Response(404))
    respx.get(f"{PPRA}/public/tenders/active-tenders").mock(
        return_value=httpx.Response(200, text="<html><table class='cb-rt'></table></html>")
    )
    for _ in range(4):
        crawl_service.crawl_source(db, ppra_source)
    assert ppra_source.consecutive_empty_runs == 4
    assert ppra_source.last_status == "empty"
    in_app = db.scalars(
        select(Notification).where(
            Notification.user_id == admin.id,
            Notification.type == "source_health",
            Notification.channel == "in_app",
        )
    ).all()
    assert len(in_app) == 1 and "no tenders 3 times" in in_app[0].title


@respx.mock
def test_kppra_crawl_downloads_scanned_advert(db, queued_ai) -> None:
    source = Source(
        module="tender",
        name="KPPRA",
        adapter_key="kppra",
        base_url=KP,
        config={"max_pages": 1, "always_download_documents": True},
    )
    db.add(source)
    db.commit()
    respx.get(f"{KP}/robots.txt").mock(return_value=httpx.Response(404))
    respx.get(f"{KP}/activetenders").mock(return_value=httpx.Response(200, content=KP_LIST))
    respx.get(url__startswith=f"{KP}/staff/force_download.php").mock(
        return_value=httpx.Response(
            200, content=KP_SCAN, headers={"content-type": "application/pdf"}
        )
    )
    found, new = crawl_service.crawl_source(db, source)
    assert (found, new) == (3, 3)
    tender = db.scalar(select(Tender).where(Tender.external_ref == "33677"))
    assert tender.agency_name == "Highway Division, Kohat"
    kinds = sorted(
        f.kind for f in db.scalars(select(TenderFile).where(TenderFile.tender_id == tender.id))
    )
    assert kinds == ["advert", "document"]


def test_keyword_prefilter_rules(db) -> None:
    assert crawl_service.matches_it_keywords(db, "Development of ERP software")
    assert crawl_service.matches_it_keywords(db, "Hiring of IT consultant")
    # Found by the end-to-end tests: spelled-out systems must reach the AI filter.
    assert crawl_service.matches_it_keywords(db, "HR management information system")
    assert crawl_service.matches_it_keywords(db, "Computerization of land records")
    # Lower-case "it" is an ordinary word, not the acronym.
    assert not crawl_service.matches_it_keywords(db, "Construction of road as it is required")
    assert not crawl_service.matches_it_keywords(db, "Supply of furniture and stationery")


def test_crawl_job_without_source_is_rejected(db) -> None:
    from app.core.errors import AppError

    with pytest.raises(AppError):
        job_service.start_run(db, "tender_crawl", trigger="manual")

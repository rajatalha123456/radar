"""Tender adapters against pages saved from the real sites (NFR-12, Section 13 rule 7) and the
polite fetcher (robots.txt, per-host delay, cache, user agent; C5, NFR-05). No live calls."""

import asyncio
import re
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
import respx

from app.adapters.base import USER_AGENT, RawDocument, load_adapters
from app.adapters.http import Fetcher, FetchError, RobotsDisallowed
from app.adapters.tenders.common import PKT, parse_amount, parse_datetime_text, percentage_note

FIXTURES = Path(__file__).parent / "fixtures"
PPRA = "https://epms.ppra.gov.pk"
KP = "https://kppra.gov.pk"


def fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def adapter(key: str, base: str, config: dict | None = None):
    return load_adapters()[key](base, config or {}, Fetcher())


# ------------------------------------------------------------------ PPRA EPMS (federal)
def test_ppra_list_page_parses_real_rows() -> None:
    items = adapter("ppra_epms", PPRA).parse_list(fixture("ppra_epms/list_page1.html"))
    assert [i.external_ref for i in items] == ["TS0000082373E", "TS0000082413E", "TS0000082368E"]
    first = items[0]
    assert first.title == "Solar System"
    assert first.url == f"{PPRA}/public/tenders/tender-details/TS0000082373E"
    assert first.published_at == datetime(2026, 12, 11, 0, 0, tzinfo=PKT)
    assert first.extra["closing_at"] == datetime(2027, 1, 18, 13, 0, tzinfo=PKT)
    assert first.extra["agency_name"] == "Higher Education Commission (HEC)"
    assert first.extra["reference_no"] == "P231804"
    assert first.extra["city"] == "Lahore - Pakistan"


def test_ppra_detail_page_parses_fields_and_documents() -> None:
    a = adapter("ppra_epms", PPRA)
    item = a.parse_list(fixture("ppra_epms/list_page1.html"))[0]
    parsed = a.parse(RawDocument(item, fixture("ppra_epms/detail_TS0000082373E.html"), "text/html"))
    f = parsed.fields
    assert f["external_ref"] == "TS0000082373E"
    assert f["title"] == "Solar System"
    assert f["agency_name"].startswith("Higher Education Commission (HEC) - School of Biological")
    assert f["reference_no"] == "P231804"
    assert f["closing_at"] == datetime(2027, 1, 18, 13, 0, tzinfo=PKT)
    assert f["opening_at"] == datetime(2027, 1, 18, 14, 0, tzinfo=PKT)
    assert f["bid_security"] == Decimal("299999.95")
    assert f["method"] == "Single Stage-Two Envelope / Competitive Bidding"
    assert f["contact"]["email"] == "gulnayabsbs@gmail.com"
    assert f["location"] == "Lahore"
    assert {a.kind for a in parsed.attachments} == {"advert", "document"}
    assert all(x.url.startswith(f"{PPRA}/pdf?file=") for x in parsed.attachments)
    assert "Procurement Procedure: Single Stage-Two Envelope" in parsed.text


@respx.mock
def test_ppra_fetch_list_reads_pages_until_older_than_since(redis) -> None:
    respx.get(f"{PPRA}/robots.txt").mock(return_value=httpx.Response(404))
    page1 = respx.get(f"{PPRA}/public/tenders/active-tenders", params={"page": "1"}).mock(
        return_value=httpx.Response(200, content=fixture("ppra_epms/list_page1.html"))
    )
    page2 = respx.get(f"{PPRA}/public/tenders/active-tenders", params={"page": "2"}).mock(
        return_value=httpx.Response(200, content=b"<html><table class='cb-rt'></table></html>")
    )
    a = adapter("ppra_epms", PPRA, {"max_pages": 3})
    items = asyncio.run(a.fetch_list(since=None))
    assert len(items) == 3 and page1.called and page2.called

    page1.reset()
    page2.reset()
    since = datetime(2027, 6, 1, tzinfo=PKT)  # every listed tender is older
    asyncio.run(a.fetch_list(since=since))
    assert page1.called and not page2.called


# ------------------------------------------------------------------ KPPRA (Khyber Pakhtunkhwa)
def test_kppra_list_page_parses_rows_and_links() -> None:
    a = adapter("kppra", KP)
    items = a.parse_list(fixture("kppra/list_page1.html"))
    assert [i.external_ref for i in items] == ["33681", "33677", "33674"]
    second = items[1]
    assert second.title == "Tender for works etc (see details in file)"
    assert second.extra["agency_name"] == "Highway Division, Kohat"
    assert second.extra["closing_at"] == datetime(2026, 12, 28, 23, 59, tzinfo=PKT)
    kinds = [x.kind for x in second.extra["attachments"]]
    assert kinds == ["advert", "document"]
    assert second.url == f"{KP}/staff/force_download.php?file=dept/upload/1796979744hdkohat.pdf"
    assert items[0].extra["bidding_documents_note"] == "Can be obtained from the P.E office"
    assert items[0].extra["corrigenda"] == []


def test_kppra_parse_applies_latest_corrigendum_date() -> None:
    a = adapter("kppra", KP)
    item = a.parse_list(fixture("kppra/list_page1.html"))[0]
    item.extra["corrigenda"] = [
        {
            "description": "Closing date extended",
            "closing_at": datetime(2027, 1, 5, 23, 59, tzinfo=PKT),
            "url": f"{KP}/staff/force_download.php?file=c.pdf",
        }
    ]
    parsed = a.parse(asyncio.run(a.fetch_detail(item)))
    assert parsed.fields["closing_at"] == datetime(2027, 1, 5, 23, 59, tzinfo=PKT)
    assert [x.kind for x in parsed.attachments] == ["advert", "corrigendum"]
    assert "Corrigendum: Closing date extended" in parsed.text


def test_kppra_corrigendum_rows_are_read_from_the_hidden_section() -> None:
    row = (
        "<tr><td>33681</td><td>Date extended</td><td>05-Jan-2027</td><td>15-Dec-2026</td>"
        '<td><a href="staff/c1.pdf">x</a></td></tr>'
    )
    html = re.sub(
        r"(<th>Download</th>\s*</tr>)(\s*</table>)",
        lambda m: m.group(1) + row + m.group(2),
        fixture("kppra/list_page1.html").decode(),
        count=1,
    )
    items = adapter("kppra", KP).parse_list(html)
    assert len(items) == 3
    assert items[0].extra["corrigenda"][0]["closing_at"] == datetime(2027, 1, 5, 23, 59, tzinfo=PKT)
    assert items[0].extra["corrigenda"][0]["url"] == f"{KP}/staff/c1.pdf"


def test_kppra_next_page_link() -> None:
    a = adapter("kppra", KP)
    assert a._next_page(fixture("kppra/list_page1.html"), 2) == (
        f"{KP}/activetenders.php/?&sort=&order=&&p=2"
    )
    assert a._next_page(fixture("kppra/list_page1.html"), 9) is None


# ------------------------------------------------------------------ generic table (TR-01)
GENERIC = {
    "list_url": "/activetenders",
    "row_selector": "table.custom-table tr",
    "required_field": "external_ref",
    "required_pattern": r"^\d+$",
    "fields": {
        "external_ref": "td:nth-child(1)",
        "title": "td:nth-child(2)",
        "agency_name": "td:nth-child(3)",
        "published_at": "td:nth-child(4)",
        "closing_at": "td:nth-child(5)",
    },
    "attachments": {"advert": "td:nth-child(6) a::attr(href)"},
}


def test_generic_table_adapter_is_configured_without_code() -> None:
    a = adapter("generic_table", KP, GENERIC)
    items = a.parse_list(fixture("kppra/list_page1.html"))
    assert [i.external_ref for i in items] == ["33681", "33677", "33674"]
    parsed = a.parse(asyncio.run(a.fetch_detail(items[2])))
    assert parsed.fields["title"] == "Rent out of Pharmacy shop in Women University, Swabi"
    assert parsed.fields["closing_at"] == datetime(2026, 12, 28, 23, 59, tzinfo=PKT)
    assert parsed.fields["published_at"] == datetime(2026, 12, 11, 0, 0, tzinfo=PKT)
    assert parsed.attachments[0].kind == "advert"


# ------------------------------------------------------------------ helpers
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("January 18, 2027 at 01:00 PM", datetime(2027, 1, 18, 13, 0, tzinfo=PKT)),
        ("28-Dec-2026", datetime(2026, 12, 28, 23, 59, tzinfo=PKT)),
        ("2026-12-30", datetime(2026, 12, 30, 23, 59, tzinfo=PKT)),
        ("not a date", None),
    ],
)
def test_date_parsing(text: str, expected: datetime | None) -> None:
    assert parse_datetime_text(text) == expected


def test_amount_parsing() -> None:
    assert parse_amount("Rs. 1,250,000/-") == Decimal("1250000")
    assert parse_amount("299,999.95") == Decimal("299999.95")
    assert parse_amount("--") is None


# ------------------------------------------------------------------ polite fetcher (NFR-05)
@respx.mock
def test_fetcher_respects_robots_txt(redis) -> None:
    respx.get("https://site.test/robots.txt").mock(
        return_value=httpx.Response(
            200, text="User-agent: *\nDisallow: /private\n", headers={"content-type": "text/plain"}
        )
    )
    ok = respx.get("https://site.test/public").mock(return_value=httpx.Response(200, text="hi"))
    blocked = respx.get("https://site.test/private/x").mock(return_value=httpx.Response(200))
    f = Fetcher()
    assert asyncio.run(f.get("https://site.test/public")).text == "hi"
    with pytest.raises(RobotsDisallowed):
        asyncio.run(f.get("https://site.test/private/x"))
    assert ok.called and not blocked.called
    assert ok.calls[0].request.headers["user-agent"] == USER_AGENT


@respx.mock
def test_fetcher_waits_between_requests_to_one_host(redis, instant_crawl_waits) -> None:
    respx.get("https://site.test/robots.txt").mock(return_value=httpx.Response(404))
    respx.get(url__regex=r"https://site\.test/p\d").mock(return_value=httpx.Response(200))
    f = Fetcher(rate_limit_seconds=1)  # raised to the 3-second minimum
    for n in range(3):
        asyncio.run(f.get(f"https://site.test/p{n}", cache=False))
    assert f.rate_limit_seconds == 3
    assert len(instant_crawl_waits) >= 3
    assert all(0 < w <= 3 for w in instant_crawl_waits)


@respx.mock
def test_fetcher_caches_html_pages(redis) -> None:
    respx.get("https://site.test/robots.txt").mock(return_value=httpx.Response(404))
    page = respx.get("https://site.test/page").mock(
        return_value=httpx.Response(200, text="<p>x</p>", headers={"content-type": "text/html"})
    )
    f = Fetcher()
    asyncio.run(f.get("https://site.test/page"))
    asyncio.run(f.get("https://site.test/page"))
    assert page.call_count == 1


@respx.mock
def test_fetcher_raises_on_http_errors(redis) -> None:
    respx.get("https://site.test/robots.txt").mock(return_value=httpx.Response(404))
    respx.get("https://site.test/gone").mock(return_value=httpx.Response(500))
    with pytest.raises(FetchError):
        asyncio.run(Fetcher().get("https://site.test/gone", cache=False))


def test_pinned_certificate_mismatch_is_refused(monkeypatch) -> None:
    """A pinned source sends nothing unless the server shows exactly the pinned certificate."""
    sent: list[str] = []

    class FakeSock:
        def getpeercert(self, binary_form: bool = False) -> bytes:
            return b"some other certificate"

    class FakeConn:
        def __init__(self, *a, **k) -> None:
            self.sock = FakeSock()

        def connect(self) -> None:
            pass

        def request(self, *a, **k) -> None:
            sent.append("request")

        def close(self) -> None:
            pass

    monkeypatch.setattr("app.adapters.http.http.client.HTTPSConnection", FakeConn)
    f = Fetcher(tls_pin_sha256="AB:" * 31 + "AB", respect_robots=False)
    with pytest.raises(FetchError, match="does not match"):
        asyncio.run(f.get("https://pinned.test/x", cache=False))
    assert sent == []


def test_percentage_is_not_an_amount() -> None:
    """Pilot bug: a bid security of "2% of bid value" was read as PKR 2."""
    assert parse_amount("2% of bid value") is None
    assert percentage_note("  2% of bid value ") == "2% of bid value"
    assert parse_amount("Rs. 50,000/-") == Decimal("50000")
    assert percentage_note("Rs. 50,000/-") is None

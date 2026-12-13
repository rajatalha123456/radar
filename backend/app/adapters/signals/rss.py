"""Generic RSS/Atom feed adapter for private-sector signals (SG-01, SG-02).

Feeds are published for automated reading, so a feed is the politest way to follow a news site.
Only the feed is read: the headline, link, date and the feed's own short summary. Articles are
never downloaded or copied (see docs/ADAPTERS.md for the sources whose terms allow this).

Example config:
    {
        "feed_url": "/feed/",
        "signal_type": "growth",
        "source_name": "ProPakistani",
        "include_keywords": ["funding", "expansion", "launch", "acquires"],
        "max_items": 30
    }
"""

import re
import xml.etree.ElementTree as ET  # noqa: S405 - DTDs are refused before parsing (see _parse)
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any, ClassVar
from urllib.parse import urljoin

from app.adapters.base import BaseAdapter, ListItem, ParsedItem, RawDocument, register
from app.adapters.tenders.common import clean, find_date, html, node_text, pkt_datetime

SIGNAL_TYPES = ("hiring", "website", "growth", "directory", "news")
MAX_SUMMARY = 2000
ATOM = "{http://www.w3.org/2005/Atom}"


class FeedError(ValueError):
    pass


def _plain(value: str | None) -> str | None:
    """Feed summaries often hold HTML; keep the text only."""
    if not value:
        return None
    if "<" in value:
        tree = html(value)
        return node_text(tree.body) if tree.body is not None else clean(value)
    return clean(value)


def _date(value: str | None) -> datetime | None:
    text = clean(value)
    if not text:
        return None
    try:
        parsed = parsedate_to_datetime(text)  # RSS: RFC 822
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    except (TypeError, ValueError):
        pass
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))  # Atom: ISO 8601
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    except ValueError:
        return pkt_datetime(find_date(text), start_of_day=True)


def keyword_match(text: str, keywords: list[str]) -> bool:
    """Whole-word, case-insensitive match of any keyword (a trailing * allows any ending)."""
    for k in keywords:
        k = k.strip()
        if not k:
            continue
        stem = re.escape(k.rstrip("*"))
        pattern = rf"\b{stem}\w*\b" if k.endswith("*") else rf"\b{stem}\b"
        if re.search(pattern, text, re.I):
            return True
    return False


@register
class GenericRssAdapter(BaseAdapter):
    key = "generic_rss"
    module = "signal"
    name = "RSS or Atom news feed (configured by the Admin)"
    config_help: ClassVar[dict[str, str]] = {
        "feed_url": "Path or URL of the feed. Default: the base URL.",
        "signal_type": "growth (default), hiring, directory or news.",
        "source_name": "Name shown on each signal, e.g. ProPakistani.",
        "include_keywords": "Keep only items whose title or summary has one of these words "
        "(a trailing * matches any ending, e.g. expan*). Empty keeps all.",
        "exclude_keywords": "Drop items with any of these words.",
        "max_items": "Newest items to read per run. Default 30.",
    }

    @staticmethod
    def parse_feed(content: bytes | str) -> list[dict[str, Any]]:
        data = content.encode() if isinstance(content, str) else content
        head = data[:4096].lower()
        # No DTDs: this blocks entity-expansion and external-entity tricks before parsing.
        if b"<!doctype" in head or b"<!entity" in data.lower():
            raise FeedError("Feeds with a DTD are not accepted")
        try:
            root = ET.fromstring(data)  # noqa: S314 - DTDs refused above
        except ET.ParseError as exc:
            raise FeedError(f"Not a valid feed: {exc}") from exc
        out: list[dict[str, Any]] = []
        if root.tag == f"{ATOM}feed":
            for e in root.findall(f"{ATOM}entry"):
                link = e.find(f"{ATOM}link[@rel='alternate']") or e.find(f"{ATOM}link")
                out.append(
                    {
                        "title": clean(e.findtext(f"{ATOM}title")),
                        "url": link.get("href") if link is not None else None,
                        "published": e.findtext(f"{ATOM}published") or e.findtext(f"{ATOM}updated"),
                        "summary": e.findtext(f"{ATOM}summary") or e.findtext(f"{ATOM}content"),
                        "categories": [c.get("term") for c in e.findall(f"{ATOM}category")],
                    }
                )
            return out
        for e in root.iter("item"):
            out.append(
                {
                    "title": clean(e.findtext("title")),
                    "url": clean(e.findtext("link")) or clean(e.findtext("guid")),
                    "published": e.findtext("pubDate")
                    or e.findtext("{http://purl.org/dc/elements/1.1/}date"),
                    "summary": e.findtext("description"),
                    "categories": [clean(c.text) for c in e.findall("category") if c.text],
                }
            )
        return out

    def items_from(self, content: bytes | str) -> list[ListItem]:
        include = list(self.config.get("include_keywords") or [])
        exclude = list(self.config.get("exclude_keywords") or [])
        base = self.base_url + "/"
        items: list[ListItem] = []
        seen: set[str] = set()
        for entry in self.parse_feed(content):
            title = entry["title"]
            url = urljoin(base, entry["url"]) if entry["url"] else None
            if not title or not url or url in seen:
                continue
            summary = (_plain(entry["summary"]) or "")[:MAX_SUMMARY]
            text = f"{title} {summary} {' '.join(c for c in entry['categories'] if c)}"
            if include and not keyword_match(text, include):
                continue
            if exclude and keyword_match(text, exclude):
                continue
            seen.add(url)
            items.append(
                ListItem(
                    url=url,
                    title=title,
                    published_at=_date(entry["published"]),
                    extra={"summary": summary, "categories": [c for c in entry["categories"] if c]},
                )
            )
        return items[: int(self.config.get("max_items", 30))]

    async def fetch_list(self, since: datetime | None) -> list[ListItem]:
        url = urljoin(self.base_url + "/", str(self.config.get("feed_url") or ""))
        res = await self.fetcher.get(url, cache=False)
        return self.items_from(res.content)

    async def fetch_detail(self, item: ListItem) -> RawDocument:
        # The article is not downloaded: the feed's own summary is all we keep.
        return RawDocument(item=item, content=b"", content_type="text/plain")

    def parse(self, raw: RawDocument) -> ParsedItem:
        item = raw.item
        signal_type = str(self.config.get("signal_type") or "growth")
        fields: dict[str, Any] = {
            "title": item.title,
            "url": item.url,
            "published_at": item.published_at,
            "signal_type": signal_type if signal_type in SIGNAL_TYPES else "growth",
            "source_name": self.config.get("source_name"),
            "company": None,
            "city": None,
        }
        summary = item.extra.get("summary") or ""
        cats = ", ".join(item.extra.get("categories") or [])
        text = "\n".join(
            x for x in (item.title, summary, f"Categories: {cats}" if cats else "") if x
        )
        return ParsedItem(fields=fields, text=text)

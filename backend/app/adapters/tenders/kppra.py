"""Khyber Pakhtunkhwa PPRA (KPPRA) active tenders: https://kppra.gov.pk/activetenders

The listing table holds everything KPPRA publishes in HTML: tender number, description,
procuring entity, advertisement and closing dates, a link to the advert (often a scanned PDF,
so OCR matters) and sometimes the bidding documents. Each tender row is followed by a hidden
row with its corrigenda. There is no separate detail page: the advert PDF is the detail.
"""

import re
from datetime import datetime
from typing import Any, ClassVar
from urllib.parse import urljoin

from app.adapters.base import Attachment, BaseAdapter, ListItem, ParsedItem, RawDocument, register
from app.adapters.tenders.common import (
    html,
    node_text,
    parse_date,
    parse_datetime_text,
    pkt_datetime,
)

LIST_PATH = "/activetenders"


@register
class KppraAdapter(BaseAdapter):
    key = "kppra"
    module = "tender"
    name = "Khyber Pakhtunkhwa PPRA"
    config_help: ClassVar[dict[str, str]] = {
        "max_pages": "Listing pages to read per run (25 tenders each). Default 4.",
    }

    async def fetch_list(self, since: datetime | None) -> list[ListItem]:
        max_pages = int(self.config.get("max_pages", 4))
        url: str | None = self.base_url + LIST_PATH
        seen: set[str] = set()
        items: list[ListItem] = []
        for _ in range(max_pages):
            if url is None or url in seen:
                break
            seen.add(url)
            res = await self.fetcher.get(url, cache=False)
            page_items = self.parse_list(res.content)
            items.extend(page_items)
            if not page_items or (
                since is not None
                and all(i.published_at and i.published_at < since for i in page_items)
            ):
                break
            url = self._next_page(res.content, len(seen) + 1)
        return items

    def _next_page(self, content: bytes, page: int) -> str | None:
        for a in html(content).css(".tsc_pagination a"):
            href = a.attributes.get("href") or ""
            if re.search(rf"[?&]p={page}\b", href):
                return urljoin(self.base_url + "/", href)
        return None

    def parse_list(self, content: bytes | str) -> list[ListItem]:
        tree = html(content)
        items: list[ListItem] = []
        for row in tree.css("table.custom-table tr"):
            cells = [c for c in row.iter() if c.tag == "td"]
            if len(cells) < 6:
                continue
            ref = node_text(cells[0])
            if not ref or not ref.isdigit():
                continue
            advert = cells[5].css_first("a[href]")
            docs = cells[6].css_first("a[href]") if len(cells) > 6 else None
            attachments = []
            if advert is not None:
                attachments.append(
                    Attachment(self._abs(advert.attributes.get("href")), "advert", "Advert")
                )
            if docs is not None:
                attachments.append(
                    Attachment(
                        self._abs(docs.attributes.get("href")), "document", "Bidding documents"
                    )
                )
            title = node_text(cells[1])
            extra: dict[str, Any] = {
                "agency_name": node_text(cells[2]),
                "closing_at": parse_datetime_text(node_text(cells[4])),
                "bidding_documents_note": None
                if docs is not None
                else node_text(cells[6])
                if len(cells) > 6
                else None,
                "attachments": attachments,
                "corrigenda": self._corrigenda(tree, ref),
            }
            items.append(
                ListItem(
                    # No HTML detail page: the advert is the tender's public URL.
                    url=attachments[0].url if attachments else self.base_url + LIST_PATH,
                    external_ref=ref,
                    title=title,
                    published_at=pkt_datetime(parse_date(node_text(cells[3])), start_of_day=True),
                    extra=extra,
                )
            )
        return items

    def _corrigenda(self, tree: Any, ref: str) -> list[dict[str, Any]]:
        section = tree.css_first(f"tr#item_temp_section_{ref}")
        if section is None:
            return []
        out = []
        for row in section.css("table.NOEDITS tr"):
            cells = [c for c in row.iter() if c.tag == "td"]
            if len(cells) < 3:
                continue
            link = cells[4].css_first("a[href]") if len(cells) > 4 else None
            out.append(
                {
                    "description": node_text(cells[1]),
                    "closing_at": parse_datetime_text(node_text(cells[2])),
                    "created": node_text(cells[3]) if len(cells) > 3 else None,
                    "url": self._abs(link.attributes.get("href")) if link is not None else None,
                }
            )
        return out

    def _abs(self, href: str | None) -> str:
        return urljoin(self.base_url + "/", (href or "").strip())

    async def fetch_detail(self, item: ListItem) -> RawDocument:
        # The listing row is the detail; documents are downloaded by the crawl service.
        return RawDocument(
            item=item,
            content=b"",
            content_type="text/plain",
            attachments=list(item.extra.get("attachments", [])),
        )

    def parse(self, raw: RawDocument) -> ParsedItem:
        item, extra = raw.item, raw.item.extra
        attachments = list(raw.attachments)
        closing = extra.get("closing_at")
        corrigenda = extra.get("corrigenda") or []
        for c in corrigenda:
            if c.get("url"):
                attachments.append(Attachment(c["url"], "corrigendum", c.get("description")))
        # The latest corrigendum closing date replaces the original one (TR-11).
        dated = [c["closing_at"] for c in corrigenda if c.get("closing_at")]
        if dated:
            closing = max(dated)
        fields = {
            "external_ref": item.external_ref,
            "url": item.url,
            "title": item.title or f"KPPRA tender {item.external_ref}",
            "agency_name": extra.get("agency_name"),
            "published_at": item.published_at,
            "closing_at": closing,
            "location": "Khyber Pakhtunkhwa",
        }
        lines = [
            f"Tender No: {item.external_ref}",
            f"Description: {item.title}",
            f"Procurement entity: {extra.get('agency_name')}",
            f"Closing date: {closing.date().isoformat() if closing else 'unknown'}",
        ]
        if extra.get("bidding_documents_note"):
            lines.append(f"Bidding documents: {extra['bidding_documents_note']}")
        lines += [f"Corrigendum: {c.get('description')}" for c in corrigenda]
        return ParsedItem(fields=fields, text="\n".join(lines), attachments=attachments)

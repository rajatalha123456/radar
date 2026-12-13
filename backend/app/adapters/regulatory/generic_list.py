"""Config-driven adapter for any regulator's public circulars or notices list (RW-01, SEC-04).

It works for any industry: an Admin adds a source for a banking, health, education or telecom
regulator from the Sources screen, names the list page, the CSS selector for one item and a
selector per field. A selector is relative to the item; add `::attr(name)` to read an attribute.
The source also carries the regulator's name, its sectors and the account types it governs.

Example config (SBP circulars; see tests/test_regulatory.py):

    {
      "regulator": "SBP",
      "list_url": "/circulars/index.asp",
      "row_selector": "div.publication-box-new",
      "fields": {
        "title": "h4 a",
        "url": "h4 a::attr(href)",
        "ref_no": "p.mb-3",
        "published_at": "p.date:last-child"
      },
      "fetch_detail": true,
      "detail_attachments": "a[href$='.pdf']::attr(href)",
      "max_items": 30
    }

Item fields: title (required), url, ref_no, published_at (any text holding a date), category.
`attachments` is a selector for document links in the item itself (every match is kept).
With `fetch_detail` the item's own page is read for document links and its text.
"""

import re
from datetime import datetime
from typing import Any, ClassVar
from urllib.parse import urljoin

from selectolax.lexbor import LexborNode

from app.adapters.base import (
    Attachment,
    BaseAdapter,
    ListItem,
    Module,
    ParsedItem,
    RawDocument,
    register,
)
from app.adapters.tenders.common import clean, find_date, html, node_text, pkt_datetime
from app.adapters.tenders.generic_table import select

TEXT_FIELDS = ("title", "ref_no", "category")
MAX_DETAIL_TEXT = 20000


def select_all(node: LexborNode, selector: str) -> list[str]:
    css, _, attr = selector.partition("::attr(")
    values: list[str] = []
    for match in node.css(css.strip()):
        value = clean(match.attributes.get(attr.rstrip(")"))) if attr else node_text(match)
        if value and value not in values:
            values.append(value)
    return values


@register
class GenericRegulatoryAdapter(BaseAdapter):
    key = "generic_regulatory"
    module: ClassVar[Module] = "regulatory"
    name = "Generic regulator notices list (configured by the Admin)"
    config_help: ClassVar[dict[str, str]] = {
        "regulator": "Short name shown on every item, e.g. SBP, DRAP, HEC, PTA.",
        "list_url": "Path or URL of the circulars or notices page.",
        "row_selector": "CSS selector matching one notice.",
        "fields": "Map of field (title, url, ref_no, published_at, category) -> CSS selector.",
        "required_field": "Items without this field are skipped. Default title.",
        "required_pattern": "Optional regex the required field must match (skips header rows).",
        "attachments": "Optional selector for document links in the item (::attr(href)).",
        "fetch_detail": "true to open each new item's page for its documents and text.",
        "detail_attachments": "Selector for document links on the item page.",
        "detail_text": "Optional selector for the item page's main text.",
        "next_page": "Optional selector for the next-page link.",
        "max_pages": "Listing pages to read per run. Default 1.",
        "max_items": "Newest items to keep per run. Default 50.",
    }

    def _url(self, href: str, base: str | None = None) -> str:
        return urljoin(base or self.base_url + "/", href)

    async def fetch_list(self, since: datetime | None) -> list[ListItem]:
        url: str | None = self._url(str(self.config.get("list_url", "")))
        items: list[ListItem] = []
        seen: set[str] = set()
        for _ in range(int(self.config.get("max_pages", 1))):
            if not url or url in seen:
                break
            seen.add(url)
            res = await self.fetcher.get(url, cache=False)
            items.extend(self.parse_list(res.content, page_url=url))
            nxt = self.config.get("next_page")
            if not nxt:
                break
            tree = html(res.content)
            href = select(tree.root, nxt) if tree.root is not None else None
            url = self._url(href, url) if href else None
        # No date cut-off: regulators publish rarely, so the newest `max_items` are always
        # listed (the crawl service skips known ones) and a quiet week is not "empty".
        return items[: int(self.config.get("max_items", 50))]

    def parse_list(self, content: bytes | str, page_url: str | None = None) -> list[ListItem]:
        tree = html(content)
        fields_cfg: dict[str, str] = self.config.get("fields", {})
        required = self.config.get("required_field", "title")
        pattern = (
            re.compile(self.config["required_pattern"])
            if self.config.get("required_pattern")
            else None
        )
        base = page_url or self.base_url + "/"
        items: list[ListItem] = []
        seen: set[str] = set()
        # Fields written once for a group of rows (a date cell with rowspan) are carried down.
        carry: list[str] = self.config.get("carry_down", [])
        last: dict[str, str] = {}
        for row in tree.css(self.config["row_selector"]):
            values = {name: select(row, sel) for name, sel in fields_cfg.items()}
            for name in carry:
                if values.get(name):
                    last[name] = str(values[name])
                else:
                    values[name] = last.get(name)
            key_value = values.get(required)
            if not key_value or (pattern is not None and not pattern.search(key_value)):
                continue
            attachments = [
                Attachment(self._url(href, base), "document")
                for href in (
                    select_all(row, self.config["attachments"])
                    if self.config.get("attachments")
                    else []
                )
            ]
            link = values.get("url")
            url = self._url(link, base) if link else (attachments[0].url if attachments else None)
            if not url or url in seen:
                continue
            seen.add(url)
            published = pkt_datetime(find_date(values.get("published_at")), start_of_day=True)
            items.append(
                ListItem(
                    url=url,
                    external_ref=values.get("ref_no"),
                    title=values.get("title"),
                    published_at=published,
                    extra={
                        **{k: values.get(k) for k in TEXT_FIELDS if values.get(k)},
                        "attachments": attachments,
                    },
                )
            )
        return items

    async def fetch_detail(self, item: ListItem) -> RawDocument:
        attachments = list(item.extra.get("attachments", []))
        is_document = item.url.lower().split("?")[0].endswith((".pdf", ".doc", ".docx"))
        if is_document and not any(a.url == item.url for a in attachments):
            attachments.insert(0, Attachment(item.url, "document"))
        if not self.config.get("fetch_detail") or is_document:
            return RawDocument(
                item=item, content=b"", content_type="text/plain", attachments=attachments
            )
        res = await self.fetcher.get(item.url)
        return RawDocument(
            item=item,
            content=res.content,
            content_type=res.content_type or "text/html",
            attachments=attachments + self.detail_attachments(res.content, item.url, attachments),
        )

    def detail_attachments(
        self, content: bytes | str, page_url: str, known: list[Attachment] | None = None
    ) -> list[Attachment]:
        selector = self.config.get("detail_attachments", "a[href$='.pdf']::attr(href)")
        tree = html(content)
        if tree.root is None:
            return []
        have = {a.url for a in known or []}
        out: list[Attachment] = []
        for href in select_all(tree.root, selector):
            url = self._url(href, page_url)
            if url not in have:
                have.add(url)
                out.append(Attachment(url, "document"))
        return out

    def detail_text(self, content: bytes) -> str:
        if not content:
            return ""
        tree = html(content)
        selector = self.config.get("detail_text")
        node = tree.css_first(selector) if selector else tree.body
        return (node_text(node) or "")[:MAX_DETAIL_TEXT]

    def parse(self, raw: RawDocument) -> ParsedItem:
        extra = raw.item.extra
        fields: dict[str, Any] = {k: extra[k] for k in TEXT_FIELDS if extra.get(k)}
        fields["url"] = raw.item.url
        fields["published_at"] = raw.item.published_at
        fields["regulator"] = self.config.get("regulator")
        fields.setdefault("title", raw.item.title or raw.item.url.rsplit("/", 1)[-1])
        lines = [f"{k.replace('_', ' ').capitalize()}: {v}" for k, v in fields.items() if v]
        body = self.detail_text(raw.content) if "html" in raw.content_type else ""
        text = "\n".join(lines) + (f"\n\n{body}" if body else "")
        return ParsedItem(fields=fields, text=text, attachments=list(raw.attachments))

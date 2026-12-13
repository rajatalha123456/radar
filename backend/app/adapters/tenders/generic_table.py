"""Config-driven adapter for any public tender listing that is a plain HTML table (TR-01).

An Admin can add such a source from the Sources screen without code: the source `config`
names the list page, the CSS selector for one row, and a selector per field. A selector is a
CSS selector relative to the row; add `::attr(name)` to read an attribute instead of the text.

Example config (it matches the KPPRA listing; see tests/test_adapters.py):

    {
      "list_url": "/activetenders",
      "row_selector": "table.custom-table tr",
      "required_field": "external_ref",
      "required_pattern": "^\\d+$",
      "fields": {
        "external_ref": "td:nth-child(1)",
        "title": "td:nth-child(2)",
        "agency_name": "td:nth-child(3)",
        "published_at": "td:nth-child(4)",
        "closing_at": "td:nth-child(5)"
      },
      "attachments": {"advert": "td:nth-child(6) a::attr(href)"},
      "detail_url": "td:nth-child(6) a::attr(href)",
      "next_page": ".pagination a.next::attr(href)",
      "max_pages": 3
    }
"""

import re
from datetime import datetime
from typing import Any, ClassVar
from urllib.parse import urljoin

from selectolax.lexbor import LexborNode

from app.adapters.base import Attachment, BaseAdapter, ListItem, ParsedItem, RawDocument, register
from app.adapters.tenders.common import (
    clean,
    html,
    node_text,
    parse_datetime_text,
)

DATE_FIELDS = ("published_at", "closing_at", "opening_at")
TEXT_FIELDS = ("external_ref", "title", "agency_name", "reference_no", "category", "location")


def select(row: LexborNode, selector: str) -> str | None:
    css, _, attr = selector.partition("::attr(")
    node = row.css_first(css.strip()) if css.strip() else row
    if node is None:
        return None
    if attr:
        return clean(node.attributes.get(attr.rstrip(")")))
    return node_text(node)


@register
class GenericTableAdapter(BaseAdapter):
    key = "generic_table"
    module = "tender"
    name = "Generic HTML table (configured by the Admin)"
    config_help: ClassVar[dict[str, str]] = {
        "list_url": "Path or URL of the listing page.",
        "row_selector": "CSS selector matching one tender row.",
        "fields": "Map of tender field -> CSS selector relative to the row.",
        "attachments": "Map of kind (advert/document) -> selector ending in ::attr(href).",
        "detail_url": "Optional selector for the tender's own page link.",
        "required_field": "Rows without this field are skipped. Default external_ref.",
        "required_pattern": "Optional regex the required field must match (skips header rows).",
        "next_page": "Optional selector for the next-page link.",
        "max_pages": "Listing pages to read per run. Default 3.",
        "tls_pin_sha256": "Only for a site with a self-signed certificate (see docs).",
    }

    async def fetch_list(self, since: datetime | None) -> list[ListItem]:
        url: str | None = urljoin(self.base_url + "/", str(self.config.get("list_url", "")))
        items: list[ListItem] = []
        seen: set[str] = set()
        for _ in range(int(self.config.get("max_pages", 3))):
            if not url or url in seen:
                break
            seen.add(url)
            res = await self.fetcher.get(url, cache=False)
            items.extend(self.parse_list(res.content))
            nxt = self.config.get("next_page")
            if not nxt:
                break
            tree = html(res.content)
            href = select(tree.root, nxt) if tree.root is not None else None
            url = urljoin(url, href) if href else None
        return items

    def parse_list(self, content: bytes | str) -> list[ListItem]:
        tree = html(content)
        fields_cfg: dict[str, str] = self.config.get("fields", {})
        required = self.config.get("required_field", "external_ref")
        pattern = (
            re.compile(self.config["required_pattern"])
            if self.config.get("required_pattern")
            else None
        )
        items: list[ListItem] = []
        for row in tree.css(self.config["row_selector"]):
            values = {name: select(row, sel) for name, sel in fields_cfg.items()}
            key_value = values.get(required)
            if not key_value or (pattern is not None and not pattern.search(key_value)):
                continue
            attachments = [
                Attachment(urljoin(self.base_url + "/", href), kind)
                for kind, sel in self.config.get("attachments", {}).items()
                if (href := select(row, sel))
            ]
            detail_sel = self.config.get("detail_url")
            detail = select(row, detail_sel) if detail_sel else None
            url = urljoin(self.base_url + "/", detail) if detail else None
            extra: dict[str, Any] = {k: v for k, v in values.items() if k not in DATE_FIELDS}
            extra.update({k: parse_datetime_text(values.get(k)) for k in DATE_FIELDS})
            extra["attachments"] = attachments
            items.append(
                ListItem(
                    url=url or (attachments[0].url if attachments else self.base_url),
                    external_ref=values.get("external_ref"),
                    title=values.get("title"),
                    published_at=extra.get("published_at"),
                    extra=extra,
                )
            )
        return items

    async def fetch_detail(self, item: ListItem) -> RawDocument:
        return RawDocument(
            item=item,
            content=b"",
            content_type="text/plain",
            attachments=list(item.extra.get("attachments", [])),
        )

    def parse(self, raw: RawDocument) -> ParsedItem:
        extra = raw.item.extra
        fields: dict[str, Any] = {k: extra.get(k) for k in TEXT_FIELDS if extra.get(k)}
        fields.update({k: extra[k] for k in DATE_FIELDS if extra.get(k)})
        if fields.get("published_at"):
            fields["published_at"] = fields["published_at"].replace(hour=0, minute=0)
        fields["url"] = raw.item.url
        fields.setdefault("title", raw.item.title or f"Tender {raw.item.external_ref}")
        text = "\n".join(
            f"{k.replace('_', ' ').capitalize()}: {v}"
            for k, v in extra.items()
            if v and k != "attachments"
        )
        return ParsedItem(fields=fields, text=text, attachments=list(raw.attachments))

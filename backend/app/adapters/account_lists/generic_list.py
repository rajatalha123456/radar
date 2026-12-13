"""Config-driven adapter for a public list of organisations, e.g. a regulator's list of
licensed institutions (AM-01, SEC-04).

Each row becomes an account. The source carries the account type (its first
`account_type_slugs` entry) and the sectors given to every imported account.

Example config:

    {
      "list_url": "/licensed-institutions",
      "row_selector": "table.institutions tr",
      "required_pattern": "[A-Za-z]",
      "fields": {
        "name": "td:nth-child(2)",
        "website": "td:nth-child(3) a::attr(href)",
        "city": "td:nth-child(4)"
      }
    }

Fields: name (required), website, city, phone, email, type (an account type slug or name that
overrides the source's type for that row).
"""

import re
from datetime import datetime
from typing import Any, ClassVar
from urllib.parse import urljoin

from app.adapters.base import BaseAdapter, ListItem, ParsedItem, RawDocument, register
from app.adapters.tenders.common import html
from app.adapters.tenders.generic_table import select

ACCOUNT_FIELDS = ("name", "website", "city", "phone", "email", "type")


@register
class GenericAccountListAdapter(BaseAdapter):
    key = "generic_account_list"
    module = "account_list"
    name = "Generic public list of organisations (configured by the Admin)"
    config_help: ClassVar[dict[str, str]] = {
        "list_url": "Path or URL of the page listing the organisations.",
        "row_selector": "CSS selector matching one organisation.",
        "fields": "Map of field (name, website, city, phone, email, type) -> CSS selector.",
        "required_pattern": "Optional regex the name must match (skips header rows).",
        "next_page": "Optional selector for the next-page link.",
        "max_pages": "Listing pages to read per run. Default 5.",
    }

    async def fetch_list(self, since: datetime | None) -> list[ListItem]:
        url: str | None = urljoin(self.base_url + "/", str(self.config.get("list_url", "")))
        items: list[ListItem] = []
        seen: set[str] = set()
        for _ in range(int(self.config.get("max_pages", 5))):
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
            url = urljoin(url, href) if href else None
        return items

    def parse_list(self, content: bytes | str, page_url: str | None = None) -> list[ListItem]:
        tree = html(content)
        fields_cfg: dict[str, str] = self.config.get("fields", {})
        pattern = (
            re.compile(self.config["required_pattern"])
            if self.config.get("required_pattern")
            else None
        )
        base = page_url or self.base_url + "/"
        items: list[ListItem] = []
        names: set[str] = set()
        for row in tree.css(self.config["row_selector"]):
            values: dict[str, Any] = {k: select(row, sel) for k, sel in fields_cfg.items()}
            name = values.get("name")
            if not name or (pattern is not None and not pattern.search(name)):
                continue
            if name.lower() in names:
                continue
            names.add(name.lower())
            if values.get("website"):
                values["website"] = urljoin(base, values["website"])
            items.append(
                ListItem(
                    url=page_url or self.base_url,
                    title=name,
                    extra={k: values.get(k) for k in ACCOUNT_FIELDS if values.get(k)},
                )
            )
        return items

    async def fetch_detail(self, item: ListItem) -> RawDocument:
        return RawDocument(item=item, content=b"", content_type="text/plain")

    def parse(self, raw: RawDocument) -> ParsedItem:
        fields = dict(raw.item.extra)
        return ParsedItem(fields=fields, text=", ".join(f"{k}: {v}" for k, v in fields.items()))

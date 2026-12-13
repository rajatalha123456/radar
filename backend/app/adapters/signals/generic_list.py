"""Generic HTML list adapter for private-sector signals: job boards, business directories,
company news pages (SG-01, SG-02). Configured like the generic regulator adapter.

Example config (a public job list):
    {
        "signal_type": "hiring",
        "source_name": "Example jobs",
        "list_url": "/jobs?category=it",
        "row_selector": "div.job",
        "fields": {"title": "h3", "url": "h3 a::attr(href)", "company": ".company",
                   "city": ".location", "published_at": ".date"},
        "max_items": 30
    }
"""

from typing import Any, ClassVar

from app.adapters.base import ListItem, ParsedItem, RawDocument, register
from app.adapters.regulatory.generic_list import GenericRegulatoryAdapter
from app.adapters.signals.rss import SIGNAL_TYPES, keyword_match
from app.adapters.tenders.common import html
from app.adapters.tenders.generic_table import select


@register
class GenericSignalListAdapter(GenericRegulatoryAdapter):
    key = "generic_signal_list"
    module = "signal"
    name = "Generic signal list: job board, directory or news page (configured by the Admin)"
    config_help: ClassVar[dict[str, str]] = {
        "signal_type": "hiring, directory, growth or news.",
        "source_name": "Name shown on each signal.",
        "list_url": "Path or URL of the list page.",
        "row_selector": "CSS selector matching one item.",
        "fields": "Map of field (title, url, company, city, published_at) -> CSS selector.",
        "required_field": "Items without this field are skipped. Default title.",
        "include_keywords": "Keep only items with one of these words. Empty keeps all.",
        "fetch_detail": "true to read each item's page text (only if the site's terms allow).",
        "detail_text": "Selector of the item page's main text.",
        "next_page": "Optional selector for the next-page link.",
        "max_pages": "Pages per run. Default 1.",
        "max_items": "Newest items per run. Default 30.",
    }

    def parse_list(self, content: bytes | str, page_url: str | None = None) -> list[ListItem]:
        items = super().parse_list(content, page_url)
        # The parent keeps title/ref/category; add company and city from the same rows.
        fields_cfg: dict[str, str] = self.config.get("fields", {})
        extra_fields = {k: v for k, v in fields_cfg.items() if k in ("company", "city")}
        include = list(self.config.get("include_keywords") or [])
        if extra_fields or include:
            tree = html(content)
            by_title: dict[str, dict[str, Any]] = {}
            for row in tree.css(self.config["row_selector"]):
                selector = fields_cfg.get("title")
                title = select(row, selector) if selector else None
                if title:
                    by_title[title] = {k: select(row, sel) for k, sel in extra_fields.items()}
            kept = []
            for item in items:
                item.extra.update(by_title.get(item.title or "", {}))
                text = " ".join(str(v) for v in (item.title, item.extra.get("company")) if v)
                if include and not keyword_match(text, include):
                    continue
                kept.append(item)
            items = kept
        return items[: int(self.config.get("max_items", 30))]

    def parse(self, raw: RawDocument) -> ParsedItem:
        item = raw.item
        signal_type = str(self.config.get("signal_type") or "hiring")
        fields: dict[str, Any] = {
            "title": item.title or item.url,
            "url": item.url,
            "published_at": item.published_at,
            "signal_type": signal_type if signal_type in SIGNAL_TYPES else "hiring",
            "source_name": self.config.get("source_name"),
            "company": item.extra.get("company"),
            "city": item.extra.get("city"),
        }
        lines = [
            f"{k.replace('_', ' ').capitalize()}: {fields[k]}"
            for k in ("title", "company", "city")
            if fields[k]
        ]
        body = self.detail_text(raw.content) if "html" in raw.content_type else ""
        return ParsedItem(fields=fields, text="\n".join(lines) + (f"\n\n{body}" if body else ""))

"""Federal PPRA e-Publish & Monitoring System (EPMS): https://epms.ppra.gov.pk

List: /public/tenders/active-tenders?page=N (50 tenders per page, newest first).
Detail: /public/tenders/tender-details/<Tender No>, with links to the advert and tender
document PDFs. See docs/ADAPTERS.md for the page structure and the date it was checked.
"""

from datetime import datetime
from typing import Any, ClassVar
from urllib.parse import urljoin

from app.adapters.base import Attachment, BaseAdapter, ListItem, ParsedItem, RawDocument, register
from app.adapters.tenders.common import (
    clean,
    html,
    next_element,
    node_text,
    parse_amount,
    parse_date,
    parse_datetime_text,
    parse_time,
    percentage_note,
    pkt_datetime,
)

LIST_PATH = "/public/tenders/active-tenders"


@register
class PpraEpmsAdapter(BaseAdapter):
    key = "ppra_epms"
    module = "tender"
    name = "Federal PPRA (EPMS)"
    config_help: ClassVar[dict[str, str]] = {
        "max_pages": "Listing pages to read per run (50 tenders each). Default 3.",
        "procurement_category": "Optional EPMS category filter (1, 2 or 3).",
    }

    async def fetch_list(self, since: datetime | None) -> list[ListItem]:
        items: list[ListItem] = []
        max_pages = int(self.config.get("max_pages", 3))
        category = self.config.get("procurement_category")
        for page in range(1, max_pages + 1):
            url = f"{self.base_url}{LIST_PATH}?page={page}"
            if category:
                url += f"&procurement_category={category}"
            res = await self.fetcher.get(url, cache=False)
            page_items = self.parse_list(res.content)
            items.extend(page_items)
            # Newest first: stop once a whole page is older than the last successful run.
            if not page_items or (
                since is not None
                and all(i.published_at and i.published_at < since for i in page_items)
            ):
                break
        return items

    def parse_list(self, content: bytes | str) -> list[ListItem]:
        tree = html(content)
        items: list[ListItem] = []
        for row in tree.css("tr.cb-rt-main"):
            ref = node_text(row.css_first("strong.cb-rt-name"))
            link = row.css_first('a[href*="tender-details"]')
            if not ref or link is None:
                continue
            details = row.css_first('td[data-label="Tender Details"]')
            title = node_text(details.css_first("strong")) if details else None
            smalls = [node_text(s) for s in details.css("small.d-block")] if details else []
            badges = [node_text(b) for b in details.css("small.badge")] if details else []
            closing_td = row.css_first('td[data-label="Closing"]')
            closing = pkt_datetime(
                parse_date(node_text(closing_td.css_first("strong")) if closing_td else None),
                parse_time(node_text(closing_td.css_first("small")) if closing_td else None),
            )
            advertised = parse_date(node_text(row.css_first('td[data-label="Advertised"]')))
            extra: dict[str, Any] = {
                "closing_at": closing,
                "note": smalls[0] if smalls else None,
                "description": smalls[1] if len(smalls) > 1 else None,
                "sector_label": badges[0] if badges else None,
                "reference_no": badges[1] if len(badges) > 1 else None,
            }
            detail_row = next_element(row)
            if detail_row is not None and "cb-rt-detail" in (
                detail_row.attributes.get("class") or ""
            ):
                extra.update(self._detail_grid(detail_row))
            items.append(
                ListItem(
                    url=urljoin(self.base_url + "/", link.attributes.get("href") or ""),
                    external_ref=ref,
                    title=title,
                    published_at=pkt_datetime(advertised, start_of_day=True),
                    extra=extra,
                )
            )
        return items

    @staticmethod
    def _detail_grid(row: Any) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for cell in row.css(".cb-rt-grid > div"):
            label = node_text(cell.css_first(".cb-rt-dl"))
            value_node = cell.css_first(".cb-rt-dv")
            if not label or value_node is None:
                continue
            if label == "Organization":
                out["agency_name"] = node_text(value_node.css_first("strong"))
                out["office_name"] = node_text(value_node.css_first("span.d-block"))
                out["city"] = node_text(value_node.css_first("small"))
            else:
                out[label.lower().replace(" ", "_")] = node_text(value_node)
        return out

    async def fetch_detail(self, item: ListItem) -> RawDocument:
        res = await self.fetcher.get(item.url)
        return RawDocument(item=item, content=res.content, content_type=res.content_type)

    def parse(self, raw: RawDocument) -> ParsedItem:
        tree = html(raw.content)
        labels: dict[str, str] = {}
        for label in tree.css(".detail-label"):
            value = next_element(label)
            key = clean(label.text())
            if key and value is not None:
                labels[key.rstrip(":").strip()] = node_text(value) or ""

        attachments = []
        for a in tree.css('a[href^="/pdf"]'):
            text = (node_text(a) or "").lower()
            attachments.append(
                Attachment(
                    url=urljoin(self.base_url + "/", a.attributes.get("href") or ""),
                    kind="advert" if "advert" in text else "document",
                    name=node_text(a),
                )
            )
        item, extra = raw.item, raw.item.extra
        closing = parse_datetime_text(labels.get("Closing Date & Time")) or extra.get("closing_at")
        opening = None
        if closing is not None and (t := parse_time(labels.get("Opening Time"))):
            opening = closing.replace(hour=t.hour, minute=t.minute)
        agency = labels.get("Organization Name") or extra.get("agency_name")
        office = labels.get("Office Name") or extra.get("office_name")
        contact = {
            k: v
            for k, v in {
                "person": labels.get("Contact Person"),
                "email": labels.get("Contact Email"),
                "phone": labels.get("Contact Phone"),
                "address": labels.get("Office Address"),
            }.items()
            if v
        }
        title_node = tree.css_first("h1")
        fields: dict[str, Any] = {
            "external_ref": item.external_ref,
            "url": item.url,
            "title": node_text(title_node) or item.title,
            "agency_name": f"{agency} - {office}" if agency and office else agency or office,
            "reference_no": labels.get("Tender No / Reference No / Tender Inquiry No")
            or extra.get("reference_no"),
            "category": labels.get("Procurement Category") or extra.get("procurement_category"),
            "published_at": pkt_datetime(
                parse_date(labels.get("Advertisement Date")), start_of_day=True
            )
            or item.published_at,
            "closing_at": closing,
            "opening_at": opening,
            "bid_security": parse_amount(labels.get("Bid Security")),
            "bid_security_note": percentage_note(labels.get("Bid Security")),
            "tender_fee": parse_amount(labels.get("Tender Document Cost")),
            "method": " / ".join(
                v for v in (labels.get("Procurement Procedure"), labels.get("Method")) if v
            )
            or None,
            "location": labels.get("City") or extra.get("city"),
            "contact": contact,
            "description": extra.get("description") or labels.get("Description"),
        }
        lines = [f"Title: {fields['title']}", f"Tender No: {item.external_ref}"]
        lines += [f"{k}: {v}" for k, v in labels.items() if v]
        for key in ("description", "note"):
            if extra.get(key):
                lines.append(f"{key.capitalize()}: {extra[key]}")
        return ParsedItem(fields=fields, text="\n".join(lines), attachments=attachments)

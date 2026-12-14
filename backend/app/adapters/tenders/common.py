"""Parsing helpers shared by tender adapters: dates in Pakistan time, amounts, clean text."""

import re
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from selectolax.lexbor import LexborHTMLParser, LexborNode

PKT = ZoneInfo("Asia/Karachi")

_DATE_FORMATS = (
    "%b %d, %Y",  # Dec 11, 2026
    "%B %d, %Y",  # December 11, 2026
    "%d-%b-%Y",  # 11-Dec-2026
    "%d-%B-%Y",
    "%d-%m-%Y",
    "%d/%m/%Y",
    "%Y-%m-%d",
    "%d %b %Y",
    "%d %B %Y",
    "%B %d %Y",  # December 03 2026 (SBP)
    "%b %d %Y",  # Nov 11 2026 (FMU)
)
_DATE_PATTERNS = (
    re.compile(r"[A-Za-z]{3,9}\.? \d{1,2},? \d{4}"),
    re.compile(r"\d{1,2}[-/ ][A-Za-z]{3,9}[-/ ]\d{4}"),
    re.compile(r"\d{1,2}[-/]\d{1,2}[-/]\d{4}"),
    re.compile(r"\d{4}-\d{2}-\d{2}"),
)
_TIME_FORMATS = ("%I:%M %p", "%I:%M%p", "%H:%M")


def clean(value: str | None) -> str | None:
    if value is None:
        return None
    text = re.sub(r"\s+", " ", value).strip()
    return text or None


def parse_date(value: str | None, formats: tuple[str, ...] = _DATE_FORMATS) -> date | None:
    text = clean(value)
    if not text:
        return None
    for fmt in formats:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def find_date(value: str | None) -> date | None:
    """The first date found anywhere in a text, e.g. 'December 03 2026 | EPD | Circulars'."""
    text = clean(value)
    if not text:
        return None
    found = parse_date(text)
    if found:
        return found
    for pattern in _DATE_PATTERNS:
        for m in pattern.finditer(text):
            candidate = m.group(0).replace(".", "")
            found = parse_date(candidate) or parse_date(_full_month(candidate))
            if found:
                return found
    return None


def _full_month(text: str) -> str:
    # "Sept 5 2026" and "July 28 2026" style months that strptime's %b/%B miss.
    return re.sub(r"^Sept\b", "Sep", text)


def parse_time(value: str | None) -> time | None:
    text = clean(value)
    if not text:
        return None
    for fmt in _TIME_FORMATS:
        try:
            return datetime.strptime(text.upper(), fmt).time()
        except ValueError:
            continue
    return None


def pkt_datetime(
    day: date | None, at: time | None = None, *, start_of_day: bool = False
) -> datetime | None:
    """A date (and optional time) on Pakistan time.

    Without a time, a deadline means the end of that day and a publication date its start.
    """
    if day is None:
        return None
    default = time(0, 0) if start_of_day else time(23, 59)
    return datetime.combine(day, at or default, tzinfo=PKT)


def parse_datetime_text(value: str | None) -> datetime | None:
    """'January 18, 2027 at 01:00 PM' or '28-Dec-2026' -> aware datetime in PKT."""
    text = clean(value)
    if not text:
        return None
    day_part, _, time_part = text.partition(" at ")
    return pkt_datetime(parse_date(day_part), parse_time(time_part) if time_part else None)


def parse_amount(value: str | None) -> Decimal | None:
    text = clean(value)
    if not text or "%" in text:
        # A percentage ("2% of bid value") is not an amount; see percentage_note().
        return None
    m = re.search(r"\d[\d,]*(?:\.\d+)?", text)
    if not m:
        return None
    try:
        return Decimal(m.group(0).replace(",", ""))
    except InvalidOperation:
        return None


def percentage_note(value: str | None) -> str | None:
    """The wording of an amount field given as a percentage ("2% of bid value"), else None."""
    text = clean(value)
    return text[:300] if text and "%" in text else None


def html(content: bytes | str) -> LexborHTMLParser:
    if isinstance(content, bytes):
        content = content.decode("utf-8", errors="replace")
    return LexborHTMLParser(content)


def node_text(node: LexborNode | None) -> str | None:
    return clean(node.text(separator=" ")) if node is not None else None


def next_element(node: LexborNode) -> LexborNode | None:
    sib = node.next
    while sib is not None and sib.tag in ("-text", "_comment", "-comment"):
        sib = sib.next
    return sib

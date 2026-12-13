"""Common source adapter interface (BRD Section 13) and the adapter registry (TR-01).

Every external website is an adapter in app/adapters/<module>/ implementing `SourceAdapter`.
No site-specific code lives outside adapters. Adapters fetch through `app.adapters.http.Fetcher`,
which respects robots.txt, waits at least `rate_limit_seconds` (default 3) between requests to
one host, identifies itself with USER_AGENT, caches pages, and never bypasses logins, CAPTCHAs
or paywalls (C5, NFR-05).

A source row (table `sources`) names its adapter by `adapter_key` and carries the adapter's
settings in `config`, so adding a source needs no change to core code.
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any, ClassVar, Literal, Protocol

if TYPE_CHECKING:
    from app.adapters.http import Fetcher

Module = Literal["tender", "regulatory", "directory", "account_list", "signal"]

USER_AGENT = "NovuDealRadar/0.1 (+https://www.novulabs.net; public procurement monitor)"


@dataclass
class Attachment:
    """A document linked from a listing or detail page; downloaded by the crawl service."""

    url: str
    kind: str = "document"  # advert | document | corrigendum
    name: str | None = None


@dataclass
class ListItem:
    url: str
    external_ref: str | None = None
    title: str | None = None
    published_at: datetime | None = None
    # Everything else the listing shows (agency, closing date, links...), adapter specific.
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class RawDocument:
    item: ListItem
    content: bytes
    content_type: str
    attachments: list[Attachment] = field(default_factory=list)


@dataclass
class ParsedItem:
    """Structured fields in the tender model's names (see crawl_service.TENDER_FIELDS)."""

    fields: dict[str, Any]
    text: str
    attachments: list[Attachment] = field(default_factory=list)


class SourceAdapter(Protocol):
    key: str  # e.g. "ppra_epms"
    module: Module

    async def fetch_list(self, since: datetime | None) -> list[ListItem]: ...

    async def fetch_detail(self, item: ListItem) -> RawDocument: ...

    def parse(self, raw: RawDocument) -> ParsedItem: ...


class BaseAdapter:
    """Shared constructor: adapters get the source's base URL, its config and a Fetcher."""

    key: ClassVar[str]
    module: ClassVar[Module]
    name: ClassVar[str] = ""
    # Shown in the Admin "add source" form: config keys this adapter understands.
    config_help: ClassVar[dict[str, str]] = {}

    def __init__(self, base_url: str, config: dict[str, Any], fetcher: "Fetcher") -> None:
        self.base_url = base_url.rstrip("/")
        self.config = config or {}
        self.fetcher = fetcher

    async def fetch_list(self, since: datetime | None) -> list[ListItem]:
        raise NotImplementedError

    async def fetch_detail(self, item: ListItem) -> RawDocument:
        raise NotImplementedError

    def parse(self, raw: RawDocument) -> ParsedItem:
        raise NotImplementedError


ADAPTERS: dict[str, type[BaseAdapter]] = {}


def register[T: type[BaseAdapter]](cls: T) -> T:
    """Class decorator: make an adapter available by its key without touching core code."""
    ADAPTERS[cls.key] = cls
    return cls


def load_adapters() -> dict[str, type[BaseAdapter]]:
    """Import adapter packages so their @register decorators run."""
    import app.adapters.account_lists  # noqa: F401
    import app.adapters.regulatory  # noqa: F401
    import app.adapters.signals  # noqa: F401
    import app.adapters.tenders  # noqa: F401

    return ADAPTERS

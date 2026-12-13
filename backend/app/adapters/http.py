"""Polite HTTP fetching for every adapter (C5, NFR-05).

- Reads robots.txt once per host (cached 24 h) and refuses disallowed URLs.
- Waits at least `rate_limit_seconds` between requests to the same host, across workers
  (the last request time per host is kept in Redis).
- Sends a clear User-Agent and caches HTML pages so the same page is not fetched twice.
- Verifies TLS certificates. A source whose server uses a self-signed certificate can pin that
  exact certificate's SHA-256 fingerprint (`tls_pin_sha256` in the source config): the
  connection is accepted only if the server presents that certificate, and the request is
  sent only after the check (see docs/DECISIONS.md).
"""

import asyncio
import base64
import hashlib
import http.client
import json
import logging
import ssl
import time
import urllib.robotparser
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlsplit

import httpx

from app.adapters.base import USER_AGENT
from app.core.redis import get_redis

log = logging.getLogger(__name__)

DEFAULT_RATE_LIMIT_SECONDS = 3.0
MAX_BYTES = 25 * 1024 * 1024
CACHEABLE_BYTES = 1024 * 1024
ROBOTS_TTL = 24 * 3600


class FetchError(Exception):
    pass


class RobotsDisallowed(FetchError):
    pass


class CertificatePinMismatch(FetchError):
    pass


@dataclass
class FetchResult:
    url: str
    status: int
    content: bytes
    content_type: str
    # Response headers (lower-case names) and time to the full response, without the polite
    # wait: used by the website checker (SG-03). Not kept for cached pages.
    headers: dict[str, str] = field(default_factory=dict)
    elapsed_ms: int | None = None

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", errors="replace")


async def polite_sleep(seconds: float) -> None:
    """The wait between requests to one host (replaced in tests)."""
    await asyncio.sleep(seconds)


class Fetcher:
    def __init__(
        self,
        *,
        rate_limit_seconds: float = DEFAULT_RATE_LIMIT_SECONDS,
        tls_pin_sha256: str | None = None,
        cache_ttl_seconds: int = 12 * 3600,
        respect_robots: bool = True,
        timeout: float = 60.0,
        sleep: Callable[[float], Awaitable[None]] | None = None,
        url_guard: Callable[[str], str | None] | None = None,
    ) -> None:
        self.rate_limit_seconds = max(DEFAULT_RATE_LIMIT_SECONDS, float(rate_limit_seconds))
        self.tls_pin = tls_pin_sha256.lower().replace(":", "") if tls_pin_sha256 else None
        self.cache_ttl = cache_ttl_seconds
        self.respect_robots = respect_robots
        self.timeout = timeout
        self._sleep = sleep
        # Checked for every request, redirects included: returns a reason to refuse a URL
        # (used for websites typed into public forms, so they cannot reach internal hosts).
        self.url_guard = url_guard
        self.requests_made = 0
        self._robots: dict[str, urllib.robotparser.RobotFileParser] = {}

    # ------------------------------------------------------------------ public
    @staticmethod
    def _cache_key(url: str) -> str:
        return "crawl:cache:" + hashlib.sha256(url.encode()).hexdigest()

    def forget(self, url: str) -> None:
        """Drop a cached page, so the next get() fetches it again (e.g. after a change)."""
        get_redis().delete(self._cache_key(url))

    async def get(self, url: str, *, cache: bool = True) -> FetchResult:
        cache_key = self._cache_key(url)
        if cache:
            hit = get_redis().get(cache_key)
            if hit:
                data = json.loads(hit)
                return FetchResult(
                    data["url"], data["status"], base64.b64decode(data["b64"]), data["ct"]
                )
        if self.respect_robots and not await self._allowed(url):
            raise RobotsDisallowed(f"robots.txt disallows {url}")
        result = await self._request(url)
        if result.status >= 400:
            raise FetchError(f"HTTP {result.status} for {url}")
        if cache and len(result.content) <= CACHEABLE_BYTES and "html" in result.content_type:
            payload = {
                "url": result.url,
                "status": result.status,
                "ct": result.content_type,
                "b64": base64.b64encode(result.content).decode(),
            }
            get_redis().set(cache_key, json.dumps(payload), ex=self.cache_ttl)
        return result

    # ------------------------------------------------------------------ internals
    async def _wait_turn(self, host: str) -> None:
        r = get_redis()
        key = f"crawl:last:{host}"
        last = r.get(key)
        if last:
            wait = float(last) + self.rate_limit_seconds - time.time()
            if wait > 0:
                await (self._sleep or polite_sleep)(wait)
        r.set(key, str(time.time()), ex=3600)

    async def _request(self, url: str) -> FetchResult:
        host = urlsplit(url).netloc
        await self._wait_turn(host)
        self.requests_made += 1
        if self.tls_pin and url.startswith("https://"):
            return await asyncio.to_thread(self._pinned_get, url)
        guard = self.url_guard

        async def check(request: httpx.Request) -> None:
            if guard is not None and (reason := guard(str(request.url))):
                raise FetchError(f"Refused {request.url}: {reason}")

        async with httpx.AsyncClient(
            headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/pdf,*/*"},
            timeout=self.timeout,
            follow_redirects=True,
            event_hooks={"request": [check]},
        ) as client:
            started = time.monotonic()
            try:
                resp = await client.get(url)
            except httpx.HTTPError as exc:
                raise FetchError(f"{type(exc).__name__} fetching {url}: {exc}") from exc
        content = resp.content[: MAX_BYTES + 1]
        if len(content) > MAX_BYTES:
            raise FetchError(f"Response larger than {MAX_BYTES} bytes: {url}")
        return FetchResult(
            str(resp.url),
            resp.status_code,
            content,
            resp.headers.get("content-type", ""),
            headers={k.lower(): v for k, v in resp.headers.items()},
            elapsed_ms=round((time.monotonic() - started) * 1000),
        )

    def _pinned_get(self, url: str, redirects: int = 5) -> FetchResult:
        """GET over TLS accepting only the pinned certificate (checked before sending)."""
        parts = urlsplit(url)
        ctx = ssl.create_default_context()
        # The CA chain is replaced by an exact certificate match below.
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        conn = http.client.HTTPSConnection(
            parts.hostname or "", parts.port or 443, context=ctx, timeout=self.timeout
        )
        try:
            conn.connect()
            assert conn.sock is not None
            cert = conn.sock.getpeercert(binary_form=True) or b""
            if hashlib.sha256(cert).hexdigest() != self.tls_pin:
                raise CertificatePinMismatch(f"Certificate for {parts.hostname} does not match")
            path = parts.path or "/"
            if parts.query:
                path += "?" + parts.query
            conn.request("GET", path, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
            resp = conn.getresponse()
            body = resp.read(MAX_BYTES + 1)
            location = resp.getheader("Location")
            if resp.status in (301, 302, 303, 307, 308) and location and redirects > 0:
                target = urljoin(url, location)
                if urlsplit(target).hostname != parts.hostname:
                    raise FetchError(f"Pinned source redirected to another host: {target}")
                return self._pinned_get(target, redirects - 1)
            if len(body) > MAX_BYTES:
                raise FetchError(f"Response larger than {MAX_BYTES} bytes: {url}")
            return FetchResult(url, resp.status, body, resp.getheader("Content-Type") or "")
        except (OSError, http.client.HTTPException) as exc:
            raise FetchError(f"{type(exc).__name__} fetching {url}: {exc}") from exc
        finally:
            conn.close()

    async def _allowed(self, url: str) -> bool:
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        parser = self._robots.get(origin)
        if parser is None:
            parser = await self._load_robots(origin)
            self._robots[origin] = parser
        return parser.can_fetch(USER_AGENT, url)

    async def _load_robots(self, origin: str) -> urllib.robotparser.RobotFileParser:
        parser = urllib.robotparser.RobotFileParser()
        key = f"crawl:robots:{origin}"
        cached = get_redis().get(key)
        if cached is None:
            try:
                res = await self._request(origin + "/robots.txt")
                # Only a real robots file counts: missing files and HTML error pages allow all.
                looks_like_robots = res.status == 200 and "html" not in res.content_type.lower()
                cached = res.text if looks_like_robots else ""
            except FetchError as exc:
                log.info("robots_unavailable", extra={"origin": origin, "error": str(exc)})
                cached = ""
            get_redis().set(key, cached, ex=ROBOTS_TTL)
        parser.parse(cached.splitlines())
        return parser

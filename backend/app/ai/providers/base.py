"""Provider interface. Only code in app/ai/ talks to AI APIs (BRD Section 13, rule 5)."""

from dataclasses import dataclass
from typing import Any, Protocol

import httpx


class ProviderError(Exception):
    """Non-retryable provider error (bad request, auth failure)."""


class ProviderRateLimited(ProviderError):
    """HTTP 429: retry with backoff, then fall back to the next provider."""


class ProviderUnavailable(ProviderError):
    """HTTP 5xx or network failure: retry with backoff, then fall back."""


@dataclass
class Completion:
    text: str
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass
class Transcription:
    text: str
    language: str | None = None
    duration_seconds: float | None = None


class LLMProvider(Protocol):
    name: str

    def is_configured(self) -> bool: ...

    def generate(
        self,
        *,
        model: str,
        system: str,
        prompt: str,
        json_schema: dict[str, Any],
        temperature: float,
    ) -> Completion: ...

    def embed(
        self, *, model: str, texts: list[str], task_type: str, dimensions: int
    ) -> list[list[float]]: ...

    def ping(self) -> bool: ...


def raise_for_status(resp: httpx.Response) -> None:
    if resp.status_code == 429:
        raise ProviderRateLimited(resp.text[:500])
    if resp.status_code >= 500:
        raise ProviderUnavailable(f"HTTP {resp.status_code}: {resp.text[:300]}")
    if resp.status_code >= 400:
        raise ProviderError(f"HTTP {resp.status_code}: {resp.text[:500]}")


def post_json(client: httpx.Client, url: str, **kwargs: Any) -> dict[str, Any]:
    try:
        resp = client.post(url, **kwargs)
    except httpx.TransportError as exc:
        raise ProviderUnavailable(str(exc)) from exc
    raise_for_status(resp)
    data: dict[str, Any] = resp.json()
    return data

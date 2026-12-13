"""Google Gemini API provider (free tier via a Google AI Studio key)."""

import math
from typing import Any

import httpx

from app.ai.providers.base import Completion, ProviderError, post_json
from app.core.config import get_settings


class GeminiProvider:
    name = "gemini"

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        settings = get_settings()
        self._key = api_key if api_key is not None else settings.gemini_api_key
        self._base = (base_url or settings.gemini_base_url).rstrip("/")
        self._client = client or httpx.Client(timeout=120)

    def is_configured(self) -> bool:
        return bool(self._key)

    def _headers(self) -> dict[str, str]:
        return {"x-goog-api-key": self._key or "", "Content-Type": "application/json"}

    def generate(
        self,
        *,
        model: str,
        system: str,
        prompt: str,
        json_schema: dict[str, Any],
        temperature: float,
    ) -> Completion:
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": temperature,
                "responseMimeType": "application/json",
                "responseJsonSchema": json_schema,
            },
        }
        data = post_json(
            self._client,
            f"{self._base}/models/{model}:generateContent",
            json=body,
            headers=self._headers(),
        )
        try:
            parts = data["candidates"][0]["content"]["parts"]
            text = "".join(p.get("text", "") for p in parts)
        except (KeyError, IndexError) as exc:
            reason = data.get("promptFeedback") or data.get("candidates", [{}])[0].get(
                "finishReason"
            )
            raise ProviderError(f"Gemini returned no content: {reason}") from exc
        usage = data.get("usageMetadata", {})
        return Completion(
            text=text,
            input_tokens=int(usage.get("promptTokenCount", 0)),
            output_tokens=int(usage.get("candidatesTokenCount", 0)),
        )

    def embed(
        self, *, model: str, texts: list[str], task_type: str, dimensions: int
    ) -> list[list[float]]:
        body = {
            "requests": [
                {
                    "model": f"models/{model}",
                    "content": {"parts": [{"text": t}]},
                    "taskType": task_type,
                    "outputDimensionality": dimensions,
                }
                for t in texts
            ]
        }
        data = post_json(
            self._client,
            f"{self._base}/models/{model}:batchEmbedContents",
            json=body,
            headers=self._headers(),
        )
        vectors = [e["values"] for e in data.get("embeddings", [])]
        if len(vectors) != len(texts):
            raise ProviderError("Gemini returned a different number of embeddings")
        # Truncated (non-3072) Gemini embeddings must be normalised for cosine similarity.
        return [_normalise(v) for v in vectors]

    def ping(self) -> bool:
        """Cheap check that the key works; listing models uses no generation quota."""
        if not self.is_configured():
            return False
        try:
            resp = self._client.get(
                f"{self._base}/models", headers=self._headers(), params={"pageSize": 1}, timeout=10
            )
        except httpx.HTTPError:
            return False
        return resp.status_code == 200


def _normalise(vector: list[float]) -> list[float]:
    norm = math.sqrt(sum(x * x for x in vector)) or 1.0
    return [x / norm for x in vector]

"""Groq provider (free tier; OpenAI-compatible API): fallback LLM and Whisper speech to text."""

import json
from typing import Any

import httpx

from app.ai.providers.base import Completion, ProviderError, Transcription, post_json
from app.core.config import get_settings


class GroqProvider:
    name = "groq"

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        settings = get_settings()
        self._key = api_key if api_key is not None else settings.groq_api_key
        self._base = (base_url or settings.groq_base_url).rstrip("/")
        self._client = client or httpx.Client(timeout=120)

    def is_configured(self) -> bool:
        return bool(self._key)

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._key}", "Content-Type": "application/json"}

    def generate(
        self,
        *,
        model: str,
        system: str,
        prompt: str,
        json_schema: dict[str, Any],
        temperature: float,
    ) -> Completion:
        # JSON mode works on every Groq chat model; strict json_schema mode only on some, so the
        # schema is given in the system message and the result is validated by Pydantic.
        schema_note = "\n\nReturn only a JSON object that matches this JSON Schema:\n" + json.dumps(
            json_schema, ensure_ascii=False
        )
        body = {
            "model": model,
            "temperature": temperature,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system + schema_note},
                {"role": "user", "content": prompt},
            ],
        }
        data = post_json(
            self._client, f"{self._base}/chat/completions", json=body, headers=self._headers()
        )
        try:
            text = data["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError) as exc:
            raise ProviderError("Groq returned no content") from exc
        usage = data.get("usage", {})
        return Completion(
            text=text,
            input_tokens=int(usage.get("prompt_tokens", 0)),
            output_tokens=int(usage.get("completion_tokens", 0)),
        )

    def embed(
        self, *, model: str, texts: list[str], task_type: str, dimensions: int
    ) -> list[list[float]]:
        raise ProviderError("Groq has no embedding model; embeddings use Gemini only")

    def transcribe(
        self,
        *,
        model: str,
        filename: str,
        audio: bytes,
        language: str | None = None,
        prompt: str | None = None,
    ) -> Transcription:
        """Whisper (AA-05). Without a language Whisper detects it (English, Urdu or a mix)."""
        form = {"model": model, "response_format": "verbose_json", "temperature": "0"}
        if language:
            form["language"] = language
        if prompt:
            form["prompt"] = prompt[:800]
        data = post_json(
            self._client,
            f"{self._base}/audio/transcriptions",
            data=form,
            files={"file": (filename, audio)},
            headers={"Authorization": f"Bearer {self._key}"},
            timeout=600,
        )
        text = data.get("text")
        if not isinstance(text, str):
            raise ProviderError("Groq returned no transcript")
        duration = data.get("duration")
        return Transcription(
            text=text.strip(),
            language=data.get("language"),
            duration_seconds=float(duration) if duration is not None else None,
        )

    def ping(self) -> bool:
        if not self.is_configured():
            return False
        try:
            resp = self._client.get(f"{self._base}/models", headers=self._headers(), timeout=10)
        except httpx.HTTPError:
            return False
        return resp.status_code == 200

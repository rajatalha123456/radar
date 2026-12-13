from app.ai.providers.base import (
    Completion,
    LLMProvider,
    ProviderError,
    ProviderRateLimited,
    ProviderUnavailable,
    Transcription,
)
from app.ai.providers.gemini import GeminiProvider
from app.ai.providers.groq import GroqProvider


def default_providers() -> dict[str, LLMProvider]:
    return {"gemini": GeminiProvider(), "groq": GroqProvider()}


__all__ = [
    "Completion",
    "GeminiProvider",
    "GroqProvider",
    "LLMProvider",
    "ProviderError",
    "ProviderRateLimited",
    "ProviderUnavailable",
    "Transcription",
    "default_providers",
]

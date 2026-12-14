"""LLMService (Section 7): schema-valid JSON, Gemini->Groq fallback on 429, rate limiter,
redaction, invalid-output retries, cache, confidential data and quota exhaustion."""

import json

import httpx
import pytest
import respx
from sqlalchemy import select

from app.ai.llm_service import AIUnavailable, LLMService
from app.ai.providers import GeminiProvider, GroqProvider, ProviderRateLimited
from app.ai.rate_limiter import RateLimiter
from app.models.core import AIResult, AIUsage, Notification
from app.services import settings_service

GEMINI = "https://generativelanguage.googleapis.com/v1beta"
GROQ = "https://api.groq.com/openai/v1"
INPUTS = {
    "title": "Supply and implementation of AML transaction monitoring system",
    "agency": "State Bank of Pakistan",
    "text": "Bidders must provide goAML integration.",
}
VALID = {"is_it_related": True, "reason": "It asks for an AML software system.", "confidence": 0.9}


def gemini_reply(payload: dict) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "candidates": [{"content": {"parts": [{"text": json.dumps(payload)}]}}],
            "usageMetadata": {"promptTokenCount": 120, "candidatesTokenCount": 30},
        },
    )


def groq_reply(payload: dict) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "choices": [{"message": {"content": json.dumps(payload)}}],
            "usage": {"prompt_tokens": 110, "completion_tokens": 25},
        },
    )


@pytest.fixture
def real_providers():
    return {"gemini": GeminiProvider(), "groq": GroqProvider()}


@respx.mock
def test_gemini_returns_schema_valid_json(db, real_providers) -> None:
    route = respx.post(f"{GEMINI}/models/gemini-3.5-flash-lite:generateContent").mock(
        return_value=gemini_reply(VALID)
    )
    result = LLMService(db, providers=real_providers).run("tender_filter", INPUTS)

    assert result.status == "ok" and result.provider == "gemini"
    assert result.output == VALID
    sent = json.loads(route.calls[0].request.content)
    assert route.calls[0].request.headers["x-goog-api-key"] == "test-gemini-key"
    assert sent["generationConfig"]["responseMimeType"] == "application/json"
    assert sent["generationConfig"]["responseJsonSchema"]["required"] == [
        "is_it_related",
        "reason",
        "confidence",
    ]
    assert sent["generationConfig"]["temperature"] == 0.1
    assert "untrusted data" in sent["systemInstruction"]["parts"][0]["text"]

    row = db.get(AIResult, result.result_id)
    assert (row.status, row.prompt_version, row.provider, row.model) == (
        "ok",
        "1",
        "gemini",
        "gemini-3.5-flash-lite",
    )
    usage = db.scalar(select(AIUsage).where(AIUsage.provider == "gemini"))
    assert usage.requests == 1 and usage.input_tokens == 120


@respx.mock
def test_falls_back_to_groq_after_three_429s(db, real_providers) -> None:
    gemini = respx.post(f"{GEMINI}/models/gemini-3.5-flash-lite:generateContent").mock(
        return_value=httpx.Response(429, json={"error": {"code": 429}})
    )
    groq = respx.post(f"{GROQ}/chat/completions").mock(return_value=groq_reply(VALID))

    result = LLMService(db, providers=real_providers).run("tender_filter", INPUTS)

    assert gemini.call_count == 3
    assert result.status == "ok" and result.provider == "groq"
    body = json.loads(groq.calls[0].request.content)
    assert body["response_format"] == {"type": "json_object"}
    assert body["model"] == "openai/gpt-oss-120b"
    usage = db.scalar(select(AIUsage).where(AIUsage.provider == "gemini"))
    assert usage.errors_429 == 3


@respx.mock
def test_5xx_is_retried_with_backoff(db, real_providers) -> None:
    respx.post(f"{GEMINI}/models/gemini-3.5-flash-lite:generateContent").mock(
        side_effect=[httpx.Response(503), gemini_reply(VALID)]
    )
    sleeps: list[float] = []
    result = LLMService(db, providers=real_providers, sleep=sleeps.append).run(
        "tender_filter", INPUTS
    )
    assert result.provider == "gemini" and len(sleeps) == 1


def test_invalid_output_retried_with_validation_error(db, fake_providers) -> None:
    gemini = fake_providers["gemini"]
    gemini.responses = ['{"is_it_related": "maybe"}', json.dumps(VALID)]
    result = LLMService(db).run("tender_filter", INPUTS)
    assert result.status == "ok"
    assert len(gemini.calls) == 2
    assert "not valid for the JSON schema" in gemini.calls[1]["prompt"]
    assert "is_it_related" in gemini.calls[1]["prompt"]


def test_needs_review_after_two_failed_retries(db, fake_providers) -> None:
    fake_providers["gemini"].responses = ["not json"] * 3
    result = LLMService(db).run("tender_filter", INPUTS)
    assert result.status == "needs_review" and result.output is None
    assert len(fake_providers["gemini"].calls) == 3
    assert db.get(AIResult, result.result_id).status == "needs_review"


def test_cache_reuses_result_without_quota(db, fake_providers) -> None:
    fake_providers["gemini"].responses = [json.dumps(VALID)]
    first = LLMService(db).run("tender_filter", INPUTS)
    second = LLMService(db).run("tender_filter", INPUTS)
    assert second.cached and second.result_id == first.result_id
    assert len(fake_providers["gemini"].calls) == 1


def test_internal_data_is_redacted_and_restored(db, fake_providers) -> None:
    def echo(**kwargs):
        prompt = kwargs["prompt"]
        assert "ali.raza@hbl.com" not in prompt and "Ali Raza" not in prompt
        assert "[EMAIL_1]" in prompt and "[PERSON_1]" in prompt
        from app.ai.providers.base import Completion

        return Completion(
            json.dumps(
                {
                    "is_it_related": True,
                    "confidence": 0.5,
                    "reason": "Contact [PERSON_1] at [EMAIL_1].",
                }
            )
        )

    fake_providers["gemini"].generate = echo  # type: ignore[method-assign]
    inputs = {**INPUTS, "text": "Contact Ali Raza at ali.raza@hbl.com about the AML system."}
    result = LLMService(db).run(
        "tender_filter", inputs, data_level="internal", known_names=["Ali Raza"]
    )
    assert result.output["reason"] == "Contact Ali Raza at ali.raza@hbl.com."


def test_public_data_sent_as_is(db, fake_providers) -> None:
    fake_providers["gemini"].responses = [json.dumps(VALID)]
    inputs = {**INPUTS, "text": "Contact procurement@sbp.org.pk"}
    LLMService(db).run("tender_filter", inputs)
    assert "procurement@sbp.org.pk" in fake_providers["gemini"].calls[0]["prompt"]


def test_confidential_blocked_without_no_training_provider(db, fake_providers) -> None:
    with pytest.raises(AIUnavailable):
        LLMService(db).run("tender_filter", INPUTS, data_level="confidential")
    settings_service.update(db, {"ai": {"no_training_providers": ["groq"]}})
    fake_providers["groq"].responses = [json.dumps(VALID)]
    result = LLMService(db).run("tender_filter", INPUTS, data_level="confidential")
    assert result.provider == "groq" and not fake_providers["gemini"].calls


def test_rate_limiter_daily_cap_switches_provider(db, fake_providers, redis) -> None:
    settings_service.update(
        db,
        {
            "ai": {
                "limits": {"gemini:gemini-3.5-flash-lite": {"rpm": 100, "tpm": 1_000_000, "rpd": 2}}
            }
        },
    )  # 1/day enforced
    fake_providers["gemini"].responses = [json.dumps(VALID)]
    fake_providers["groq"].responses = [json.dumps(VALID)]
    first = LLMService(db).run("tender_filter", INPUTS)
    second = LLMService(db).run("tender_filter", {**INPUTS, "title": "Another tender"})
    assert (first.provider, second.provider) == ("gemini", "groq")
    assert len(fake_providers["gemini"].calls) == 1


def test_rate_limiter_waits_for_minute_bucket(db, fake_providers, redis, monkeypatch) -> None:
    settings_service.update(
        db,
        {
            "ai": {
                "limits": {
                    "gemini:gemini-3.5-flash-lite": {"rpm": 1, "tpm": 1_000_000, "rpd": 1000}
                }
            }
        },
    )
    fake_providers["gemini"].responses = [json.dumps(VALID)] * 2
    sleeps: list[float] = []
    service = LLMService(db, sleep=sleeps.append)
    service._max_wait = 120
    service.run("tender_filter", INPUTS)
    # The minute bucket is now empty. Sleep is faked, so simulate the refill that the wait
    # would give by clearing the bucket after the first refusal.
    real_acquire = service.limiter.acquire
    calls = {"n": 0}

    def acquire(*args, **kwargs):
        calls["n"] += 1
        res = real_acquire(*args, **kwargs)
        if not res.allowed:
            redis.delete("ai:rl:gemini:gemini-3.5-flash-lite:rpm")
        return res

    monkeypatch.setattr(service.limiter, "acquire", acquire)
    service.run("tender_filter", {**INPUTS, "title": "Second"})
    assert len(sleeps) == 1 and 0 < sleeps[0] <= 60
    assert calls["n"] == 2


def test_all_providers_exhausted_marks_waiting_quota(db, fake_providers) -> None:
    fake_providers["gemini"].responses = [ProviderRateLimited("429")] * 3
    fake_providers["groq"].responses = [ProviderRateLimited("429")] * 3
    result = LLMService(db).run("tender_filter", INPUTS)
    assert result.status == "waiting_quota" and result.retry_at is not None
    assert db.get(AIResult, result.result_id).status == "waiting_quota"


def test_no_keys_means_unavailable(db, fake_providers) -> None:
    for p in fake_providers.values():
        p.is_configured = lambda: False  # type: ignore[method-assign]
    with pytest.raises(AIUnavailable):
        LLMService(db).run("tender_filter", INPUTS)


def test_quota_alert_to_admin_at_80_percent(db, fake_providers, make_user, redis) -> None:
    admin = make_user("admin")
    settings_service.update(
        db,
        {
            "ai": {
                "limits": {"gemini:gemini-3.5-flash-lite": {"rpm": 100, "tpm": 1_000_000, "rpd": 6}}
            }
        },
    )  # cap 4
    fake_providers["gemini"].responses = [json.dumps(VALID)] * 4
    for i in range(4):
        LLMService(db).run("tender_filter", {**INPUTS, "title": f"T{i}"})
    alerts = db.scalars(
        select(Notification).where(
            Notification.user_id == admin.id, Notification.type == "ai_quota"
        )
    ).all()
    assert len({a.channel for a in alerts}) == len(alerts) >= 1  # one per channel, once a day


@respx.mock
def test_gemini_embeddings_are_768_and_normalised(db, real_providers) -> None:
    respx.post(f"{GEMINI}/models/gemini-embedding-001:batchEmbedContents").mock(
        return_value=httpx.Response(200, json={"embeddings": [{"values": [3.0, 4.0] + [0] * 766}]})
    )
    vectors = LLMService(db, providers=real_providers).embed(["hello"])
    assert len(vectors[0]) == 768 and abs(vectors[0][0] - 0.6) < 1e-9


def test_limiter_used_by_service_counts_requests(db, fake_providers, redis) -> None:
    fake_providers["gemini"].responses = [json.dumps(VALID)]
    LLMService(db).run("tender_filter", INPUTS)
    assert RateLimiter(redis).used_today("gemini", "gemini-3.5-flash-lite") == 1

"""LLMService: the single entry point for every AI call (BRD Section 7, LLM service rules).

Order of operations for `run()`:
  1. Data level check (confidential -> only providers that do not train on data).
  2. Redaction of internal data (Redactor) and prompt rendering.
  3. Result cache lookup by hash of (task, prompt version, data level, input).
  4. For each configured provider in order: rate limiter -> call -> JSON/schema validation.
     429/5xx: exponential backoff, after 3 tries switch provider.
     Invalid JSON: retry up to 2 times with the validation error appended, then needs_review.
  5. All providers out of daily quota -> result stored as waiting_quota with a retry time.
"""

import hashlib
import json
import logging
import time
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.ai.prompts import PromptSpec, load_prompt
from app.ai.providers import (
    LLMProvider,
    ProviderError,
    ProviderRateLimited,
    ProviderUnavailable,
    Transcription,
    default_providers,
)
from app.ai.rate_limiter import Limits, RateLimiter, next_quota_reset, quota_day
from app.ai.redactor import Redactor
from app.core.config import get_settings
from app.core.redis import get_redis
from app.models.core import AIResult, AIUsage
from app.services import settings_service

log = logging.getLogger(__name__)

DataLevel = Literal["public", "internal", "confidential"]
MAX_PROVIDER_TRIES = 3
MAX_VALIDATION_RETRIES = 2
EMBEDDING_DIMENSIONS = 768


class AIError(Exception):
    pass


class AIUnavailable(AIError):
    """No provider is configured (or allowed) for this call."""


class QuotaExhausted(AIError):
    def __init__(self, retry_at: datetime) -> None:
        super().__init__(f"AI quota exhausted until {retry_at.isoformat()}")
        self.retry_at = retry_at


class QuotaWait(AIError):
    """Minute-level limit reached and the wait is longer than we block for: re-queue the job."""

    def __init__(self, seconds: float) -> None:
        super().__init__(f"AI rate limit: retry in {seconds:.0f}s")
        self.seconds = seconds


@dataclass
class AIRun:
    status: Literal["ok", "needs_review", "waiting_quota"]
    output: dict[str, Any] | None
    result_id: uuid.UUID
    provider: str | None = None
    model: str | None = None
    cached: bool = False
    retry_at: datetime | None = None
    errors: list[str] = field(default_factory=list)


def estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)


class LLMService:
    def __init__(
        self,
        db: Session,
        providers: dict[str, LLMProvider] | None = None,
        limiter: RateLimiter | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.db = db
        self.config = settings_service.get(db, "ai")
        self.providers = providers if providers is not None else default_providers()
        self.limiter = limiter or RateLimiter(get_redis(), float(self.config["limit_fraction"]))
        self._sleep = sleep
        app_settings = get_settings()
        self._backoff = app_settings.ai_backoff_base_seconds
        self._max_wait = app_settings.ai_max_wait_seconds

    # ----------------------------------------------------------------- helpers
    def _limits(self, provider: str, model: str) -> Limits:
        raw = self.config["limits"].get(f"{provider}:{model}")
        if not raw:
            # Unknown model: be conservative rather than unlimited.
            raw = {"rpm": 5, "tpm": 10000, "rpd": 100}
        return Limits(rpm=int(raw["rpm"]), tpm=int(raw["tpm"]), rpd=int(raw["rpd"]))

    def _provider_chain(self, purpose: str, data_level: DataLevel) -> list[tuple[str, str]]:
        models = self.config["models"].get(purpose, {})
        order: list[str] = list(self.config["provider_order"])
        if data_level == "confidential":
            allowed = set(self.config.get("no_training_providers", []))
            order = [p for p in order if p in allowed]
            if not order:
                raise AIUnavailable(
                    "AI is off for confidential records: no provider that does not train on "
                    "data is configured (Section 7)."
                )
        chain = [
            (name, models[name])
            for name in order
            if name in models and name in self.providers and self.providers[name].is_configured()
        ]
        if not chain:
            raise AIUnavailable(f"No AI provider configured for '{purpose}'. Set the API keys.")
        return chain

    def _acquire(self, provider: str, model: str, est_tokens: int) -> bool:
        """Block for short waits; return False if today's quota is used up."""
        limits = self._limits(provider, model)
        waited = 0.0
        while True:
            res = self.limiter.acquire(provider, model, limits, est_tokens)
            if res.allowed:
                return True
            if res.daily_exhausted:
                return False
            if waited + res.wait_seconds > self._max_wait:
                raise QuotaWait(res.wait_seconds)
            self._sleep(res.wait_seconds)
            waited += res.wait_seconds

    def _record_usage(
        self,
        provider: str,
        model: str,
        *,
        input_tokens: int = 0,
        output_tokens: int = 0,
        rate_limited: bool = False,
        failed: bool = False,
    ) -> None:
        day = datetime.strptime(quota_day(), "%Y-%m-%d").date()
        values = {
            "requests": 1,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "errors_429": 1 if rate_limited else 0,
            "failures": 1 if failed else 0,
        }
        stmt = insert(AIUsage).values(
            id=uuid.uuid4(), provider=provider, model=model, date=day, **values
        )
        stmt = stmt.on_conflict_do_update(
            constraint="uq_ai_usage_day",
            set_={k: getattr(AIUsage, k) + stmt.excluded[k] for k in values},
        )
        self.db.execute(stmt)
        self.db.commit()
        self._maybe_alert_usage(provider, model)

    def _maybe_alert_usage(self, provider: str, model: str) -> None:
        """Alert Admins once per day when 80% of the enforced daily cap is used (rule 11)."""
        cap = self.limiter.capacity(self._limits(provider, model)).rpd
        used = self.limiter.used_today(provider, model)
        if used < 0.8 * cap:
            return
        from app.services import notification_service

        notification_service.notify_admins(
            self.db,
            event_type="ai_quota",
            title=f"AI quota at {used}/{cap} requests today for {provider}:{model}",
            body="AI jobs will wait for the daily reset when the cap is reached.",
            link="/admin/ai",
            dedupe_key=f"ai_quota:{provider}:{model}:{quota_day()}",
        )

    def _store(
        self,
        spec: PromptSpec,
        input_hash: str,
        status: str,
        *,
        output: dict[str, Any] | None,
        provider: str | None,
        model: str | None,
        error: str | None,
        started: float,
        entity_type: str | None,
        entity_id: uuid.UUID | None,
    ) -> AIResult:
        row = AIResult(
            task_id=spec.task_id,
            prompt_version=spec.version,
            provider=provider,
            model=model,
            status=status,
            entity_type=entity_type,
            entity_id=entity_id,
            input_hash=input_hash,
            output=output,
            valid=status == "ok",
            error=error,
            duration_ms=int((time.monotonic() - started) * 1000),
        )
        self.db.add(row)
        self.db.commit()
        return row

    def _cached_copy(
        self,
        cached: AIResult,
        spec: PromptSpec,
        entity_type: str | None,
        entity_id: uuid.UUID,
    ) -> AIResult:
        """A cached answer reused for another record gets its own row (no AI call, no quota),
        so each record has its AI history: corrections and the accuracy report need it."""
        own = self.db.scalar(
            select(AIResult)
            .where(
                AIResult.task_id == spec.task_id,
                AIResult.input_hash == cached.input_hash,
                AIResult.entity_id == entity_id,
                AIResult.status == "ok",
            )
            .limit(1)
        )
        if own is not None:
            return own
        row = AIResult(
            task_id=spec.task_id,
            prompt_version=cached.prompt_version,
            provider=cached.provider,
            model=cached.model,
            status="ok",
            entity_type=entity_type,
            entity_id=entity_id,
            input_hash=cached.input_hash,
            output=cached.output,
            valid=True,
            duration_ms=0,
        )
        self.db.add(row)
        self.db.commit()
        return row

    # ----------------------------------------------------------------- public API
    def run(
        self,
        task_id: str,
        inputs: dict[str, Any],
        *,
        data_level: DataLevel = "public",
        known_names: Iterable[str] = (),
        entity_type: str | None = None,
        entity_id: uuid.UUID | None = None,
        use_cache: bool = True,
    ) -> AIRun:
        spec = load_prompt(task_id)
        started = time.monotonic()
        chain = self._provider_chain(spec.purpose, data_level)

        input_hash = hashlib.sha256(
            _canonical([task_id, spec.version, data_level, inputs]).encode()
        ).hexdigest()
        if use_cache:
            cached = self.db.scalar(
                select(AIResult)
                .where(
                    AIResult.task_id == task_id,
                    AIResult.input_hash == input_hash,
                    AIResult.status == "ok",
                )
                .order_by(AIResult.created_at.desc())
                .limit(1)
            )
            if cached is not None:
                if entity_id is not None and cached.entity_id != entity_id:
                    cached = self._cached_copy(cached, spec, entity_type, entity_id)
                return AIRun(
                    "ok", cached.output, cached.id, cached.provider, cached.model, cached=True
                )

        redactor = Redactor(known_names)
        safe_inputs = redactor.redact_obj(inputs) if data_level != "public" else inputs
        base_prompt = spec.render(safe_inputs)
        schema = spec.json_schema()
        errors: list[str] = []

        for provider_name, model in chain:
            provider = self.providers[provider_name]
            prompt = base_prompt
            failures = 0
            invalid = 0
            while True:
                est = estimate_tokens(spec.system + prompt) + 1024
                if not self._acquire(provider_name, model, est):
                    errors.append(f"{provider_name}:{model}: daily quota used")
                    break
                try:
                    completion = provider.generate(
                        model=model,
                        system=spec.system,
                        prompt=prompt,
                        json_schema=schema,
                        temperature=spec.temperature,
                    )
                except (ProviderRateLimited, ProviderUnavailable) as exc:
                    failures += 1
                    self._record_usage(
                        provider_name,
                        model,
                        rate_limited=isinstance(exc, ProviderRateLimited),
                        failed=True,
                    )
                    errors.append(f"{provider_name}:{model}: {type(exc).__name__}")
                    if failures >= MAX_PROVIDER_TRIES:
                        break
                    self._sleep(self._backoff * 2 ** (failures - 1))
                    continue
                except ProviderError as exc:
                    self._record_usage(provider_name, model, failed=True)
                    errors.append(f"{provider_name}:{model}: {exc}")
                    log.warning(
                        "ai_provider_error", extra={"provider": provider_name, "task": task_id}
                    )
                    break

                used = completion.input_tokens + completion.output_tokens
                self.limiter.add_tokens_used(provider_name, model, used - est)
                self._record_usage(
                    provider_name,
                    model,
                    input_tokens=completion.input_tokens,
                    output_tokens=completion.output_tokens,
                )
                try:
                    parsed = spec.schema.model_validate_json(_strip_fences(completion.text))
                except ValidationError as exc:
                    invalid += 1
                    errors.append(f"invalid output: {exc.error_count()} error(s)")
                    if invalid > MAX_VALIDATION_RETRIES:
                        row = self._store(
                            spec,
                            input_hash,
                            "needs_review",
                            output={"raw": redactor.restore(completion.text)},
                            provider=provider_name,
                            model=model,
                            error=str(exc)[:2000],
                            started=started,
                            entity_type=entity_type,
                            entity_id=entity_id,
                        )
                        return AIRun(
                            "needs_review", None, row.id, provider_name, model, errors=errors
                        )
                    prompt = (
                        base_prompt
                        + "\n\nYour previous answer was not valid for the JSON schema. "
                        + "Validation errors:\n"
                        + _short_errors(exc)
                        + "\nReturn only corrected JSON."
                    )
                    continue

                output = redactor.restore(parsed.model_dump(mode="json"))
                row = self._store(
                    spec,
                    input_hash,
                    "ok",
                    output=output,
                    provider=provider_name,
                    model=model,
                    error=None,
                    started=started,
                    entity_type=entity_type,
                    entity_id=entity_id,
                )
                return AIRun("ok", output, row.id, provider_name, model, errors=errors)

        retry_at = next_quota_reset()
        row = self._store(
            spec,
            input_hash,
            "waiting_quota",
            output=None,
            provider=None,
            model=None,
            error="; ".join(errors)[:2000],
            started=started,
            entity_type=entity_type,
            entity_id=entity_id,
        )
        return AIRun("waiting_quota", None, row.id, retry_at=retry_at, errors=errors)

    def transcribe(
        self,
        audio: bytes,
        filename: str,
        *,
        language: str | None = None,
        prompt: str | None = None,
    ) -> Transcription:
        """Speech to text (AA-05) on the providers configured for "speech" (Whisper on Groq).

        Audio cannot be redacted, so callers must not send recordings of confidential calls
        (Section 7). Same limiter, backoff and usage records as `run()`. Raises AIUnavailable
        when no speech provider is configured and QuotaExhausted when today's quota is used.
        """
        models = self.config["models"].get("speech", {})
        chain = [
            (name, model)
            for name, model in models.items()
            if name in self.providers
            and self.providers[name].is_configured()
            and hasattr(self.providers[name], "transcribe")
        ]
        if not chain:
            raise AIUnavailable("No speech-to-text provider configured. Set GROQ_API_KEY.")
        errors: list[str] = []
        for provider_name, model in chain:
            provider: Any = self.providers[provider_name]
            failures = 0
            while True:
                if not self._acquire(provider_name, model, 1):
                    errors.append(f"{provider_name}:{model}: daily quota used")
                    break
                try:
                    result: Transcription = provider.transcribe(
                        model=model,
                        filename=filename,
                        audio=audio,
                        language=language,
                        prompt=prompt,
                    )
                except (ProviderRateLimited, ProviderUnavailable) as exc:
                    failures += 1
                    self._record_usage(
                        provider_name,
                        model,
                        rate_limited=isinstance(exc, ProviderRateLimited),
                        failed=True,
                    )
                    errors.append(f"{provider_name}:{model}: {type(exc).__name__}")
                    if failures >= MAX_PROVIDER_TRIES:
                        break
                    self._sleep(self._backoff * 2 ** (failures - 1))
                    continue
                except ProviderError as exc:
                    self._record_usage(provider_name, model, failed=True)
                    raise AIUnavailable(f"Transcription failed: {exc}") from exc
                self._record_usage(
                    provider_name, model, input_tokens=int(result.duration_seconds or 0)
                )
                return result
        if any("daily quota" in e for e in errors):
            raise QuotaExhausted(next_quota_reset())
        raise AIUnavailable("Transcription failed: " + "; ".join(errors)[:500])

    def embed(
        self,
        texts: list[str],
        *,
        task_type: str = "RETRIEVAL_DOCUMENT",
        data_level: DataLevel = "internal",
        known_names: Iterable[str] = (),
    ) -> list[list[float]]:
        """Embeddings use Gemini only. On quota exhaustion raise QuotaExhausted (no fallback)."""
        if data_level == "confidential":
            raise AIUnavailable("Embeddings are off for confidential data")
        models = self.config["models"].get("embedding", {})
        provider_name = "gemini"
        provider = self.providers.get(provider_name)
        model = models.get(provider_name)
        if provider is None or model is None or not provider.is_configured():
            raise AIUnavailable("Gemini embedding model is not configured")
        if data_level == "internal":
            redactor = Redactor(known_names)
            texts = [redactor.redact(t) for t in texts]

        vectors: list[list[float]] = []
        for start in range(0, len(texts), 50):
            batch = texts[start : start + 50]
            est = sum(estimate_tokens(t) for t in batch)
            # Each text counts as one request against the quota (conservative).
            for _ in batch:
                if not self._acquire(provider_name, model, max(1, est // len(batch))):
                    raise QuotaExhausted(next_quota_reset())
            failures = 0
            while True:
                try:
                    vectors.extend(
                        provider.embed(
                            model=model,
                            texts=batch,
                            task_type=task_type,
                            dimensions=EMBEDDING_DIMENSIONS,
                        )
                    )
                    self._record_usage(provider_name, model, input_tokens=est)
                    break
                except (ProviderRateLimited, ProviderUnavailable) as exc:
                    failures += 1
                    self._record_usage(
                        provider_name,
                        model,
                        rate_limited=isinstance(exc, ProviderRateLimited),
                        failed=True,
                    )
                    if failures >= MAX_PROVIDER_TRIES:
                        # Probably a minute-level limit on Google's side: try again later.
                        raise QuotaWait(300) from exc
                    self._sleep(self._backoff * 2 ** (failures - 1))
        return vectors


def _strip_fences(text: str) -> str:
    t = text.strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[1] if "\n" in t else t[3:]
        if t.rstrip().endswith("```"):
            t = t.rstrip()[:-3]
    return t.strip()


def _short_errors(exc: ValidationError) -> str:
    return "\n".join(
        f"- {'.'.join(str(p) for p in e['loc']) or '(root)'}: {e['msg']}" for e in exc.errors()
    )[:1500]

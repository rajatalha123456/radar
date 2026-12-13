"""Redis token-bucket rate limiter at 80% of free-tier limits (Section 7, rule 2)."""

from datetime import datetime
from zoneinfo import ZoneInfo

from app.ai.rate_limiter import Limits, RateLimiter, next_quota_reset


def test_capacity_is_80_percent(redis) -> None:
    cap = RateLimiter(redis).capacity(Limits(rpm=10, tpm=1000, rpd=250))
    assert (cap.rpm, cap.tpm, cap.rpd) == (8, 800, 200)


def test_rpm_bucket_blocks_and_reports_wait(redis) -> None:
    limiter = RateLimiter(redis)
    limits = Limits(rpm=10, tpm=1_000_000, rpd=1000)
    results = [limiter.acquire("gemini", "m", limits, 10) for _ in range(9)]
    assert all(r.allowed for r in results[:8])
    assert not results[8].allowed and results[8].reason == "rpm"
    assert 0 < results[8].wait_seconds <= 60 / 8 + 0.1


def test_tpm_bucket(redis) -> None:
    limiter = RateLimiter(redis)
    limits = Limits(rpm=100, tpm=1000, rpd=1000)  # 800 tokens/min enforced
    assert limiter.acquire("groq", "m", limits, 700).allowed
    blocked = limiter.acquire("groq", "m", limits, 200)
    assert not blocked.allowed and blocked.reason == "tpm"


def test_daily_cap(redis) -> None:
    limiter = RateLimiter(redis)
    limits = Limits(rpm=1000, tpm=1_000_000, rpd=5)  # 4 per day enforced
    assert all(limiter.acquire("gemini", "d", limits, 1).allowed for _ in range(4))
    res = limiter.acquire("gemini", "d", limits, 1)
    assert res.daily_exhausted
    assert limiter.used_today("gemini", "d") == 4


def test_limits_are_per_provider_and_model(redis) -> None:
    limiter = RateLimiter(redis)
    limits = Limits(rpm=1000, tpm=1_000_000, rpd=2)  # 1 per day enforced
    assert limiter.acquire("gemini", "a", limits, 1).allowed
    assert limiter.acquire("gemini", "b", limits, 1).allowed
    assert limiter.acquire("groq", "a", limits, 1).allowed
    assert not limiter.acquire("gemini", "a", limits, 1).allowed


def test_next_reset_is_after_pacific_midnight() -> None:
    pt = ZoneInfo("America/Los_Angeles")
    reset = next_quota_reset(datetime(2026, 12, 11, 23, 0, tzinfo=pt))
    assert reset == datetime(2026, 12, 12, 0, 5, tzinfo=pt)

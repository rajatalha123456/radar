"""Redis token-bucket rate limiter per provider and model (BRD Section 7, rule 2).

Three limits are enforced atomically (one Lua script): requests per minute and tokens per
minute as token buckets, and requests per day as a counter that resets at the provider's daily
reset time. Capacities are a fraction (default 80%) of the configured free-tier limits.
"""

import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from redis import Redis

# Gemini free-tier daily quotas reset at midnight Pacific time; we use the same boundary for
# every provider so that "after the daily reset" is one well-defined moment.
QUOTA_RESET_TZ = ZoneInfo("America/Los_Angeles")

_LUA = """
local now = tonumber(ARGV[1])
local rpm_cap = tonumber(ARGV[2])
local tpm_cap = tonumber(ARGV[3])
local rpd_cap = tonumber(ARGV[4])
local tokens = tonumber(ARGV[5])
local day_ttl = tonumber(ARGV[6])

local day_count = tonumber(redis.call('GET', KEYS[3]) or '0')
if day_count + 1 > rpd_cap then
  return {0, '-1', 'rpd'}
end

local function level(key, cap)
  local data = redis.call('HMGET', key, 'v', 'ts')
  local v = tonumber(data[1])
  local ts = tonumber(data[2])
  if v == nil then return cap end
  return math.min(cap, v + (now - ts) * cap / 60.0)
end

if tokens > tpm_cap then tokens = tpm_cap end
local r = level(KEYS[1], rpm_cap)
local t = level(KEYS[2], tpm_cap)
local wait = 0
local reason = ''
if r < 1 then
  wait = (1 - r) * 60.0 / rpm_cap
  reason = 'rpm'
end
if t < tokens then
  local w2 = (tokens - t) * 60.0 / tpm_cap
  if w2 > wait then wait = w2; reason = 'tpm' end
end
if wait > 0 then
  return {0, tostring(wait), reason}
end
redis.call('HSET', KEYS[1], 'v', r - 1, 'ts', now)
redis.call('HSET', KEYS[2], 'v', t - tokens, 'ts', now)
redis.call('EXPIRE', KEYS[1], 120)
redis.call('EXPIRE', KEYS[2], 120)
redis.call('INCR', KEYS[3])
redis.call('EXPIRE', KEYS[3], day_ttl)
return {1, '0', ''}
"""


@dataclass(frozen=True)
class Limits:
    rpm: int
    tpm: int
    rpd: int


@dataclass(frozen=True)
class Acquire:
    allowed: bool
    wait_seconds: float = 0.0
    reason: str = ""

    @property
    def daily_exhausted(self) -> bool:
        return not self.allowed and self.reason == "rpd"


def quota_day(now: datetime | None = None) -> str:
    return (now or datetime.now(QUOTA_RESET_TZ)).astimezone(QUOTA_RESET_TZ).strftime("%Y-%m-%d")


def next_quota_reset(now: datetime | None = None) -> datetime:
    local = (now or datetime.now(QUOTA_RESET_TZ)).astimezone(QUOTA_RESET_TZ)
    midnight = datetime(local.year, local.month, local.day, tzinfo=QUOTA_RESET_TZ)
    return midnight + timedelta(days=1, minutes=5)


class RateLimiter:
    def __init__(self, redis: Redis, fraction: float = 0.8) -> None:
        self._redis = redis
        self._fraction = fraction
        self._script = redis.register_script(_LUA)

    def capacity(self, limits: Limits) -> Limits:
        f = self._fraction
        return Limits(
            rpm=max(1, int(limits.rpm * f)),
            tpm=max(1, int(limits.tpm * f)),
            rpd=max(1, int(limits.rpd * f)),
        )

    @staticmethod
    def _keys(provider: str, model: str) -> list[str]:
        base = f"ai:rl:{provider}:{model}"
        return [f"{base}:rpm", f"{base}:tpm", f"{base}:rpd:{quota_day()}"]

    def acquire(self, provider: str, model: str, limits: Limits, est_tokens: int) -> Acquire:
        cap = self.capacity(limits)
        allowed, wait, reason = self._script(
            keys=self._keys(provider, model),
            args=[time.time(), cap.rpm, cap.tpm, cap.rpd, max(1, est_tokens), 2 * 86400],
        )
        if int(allowed) == 1:
            return Acquire(True)
        return Acquire(False, float(wait) if reason != "rpd" else 0.0, str(reason))

    def add_tokens_used(self, provider: str, model: str, extra_tokens: int) -> None:
        """Charge tokens beyond the estimate after the call (the bucket may go into debt)."""
        if extra_tokens > 0:
            self._redis.hincrbyfloat(self._keys(provider, model)[1], "v", -extra_tokens)

    def used_today(self, provider: str, model: str) -> int:
        return int(self._redis.get(self._keys(provider, model)[2]) or 0)

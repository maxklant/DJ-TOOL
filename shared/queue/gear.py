"""Gear-lever concurrency control.

Per ARCHITECTURE.md / DOMAIN_RULES.md: a single Redis key `system:gear`
(values: quiet | normal | turbo) caps how many workers each lane may run
concurrently. A worker that finds the cap exceeded backs off 30s and retries.

The acquire/release primitives are atomic via Lua so two workers racing on
the same lane cannot both slip past the cap.
"""

from __future__ import annotations

import logging
from typing import Literal

from redis.asyncio import Redis

logger = logging.getLogger("shared.queue.gear")

Lane = Literal["hot", "cold"]
Gear = Literal["quiet", "normal", "turbo"]

GEAR_KEY = "system:gear"
ACTIVE_KEY_FMT = "system:lane:{lane}:active"
DEFAULT_GEAR: Gear = "normal"

# TTL on the active-slot counter. A worker SIGKILL'd between `try_acquire`'s
# INCR and the `finally:` DECR leaks a slot; if cap is reached by leaks the
# lane is permanently starved (workers find cap_exceeded forever). The TTL
# bounds the leak: at most LANE_ACTIVE_TTL_S of stuck state per crash before
# the key auto-clears. Healthy workers refresh the TTL each tick (via
# `refresh()`) so legitimate long-running batches never trip it.
#
# Value picked: 30 minutes. Each tick processes up to BATCH=10 messages; the
# longest single message is the download-worker's slskd transfer at 600s, so
# the worst legitimate batch is ~100 min — but the worker calls refresh()
# between every message, so only a single message's worth of progress
# (~10 min max) must fit inside the TTL window. 30 min gives 3x headroom.
LANE_ACTIVE_TTL_S = 1800

GEAR_CAPS: dict[str, dict[str, int]] = {
    "quiet": {"hot": 1, "cold": 0},
    "normal": {"hot": 2, "cold": 1},
    # Bumped 2026-06-07 to relieve the throughput floor under Soulseek-peer
    # network conditions: with the rev-2 search expansion + #2 candidate
    # fallback in place, the local concurrency cap was the active limiter
    # when many tracks had no offline candidates. 50% increase keeps slskd
    # rate-limit risk modest (slskd handles ~6 concurrent search POSTs and
    # ~8 concurrent transfer initiations comfortably in observation).
    "turbo": {"hot": 6, "cold": 6},
}

# Atomic try-acquire. INCR + check-against-cap; rollback (DECR) and return 0
# on cap exceeded. On success, EXPIRE the key so a leaked slot cannot pin
# the lane forever. Single-server-side execution = race-free.
_TRY_ACQUIRE_LUA = """
local active = redis.call('INCR', KEYS[1])
local cap = tonumber(ARGV[1])
if active > cap then
    redis.call('DECR', KEYS[1])
    return 0
end
redis.call('EXPIRE', KEYS[1], tonumber(ARGV[2]))
return 1
"""

# DECR clamped at zero, in case a worker over-releases (defensive — should
# not happen, but a leak here can pin the lane below cap permanently).
_RELEASE_LUA = """
local v = redis.call('DECR', KEYS[1])
if v < 0 then
    redis.call('SET', KEYS[1], 0)
    return 0
end
return v
"""

# Refresh the TTL on a key that's actively held. Called between messages in a
# long batch so a healthy worker's slot doesn't expire while still in use.
# Only sets EXPIRE if the key exists (avoids racing a release that already
# deleted/zeroed it).
_REFRESH_LUA = """
if redis.call('EXISTS', KEYS[1]) == 1 then
    redis.call('EXPIRE', KEYS[1], tonumber(ARGV[1]))
end
return 1
"""


class GearLever:
    """Read system:gear, return per-lane caps, atomically acquire/release."""

    def __init__(self, redis: Redis, *, active_ttl_s: int = LANE_ACTIVE_TTL_S) -> None:
        self.redis = redis
        self._active_ttl_s = active_ttl_s

    async def get_gear(self) -> Gear:
        raw = await self.redis.get(GEAR_KEY)
        if raw is None:
            return DEFAULT_GEAR
        if isinstance(raw, bytes):
            raw = raw.decode()
        if raw not in GEAR_CAPS:
            logger.warning(
                "unknown_gear_value",
                extra={"value": raw, "fallback": DEFAULT_GEAR},
            )
            return DEFAULT_GEAR
        return raw  # type: ignore[return-value]

    async def set_gear(self, gear: Gear) -> None:
        if gear not in GEAR_CAPS:
            raise ValueError(f"unknown gear: {gear}")
        await self.redis.set(GEAR_KEY, gear)

    async def get_cap(self, lane: Lane) -> int:
        gear = await self.get_gear()
        return GEAR_CAPS[gear][lane]

    async def try_acquire(self, lane: Lane) -> bool:
        """Atomically reserve a slot if under cap. False if cap exceeded."""
        cap = await self.get_cap(lane)
        if cap <= 0:
            return False
        result = await self.redis.eval(
            _TRY_ACQUIRE_LUA,
            1,
            ACTIVE_KEY_FMT.format(lane=lane),
            cap,
            self._active_ttl_s,
        )
        return int(result) == 1

    async def release(self, lane: Lane) -> int:
        """Return a slot. Clamped at zero so over-release can't poison the cap."""
        result = await self.redis.eval(
            _RELEASE_LUA,
            1,
            ACTIVE_KEY_FMT.format(lane=lane),
        )
        return int(result)

    async def refresh(self, lane: Lane) -> None:
        """Refresh the TTL on a held slot. No-op if the key doesn't exist
        (e.g. it expired between messages — race with a parallel release).

        Called by `BaseWorker` between messages in a multi-message tick so
        legitimately long batches don't trip the leak-recovery TTL.
        """
        await self.redis.eval(
            _REFRESH_LUA,
            1,
            ACTIVE_KEY_FMT.format(lane=lane),
            self._active_ttl_s,
        )

    async def active_count(self, lane: Lane) -> int:
        raw = await self.redis.get(ACTIVE_KEY_FMT.format(lane=lane))
        if raw is None:
            return 0
        if isinstance(raw, bytes):
            raw = raw.decode()
        return int(raw)

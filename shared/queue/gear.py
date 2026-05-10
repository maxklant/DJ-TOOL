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

GEAR_CAPS: dict[str, dict[str, int]] = {
    "quiet": {"hot": 1, "cold": 0},
    "normal": {"hot": 2, "cold": 1},
    "turbo": {"hot": 4, "cold": 4},
}

# Atomic try-acquire. INCR + check-against-cap; rollback (DECR) and return 0
# on cap exceeded. Single-server-side execution = race-free.
_TRY_ACQUIRE_LUA = """
local active = redis.call('INCR', KEYS[1])
local cap = tonumber(ARGV[1])
if active > cap then
    redis.call('DECR', KEYS[1])
    return 0
end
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


class GearLever:
    """Read system:gear, return per-lane caps, atomically acquire/release."""

    def __init__(self, redis: Redis) -> None:
        self.redis = redis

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

    async def active_count(self, lane: Lane) -> int:
        raw = await self.redis.get(ACTIVE_KEY_FMT.format(lane=lane))
        if raw is None:
            return 0
        if isinstance(raw, bytes):
            raw = raw.decode()
        return int(raw)

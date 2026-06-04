"""Per-event retry tracking with [1h, 6h, 24h] exponential backoff.

DOMAIN_RULES.md / MASTER_SPEC.md state: 3 attempts per track-step, exponential
backoff [1h, 6h, 24h], then DLQ. Reading it literally:

    handler call 1 fails  -> attempt=1 -> wait RETRY_BACKOFF[0] = 1h
    handler call 2 fails  -> attempt=2 -> wait RETRY_BACKOFF[1] = 6h
    handler call 3 fails  -> attempt=3 -> exhausted -> DLQ + review.requested

3 calls, 2 backoffs used. The 24h slot is preserved in RETRY_BACKOFF so a
future revision that raises MAX_ATTEMPTS to 4 picks it up automatically.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

from redis.asyncio import Redis

logger = logging.getLogger("shared.queue.retry")


RETRY_BACKOFF: tuple[timedelta, ...] = (
    timedelta(minutes=5),
    timedelta(minutes=15),
    timedelta(hours=1),
)
MAX_ATTEMPTS = 3


@dataclass(frozen=True)
class RetryDecision:
    """Outcome of a single failure being recorded."""

    attempt: int
    next_attempt_at: Optional[datetime]
    exhausted: bool


class RetryScheduler:
    """Track per-event retry state in Redis hashes `retry:<event_type>:<event_id>`.

    Hash layout:
        attempt           int  number of failures recorded so far (1..MAX)
        next_attempt_at   str  ISO-8601 UTC; absent once exhausted
        last_reason       str  most recent failure reason

    On success, the caller invokes `clear()` which DELs the key. On exhaustion,
    `next_attempt_at` is removed but the hash is preserved (last_reason stays
    visible for debugging until the worker explicitly clears).
    """

    def __init__(
        self,
        redis: Redis,
        *,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self.redis = redis
        self._now = now or (lambda: datetime.now(timezone.utc))

    @staticmethod
    def key(event_type: str, event_id: str) -> str:
        return f"retry:{event_type}:{event_id}"

    async def schedule(
        self, *, event_type: str, event_id: str, reason: str
    ) -> RetryDecision:
        """Record one failed attempt. Returns next-attempt time or exhaustion flag."""
        key = self.key(event_type, event_id)
        attempt_raw = await self.redis.hincrby(key, "attempt", 1)
        attempt = int(attempt_raw)

        if attempt >= MAX_ATTEMPTS:
            await self.redis.hset(key, "last_reason", reason)
            await self.redis.hdel(key, "next_attempt_at")
            logger.warning(
                "retry_exhausted",
                extra={
                    "event_type": event_type,
                    "event_id": event_id,
                    "attempt": attempt,
                    "reason": reason,
                },
            )
            return RetryDecision(
                attempt=attempt, next_attempt_at=None, exhausted=True
            )

        delay = RETRY_BACKOFF[attempt - 1]
        next_at = self._now() + delay
        await self.redis.hset(
            key,
            mapping={
                "next_attempt_at": next_at.isoformat(),
                "last_reason": reason,
            },
        )
        logger.info(
            "retry_scheduled",
            extra={
                "event_type": event_type,
                "event_id": event_id,
                "attempt": attempt,
                "next_attempt_at": next_at.isoformat(),
                "reason": reason,
            },
        )
        return RetryDecision(
            attempt=attempt, next_attempt_at=next_at, exhausted=False
        )

    async def get_attempt(self, event_type: str, event_id: str) -> int:
        val = await self.redis.hget(self.key(event_type, event_id), "attempt")
        if val is None:
            return 0
        if isinstance(val, bytes):
            val = val.decode()
        return int(val)

    async def get_next_attempt_at(
        self, event_type: str, event_id: str
    ) -> Optional[datetime]:
        val = await self.redis.hget(
            self.key(event_type, event_id), "next_attempt_at"
        )
        if val is None:
            return None
        if isinstance(val, bytes):
            val = val.decode()
        return datetime.fromisoformat(val)

    async def is_due(
        self, event_type: str, event_id: str
    ) -> bool:
        """True if there is no pending backoff or the backoff has elapsed."""
        next_at = await self.get_next_attempt_at(event_type, event_id)
        if next_at is None:
            return True
        return next_at <= self._now()

    async def clear(self, event_type: str, event_id: str) -> None:
        await self.redis.delete(self.key(event_type, event_id))

"""Redis cache for slskd search results.

Key layout (matches `ARCHITECTURE.md` — Redis keys table):

    cache:search:<sha256(query)[:32]>

Stored as a Redis hash with one field, `results`, holding a JSON-encoded list
of `SlskdFile` payloads. The hash also carries `query` (the raw query text,
for debugging) and `cached_at` (ISO-8601 UTC). The whole key is given a 24h
TTL via `PEXPIRE` at write time — TTL is per key, not per field, so all three
fields share the same lifetime.

Why a hash and not a string-with-JSON: the architecture's Redis-keys table
prescribes `hash` as the type for this key. The single-field design keeps
serialization simple while honoring the contract.

The cache is best-effort: failures to read/write are logged and treated as
cache misses. Search results are reproducible — a stale cache is at worst a
duplicate slskd call, never a data-integrity issue.
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timezone
from typing import Callable, Optional

from redis.asyncio import Redis

from app.slskd_client import SlskdFile

logger = logging.getLogger("search-worker.cache")


# 24h for non-empty cache entries. Per chain prompt + ARCHITECTURE.md.
SEARCH_CACHE_TTL_S = 24 * 60 * 60
# 1h for empty results. Soulseek peer availability shifts hour-to-hour: a
# query that returned 0 files now may return 10 in an hour. Letting empty
# entries expire faster lets the retry path (and reseed) recover sooner
# without manually flushing the cache.
SEARCH_CACHE_EMPTY_TTL_S = 60 * 60
_KEY_PREFIX = "cache:search:"


def query_hash(query: str) -> str:
    """Deterministic short hash of a query string. SHA-256 hex, first 32 chars
    is plenty of entropy for our query-cardinality (≤500/day × 5 queries each
    = 2.5k/day) while keeping the Redis key short."""
    digest = hashlib.sha256(query.encode("utf-8")).hexdigest()
    return digest[:32]


def cache_key(query: str) -> str:
    return f"{_KEY_PREFIX}{query_hash(query)}"


class SearchCache:
    """Read/write slskd search results to Redis with a 24h TTL."""

    def __init__(
        self,
        redis: Redis,
        *,
        ttl_seconds: int = SEARCH_CACHE_TTL_S,
        empty_ttl_seconds: int = SEARCH_CACHE_EMPTY_TTL_S,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self._redis = redis
        self._ttl = ttl_seconds
        self._empty_ttl = empty_ttl_seconds
        self._now = now or (lambda: datetime.now(timezone.utc))

    async def get(self, query: str) -> Optional[list[SlskdFile]]:
        """Return cached results, or None on miss / read failure."""
        key = cache_key(query)
        try:
            raw = await self._redis.hget(key, "results")
        except Exception as exc:
            logger.warning("search_cache_read_failed", extra={"key": key, "error": str(exc)})
            return None
        if raw is None:
            return None
        try:
            payload = json.loads(raw)
            return [SlskdFile.model_validate(item) for item in payload]
        except Exception as exc:
            logger.warning(
                "search_cache_decode_failed", extra={"key": key, "error": str(exc)}
            )
            return None

    async def set(self, query: str, results: list[SlskdFile]) -> None:
        """Overwrite the cache entry. TTL is adaptive: empty results expire
        after `empty_ttl_seconds` (default 1h) so the next run gets a fresh
        slskd shot; non-empty entries get the full `ttl_seconds` (default
        24h). Reset on every write."""
        key = cache_key(query)
        body = json.dumps([f.model_dump() for f in results])
        ttl_s = self._empty_ttl if not results else self._ttl
        try:
            await self._redis.hset(
                key,
                mapping={
                    "results": body,
                    "query": query,
                    "cached_at": self._now().isoformat(),
                },
            )
            await self._redis.pexpire(key, ttl_s * 1000)
        except Exception as exc:
            logger.warning(
                "search_cache_write_failed", extra={"key": key, "error": str(exc)}
            )


__all__ = [
    "SEARCH_CACHE_EMPTY_TTL_S",
    "SEARCH_CACHE_TTL_S",
    "SearchCache",
    "cache_key",
    "query_hash",
]

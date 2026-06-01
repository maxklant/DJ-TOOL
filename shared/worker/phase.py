"""Per-track phase tracker — Redis-backed live status of a track in the pipeline.

Why this exists: when a track is "stuck", grepping logs across 9 workers is
slow. The phase tracker lets the API answer "where is track X right now?"
with a single Redis lookup.

Design:
- Single hash per track at `track:{track_id}:phase` with fields:
    phase        — the worker-emitted phase string (e.g. "worker.hashing")
    updated_at   — ISO-8601 UTC timestamp of the last update
    worker       — which worker reported it
- 24-hour TTL so completed-and-forgotten tracks expire automatically.
- No DB schema change. Redis is canonical for live phase; the DB's
  `tracks.status` enum remains the authoritative coarse-grained state.

Workers call `set_track_phase` at every existing log boundary; the API
exposes `get_track_phase` via GET /tracks/{id}/phase.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Optional
from uuid import UUID

from redis.asyncio import Redis

logger = logging.getLogger("shared.worker.phase")

PHASE_KEY_FMT = "track:{track_id}:phase"
# 24h — long enough to debug a stuck overnight run; short enough that
# completed tracks don't accumulate indefinitely in Redis.
DEFAULT_PHASE_TTL_S = 86_400


async def set_track_phase(
    redis: Redis,
    track_id: UUID,
    phase: str,
    *,
    worker: str,
    ttl_s: int = DEFAULT_PHASE_TTL_S,
    now: Optional[datetime] = None,
) -> None:
    """Write the current phase for a track. Cheap (1 HSET + 1 EXPIRE).

    Best-effort: a Redis error here must never break the pipeline. We log
    and swallow so a transient Redis blip doesn't cascade into a retry
    storm on the underlying work.
    """
    key = PHASE_KEY_FMT.format(track_id=track_id)
    when = (now or datetime.now(timezone.utc)).isoformat()
    try:
        async with redis.pipeline(transaction=False) as pipe:
            pipe.hset(
                key,
                mapping={"phase": phase, "updated_at": when, "worker": worker},
            )
            pipe.expire(key, ttl_s)
            await pipe.execute()
    except Exception:  # pragma: no cover — defensive only
        logger.exception(
            "set_track_phase_failed",
            extra={"track_id": str(track_id), "phase": phase, "worker": worker},
        )


async def get_track_phase(
    redis: Redis, track_id: UUID
) -> Optional[dict[str, str]]:
    """Return {phase, updated_at, worker} for a track, or None if unknown."""
    key = PHASE_KEY_FMT.format(track_id=track_id)
    raw = await redis.hgetall(key)
    if not raw:
        return None
    # redis-py with decode_responses=True returns str:str; without, bytes.
    # Normalize so callers don't care.
    out: dict[str, str] = {}
    for k, v in raw.items():
        ks = k.decode() if isinstance(k, bytes) else k
        vs = v.decode() if isinstance(v, bytes) else v
        out[ks] = vs
    return out


__all__ = [
    "DEFAULT_PHASE_TTL_S",
    "PHASE_KEY_FMT",
    "get_track_phase",
    "set_track_phase",
]

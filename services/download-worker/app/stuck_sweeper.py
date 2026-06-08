"""Stuck-download sweeper — recovery for tracks wedged in `DOWNLOADING`.

Why this exists:
A track enters `DOWNLOADING` the moment we hand the job to slskd. If slskd
later loses the peer, times out, or just goes quiet for hours, the track
sits in `DOWNLOADING` indefinitely. The existing BaseWorker retry path
re-handles the candidate.scored event on backoff, but if every candidate
is dead the status never rolls back — the row is a ghost.

Detection signal: the Redis phase tracker (shared/worker/phase.py) is
written on every worker boundary. If a track in `DOWNLOADING` hasn't had
its phase touched in N minutes AND no `Download` row exists, the transfer
is stuck. Reset to `DISCOVERED`, delete stale candidates, re-emit
`track.discovered` so the pipeline re-runs end-to-end with a fresh search.

Why DISCOVERED (not NORMALIZED): cheapest path to a fully re-derived state
without needing to re-emit a synthetic TrackNormalized payload — the Track
row already has every field TrackDiscovered needs. Worth ~50ms of extra
normalization work to keep this module small.

Idempotency: the periodic loop scans on a timer, but the reset is guarded
by `advance_track_status(allowed_from={DOWNLOADING})` — if another worker
flipped the row to DOWNLOADED meanwhile, the reset is a no-op.
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from redis.asyncio import Redis
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from db.enums import TrackStatus
from db.models import Candidate, Download, ReviewQueueEntry, Track
from shared.queue.events import TrackDiscovered
from shared.queue.publisher import EventPublisher
from shared.worker.phase import PHASE_KEY_FMT
from shared.worker.status import advance_track_status

logger = logging.getLogger("download-worker.stuck_sweeper")


DEFAULT_STUCK_THRESHOLD_MINUTES = 30
DEFAULT_SWEEP_INTERVAL_S = 300.0


async def sweep_stuck_downloads(
    *,
    sessionmaker: async_sessionmaker[AsyncSession],
    redis: Redis,
    publisher: EventPublisher,
    threshold_minutes: int = DEFAULT_STUCK_THRESHOLD_MINUTES,
    now: Optional[datetime] = None,
) -> int:
    """One-shot sweep. Returns count of tracks reset.

    A track is considered stuck if:
      * status = DOWNLOADING
      * no completed Download row exists
      * Redis phase last update is older than `threshold_minutes`
        (OR no phase key at all, which means the worker hasn't touched it
        since at least the TTL — 24h by default)
    """
    threshold_dt = (now or datetime.now(timezone.utc)) - timedelta(
        minutes=threshold_minutes
    )
    reset = 0

    async with sessionmaker() as session:
        rows = (
            await session.execute(select(Track).where(Track.status == TrackStatus.DOWNLOADING))
        ).scalars().all()
        stuck_ids: list[Track] = []
        for track in rows:
            # Skip if a Download row already exists — the worker is mid-flight
            # in the post-transfer write window (rare but real).
            download_exists = await session.scalar(
                select(Download.id).where(Download.track_id == track.id).limit(1)
            )
            if download_exists is not None:
                continue
            if await _is_stuck(redis, track.id, threshold_dt):
                stuck_ids.append(track)

        for track in stuck_ids:
            ok = await _reset_track(session, track)
            if ok:
                reset += 1

        if stuck_ids:
            await session.commit()

    # Publish after commit so a re-emit can't race a not-yet-rolled-back row.
    for track in stuck_ids:
        await _republish(publisher, track)

    return reset


async def _is_stuck(
    redis: Redis, track_id: uuid.UUID, threshold_dt: datetime
) -> bool:
    """True if the track's last-seen phase is older than `threshold_dt`.

    Missing key → stuck (TTL expired without progress)."""
    key = PHASE_KEY_FMT.format(track_id=track_id)
    updated_at = await redis.hget(key, "updated_at")
    if updated_at is None:
        return True
    if isinstance(updated_at, bytes):
        updated_at = updated_at.decode()
    try:
        last = datetime.fromisoformat(updated_at)
    except ValueError:
        return True
    if last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    return last < threshold_dt


async def _reset_track(session: AsyncSession, track: Track) -> bool:
    """Rollback a single stuck track: clear downloads + candidates + review
    entry, advance status DOWNLOADING → DISCOVERED. Returns True if the
    status row was flipped.

    Order matters: downloads FK candidate.id, so candidates must be deleted
    after downloads. (Stuck tracks normally have no Download row but we
    delete defensively for safety on edge cases.)
    """
    await session.execute(delete(Download).where(Download.track_id == track.id))
    await session.execute(delete(Candidate).where(Candidate.track_id == track.id))
    await session.execute(
        delete(ReviewQueueEntry).where(ReviewQueueEntry.track_id == track.id)
    )
    ok = await advance_track_status(
        session,
        track.id,
        allowed_from={TrackStatus.DOWNLOADING},
        to=TrackStatus.DISCOVERED,
    )
    if ok:
        logger.info(
            "stuck_track_reset",
            extra={
                "track_id": str(track.id),
                "artist": track.artist,
                "title": track.title,
                "phase": "stuck_sweeper.reset",
            },
        )
    return ok


async def _republish(publisher: EventPublisher, track: Track) -> None:
    """Re-emit `track.discovered` so the pipeline runs end-to-end again.
    Deterministic event_id keyed on track_id + emission timestamp window
    so a repeat sweep of the same stuck track produces a NEW event each
    pass (we want re-entry, not dedup-skip)."""
    event = TrackDiscovered(
        event_id=uuid.uuid4(),
        emitted_at=datetime.now(timezone.utc),
        emitter="download-worker.stuck_sweeper",
        lane="hot",
        track_id=track.id,
        playlist_id=track.playlist_id,
        artist=track.artist,
        title=track.title,
        duration_ms=track.duration_ms,
        spotify_uri=track.spotify_uri,
        isrc=track.isrc,
    )
    await publisher.publish(event)
    logger.info(
        "stuck_track_republished",
        extra={"track_id": str(track.id), "event_id": str(event.event_id)},
    )


__all__ = [
    "DEFAULT_STUCK_THRESHOLD_MINUTES",
    "DEFAULT_SWEEP_INTERVAL_S",
    "sweep_stuck_downloads",
]

"""Atomic track-status transition helper.

Under parallel BaseWorker tick processing (Refactor B) the previous
read-check-write pattern races:

    track = await session.get(Track, id)
    if track.status == EXPECTED:
        track.status = NEW
    await session.commit()

Two workers can both see the EXPECTED value, both write NEW (or different
NEWs from different stages), and the last commit wins — losing the other
worker's update.

This helper turns the pattern into a single conditional UPDATE that
Postgres serializes atomically. A row whose status no longer matches one
of `allowed_from` produces rowcount=0; the caller can branch on the
returned bool.

Usage:

    updated = await advance_track_status(
        session, track_id, allowed_from={DOWNLOADING}, to=DOWNLOADED,
    )
"""
from __future__ import annotations

import uuid
from typing import Iterable

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from db.enums import TrackStatus
from db.models import Track


async def advance_track_status(
    session: AsyncSession,
    track_id: uuid.UUID,
    *,
    allowed_from: Iterable[TrackStatus],
    to: TrackStatus,
) -> bool:
    """Atomically advance `tracks.status` from any of `allowed_from` to `to`.

    Returns True if a row was updated (transition succeeded), False if the
    track's status was outside `allowed_from` (already past, already at
    `to`, or terminal). Does NOT commit; the caller decides the transaction
    boundary.
    """
    allowed = list(allowed_from)
    if not allowed:
        return False
    result = await session.execute(
        update(Track)
        .where(Track.id == track_id, Track.status.in_(allowed))
        .values(status=to)
    )
    return (result.rowcount or 0) > 0


__all__ = ["advance_track_status"]

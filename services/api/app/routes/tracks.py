"""Track + queue endpoints.

- `GET /tracks?bucket=...` returns the per-bucket list for a queue panel.
- `GET /tracks/{id}` returns a single track summary.
- `GET /tracks/{id}/waveform` streams the metadata-worker peaks JSON from
  `<MUSIC_LIBRARY_PATH>/.waveforms/<id>.json`. Returning via the api keeps
  the library directory off the public attack surface (no bind-mount on the
  frontend container).

The Review bucket is special: it's driven by `review_queue.status='pending'`
plus a join to `tracks` for the display fields, not by `tracks.status` alone.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.buckets import BUCKETS, Bucket, STATUS_BUCKET, statuses_for_bucket
from app.deps import get_redis
from db.models import ReviewQueueEntry, Track
from db.session import get_session
from shared.config import get_settings
from shared.worker.phase import get_track_phase

logger = logging.getLogger("app.routes.tracks")

router = APIRouter(prefix="/tracks", tags=["tracks"])

MAX_LIMIT = 200


class TrackSummary(BaseModel):
    id: UUID
    artist: str
    title: str
    status: str
    duration_ms: int
    created_at: datetime
    bucket: Bucket
    review_reason: Optional[str] = None


class TrackList(BaseModel):
    bucket: Bucket
    total: int
    items: list[TrackSummary]


async def _list_by_status(
    session: AsyncSession, bucket: Bucket, limit: int
) -> list[TrackSummary]:
    statuses = statuses_for_bucket(bucket)
    if not statuses:
        return []
    stmt = (
        select(Track)
        .where(Track.status.in_(statuses))
        .order_by(Track.created_at.desc())
        .limit(limit)
    )
    result = await session.execute(stmt)
    rows = result.scalars().all()
    return [
        TrackSummary(
            id=row.id,
            artist=row.artist,
            title=row.title,
            status=row.status.value,
            duration_ms=row.duration_ms,
            created_at=row.created_at,
            bucket=bucket,
        )
        for row in rows
    ]


async def _list_review(
    session: AsyncSession, limit: int
) -> list[TrackSummary]:
    stmt = (
        select(ReviewQueueEntry, Track)
        .join(Track, Track.id == ReviewQueueEntry.track_id)
        .where(ReviewQueueEntry.status == "pending")
        .order_by(ReviewQueueEntry.queued_at.desc())
        .limit(limit)
    )
    result = await session.execute(stmt)
    rows = result.all()
    return [
        TrackSummary(
            id=track.id,
            artist=track.artist,
            title=track.title,
            status=track.status.value,
            duration_ms=track.duration_ms,
            created_at=track.created_at,
            bucket="review",
            review_reason=entry.reason,
        )
        for entry, track in rows
    ]


@router.get("", response_model=TrackList)
async def list_tracks(
    bucket: Bucket = Query(..., description="Queue panel bucket"),
    limit: int = Query(50, ge=1, le=MAX_LIMIT),
    session: AsyncSession = Depends(get_session),
) -> TrackList:
    if bucket not in BUCKETS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"unknown bucket: {bucket}",
        )
    if bucket == "review":
        items = await _list_review(session, limit)
    else:
        items = await _list_by_status(session, bucket, limit)
    return TrackList(bucket=bucket, total=len(items), items=items)


@router.get("/{track_id}", response_model=TrackSummary)
async def get_track(
    track_id: UUID,
    session: AsyncSession = Depends(get_session),
) -> TrackSummary:
    stmt = select(Track).where(Track.id == track_id)
    row = (await session.execute(stmt)).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="track not found")
    bucket = STATUS_BUCKET.get(row.status, "in_progress")
    return TrackSummary(
        id=row.id,
        artist=row.artist,
        title=row.title,
        status=row.status.value,
        duration_ms=row.duration_ms,
        created_at=row.created_at,
        bucket=bucket,
    )


@router.get("/{track_id}/waveform")
async def get_waveform(track_id: UUID) -> dict:
    """Read `<MUSIC_LIBRARY_PATH>/.waveforms/<id>.json` and return as JSON.

    404 when the metadata-worker hasn't run yet for this track.
    """
    settings = get_settings()
    library = settings.music_library_path
    if not library:
        raise HTTPException(
            status_code=503, detail="MUSIC_LIBRARY_PATH not configured"
        )
    path = Path(library) / ".waveforms" / f"{track_id}.json"
    if not path.exists():
        raise HTTPException(status_code=404, detail="waveform not found")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("waveform_read_failed", extra={"path": str(path), "err": str(exc)})
        raise HTTPException(status_code=500, detail="waveform read failed") from exc


class TrackPhase(BaseModel):
    track_id: UUID
    phase: str
    updated_at: str
    worker: str


@router.get("/{track_id}/phase", response_model=TrackPhase)
async def get_phase(track_id: UUID, redis=Depends(get_redis)) -> TrackPhase:
    """Return the live pipeline phase for a track (Redis-backed).

    Returns 404 when no worker has reported a phase yet, or when the phase
    has expired (24h TTL — tracks that finished a day ago drop off).
    """
    data = await get_track_phase(redis, track_id)
    if data is None:
        raise HTTPException(status_code=404, detail="no phase recorded")
    return TrackPhase(
        track_id=track_id,
        phase=data.get("phase", ""),
        updated_at=data.get("updated_at", ""),
        worker=data.get("worker", ""),
    )


@router.get("/{track_id}/audio")
async def get_audio(
    track_id: UUID,
    session: AsyncSession = Depends(get_session),
):
    """Stream the canonical downloaded audio file for this track.

    Returns 404 if no download exists. Used by the review UI's WaveformPlayer
    so the browser can decode the file for playback while WaveSurfer renders
    the precomputed peaks for the visualization.
    """
    from db.models import Download

    stmt = (
        select(Download)
        .where(Download.track_id == track_id)
        .order_by(Download.downloaded_at.desc())
        .limit(1)
    )
    download = (await session.execute(stmt)).scalar_one_or_none()
    if download is None or not download.file_path:
        raise HTTPException(status_code=404, detail="no download for track")
    audio_path = Path(download.file_path)
    if not audio_path.exists():
        raise HTTPException(status_code=404, detail="audio file missing on disk")
    from fastapi.responses import FileResponse
    return FileResponse(audio_path)

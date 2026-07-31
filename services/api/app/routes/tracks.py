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
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.buckets import BUCKETS, Bucket, STATUS_BUCKET, statuses_for_bucket
from app.deps import get_redis
from db.enums import TrackStatus
from db.models import (
    Candidate,
    Download,
    Playlist,
    RetryLogEntry,
    ReviewQueueEntry,
    Track,
)
from db.session import get_session
from shared.config import get_settings
from shared.queue.events import TrackDiscovered
from shared.queue.publisher import EventPublisher
from shared.worker.phase import get_track_phase
from shared.worker.status import advance_track_status

logger = logging.getLogger("app.routes.tracks")

router = APIRouter(prefix="/tracks", tags=["tracks"])

# Bumped from 200 → 2500 so the playlist deep-dive page can render a full
# playlist in one go (DOMAIN_RULES caps playlist size at 2500 tracks).
MAX_LIMIT = 2500


class TrackSummary(BaseModel):
    id: UUID
    artist: str
    title: str
    status: str
    duration_ms: int
    created_at: datetime
    bucket: Bucket
    review_reason: Optional[str] = None
    bpm: Optional[float] = None
    camelot_key: Optional[str] = None
    playlist_id: Optional[UUID] = None


class TrackList(BaseModel):
    bucket: Bucket
    total: int
    items: list[TrackSummary]


def _build_filter_where(
    *,
    playlist_id: Optional[UUID],
    q: Optional[str],
    bpm_min: Optional[float],
    bpm_max: Optional[float],
    camelot_key: Optional[str],
    duration_min_ms: Optional[int],
    duration_max_ms: Optional[int],
) -> list:
    """Build the optional-filter WHERE list shared by review + status paths."""
    where: list = []
    if playlist_id is not None:
        where.append(Track.playlist_id == playlist_id)
    if q:
        like = f"%{q.lower()}%"
        where.append(
            or_(
                func.lower(Track.artist).like(like),
                func.lower(Track.title).like(like),
            )
        )
    if bpm_min is not None:
        where.append(Track.bpm >= bpm_min)
    if bpm_max is not None:
        where.append(Track.bpm <= bpm_max)
    if camelot_key:
        where.append(Track.camelot_key == camelot_key)
    if duration_min_ms is not None:
        where.append(Track.duration_ms >= duration_min_ms)
    if duration_max_ms is not None:
        where.append(Track.duration_ms <= duration_max_ms)
    return where


# Sort column whitelist. We expose only the columns that make sense for a
# DJ workflow (BPM/key for harmonic mixing, length for set planning, added
# for recency). Pre-resolving the column avoids any SQL injection risk.
_SORT_COLUMNS = {
    "added": Track.created_at,
    "bpm": Track.bpm,
    "key": Track.camelot_key,
    "duration": Track.duration_ms,
    "artist": Track.artist,
    "title": Track.title,
}


def _resolve_sort_clause(sort_by: Optional[str], sort_dir: Optional[str]):
    """Return an ORDER BY clause tuple. Defaults to `created_at DESC`.

    For nullable sort columns (bpm, camelot_key) we push NULLs to the end
    on ascending sort and to the start on descending — so a tracklist
    sorted by BPM ascending doesn't show every un-analysed track first.
    """
    col = _SORT_COLUMNS.get(sort_by or "", Track.created_at)
    descending = (sort_dir or "desc").lower() == "desc"
    order = col.desc() if descending else col.asc()
    # NULLS LAST on asc, NULLS FIRST on desc keeps the populated rows up top
    # except when the user explicitly wants the most-recent slice first
    # (created_at is non-null so this is a no-op there).
    order = order.nullslast() if not descending else order.nullslast()
    # Secondary sort on created_at so the order is stable when the primary
    # column has many ties.
    return (order, Track.created_at.desc())


async def _list_by_status(
    session: AsyncSession,
    bucket: Bucket,
    limit: int,
    *,
    playlist_id: Optional[UUID] = None,
    q: Optional[str] = None,
    bpm_min: Optional[float] = None,
    bpm_max: Optional[float] = None,
    camelot_key: Optional[str] = None,
    duration_min_ms: Optional[int] = None,
    duration_max_ms: Optional[int] = None,
    sort_by: Optional[str] = None,
    sort_dir: Optional[str] = None,
) -> list[TrackSummary]:
    statuses = statuses_for_bucket(bucket)
    if not statuses:
        return []
    where = [Track.status.in_(statuses)] + _build_filter_where(
        playlist_id=playlist_id,
        q=q,
        bpm_min=bpm_min,
        bpm_max=bpm_max,
        camelot_key=camelot_key,
        duration_min_ms=duration_min_ms,
        duration_max_ms=duration_max_ms,
    )
    order = _resolve_sort_clause(sort_by, sort_dir)
    stmt = (
        select(Track)
        .where(*where)
        .order_by(*order)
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
            bpm=row.bpm,
            camelot_key=row.camelot_key,
            playlist_id=row.playlist_id,
        )
        for row in rows
    ]


async def _list_review(
    session: AsyncSession,
    limit: int,
    *,
    playlist_id: Optional[UUID] = None,
    q: Optional[str] = None,
    bpm_min: Optional[float] = None,
    bpm_max: Optional[float] = None,
    camelot_key: Optional[str] = None,
    duration_min_ms: Optional[int] = None,
    duration_max_ms: Optional[int] = None,
    sort_by: Optional[str] = None,
    sort_dir: Optional[str] = None,
) -> list[TrackSummary]:
    where = [ReviewQueueEntry.status == "pending"] + _build_filter_where(
        playlist_id=playlist_id,
        q=q,
        bpm_min=bpm_min,
        bpm_max=bpm_max,
        camelot_key=camelot_key,
        duration_min_ms=duration_min_ms,
        duration_max_ms=duration_max_ms,
    )
    # Default review ordering is queued_at desc, but if the user asks for a
    # column-based sort we honor it; both fall back to queued_at as the
    # tiebreaker so review's natural order is preserved within ties.
    if sort_by:
        order = (*_resolve_sort_clause(sort_by, sort_dir), ReviewQueueEntry.queued_at.desc())
    else:
        order = (ReviewQueueEntry.queued_at.desc(),)
    stmt = (
        select(ReviewQueueEntry, Track)
        .join(Track, Track.id == ReviewQueueEntry.track_id)
        .where(*where)
        .order_by(*order)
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
            bpm=track.bpm,
            camelot_key=track.camelot_key,
            playlist_id=track.playlist_id,
        )
        for entry, track in rows
    ]


@router.get("", response_model=TrackList)
async def list_tracks(
    bucket: Bucket = Query(..., description="Queue panel bucket"),
    limit: int = Query(50, ge=1, le=MAX_LIMIT),
    playlist_id: Optional[UUID] = Query(
        None, description="If set, restrict results to this playlist."
    ),
    q: Optional[str] = Query(
        None,
        min_length=1,
        max_length=200,
        description="Case-insensitive substring match against artist or title.",
    ),
    bpm_min: Optional[float] = Query(None, ge=40, le=250),
    bpm_max: Optional[float] = Query(None, ge=40, le=250),
    camelot_key: Optional[str] = Query(
        None,
        pattern=r"^(1[0-2]|[1-9])[AB]$",
        description="Camelot key, e.g. '8A' or '11B'.",
    ),
    duration_min_ms: Optional[int] = Query(None, ge=0),
    duration_max_ms: Optional[int] = Query(None, ge=0),
    sort_by: Optional[str] = Query(
        None,
        pattern="^(added|bpm|key|duration|artist|title)$",
        description="Column to sort by.",
    ),
    sort_dir: Optional[str] = Query(
        None, pattern="^(asc|desc)$", description="Sort direction."
    ),
    session: AsyncSession = Depends(get_session),
) -> TrackList:
    if bucket not in BUCKETS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"unknown bucket: {bucket}",
        )
    filter_kwargs = dict(
        playlist_id=playlist_id,
        q=q,
        bpm_min=bpm_min,
        bpm_max=bpm_max,
        camelot_key=camelot_key,
        duration_min_ms=duration_min_ms,
        duration_max_ms=duration_max_ms,
    )
    # _build_filter_where only consumes the filter columns; the sort args
    # are passed through to the list helpers via filter_kwargs below.
    filter_where = _build_filter_where(**filter_kwargs)
    filter_kwargs["sort_by"] = sort_by
    filter_kwargs["sort_dir"] = sort_dir
    if bucket == "review":
        items = await _list_review(session, limit, **filter_kwargs)
        total_stmt = (
            select(func.count())
            .select_from(ReviewQueueEntry)
            .where(ReviewQueueEntry.status == "pending")
        )
        if filter_where:
            total_stmt = total_stmt.join(
                Track, Track.id == ReviewQueueEntry.track_id
            ).where(*filter_where)
    else:
        items = await _list_by_status(session, bucket, limit, **filter_kwargs)
        statuses = statuses_for_bucket(bucket)
        total_stmt = (
            select(func.count())
            .select_from(Track)
            .where(Track.status.in_(statuses), *filter_where)
        )
    total = (await session.execute(total_stmt)).scalar_one()
    return TrackList(bucket=bucket, total=total, items=items)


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
        bpm=row.bpm,
        camelot_key=row.camelot_key,
        playlist_id=row.playlist_id,
        status=row.status.value,
        duration_ms=row.duration_ms,
        created_at=row.created_at,
        bucket=bucket,
    )


class CandidateDetail(BaseModel):
    id: UUID
    uploader: str
    filename: str
    codec: Optional[str] = None
    bitrate: Optional[int] = None
    size: Optional[int] = None
    score: int
    confidence: float
    source: str


class DownloadDetail(BaseModel):
    id: UUID
    candidate_id: UUID
    file_path: str
    hash_sha256: Optional[str] = None
    filesize: Optional[int] = None
    status: Optional[str] = None
    downloaded_at: Optional[datetime] = None
    file_exists: bool = False
    file_size_on_disk: Optional[int] = None


class RetryLogDetail(BaseModel):
    id: UUID
    stage: str
    attempt: int
    reason: str
    failed_at: datetime
    next_attempt_at: Optional[datetime] = None


class TrackPhaseInline(BaseModel):
    phase: Optional[str] = None
    updated_at: Optional[str] = None
    worker: Optional[str] = None


class TrackDetail(TrackSummary):
    playlist_name: Optional[str] = None
    spotify_uri: str
    isrc: Optional[str] = None
    candidates: list[CandidateDetail] = []
    downloads: list[DownloadDetail] = []
    retry_log: list[RetryLogDetail] = []
    phase: TrackPhaseInline = TrackPhaseInline()


@router.get("/{track_id}/detail", response_model=TrackDetail)
async def get_track_detail(
    track_id: UUID,
    session: AsyncSession = Depends(get_session),
    redis=Depends(get_redis),
) -> TrackDetail:
    """Rich per-track view for the inspector page: track + playlist + all
    candidates + all downloads (with disk-existence check) + retry log +
    live phase. One DB session, ~4 queries.
    """
    track = await session.get(Track, track_id)
    if track is None:
        raise HTTPException(status_code=404, detail="track not found")

    playlist = await session.get(Playlist, track.playlist_id)

    candidates = (
        await session.execute(
            select(Candidate)
            .where(Candidate.track_id == track_id)
            .order_by(Candidate.score.desc())
        )
    ).scalars().all()
    cand_models = [
        CandidateDetail(
            id=c.id,
            uploader=c.uploader,
            filename=c.filename,
            codec=c.codec,
            bitrate=c.bitrate,
            size=c.size,
            score=c.score,
            confidence=c.confidence,
            source=c.source,
        )
        for c in candidates
    ]

    downloads = (
        await session.execute(
            select(Download)
            .where(Download.track_id == track_id)
            .order_by(Download.downloaded_at.desc())
        )
    ).scalars().all()
    dl_models: list[DownloadDetail] = []
    for d in downloads:
        path = Path(d.file_path) if d.file_path else None
        exists = bool(path and path.exists())
        size_on_disk = path.stat().st_size if exists else None
        dl_models.append(
            DownloadDetail(
                id=d.id,
                candidate_id=d.candidate_id,
                file_path=d.file_path,
                hash_sha256=d.hash_sha256,
                filesize=d.filesize,
                status=d.status,
                downloaded_at=d.downloaded_at,
                file_exists=exists,
                file_size_on_disk=size_on_disk,
            )
        )

    retries = (
        await session.execute(
            select(RetryLogEntry)
            .where(RetryLogEntry.track_id == track_id)
            .order_by(RetryLogEntry.failed_at.desc())
            .limit(20)
        )
    ).scalars().all()
    retry_models = [
        RetryLogDetail(
            id=r.id,
            stage=r.stage,
            attempt=r.attempt,
            reason=r.reason,
            failed_at=r.failed_at,
            next_attempt_at=r.next_attempt_at,
        )
        for r in retries
    ]

    phase_data = await get_track_phase(redis, track_id)
    phase_inline = TrackPhaseInline()
    if phase_data:
        phase_inline = TrackPhaseInline(
            phase=phase_data.get("phase"),
            updated_at=phase_data.get("updated_at"),
            worker=phase_data.get("worker"),
        )

    bucket = STATUS_BUCKET.get(track.status, "in_progress")
    return TrackDetail(
        id=track.id,
        artist=track.artist,
        title=track.title,
        status=track.status.value,
        duration_ms=track.duration_ms,
        created_at=track.created_at,
        bucket=bucket,
        bpm=track.bpm,
        camelot_key=track.camelot_key,
        playlist_id=track.playlist_id,
        playlist_name=playlist.name if playlist else None,
        spotify_uri=track.spotify_uri,
        isrc=track.isrc,
        candidates=cand_models,
        downloads=dl_models,
        retry_log=retry_models,
        phase=phase_inline,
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


# Statuses a user may manually retry. Anything else (already-pending or
# already-exported tracks) returns 409 — retrying a pending track is a no-op,
# retrying an exported one would silently delete user-visible artifacts.
RETRYABLE_STATUSES: frozenset[TrackStatus] = frozenset(
    {
        TrackStatus.REJECTED,
        TrackStatus.FAILED_REVIEW,
        TrackStatus.DOWNLOADING,
    }
)


class RetryResult(BaseModel):
    track_id: UUID
    previous_status: str
    event_id: UUID


class RetryAllResult(BaseModel):
    retried: int
    skipped: int


@router.post("/retry-failed", response_model=RetryAllResult)
async def retry_all_failed(
    playlist_id: Optional[UUID] = Query(
        None, description="If set, only retry failed tracks in this playlist."
    ),
    session: AsyncSession = Depends(get_session),
    redis=Depends(get_redis),
) -> RetryAllResult:
    """Bulk-retry all tracks in the failed bucket (FAILED_REVIEW + REJECTED).

    Atomically resets every qualifying track to DISCOVERED in one transaction,
    then publishes one TrackDiscovered event per track. Optional playlist_id
    filter scopes the retry to a single playlist.
    """
    where = [Track.status.in_(RETRYABLE_STATUSES)]
    if playlist_id is not None:
        where.append(Track.playlist_id == playlist_id)
    rows = (
        await session.execute(select(Track).where(*where))
    ).scalars().all()

    publisher = EventPublisher(redis)
    retried = 0
    skipped = 0
    for track in rows:
        if track.status not in RETRYABLE_STATUSES:
            skipped += 1
            continue
        await session.execute(delete(Download).where(Download.track_id == track.id))
        await session.execute(delete(Candidate).where(Candidate.track_id == track.id))
        await session.execute(
            delete(ReviewQueueEntry).where(ReviewQueueEntry.track_id == track.id)
        )
        ok = await advance_track_status(
            session,
            track.id,
            allowed_from=RETRYABLE_STATUSES,
            to=TrackStatus.DISCOVERED,
        )
        if not ok:
            skipped += 1
            continue
        event = TrackDiscovered(
            event_id=uuid.uuid4(),
            emitted_at=datetime.now(timezone.utc),
            emitter="api.retry_all",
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
        retried += 1

    await session.commit()
    logger.info(
        "retry_all_failed",
        extra={
            "playlist_id": str(playlist_id) if playlist_id else None,
            "retried": retried,
            "skipped": skipped,
        },
    )
    return RetryAllResult(retried=retried, skipped=skipped)


@router.post("/{track_id}/retry", response_model=RetryResult)
async def retry_track(
    track_id: UUID,
    session: AsyncSession = Depends(get_session),
    redis=Depends(get_redis),
) -> RetryResult:
    """Reset a failed/rejected/stuck track back to DISCOVERED and re-emit
    `track.discovered` so the full pipeline re-runs.

    Side effects (all in one transaction):
      * delete stale Candidate rows so the search-worker fetches fresh
      * delete the ReviewQueueEntry if any
      * flip status DOWNLOADING|REJECTED|FAILED_REVIEW → DISCOVERED
      * publish TrackDiscovered with a fresh event_id (no replay dedup)
    """
    track = await session.get(Track, track_id)
    if track is None:
        raise HTTPException(status_code=404, detail="track not found")
    if track.status not in RETRYABLE_STATUSES:
        raise HTTPException(
            status_code=409,
            detail=(
                f"track status is {track.status.value!r}; only "
                f"{sorted(s.value for s in RETRYABLE_STATUSES)} can be retried"
            ),
        )
    previous_status = track.status.value

    # Delete downloads first — they FK candidate.id, so candidate delete fails
    # otherwise. Tracks with a quality-validation REJECTED status typically
    # have a downloads row pointing at the rejected file.
    await session.execute(delete(Download).where(Download.track_id == track_id))
    await session.execute(delete(Candidate).where(Candidate.track_id == track_id))
    await session.execute(
        delete(ReviewQueueEntry).where(ReviewQueueEntry.track_id == track_id)
    )
    ok = await advance_track_status(
        session,
        track_id,
        allowed_from=RETRYABLE_STATUSES,
        to=TrackStatus.DISCOVERED,
    )
    if not ok:
        raise HTTPException(
            status_code=409, detail="track status changed mid-request"
        )
    await session.commit()

    event = TrackDiscovered(
        event_id=uuid.uuid4(),
        emitted_at=datetime.now(timezone.utc),
        emitter="api.retry",
        lane="hot",
        track_id=track.id,
        playlist_id=track.playlist_id,
        artist=track.artist,
        title=track.title,
        duration_ms=track.duration_ms,
        spotify_uri=track.spotify_uri,
        isrc=track.isrc,
    )
    publisher = EventPublisher(redis)
    await publisher.publish(event)

    logger.info(
        "track_retry_requested",
        extra={
            "track_id": str(track_id),
            "previous_status": previous_status,
            "event_id": str(event.event_id),
        },
    )
    return RetryResult(
        track_id=track_id,
        previous_status=previous_status,
        event_id=event.event_id,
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

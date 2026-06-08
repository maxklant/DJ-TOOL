"""Playlist endpoints — list + per-playlist detail.

The UI needs:
- `GET /playlists` — sidebar list (name, track counts per bucket)
- `GET /playlists/{id}` — deep-dive page header (name, totals, missing)

Detail-level track listing is done by `GET /tracks?bucket=...&playlist_id=X`
so the per-bucket pagination + filtering logic stays in one place.
"""
from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.buckets import Bucket, STATUS_BUCKET
from db.enums import TrackStatus
from db.models import Download, Playlist, Track
from db.session import get_session
from shared.library.tag_reader import read_existing_tags

logger = logging.getLogger("app.routes.playlists")

router = APIRouter(prefix="/playlists", tags=["playlists"])


class PlaylistBucketCounts(BaseModel):
    pending: int = 0
    in_progress: int = 0
    review: int = 0
    failed: int = 0
    done: int = 0
    total: int = 0


class PlaylistSummary(BaseModel):
    id: UUID
    spotify_id: str
    name: str
    imported_at: datetime
    updated_at: datetime
    counts: PlaylistBucketCounts


class PlaylistList(BaseModel):
    total: int
    items: list[PlaylistSummary]


@router.get("", response_model=PlaylistList)
async def list_playlists(
    session: AsyncSession = Depends(get_session),
) -> PlaylistList:
    """All playlists with per-bucket track counts. One query per playlist
    via a CASE expression — cheap enough for tens of playlists, which is
    the realistic scale for a personal DJ tool.
    """
    rows = (
        await session.execute(
            select(Playlist).order_by(Playlist.updated_at.desc())
        )
    ).scalars().all()
    counts_by_id = await _bucket_counts(session)
    items = [
        PlaylistSummary(
            id=p.id,
            spotify_id=p.spotify_id,
            name=p.name,
            imported_at=p.imported_at,
            updated_at=p.updated_at,
            counts=counts_by_id.get(p.id, PlaylistBucketCounts()),
        )
        for p in rows
    ]
    return PlaylistList(total=len(items), items=items)


class RefreshFeaturesResult(BaseModel):
    playlist_id: UUID
    name: str
    scanned: int  # tracks with a Download row whose file we tried to read
    populated: int  # tracks where we wrote at least one of bpm/camelot_key
    skipped_no_download: int  # tracks not yet exported — nothing on disk to read
    skipped_no_tags: int  # file existed but mutagen returned no bpm/key


@router.post(
    "/{playlist_id}/refresh-features", response_model=RefreshFeaturesResult
)
async def refresh_features(
    playlist_id: UUID,
    session: AsyncSession = Depends(get_session),
) -> RefreshFeaturesResult:
    """Backfill `tracks.bpm` + `tracks.camelot_key` from the ID3/Vorbis tags
    of already-exported audio files.

    Why disk-tag-reads instead of Spotify: Spotify deprecated the Audio
    Features endpoint for new apps in Nov 2024 (returns 403). The
    metadata-worker already embeds librosa-derived BPM/key into every
    exported file's tags, so for any track that's already past the cold
    lane the data exists on disk — we just haven't written it to the DB
    yet (tracks ingested before rev 3 / migration 0004).

    Tracks without a Download row are skipped (nothing to read). For those,
    BPM/key populates naturally when the metadata-worker next processes
    them (cold lane, post-export).

    Idempotent: safe to call repeatedly. Returns per-bucket counts.
    """
    playlist = await session.get(Playlist, playlist_id)
    if playlist is None:
        raise HTTPException(status_code=404, detail="playlist not found")

    # Join tracks ⇆ downloads in one query so we can decide per-row whether
    # there's a file to read.
    rows = (
        await session.execute(
            select(Track, Download)
            .outerjoin(Download, Download.track_id == Track.id)
            .where(Track.playlist_id == playlist_id)
        )
    ).all()

    scanned = 0
    populated = 0
    skipped_no_download = 0
    skipped_no_tags = 0
    seen_track_ids: set[UUID] = set()

    for track, download in rows:
        if track.id in seen_track_ids:
            # outer-join can return multiple rows when a track has >1
            # download row historically. We only need to read one file.
            continue
        seen_track_ids.add(track.id)

        if download is None or not download.file_path:
            skipped_no_download += 1
            continue

        path = Path(download.file_path)
        if not path.exists():
            skipped_no_download += 1
            continue

        scanned += 1
        tags = read_existing_tags(path)
        wrote = False
        if tags.bpm is not None and track.bpm != tags.bpm:
            track.bpm = tags.bpm
            wrote = True
        if tags.camelot_key and tags.camelot_key != track.camelot_key:
            track.camelot_key = tags.camelot_key
            wrote = True
        if wrote:
            populated += 1
        elif tags.bpm is None and tags.camelot_key is None:
            skipped_no_tags += 1

    await session.commit()
    logger.info(
        "refresh_features_complete",
        extra={
            "playlist_id": str(playlist_id),
            "playlist_name": playlist.name,
            "scanned": scanned,
            "populated": populated,
            "skipped_no_download": skipped_no_download,
            "skipped_no_tags": skipped_no_tags,
        },
    )
    return RefreshFeaturesResult(
        playlist_id=playlist_id,
        name=playlist.name,
        scanned=scanned,
        populated=populated,
        skipped_no_download=skipped_no_download,
        skipped_no_tags=skipped_no_tags,
    )


@router.get("/{playlist_id}", response_model=PlaylistSummary)
async def get_playlist(
    playlist_id: UUID,
    session: AsyncSession = Depends(get_session),
) -> PlaylistSummary:
    p = await session.get(Playlist, playlist_id)
    if p is None:
        raise HTTPException(status_code=404, detail="playlist not found")
    counts_by_id = await _bucket_counts(session, only_id=playlist_id)
    return PlaylistSummary(
        id=p.id,
        spotify_id=p.spotify_id,
        name=p.name,
        imported_at=p.imported_at,
        updated_at=p.updated_at,
        counts=counts_by_id.get(p.id, PlaylistBucketCounts()),
    )


async def _bucket_counts(
    session: AsyncSession, *, only_id: Optional[UUID] = None
) -> dict[UUID, PlaylistBucketCounts]:
    """Aggregate per-bucket counts in a single GROUP BY query.

    Uses a CASE expression to translate each `tracks.status` value to its
    bucket label, then GROUP BY (playlist_id, bucket). Postgres-side
    aggregation keeps this O(1) round-trip even at thousands of tracks.
    """
    bucket_expr = case(
        *[
            (Track.status == status_val, bucket_name)
            for status_val, bucket_name in STATUS_BUCKET.items()
        ],
        else_="in_progress",
    ).label("bucket")
    where = []
    if only_id is not None:
        where.append(Track.playlist_id == only_id)
    stmt = (
        select(
            Track.playlist_id,
            bucket_expr,
            func.count(Track.id).label("n"),
        )
        .where(*where)
        .group_by(Track.playlist_id, bucket_expr)
    )
    out: dict[UUID, PlaylistBucketCounts] = {}
    for playlist_id, bucket, n in (await session.execute(stmt)).all():
        slot = out.setdefault(playlist_id, PlaylistBucketCounts())
        # bucket is a Bucket literal at runtime; setattr is the cleanest map.
        setattr(slot, bucket, int(n))
        slot.total += int(n)
    return out


__all__ = ["router"]

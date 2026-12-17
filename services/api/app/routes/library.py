"""NAS library endpoints (Chain 12).

- `GET  /library`               search + filter the scanned NAS library
- `GET  /library/genres`        genre folders with track counts
- `GET  /library/status`        last scan state (written by library-scanner)
- `POST /library/scan`          ask the library-scanner to scan now
- `GET  /library/{id}/audio`    stream one file for preview (read-only)

The library itself is read-only: these routes never modify files.
"""
from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.deps import get_redis
from db.models import LibraryTrack
from db.repositories.library import LibraryRepository
from db.session import get_session
from shared.config import get_settings

logger = logging.getLogger("app.routes.library")

router = APIRouter(prefix="/library", tags=["library"])

MAX_LIMIT = 500
SCAN_REQUEST_KEY = "library:scan:requested"
STATUS_KEY = "library:scan:status"


class LibraryTrackOut(BaseModel):
    id: UUID
    rel_path: str
    artist: str
    title: str
    genre: Optional[str] = None
    folder_genre: Optional[str] = None
    bpm: Optional[float] = None
    camelot_key: Optional[str] = None
    key_source: Optional[str] = None
    duration_ms: Optional[int] = None
    codec: str
    bitrate_kbps: Optional[int] = None
    first_seen_at: Optional[datetime] = None
    missing: bool = False


class LibraryList(BaseModel):
    total: int
    items: list[LibraryTrackOut]


class GenreCount(BaseModel):
    genre: str
    count: int


class ScanStatus(BaseModel):
    state: str = "onbekend"
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    files: Optional[int] = None
    changed: Optional[int] = None
    missing: Optional[int] = None
    message: Optional[str] = None
    total_tracks: int = 0
    # Chain 13: key analysis progress
    key_from_tag: int = 0
    key_from_analysis: int = 0
    key_todo: int = 0
    key_failed: int = 0


_SORT_COLUMNS = {
    "added": LibraryTrack.first_seen_at,
    "artist": LibraryTrack.artist,
    "title": LibraryTrack.title,
    "bpm": LibraryTrack.bpm,
    "key": LibraryTrack.camelot_key,
    "duration": LibraryTrack.duration_ms,
    "genre": LibraryTrack.folder_genre,
}


def _to_out(row: LibraryTrack) -> LibraryTrackOut:
    return LibraryTrackOut(
        id=row.id,
        rel_path=row.rel_path,
        artist=row.artist,
        title=row.title,
        genre=row.genre,
        folder_genre=row.folder_genre,
        bpm=round(row.bpm, 1) if row.bpm is not None else None,
        camelot_key=row.camelot_key,
        key_source=row.key_source,
        duration_ms=row.duration_ms,
        codec=row.codec,
        bitrate_kbps=row.bitrate_kbps,
        first_seen_at=row.first_seen_at,
        missing=row.missing_since is not None,
    )


def build_library_where(
    *,
    q: Optional[str] = None,
    genre: Optional[str] = None,
    bpm_min: Optional[float] = None,
    bpm_max: Optional[float] = None,
    camelot_key: Optional[str] = None,
    duration_min_ms: Optional[int] = None,
    duration_max_ms: Optional[int] = None,
    include_missing: bool = False,
) -> list:
    where: list = []
    if not include_missing:
        where.append(LibraryTrack.missing_since.is_(None))
    if q:
        like = f"%{q.lower()}%"
        where.append(
            or_(
                func.lower(LibraryTrack.artist).like(like),
                func.lower(LibraryTrack.title).like(like),
                func.lower(LibraryTrack.rel_path).like(like),
            )
        )
    if genre:
        where.append(LibraryTrack.folder_genre == genre)
    if bpm_min is not None:
        where.append(LibraryTrack.bpm >= bpm_min)
    if bpm_max is not None:
        where.append(LibraryTrack.bpm <= bpm_max)
    if camelot_key:
        where.append(LibraryTrack.camelot_key == camelot_key.upper())
    if duration_min_ms is not None:
        where.append(LibraryTrack.duration_ms >= duration_min_ms)
    if duration_max_ms is not None:
        where.append(LibraryTrack.duration_ms <= duration_max_ms)
    return where


def _order(sort_by: Optional[str], sort_dir: Optional[str]):
    col = _SORT_COLUMNS.get(sort_by or "", None)
    if col is None:
        return (LibraryTrack.artist.asc(), LibraryTrack.title.asc())
    descending = (sort_dir or "asc").lower() == "desc"
    order = (col.desc() if descending else col.asc()).nullslast()
    return (order, LibraryTrack.artist.asc(), LibraryTrack.title.asc())


@router.get("", response_model=LibraryList)
async def list_library(
    q: Optional[str] = Query(default=None, max_length=200),
    genre: Optional[str] = Query(default=None, max_length=200),
    bpm_min: Optional[float] = Query(default=None, ge=0, le=400),
    bpm_max: Optional[float] = Query(default=None, ge=0, le=400),
    camelot_key: Optional[str] = Query(default=None, pattern=r"^(1[0-2]|[1-9])[ABab]$"),
    duration_min_ms: Optional[int] = Query(default=None, ge=0),
    duration_max_ms: Optional[int] = Query(default=None, ge=0),
    include_missing: bool = False,
    sort_by: Optional[str] = Query(default=None),
    sort_dir: Optional[str] = Query(default=None, pattern=r"^(asc|desc)$"),
    limit: int = Query(default=100, ge=1, le=MAX_LIMIT),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_session),
) -> LibraryList:
    where = build_library_where(
        q=q.strip() if q else None,
        genre=genre,
        bpm_min=bpm_min,
        bpm_max=bpm_max,
        camelot_key=camelot_key,
        duration_min_ms=duration_min_ms,
        duration_max_ms=duration_max_ms,
        include_missing=include_missing,
    )
    total = (
        await session.execute(select(func.count()).select_from(LibraryTrack).where(*where))
    ).scalar_one()
    rows = (
        await session.execute(
            select(LibraryTrack)
            .where(*where)
            .order_by(*_order(sort_by, sort_dir))
            .limit(limit)
            .offset(offset)
        )
    ).scalars().all()
    return LibraryList(total=int(total or 0), items=[_to_out(r) for r in rows])


@router.get("/genres", response_model=list[GenreCount])
async def list_genres(session: AsyncSession = Depends(get_session)) -> list[GenreCount]:
    rows = (
        await session.execute(
            select(LibraryTrack.folder_genre, func.count())
            .where(LibraryTrack.missing_since.is_(None), LibraryTrack.folder_genre.is_not(None))
            .group_by(LibraryTrack.folder_genre)
            .order_by(func.count().desc(), LibraryTrack.folder_genre.asc())
        )
    ).all()
    return [GenreCount(genre=g, count=int(c)) for g, c in rows]


@router.get("/status", response_model=ScanStatus)
async def scan_status(
    session: AsyncSession = Depends(get_session),
    redis=Depends(get_redis),
) -> ScanStatus:
    try:
        raw = await redis.hgetall(STATUS_KEY) or {}
    except Exception:
        raw = {}
    counts = await LibraryRepository(session).key_counts()

    def _int(v):
        try:
            return int(v)
        except (TypeError, ValueError):
            return None

    return ScanStatus(
        state=raw.get("state", "onbekend"),
        started_at=raw.get("started_at") or None,
        finished_at=raw.get("finished_at") or None,
        files=_int(raw.get("files")),
        changed=_int(raw.get("changed")),
        missing=_int(raw.get("missing")),
        message=raw.get("message") or None,
        total_tracks=int(counts["present"]),
        key_from_tag=int(counts["key_from_tag"]),
        key_from_analysis=int(counts["key_from_analysis"]),
        key_todo=int(counts["key_todo"]),
        key_failed=int(counts["key_failed"]),
    )


@router.post("/scan", status_code=status.HTTP_202_ACCEPTED)
async def request_scan(redis=Depends(get_redis)) -> dict:
    await redis.set(SCAN_REQUEST_KEY, "1", ex=3600)
    return {"requested": True}


def resolve_library_file(root: str, rel_path: str) -> Path:
    """Map a stored rel_path onto the mounted library, refusing anything that
    would escape the library root."""
    if not root:
        raise HTTPException(status_code=503, detail="NAS_LIBRARY_PATH is not configured")
    base = Path(root).resolve()
    path = (base / rel_path).resolve()
    if base != path and base not in path.parents:
        raise HTTPException(status_code=400, detail="invalid path")
    return path


@router.get("/{track_id}/audio")
async def library_audio(
    track_id: UUID,
    session: AsyncSession = Depends(get_session),
):
    row = await session.get(LibraryTrack, track_id)
    if row is None:
        raise HTTPException(status_code=404, detail="track not found")
    path = resolve_library_file(get_settings().nas_library_path, row.rel_path)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="audio file missing on disk")
    return FileResponse(path)


__all__ = ["router", "build_library_where", "resolve_library_file"]

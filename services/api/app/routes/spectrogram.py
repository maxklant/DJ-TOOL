"""GET /tracks/{id}/spectrogram — on-demand mel-spectrogram PNG.

Cache: `<MUSIC_LIBRARY_PATH>/.spectrograms/<track_id>.png`. First hit renders
(~1-2s on a small file); subsequent hits stream the cached file. The route
locates the canonical audio file via the existing `downloads.file_path` for
the track. Returns 503 if MUSIC_LIBRARY_PATH is unset, 404 if no download
exists yet, 200 with the PNG otherwise.

Concurrency:
- Per-track asyncio lock prevents duplicate renders for the same track when two
  requests arrive simultaneously on a cache miss (second request waits behind
  the first and then hits the now-warm cache).
- A global asyncio.Semaphore(2) caps concurrent renders because matplotlib's
  pyplot global state (plt.subplots / plt.close) is NOT thread-safe; two
  renders racing in different threads can corrupt each other's figure context.
  Semaphore(2) gives some parallelism while keeping matplotlib happy.
- generate_spectrogram is CPU-bound (~1-2s librosa + matplotlib). Running it
  in asyncio.to_thread() keeps the event loop unblocked so other API requests
  don't queue behind spectrogram renders.
"""
from __future__ import annotations

import asyncio
import logging
import weakref
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.spectrogram import generate_spectrogram
from db.models import Download
from db.session import get_session
from shared.config import get_settings

logger = logging.getLogger("app.routes.spectrogram")

router = APIRouter(prefix="/tracks", tags=["tracks"])

# Global render semaphore — limits concurrent matplotlib renders.
_RENDER_SEM = asyncio.Semaphore(2)

# Per-track locks so two simultaneous cache-miss requests don't race on the
# same PNG file. WeakValueDictionary drops the lock once no coroutine holds it,
# so memory usage stays O(concurrent unique tracks), not O(all tracks ever seen).
_track_locks: weakref.WeakValueDictionary[str, asyncio.Lock] = (
    weakref.WeakValueDictionary()
)
_track_locks_mu = asyncio.Lock()


async def _get_track_lock(track_id: str) -> asyncio.Lock:
    async with _track_locks_mu:
        lock = _track_locks.get(track_id)
        if lock is None:
            lock = asyncio.Lock()
            _track_locks[track_id] = lock
        return lock


@router.get("/{track_id}/spectrogram")
async def get_spectrogram(
    track_id: UUID,
    session: AsyncSession = Depends(get_session),
) -> FileResponse:
    settings = get_settings()
    library = settings.music_library_path
    if not library:
        raise HTTPException(status_code=503, detail="MUSIC_LIBRARY_PATH not configured")

    cache_dir = Path(library) / ".spectrograms"
    cache_path = cache_dir / f"{track_id}.png"

    # Fast path: cache hit before taking any lock.
    if cache_path.exists():
        return FileResponse(cache_path, media_type="image/png")

    track_lock = await _get_track_lock(str(track_id))
    async with track_lock:
        # Re-check after acquiring the lock — a concurrent request may have
        # already rendered the PNG while we were waiting.
        if cache_path.exists():
            return FileResponse(cache_path, media_type="image/png")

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
            logger.warning(
                "spectrogram_audio_missing",
                extra={"track_id": str(track_id), "path": str(audio_path)},
            )
            raise HTTPException(status_code=404, detail="audio file missing on disk")

        async with _RENDER_SEM:
            try:
                await asyncio.to_thread(generate_spectrogram, audio_path, cache_path)
            except Exception as exc:
                logger.exception(
                    "spectrogram_render_failed",
                    extra={"track_id": str(track_id), "err": str(exc)},
                )
                raise HTTPException(
                    status_code=500, detail="spectrogram render failed"
                ) from exc

    return FileResponse(cache_path, media_type="image/png")

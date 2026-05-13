"""GET /tracks/{id}/spectrogram — on-demand mel-spectrogram PNG.

Cache: `<MUSIC_LIBRARY_PATH>/.spectrograms/<track_id>.png`. First hit renders
(~1-2s on a small file); subsequent hits stream the cached file. The route
locates the canonical audio file via the existing `downloads.file_path` for
the track. Returns 503 if MUSIC_LIBRARY_PATH is unset, 404 if no download
exists yet, 200 with the PNG otherwise.
"""
from __future__ import annotations

import logging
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

    if not cache_path.exists():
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

        try:
            generate_spectrogram(audio_path, cache_path)
        except Exception as exc:
            logger.exception("spectrogram_render_failed", extra={"track_id": str(track_id), "err": str(exc)})
            raise HTTPException(status_code=500, detail="spectrogram render failed") from exc

    return FileResponse(cache_path, media_type="image/png")

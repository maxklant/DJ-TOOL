"""Cover-art proxy / cache.

GET /tracks/{id}/cover-art?size=sm|md|lg returns a 307 redirect to the
Spotify album image at the requested size. Resolved URLs are cached in
Redis (7 day TTL) keyed by `cover_art:{spotify_id}:{size}` so a follow-up
request skips Spotify entirely.

Why redirect instead of proxying bytes:
- The image is on `i.scdn.co` which is a CDN — the browser will get it
  faster directly than through our api.
- 307 keeps the cache headers from the CDN intact.
- Saves us bandwidth + memory.

Spotify only serves three sizes (640, 300, 64); we map sm/md/lg to those.
"""
from __future__ import annotations

import logging
from typing import Optional
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.deps import get_redis
from db.models import Track
from db.session import get_session
from shared.config import get_settings
from shared.spotify_ingest.audio_features import extract_track_id_from_uri
from shared.spotify_ingest.auth import SpotifyAuthError, TokenManager, TokenStore
from shared.spotify_ingest.spotify_client import (
    PlaylistNotFoundError,
    SpotifyAPIError,
    SpotifyClient,
)

logger = logging.getLogger("app.routes.cover_art")

router = APIRouter(prefix="/tracks", tags=["tracks"])


# Spotify only returns three sizes. Map our UI tokens onto target widths
# and pick the image with the smallest width >= target (so md asks Spotify
# for 300 even though Spotify might return 640 if 300 isn't available).
_SIZE_TARGETS: dict[str, int] = {"sm": 64, "md": 300, "lg": 640}

# Redis cache. Spotify CDN URLs are stable per release; 7 days is well
# inside their effective lifetime and still bounded for the rare retag.
COVER_ART_TTL_S = 7 * 24 * 3600
COVER_ART_KEY_FMT = "cover_art:{spotify_id}:{size}"


@router.get("/{track_id}/cover-art")
async def get_cover_art(
    track_id: UUID,
    size: str = Query("md", pattern="^(sm|md|lg)$"),
    session: AsyncSession = Depends(get_session),
    redis=Depends(get_redis),
) -> RedirectResponse:
    settings = get_settings()
    if not (settings.spotify_client_id and settings.spotify_client_secret):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="SPOTIFY_CLIENT_ID/SPOTIFY_CLIENT_SECRET not configured",
        )

    track = await session.get(Track, track_id)
    if track is None:
        raise HTTPException(status_code=404, detail="track not found")
    spotify_id = extract_track_id_from_uri(track.spotify_uri)
    if not spotify_id:
        raise HTTPException(
            status_code=404, detail="track has no parseable spotify uri"
        )

    cache_key = COVER_ART_KEY_FMT.format(spotify_id=spotify_id, size=size)
    cached = await redis.get(cache_key)
    if cached:
        url = cached if isinstance(cached, str) else cached.decode()
        return _redirect(url)

    url = await _fetch_url(settings, spotify_id, size=size)
    if url is None:
        raise HTTPException(status_code=404, detail="no cover art available")
    await redis.set(cache_key, url, ex=COVER_ART_TTL_S)
    return _redirect(url)


def _redirect(url: str) -> RedirectResponse:
    # 307 preserves the GET; client-side cache header so the browser
    # doesn't re-ask us until it asks the CDN.
    resp = RedirectResponse(url=url, status_code=307)
    resp.headers["Cache-Control"] = "public, max-age=3600"
    return resp


async def _fetch_url(settings, spotify_id: str, *, size: str) -> Optional[str]:
    store = TokenStore(settings.spotify_token_path)
    async with httpx.AsyncClient(timeout=15.0) as http:
        token_manager = TokenManager(
            store=store,
            client=http,
            client_id=settings.spotify_client_id,
            client_secret=settings.spotify_client_secret,
        )
        spotify = SpotifyClient(http=http, token_manager=token_manager)
        try:
            data = await spotify.get_track(spotify_id)
        except SpotifyAuthError as exc:
            logger.warning("cover_art_auth_error", extra={"err": str(exc)})
            raise HTTPException(status_code=401, detail=str(exc))
        except PlaylistNotFoundError:
            return None
        except SpotifyAPIError as exc:
            logger.warning(
                "cover_art_spotify_error",
                extra={"spotify_id": spotify_id, "err": str(exc)},
            )
            raise HTTPException(status_code=502, detail=str(exc))

    images = (data.get("album") or {}).get("images") or []
    if not images:
        return None
    target = _SIZE_TARGETS.get(size, 300)
    # Pick smallest image whose width >= target, else largest available.
    # Spotify returns images sorted descending by size.
    chosen = None
    for img in sorted(images, key=lambda i: i.get("width") or 0):
        if (img.get("width") or 0) >= target:
            chosen = img
            break
    if chosen is None:
        chosen = max(images, key=lambda i: i.get("width") or 0)
    return chosen.get("url")


__all__ = ["router"]

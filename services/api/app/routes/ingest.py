"""POST /ingest/spotify — trigger a one-shot playlist import in-process.

Single-user dev tool: the api borrows the spotify-worker's ingestion service
(now living in `shared/spotify_ingest/`) and runs it inline. OAuth bootstrap
is still CLI-only — without minted tokens, this endpoint returns 401 with
the same "run python -m app.cli auth-url" message the CLI emits.
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone

import httpx
import redis.asyncio as redis_asyncio
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.deps import get_redis
from db.session import session_scope
from shared.config import get_settings
from shared.queue.publisher import EventPublisher
from shared.spotify_ingest.auth import SpotifyAuthError, TokenManager, TokenStore
from shared.spotify_ingest.ingestion import (
    PlaylistIngestionService,
    parse_playlist_id,
)
from shared.spotify_ingest.spotify_client import (
    PlaylistNotFoundError,
    PlaylistTooLarge,
    SpotifyAPIError,
    SpotifyClient,
)

logger = logging.getLogger("app.routes.ingest")

router = APIRouter(prefix="/ingest", tags=["ingest"])


class SpotifyIngestRequest(BaseModel):
    playlist: str = Field(
        min_length=1,
        description="Spotify playlist URI, share URL, or bare 22-char id.",
    )


class SpotifyIngestResponse(BaseModel):
    playlist_id: uuid.UUID
    spotify_id: str
    name: str
    track_count: int
    new_track_count: int
    snapshot_changed: bool
    emitted_events: int


@router.post("/spotify", response_model=SpotifyIngestResponse)
async def ingest_spotify(
    body: SpotifyIngestRequest,
    redis=Depends(get_redis),
) -> SpotifyIngestResponse:
    settings = get_settings()

    if not (settings.spotify_client_id and settings.spotify_client_secret):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="SPOTIFY_CLIENT_ID/SPOTIFY_CLIENT_SECRET not configured",
        )

    try:
        playlist_id = parse_playlist_id(body.playlist)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        )

    publisher = EventPublisher(redis)
    store = TokenStore(settings.spotify_token_path)

    async with httpx.AsyncClient(timeout=30.0) as http:
        token_manager = TokenManager(
            store=store,
            client=http,
            client_id=settings.spotify_client_id,
            client_secret=settings.spotify_client_secret,
        )
        spotify = SpotifyClient(http=http, token_manager=token_manager)
        service = PlaylistIngestionService(spotify=spotify, publisher=publisher)
        try:
            async with session_scope() as session:
                result = await service.import_playlist(playlist_id, session=session)
        except SpotifyAuthError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=str(exc),
            )
        except PlaylistNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=str(exc),
            )
        except PlaylistTooLarge as exc:
            raise HTTPException(
                status_code=413,
                detail=str(exc),
            )
        except SpotifyAPIError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=str(exc),
            )

    logger.info(
        "ingest_spotify_complete",
        extra={
            "spotify_id": result.spotify_id,
            "playlist_id": str(result.playlist_id),
            "track_count": result.track_count,
            "new_track_count": result.new_track_count,
        },
    )
    return SpotifyIngestResponse(
        playlist_id=result.playlist_id,
        spotify_id=result.spotify_id,
        name=result.name,
        track_count=result.track_count,
        new_track_count=result.new_track_count,
        snapshot_changed=result.snapshot_changed,
        emitted_events=result.emitted_events,
    )

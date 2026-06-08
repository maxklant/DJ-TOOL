"""Thin async Spotify Web API client. Just what spotify-worker needs.

Handles:
- Authorization header injection from a TokenManager.
- Single retry on 401 (refresh + retry).
- Inline retry with exponential backoff on transient 5xx / network errors.
- Pagination of `playlist tracks` (Spotify caps at 100 items per request).
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional

import httpx

from shared.spotify_ingest.auth import SpotifyAuthError, TokenManager

logger = logging.getLogger("spotify-worker.client")

SPOTIFY_API_BASE = "https://api.spotify.com/v1"
PLAYLIST_TRACKS_PAGE_SIZE = 100

# Spotify's batch audio-features endpoint accepts up to 100 IDs per call.
AUDIO_FEATURES_BATCH_SIZE = 100

# Inline retry policy for transient HTTP failures during a single ingestion
# request. The persistent [1h, 6h, 24h] retry policy from DOMAIN_RULES.md
# applies to per-track stages downstream, not to playlist imports.
TRANSIENT_RETRY_DELAYS = (1.0, 4.0, 16.0)
TRANSIENT_STATUS_CODES = frozenset({500, 502, 503, 504})


class SpotifyAPIError(Exception):
    """Non-recoverable HTTP failure from the Spotify Web API."""


class PlaylistNotFoundError(SpotifyAPIError):
    """Spotify returned 404 for the requested playlist."""


class SpotifyClient:
    """A small wrapper over httpx.AsyncClient bound to Spotify's API."""

    def __init__(
        self,
        *,
        http: httpx.AsyncClient,
        token_manager: TokenManager,
        api_base: str = SPOTIFY_API_BASE,
        sleep=asyncio.sleep,
    ) -> None:
        self.http = http
        self.token_manager = token_manager
        self.api_base = api_base
        self._sleep = sleep

    async def _request(
        self,
        method: str,
        url: str,
        *,
        params: Optional[dict[str, Any]] = None,
    ) -> dict:
        """Issue an authenticated request with one 401-refresh retry and
        bounded transient retries. Returns the parsed JSON body."""
        last_exc: Optional[Exception] = None
        for attempt, delay in enumerate((0.0, *TRANSIENT_RETRY_DELAYS)):
            if delay:
                await self._sleep(delay)
            try:
                token = await self.token_manager.get_access_token()
                response = await self.http.request(
                    method,
                    url,
                    params=params,
                    headers={"Authorization": f"Bearer {token}"},
                )
            except httpx.HTTPError as exc:
                last_exc = exc
                logger.warning(
                    "spotify_request_network_error",
                    extra={
                        "url": url,
                        "attempt": attempt,
                        "exc_type": type(exc).__name__,
                    },
                )
                continue

            if response.status_code == 401:
                logger.info("spotify_request_unauthorized_refreshing")
                try:
                    await self.token_manager.force_refresh()
                except SpotifyAuthError:
                    raise
                token = await self.token_manager.get_access_token()
                response = await self.http.request(
                    method,
                    url,
                    params=params,
                    headers={"Authorization": f"Bearer {token}"},
                )

            if response.status_code == 404:
                raise PlaylistNotFoundError(f"spotify 404 at {url}: {response.text}")

            if response.status_code in TRANSIENT_STATUS_CODES:
                last_exc = SpotifyAPIError(
                    f"spotify {response.status_code} at {url}: {response.text}"
                )
                logger.warning(
                    "spotify_request_transient_failure",
                    extra={
                        "url": url,
                        "attempt": attempt,
                        "status_code": response.status_code,
                    },
                )
                continue

            if response.status_code >= 400:
                raise SpotifyAPIError(
                    f"spotify {response.status_code} at {url}: {response.text}"
                )

            return response.json()

        raise SpotifyAPIError(
            f"spotify request failed after {len(TRANSIENT_RETRY_DELAYS) + 1} attempts: "
            f"{last_exc}"
        )

    async def get_track(self, track_id: str) -> dict:
        """Fetch a single track's metadata (album, images, etc.)."""
        url = f"{self.api_base}/tracks/{track_id}"
        return await self._request("GET", url)

    async def get_playlist(self, playlist_id: str) -> dict:
        """Fetch playlist metadata. The first page of tracks is included in the
        response; remaining pages must be fetched via `get_playlist_tracks`."""
        url = f"{self.api_base}/playlists/{playlist_id}"
        return await self._request("GET", url)

    async def get_playlist_tracks(
        self,
        playlist_id: str,
        *,
        offset: int,
        limit: int = PLAYLIST_TRACKS_PAGE_SIZE,
    ) -> dict:
        """Fetch one page of tracks. Returns the full paging object — caller
        chains pages via `next` / `offset+limit`."""
        url = f"{self.api_base}/playlists/{playlist_id}/tracks"
        return await self._request(
            "GET",
            url,
            params={"offset": offset, "limit": limit},
        )

    async def get_audio_features_batch(
        self,
        track_ids: list[str],
    ) -> dict[str, dict]:
        """Fetch tempo/key/mode for up to 100 tracks per call.

        Returns a dict keyed by Spotify track id; tracks the API couldn't
        analyse (some local-files, very short audio) are simply absent.
        Splits longer input lists into 100-id chunks.

        Best-effort: a Spotify error here logs + returns the partial dict
        rather than crashing ingestion — BPM/key is enrichment, not
        critical-path data.
        """
        out: dict[str, dict] = {}
        for i in range(0, len(track_ids), AUDIO_FEATURES_BATCH_SIZE):
            batch = track_ids[i : i + AUDIO_FEATURES_BATCH_SIZE]
            url = f"{self.api_base}/audio-features"
            try:
                resp = await self._request(
                    "GET", url, params={"ids": ",".join(batch)}
                )
            except SpotifyAPIError as exc:
                logger.warning(
                    "audio_features_fetch_failed",
                    extra={"chunk_size": len(batch), "err": str(exc)},
                )
                continue
            for feat in resp.get("audio_features") or []:
                if not feat:
                    continue  # Spotify returns `null` for unanalyzable tracks
                tid = feat.get("id")
                if tid:
                    out[tid] = feat
        return out

    async def fetch_all_playlist_tracks(
        self,
        playlist_id: str,
        *,
        max_tracks: int,
        page_size: int = PLAYLIST_TRACKS_PAGE_SIZE,
    ) -> list[dict]:
        """Walk every page of a playlist's tracks. Aborts with `PlaylistTooLarge`
        if the playlist exceeds `max_tracks`."""
        first_page = await self.get_playlist_tracks(
            playlist_id, offset=0, limit=page_size
        )
        total = first_page.get("total", 0)
        if total > max_tracks:
            raise PlaylistTooLarge(
                f"playlist {playlist_id} has {total} tracks; cap is {max_tracks}"
            )

        items: list[dict] = list(first_page.get("items") or [])
        offset = page_size
        while offset < total:
            page = await self.get_playlist_tracks(
                playlist_id, offset=offset, limit=page_size
            )
            page_items = page.get("items") or []
            if not page_items:
                break
            items.extend(page_items)
            offset += page_size
        return items


class PlaylistTooLarge(SpotifyAPIError):
    """Playlist exceeds the size cap resolved in open-questions.md (2,500)."""

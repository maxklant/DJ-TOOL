"""SpotifyClient: 401-refresh-and-retry, transient retries, pagination, size cap."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from shared.spotify_ingest.auth import TokenManager, TokenSet, TokenStore
from shared.spotify_ingest.spotify_client import (
    PlaylistNotFoundError,
    PlaylistTooLarge,
    SpotifyAPIError,
    SpotifyClient,
)


def _build_token_manager(tmp_path: Path, clock, http: httpx.AsyncClient) -> TokenManager:
    store = TokenStore(tmp_path / "tokens.json")
    store.save(
        TokenSet(
            access_token="ACCESS",
            refresh_token="R",
            expires_at=clock() + timedelta(hours=1),
        )
    )
    return TokenManager(
        store=store,
        client=http,
        client_id="CID",
        client_secret="SECRET",
        now=clock,
    )


async def test_get_playlist_attaches_bearer_header(tmp_path: Path, clock):
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["auth"] = request.headers.get("authorization")
        captured["url"] = str(request.url)
        return httpx.Response(
            200, json={"id": "p1", "name": "Test", "snapshot_id": "s1", "tracks": {"total": 0}}
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http:
        tm = _build_token_manager(tmp_path, clock, http)
        client = SpotifyClient(http=http, token_manager=tm, sleep=_no_sleep)
        result = await client.get_playlist("p1")
    assert result["id"] == "p1"
    assert captured["auth"] == "Bearer ACCESS"
    assert "/playlists/p1" in captured["url"]


async def test_401_triggers_refresh_and_retry(tmp_path: Path, clock):
    """First call: 401. Refresh-grant call: returns NEW token. Retry: 200.
    The same 200 response is what the caller observes."""
    sequence = iter(
        [
            # 1st GET /playlists/<id> -> 401
            httpx.Response(401, json={"error": "expired"}),
            # POST /api/token (refresh) -> 200 with new access token
            httpx.Response(
                200, json={"access_token": "ACCESS_FRESH", "expires_in": 3600}
            ),
            # 2nd GET /playlists/<id> -> 200
            httpx.Response(
                200,
                json={
                    "id": "p1",
                    "name": "After Refresh",
                    "snapshot_id": "s2",
                    "tracks": {"total": 1},
                },
            ),
        ]
    )
    auth_headers: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if "accounts.spotify.com" in str(request.url):
            return next(sequence)
        auth_headers.append(request.headers.get("authorization", ""))
        return next(sequence)

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http:
        tm = _build_token_manager(tmp_path, clock, http)
        client = SpotifyClient(http=http, token_manager=tm, sleep=_no_sleep)
        result = await client.get_playlist("p1")
    assert result["name"] == "After Refresh"
    assert auth_headers == ["Bearer ACCESS", "Bearer ACCESS_FRESH"]


async def test_404_raises_playlist_not_found(tmp_path: Path, clock):
    transport = httpx.MockTransport(lambda req: httpx.Response(404, text="not found"))
    async with httpx.AsyncClient(transport=transport) as http:
        tm = _build_token_manager(tmp_path, clock, http)
        client = SpotifyClient(http=http, token_manager=tm, sleep=_no_sleep)
        with pytest.raises(PlaylistNotFoundError):
            await client.get_playlist("nope")


async def test_transient_5xx_retries_then_succeeds(tmp_path: Path, clock):
    sequence = iter(
        [
            httpx.Response(503, text="overloaded"),
            httpx.Response(502, text="bad gateway"),
            httpx.Response(
                200,
                json={
                    "id": "p1",
                    "name": "Eventually OK",
                    "snapshot_id": "s",
                    "tracks": {"total": 0},
                },
            ),
        ]
    )
    transport = httpx.MockTransport(lambda req: next(sequence))
    async with httpx.AsyncClient(transport=transport) as http:
        tm = _build_token_manager(tmp_path, clock, http)
        client = SpotifyClient(http=http, token_manager=tm, sleep=_no_sleep)
        result = await client.get_playlist("p1")
    assert result["name"] == "Eventually OK"


async def test_persistent_5xx_raises(tmp_path: Path, clock):
    transport = httpx.MockTransport(lambda req: httpx.Response(503, text="down"))
    async with httpx.AsyncClient(transport=transport) as http:
        tm = _build_token_manager(tmp_path, clock, http)
        client = SpotifyClient(http=http, token_manager=tm, sleep=_no_sleep)
        with pytest.raises(SpotifyAPIError):
            await client.get_playlist("p1")


async def test_fetch_all_pages_walks_offset(tmp_path: Path, clock):
    """Three pages of 100 each = total 250. Verifies the paginator stops at total."""
    items_page_1 = [{"track": {"uri": f"u{i}"}} for i in range(100)]
    items_page_2 = [{"track": {"uri": f"u{i}"}} for i in range(100, 200)]
    items_page_3 = [{"track": {"uri": f"u{i}"}} for i in range(200, 250)]

    def handler(request: httpx.Request) -> httpx.Response:
        offset = int(request.url.params.get("offset", 0))
        if offset == 0:
            page_items = items_page_1
        elif offset == 100:
            page_items = items_page_2
        elif offset == 200:
            page_items = items_page_3
        else:
            return httpx.Response(400, text=f"unexpected offset {offset}")
        return httpx.Response(200, json={"items": page_items, "total": 250})

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http:
        tm = _build_token_manager(tmp_path, clock, http)
        client = SpotifyClient(http=http, token_manager=tm, sleep=_no_sleep)
        items = await client.fetch_all_playlist_tracks("p1", max_tracks=2_500)
    assert len(items) == 250


async def test_size_cap_raises_before_pagination(tmp_path: Path, clock):
    """Total > max_tracks should abort BEFORE walking every page."""
    call_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        return httpx.Response(
            200, json={"items": [], "total": 3_000}
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http:
        tm = _build_token_manager(tmp_path, clock, http)
        client = SpotifyClient(http=http, token_manager=tm, sleep=_no_sleep)
        with pytest.raises(PlaylistTooLarge):
            await client.fetch_all_playlist_tracks("p1", max_tracks=2_500)
    # Only the first page request should have happened.
    assert call_count == 1


async def _no_sleep(seconds):
    return None

"""Auth helpers: token store atomicity, OAuth code exchange, refresh on expiry.

Network calls are stubbed via httpx.MockTransport — no real HTTP."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from shared.spotify_ingest.auth import (
    SpotifyAuthError,
    TokenManager,
    TokenSet,
    TokenStore,
    build_authorize_url,
    exchange_code_for_tokens,
    refresh_access_token,
)


# ---------------------------------------------------------------- TokenStore

def test_token_store_save_then_load_roundtrip(tmp_path: Path):
    store = TokenStore(tmp_path / "tokens.json")
    expires_at = datetime(2026, 5, 10, 13, 0, 0, tzinfo=timezone.utc)
    tokens = TokenSet(
        access_token="A",
        refresh_token="R",
        expires_at=expires_at,
        scope="playlist-read-private",
    )
    store.save(tokens)
    loaded = store.load()
    assert loaded is not None
    assert loaded.access_token == "A"
    assert loaded.refresh_token == "R"
    assert loaded.expires_at == expires_at
    assert loaded.scope == "playlist-read-private"


def test_token_store_load_missing_returns_none(tmp_path: Path):
    store = TokenStore(tmp_path / "missing.json")
    assert store.load() is None


def test_token_store_corrupt_file_returns_none(tmp_path: Path):
    path = tmp_path / "tokens.json"
    path.write_text("{not json", encoding="utf-8")
    store = TokenStore(path)
    assert store.load() is None


def test_token_store_save_creates_parent_dir(tmp_path: Path):
    nested = tmp_path / "a" / "b" / "tokens.json"
    store = TokenStore(nested)
    store.save(
        TokenSet(
            access_token="x",
            refresh_token="y",
            expires_at=datetime(2026, 5, 10, tzinfo=timezone.utc),
        )
    )
    assert nested.exists()


def test_token_store_save_atomic_no_temp_files_left(tmp_path: Path):
    store = TokenStore(tmp_path / "tokens.json")
    store.save(
        TokenSet(
            access_token="x",
            refresh_token="y",
            expires_at=datetime(2026, 5, 10, tzinfo=timezone.utc),
        )
    )
    leftovers = [p.name for p in tmp_path.iterdir() if p.name.startswith(".spotify_tokens-")]
    assert leftovers == []


# ---------------------------------------------------------------- expiry math

def test_token_set_expired_returns_true_within_leeway():
    now = datetime(2026, 5, 10, 12, 0, 0, tzinfo=timezone.utc)
    tokens = TokenSet(
        access_token="a",
        refresh_token="r",
        expires_at=now + timedelta(seconds=30),
    )
    # Default leeway is 60s, expiry is 30s away -> expired.
    assert tokens.is_expired(now) is True


def test_token_set_expired_returns_false_outside_leeway():
    now = datetime(2026, 5, 10, 12, 0, 0, tzinfo=timezone.utc)
    tokens = TokenSet(
        access_token="a",
        refresh_token="r",
        expires_at=now + timedelta(minutes=10),
    )
    assert tokens.is_expired(now) is False


# ---------------------------------------------------------------- authorize URL

def test_build_authorize_url_has_required_params():
    url = build_authorize_url(
        client_id="CID",
        redirect_uri="http://localhost:8000/auth/spotify/callback",
        scopes=("playlist-read-private",),
    )
    assert "client_id=CID" in url
    assert "response_type=code" in url
    assert "scope=playlist-read-private" in url
    assert "redirect_uri=http%3A%2F%2Flocalhost%3A8000" in url


# ---------------------------------------------------------------- code exchange

async def test_exchange_code_for_tokens_happy_path():
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["headers"] = dict(request.headers)
        captured["content"] = request.content.decode("utf-8")
        return httpx.Response(
            200,
            json={
                "access_token": "ACCESS",
                "refresh_token": "REFRESH",
                "expires_in": 3600,
                "scope": "playlist-read-private",
                "token_type": "Bearer",
            },
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        now = datetime(2026, 5, 10, 12, 0, 0, tzinfo=timezone.utc)
        tokens = await exchange_code_for_tokens(
            client=client,
            client_id="CID",
            client_secret="SECRET",
            code="THE_CODE",
            redirect_uri="http://localhost:8000/auth/spotify/callback",
            now=now,
        )
    assert tokens.access_token == "ACCESS"
    assert tokens.refresh_token == "REFRESH"
    assert tokens.expires_at == now + timedelta(seconds=3600)
    assert "Basic " in captured["headers"]["authorization"]
    assert "code=THE_CODE" in captured["content"]
    assert "grant_type=authorization_code" in captured["content"]


async def test_exchange_code_failure_raises():
    transport = httpx.MockTransport(
        lambda req: httpx.Response(400, json={"error": "invalid_grant"})
    )
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(SpotifyAuthError):
            await exchange_code_for_tokens(
                client=client,
                client_id="CID",
                client_secret="SECRET",
                code="bad",
                redirect_uri="http://localhost:8000/cb",
            )


# ---------------------------------------------------------------- refresh

async def test_refresh_keeps_old_refresh_token_when_response_omits_it():
    """Spotify often omits `refresh_token` in refresh responses; we must reuse
    the existing one (otherwise we'd break the refresh chain forever)."""
    transport = httpx.MockTransport(
        lambda req: httpx.Response(
            200,
            json={"access_token": "NEW_ACCESS", "expires_in": 3600},
        )
    )
    async with httpx.AsyncClient(transport=transport) as client:
        now = datetime(2026, 5, 10, 12, 0, 0, tzinfo=timezone.utc)
        tokens = await refresh_access_token(
            client=client,
            client_id="CID",
            client_secret="SECRET",
            refresh_token="OLD_REFRESH",
            now=now,
        )
    assert tokens.access_token == "NEW_ACCESS"
    assert tokens.refresh_token == "OLD_REFRESH"


# ---------------------------------------------------------------- TokenManager

async def test_token_manager_returns_cached_token_when_not_expired(tmp_path: Path, clock):
    """Cached non-expired token = no network call."""
    store = TokenStore(tmp_path / "tokens.json")
    store.save(
        TokenSet(
            access_token="ACCESS_1",
            refresh_token="R",
            expires_at=clock() + timedelta(hours=1),
        )
    )

    call_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        return httpx.Response(200, json={"access_token": "SHOULD_NOT_HIT"})

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        manager = TokenManager(
            store=store,
            client=client,
            client_id="CID",
            client_secret="SECRET",
            now=clock,
        )
        token = await manager.get_access_token()
    assert token == "ACCESS_1"
    assert call_count == 0


async def test_token_manager_refreshes_when_expired(tmp_path: Path, clock):
    """Success criterion: token refresh works after a forced expiry."""
    store = TokenStore(tmp_path / "tokens.json")
    # Token already expired relative to clock().
    store.save(
        TokenSet(
            access_token="ACCESS_OLD",
            refresh_token="R_OLD",
            expires_at=clock() - timedelta(minutes=5),
        )
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "access_token": "ACCESS_NEW",
                "refresh_token": "R_NEW",
                "expires_in": 3600,
            },
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        manager = TokenManager(
            store=store,
            client=client,
            client_id="CID",
            client_secret="SECRET",
            now=clock,
        )
        token = await manager.get_access_token()
    assert token == "ACCESS_NEW"

    # Persisted to disk so a process restart picks up the new tokens.
    persisted = json.loads((tmp_path / "tokens.json").read_text())
    assert persisted["access_token"] == "ACCESS_NEW"
    assert persisted["refresh_token"] == "R_NEW"


async def test_token_manager_force_refresh_after_401(tmp_path: Path, clock):
    """Used when the API returns 401 even though the cached token looked valid."""
    store = TokenStore(tmp_path / "tokens.json")
    store.save(
        TokenSet(
            access_token="ACCESS_REVOKED",
            refresh_token="R",
            expires_at=clock() + timedelta(hours=1),  # cache says it's fine
        )
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"access_token": "ACCESS_FRESH", "expires_in": 3600},
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        manager = TokenManager(
            store=store,
            client=client,
            client_id="CID",
            client_secret="SECRET",
            now=clock,
        )
        # Without force_refresh we'd return the cached (stale) token.
        cached = await manager.get_access_token()
        assert cached == "ACCESS_REVOKED"
        # Force a refresh — the refresh-grant call returns ACCESS_FRESH.
        new = await manager.force_refresh()
        assert new == "ACCESS_FRESH"
        # Subsequent get returns the fresh token.
        again = await manager.get_access_token()
        assert again == "ACCESS_FRESH"


async def test_token_manager_no_tokens_raises(tmp_path: Path, clock):
    store = TokenStore(tmp_path / "tokens.json")
    transport = httpx.MockTransport(lambda req: httpx.Response(200, json={}))
    async with httpx.AsyncClient(transport=transport) as client:
        manager = TokenManager(
            store=store,
            client=client,
            client_id="CID",
            client_secret="SECRET",
            now=clock,
        )
        with pytest.raises(SpotifyAuthError):
            await manager.get_access_token()

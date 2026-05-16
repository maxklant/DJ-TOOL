"""Tests for POST /ingest/spotify.

The route stitches together `httpx.AsyncClient`, `TokenManager`, `SpotifyClient`,
`PlaylistIngestionService`, and `session_scope`. Tests substitute fakes via
monkeypatch so no real Spotify or Postgres traffic is required.
"""
from __future__ import annotations

import os
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass

import fakeredis.aioredis
import pytest
from fastapi.testclient import TestClient

# Conftest sets dummy POSTGRES_URL/REDIS_URL. Spotify creds default to empty,
# so set dummy ones here unless a test wants to verify the 503-no-creds path.
os.environ.setdefault("SPOTIFY_CLIENT_ID", "test-client")
os.environ.setdefault("SPOTIFY_CLIENT_SECRET", "test-secret")
os.environ.setdefault("SPOTIFY_REDIRECT_URI", "http://localhost:8000/cb")

from app.deps import get_redis
from app.main import app
from app.routes import ingest as ingest_route
from shared.spotify_ingest.auth import SpotifyAuthError
from shared.spotify_ingest.ingestion import IngestionResult
from shared.spotify_ingest.spotify_client import PlaylistNotFoundError, PlaylistTooLarge


@pytest.fixture
def fake_redis():
    return fakeredis.aioredis.FakeRedis(decode_responses=True)


@pytest.fixture
def client(fake_redis):
    app.dependency_overrides[get_redis] = lambda: fake_redis
    yield TestClient(app)
    app.dependency_overrides.clear()


@asynccontextmanager
async def _noop_session_scope():
    yield object()


@dataclass
class _FakeService:
    """Replaces PlaylistIngestionService with a deterministic stub."""

    result: IngestionResult | None = None
    raises: Exception | None = None

    def __init__(self, *, spotify=None, publisher=None, **_kwargs):
        # Match the real constructor signature so the route can build us.
        pass

    async def import_playlist(self, playlist_id, *, session):
        if self.raises is not None:
            raise self.raises
        return self.result


def _patch_service(monkeypatch, *, result=None, raises=None):
    """Monkeypatch the route's PlaylistIngestionService + session_scope."""

    def factory(*, spotify, publisher):
        svc = _FakeService.__new__(_FakeService)
        svc.result = result
        svc.raises = raises
        return svc

    monkeypatch.setattr(ingest_route, "PlaylistIngestionService", factory)
    monkeypatch.setattr(ingest_route, "session_scope", _noop_session_scope)


# ---------------------------------------------------------------- 400 invalid

def test_ingest_rejects_unparseable_playlist(client):
    resp = client.post("/ingest/spotify", json={"playlist": "garbage"})
    assert resp.status_code == 400
    assert "could not parse" in resp.json()["detail"]


def test_ingest_rejects_empty_playlist(client):
    resp = client.post("/ingest/spotify", json={"playlist": ""})
    assert resp.status_code == 422  # pydantic min_length=1


# ---------------------------------------------------------------- 503 no creds

def test_ingest_returns_503_when_client_id_missing(client, monkeypatch):
    """When SPOTIFY_CLIENT_ID is empty, return 503 before any auth attempt."""

    class _Settings:
        spotify_client_id = ""
        spotify_client_secret = "x"
        spotify_token_path = "./data/spotify_tokens.json"

    monkeypatch.setattr(ingest_route, "get_settings", lambda: _Settings())
    resp = client.post("/ingest/spotify", json={"playlist": "37i9dQZF1DXcBWIGoYBM5M"})
    assert resp.status_code == 503
    assert "SPOTIFY_CLIENT_ID" in resp.json()["detail"]


# ---------------------------------------------------------------- 200 happy

def test_ingest_returns_200_on_success(client, monkeypatch):
    pid = uuid.uuid4()
    _patch_service(
        monkeypatch,
        result=IngestionResult(
            playlist_id=pid,
            spotify_id="37i9dQZF1DXcBWIGoYBM5M",
            name="Test Playlist",
            track_count=3,
            new_track_count=3,
            snapshot_changed=True,
        ),
    )
    resp = client.post(
        "/ingest/spotify",
        json={"playlist": "https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["spotify_id"] == "37i9dQZF1DXcBWIGoYBM5M"
    assert body["name"] == "Test Playlist"
    assert body["track_count"] == 3
    assert body["new_track_count"] == 3
    assert body["snapshot_changed"] is True
    # 1 playlist.imported + 3 track.discovered
    assert body["emitted_events"] == 4
    assert body["playlist_id"] == str(pid)


def test_ingest_zero_events_on_unchanged_snapshot(client, monkeypatch):
    """Re-importing an unchanged playlist returns snapshot_changed=False + 0 events."""
    _patch_service(
        monkeypatch,
        result=IngestionResult(
            playlist_id=uuid.uuid4(),
            spotify_id="37i9dQZF1DXcBWIGoYBM5M",
            name="Test Playlist",
            track_count=5,
            new_track_count=0,
            snapshot_changed=False,
        ),
    )
    resp = client.post(
        "/ingest/spotify",
        json={"playlist": "spotify:playlist:37i9dQZF1DXcBWIGoYBM5M"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["snapshot_changed"] is False
    assert body["emitted_events"] == 0


# ---------------------------------------------------------------- error mapping

def test_ingest_returns_401_on_auth_error(client, monkeypatch):
    _patch_service(monkeypatch, raises=SpotifyAuthError("no tokens at /data/x.json"))
    resp = client.post("/ingest/spotify", json={"playlist": "37i9dQZF1DXcBWIGoYBM5M"})
    assert resp.status_code == 401
    assert "no tokens" in resp.json()["detail"]


def test_ingest_returns_404_on_playlist_not_found(client, monkeypatch):
    _patch_service(monkeypatch, raises=PlaylistNotFoundError("spotify 404 at /playlists/X"))
    resp = client.post("/ingest/spotify", json={"playlist": "37i9dQZF1DXcBWIGoYBM5M"})
    assert resp.status_code == 404


def test_ingest_returns_413_when_playlist_too_large(client, monkeypatch):
    _patch_service(monkeypatch, raises=PlaylistTooLarge("playlist X has 5000 > 2500"))
    resp = client.post("/ingest/spotify", json={"playlist": "37i9dQZF1DXcBWIGoYBM5M"})
    assert resp.status_code == 413

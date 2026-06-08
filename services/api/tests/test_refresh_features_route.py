"""Tests for POST /playlists/{id}/refresh-features.

The endpoint backfills tracks.bpm + tracks.camelot_key by reading the ID3/
Vorbis tags of already-exported files. We mock the session + the
tag_reader so the test doesn't need real audio files.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.deps import get_redis
from app.main import app
from db.session import get_session
from shared.library.tag_reader import ExistingTags


class _StubResult:
    def __init__(self, rows):
        self._rows = list(rows)

    def all(self):
        return list(self._rows)


class _StubSession:
    """Returns a playlist via .get() and an outer-join rows list via .execute."""

    def __init__(self, *, playlist, rows):
        self._playlist = playlist
        self._rows = rows
        self.committed = False

    async def get(self, model, pk):
        return self._playlist

    async def execute(self, _stmt):
        return _StubResult(self._rows)

    async def commit(self):
        self.committed = True


class _NoopRedis:
    async def ping(self):
        return True


def _make_playlist():
    return SimpleNamespace(
        id=uuid.uuid4(),
        spotify_id="abc",
        name="Test Playlist",
        imported_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )


def _make_track(*, bpm=None, key=None):
    return SimpleNamespace(
        id=uuid.uuid4(),
        artist="Some Artist",
        title="The Track",
        bpm=bpm,
        camelot_key=key,
    )


def _make_download(track):
    return SimpleNamespace(
        id=uuid.uuid4(),
        track_id=track.id,
        file_path=f"/downloads/{track.id}.flac",
    )


def _client_with(session):
    async def _override_session():
        yield session

    app.dependency_overrides[get_session] = _override_session
    app.dependency_overrides[get_redis] = lambda: _NoopRedis()
    return TestClient(app)


def teardown_function(_fn):
    app.dependency_overrides.clear()


def test_refresh_features_writes_bpm_and_key():
    playlist = _make_playlist()
    track = _make_track()
    download = _make_download(track)
    session = _StubSession(playlist=playlist, rows=[(track, download)])
    client = _client_with(session)

    # tag_reader returns BPM + key from disk.
    with (
        patch("app.routes.playlists.Path") as fake_path,
        patch("app.routes.playlists.read_existing_tags") as fake_reader,
    ):
        fake_path.return_value.exists.return_value = True
        fake_reader.return_value = ExistingTags(bpm=128.0, camelot_key="8A")
        resp = client.post(f"/playlists/{playlist.id}/refresh-features")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body == {
        "playlist_id": str(playlist.id),
        "name": "Test Playlist",
        "scanned": 1,
        "populated": 1,
        "skipped_no_download": 0,
        "skipped_no_tags": 0,
    }
    assert track.bpm == 128.0
    assert track.camelot_key == "8A"
    assert session.committed is True


def test_refresh_features_counts_skips_without_download():
    """Tracks without a Download row aren't on disk yet — count as
    skipped_no_download instead of failing or trying to read."""
    playlist = _make_playlist()
    track = _make_track()
    session = _StubSession(playlist=playlist, rows=[(track, None)])
    client = _client_with(session)

    with patch("app.routes.playlists.read_existing_tags") as fake_reader:
        resp = client.post(f"/playlists/{playlist.id}/refresh-features")
        # Reader must not have been called.
        fake_reader.assert_not_called()

    body = resp.json()
    assert body["scanned"] == 0
    assert body["populated"] == 0
    assert body["skipped_no_download"] == 1
    assert track.bpm is None


def test_refresh_features_counts_skipped_no_tags():
    playlist = _make_playlist()
    track = _make_track()
    download = _make_download(track)
    session = _StubSession(playlist=playlist, rows=[(track, download)])
    client = _client_with(session)

    with (
        patch("app.routes.playlists.Path") as fake_path,
        patch("app.routes.playlists.read_existing_tags") as fake_reader,
    ):
        fake_path.return_value.exists.return_value = True
        fake_reader.return_value = ExistingTags(bpm=None, camelot_key=None)
        resp = client.post(f"/playlists/{playlist.id}/refresh-features")

    body = resp.json()
    assert body["scanned"] == 1
    assert body["populated"] == 0
    assert body["skipped_no_tags"] == 1
    assert track.bpm is None
    assert track.camelot_key is None


def test_refresh_features_404_for_unknown_playlist():
    session = _StubSession(playlist=None, rows=[])
    client = _client_with(session)

    resp = client.post(f"/playlists/{uuid.uuid4()}/refresh-features")
    assert resp.status_code == 404


def test_refresh_features_deduplicates_repeat_download_rows():
    """outer-join can return multiple rows per track (one per Download row).
    The endpoint must only count + write the track once."""
    playlist = _make_playlist()
    track = _make_track()
    d1 = _make_download(track)
    d2 = _make_download(track)
    session = _StubSession(playlist=playlist, rows=[(track, d1), (track, d2)])
    client = _client_with(session)

    with (
        patch("app.routes.playlists.Path") as fake_path,
        patch("app.routes.playlists.read_existing_tags") as fake_reader,
    ):
        fake_path.return_value.exists.return_value = True
        fake_reader.return_value = ExistingTags(bpm=128.0, camelot_key="8A")
        resp = client.post(f"/playlists/{playlist.id}/refresh-features")

    body = resp.json()
    assert body["scanned"] == 1, body
    assert body["populated"] == 1
    assert fake_reader.call_count == 1

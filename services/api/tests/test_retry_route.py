"""Tests for POST /tracks/{id}/retry.

The route resets a `failed_review`/`rejected`/`downloading` track to
`discovered`, clears candidates + downloads + review-queue entry, and
re-emits `track.discovered`. We mock the session + redis dependencies to
keep the test fast and DB-agnostic.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Optional

import pytest
from fastapi.testclient import TestClient

from app.deps import get_redis
from app.main import app
from db.enums import TrackStatus
from db.session import get_session


class _StubResult:
    def __init__(self, value=None):
        self._value = value

    def scalar_one_or_none(self):
        return self._value

    @property
    def rowcount(self):
        return 1


class _StubSession:
    """Returns a known Track from .get() and rubber-stamps DELETE/UPDATE."""

    def __init__(self, track):
        self._track = track
        self.deletes: list[str] = []
        self.updates: list[str] = []
        self.committed = False

    async def get(self, model, pk):
        # Return our pre-seeded track for any UUID lookup.
        if self._track is None:
            return None
        return self._track

    async def execute(self, stmt):
        compiled = str(stmt).lower()
        if "delete from downloads" in compiled:
            self.deletes.append("downloads")
            return _StubResult()
        if "delete from candidates" in compiled:
            self.deletes.append("candidates")
            return _StubResult()
        if "delete from review_queue" in compiled:
            self.deletes.append("review_queue")
            return _StubResult()
        if "update tracks set status" in compiled:
            self.updates.append("status")
            return _StubResult()
        return _StubResult()

    async def commit(self):
        self.committed = True


class _SpyRedis:
    def __init__(self):
        self.xadd_calls: list[tuple[str, dict]] = []

    async def xadd(self, stream, mapping, *, maxlen=None, approximate=True):
        self.xadd_calls.append((stream, mapping))
        return "1-0"

    # publisher also probes EXISTS but we don't need it for this path.
    async def exists(self, _key):
        return 0

    async def set(self, *args, **kwargs):
        return True

    async def ping(self):
        return True


def _make_track(status: TrackStatus):
    return SimpleNamespace(
        id=uuid.uuid4(),
        playlist_id=uuid.uuid4(),
        artist="Some Artist",
        title="The Track",
        duration_ms=200_000,
        spotify_uri="spotify:track:abc1234567890123456789",
        isrc=None,
        status=status,
    )


def _client_with(*, session, redis):
    async def _override_session():
        yield session

    app.dependency_overrides[get_session] = _override_session
    app.dependency_overrides[get_redis] = lambda: redis
    return TestClient(app)


def teardown_function(_fn):
    app.dependency_overrides.clear()


def test_retry_resets_failed_review_track():
    track = _make_track(TrackStatus.FAILED_REVIEW)
    session = _StubSession(track)
    redis = _SpyRedis()
    client = _client_with(session=session, redis=redis)

    resp = client.post(f"/tracks/{track.id}/retry")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["track_id"] == str(track.id)
    assert body["previous_status"] == "failed_review"
    assert uuid.UUID(body["event_id"])  # parseable

    # All three child-table deletes must have fired.
    assert set(session.deletes) == {"downloads", "candidates", "review_queue"}
    assert session.updates == ["status"]
    assert session.committed is True

    # A `track.discovered` event must have been published.
    assert len(redis.xadd_calls) == 1
    stream, payload = redis.xadd_calls[0]
    assert stream == "queue:track.discovered"
    assert payload.get("event_type") == "track.discovered"


def test_retry_resets_rejected_track():
    track = _make_track(TrackStatus.REJECTED)
    session = _StubSession(track)
    redis = _SpyRedis()
    client = _client_with(session=session, redis=redis)

    resp = client.post(f"/tracks/{track.id}/retry")
    assert resp.status_code == 200
    assert resp.json()["previous_status"] == "rejected"


def test_retry_resets_stuck_downloading_track():
    track = _make_track(TrackStatus.DOWNLOADING)
    session = _StubSession(track)
    redis = _SpyRedis()
    client = _client_with(session=session, redis=redis)

    resp = client.post(f"/tracks/{track.id}/retry")
    assert resp.status_code == 200
    assert resp.json()["previous_status"] == "downloading"


def test_retry_rejects_non_retryable_state():
    """A track that's exported (or any other non-retryable) status returns
    409 with a useful detail listing the allowed statuses."""
    track = _make_track(TrackStatus.EXPORTED)
    session = _StubSession(track)
    redis = _SpyRedis()
    client = _client_with(session=session, redis=redis)

    resp = client.post(f"/tracks/{track.id}/retry")
    assert resp.status_code == 409
    detail = resp.json()["detail"]
    assert "exported" in detail
    # No event published, no commits.
    assert redis.xadd_calls == []
    assert session.committed is False


def test_retry_returns_404_for_unknown_track():
    session = _StubSession(track=None)
    redis = _SpyRedis()
    client = _client_with(session=session, redis=redis)

    resp = client.post(f"/tracks/{uuid.uuid4()}/retry")
    assert resp.status_code == 404
    assert "not found" in resp.json()["detail"]


# ------------------------------------------------------------------ bulk retry


class _BulkStubSession:
    """Supports both .get() and .execute() for the retry-all path."""

    def __init__(self, tracks: list):
        self._tracks = tracks
        self.deletes: list[str] = []
        self.committed = False

    async def get(self, model, pk):
        return next((t for t in self._tracks if t.id == pk), None)

    async def execute(self, stmt):
        compiled = str(stmt).lower()

        class _Inner:
            def __init__(self, rows):
                self._rows = rows

            def all(self):
                return self._rows

            def scalar_one_or_none(self):
                return self._rows[0] if self._rows else None

        class _Result:
            def __init__(self, rows):
                self._rows = rows
                self.rowcount = 1

            def scalars(self):
                return _Inner(self._rows)

            def scalar_one_or_none(self):
                return self._rows[0] if self._rows else None

            def all(self):
                return self._rows

        if "select" in compiled and "tracks" in compiled and "status" in compiled:
            return _Result(self._tracks)

        if "delete from downloads" in compiled:
            self.deletes.append("downloads")
        elif "delete from candidates" in compiled:
            self.deletes.append("candidates")
        elif "delete from review_queue" in compiled:
            self.deletes.append("review_queue")
        elif "update tracks set status" in compiled:
            self.deletes.append("status_update")
        return _Result([])

    async def commit(self):
        self.committed = True


def test_retry_all_failed_resets_multiple_tracks():
    tracks = [
        _make_track(TrackStatus.FAILED_REVIEW),
        _make_track(TrackStatus.REJECTED),
    ]
    session = _BulkStubSession(tracks)
    redis = _SpyRedis()
    client = _client_with(session=session, redis=redis)

    resp = client.post("/tracks/retry-failed")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["retried"] == 2
    assert body["skipped"] == 0

    # Two track.discovered events should have been published.
    assert len(redis.xadd_calls) == 2
    for _stream, payload in redis.xadd_calls:
        assert payload.get("event_type") == "track.discovered"


def test_retry_all_failed_empty_queue_returns_zero():
    session = _BulkStubSession([])
    redis = _SpyRedis()
    client = _client_with(session=session, redis=redis)

    resp = client.post("/tracks/retry-failed")
    assert resp.status_code == 200
    body = resp.json()
    assert body["retried"] == 0
    assert body["skipped"] == 0
    assert redis.xadd_calls == []

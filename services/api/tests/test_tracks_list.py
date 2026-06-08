"""Tests for the /tracks endpoint.

The production engine is asyncpg/Postgres with the `track_status` ENUM cast,
which doesn't compile on SQLite. Rather than spin up a real Postgres for unit
tests, we override the `get_session` dependency with a stub session that
returns canned rows from in-memory data. This isolates the route logic and
the bucket mapping from the DB driver.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Iterable

import pytest
from fastapi.testclient import TestClient

from app.deps import get_redis
from app.main import app
from db.enums import TrackStatus
from db.session import get_session


class _FakeResult:
    def __init__(self, rows):
        self._rows = list(rows)

    def scalars(self):
        return SimpleNamespace(all=lambda: list(self._rows))

    def scalar_one_or_none(self):
        return self._rows[0] if self._rows else None

    def scalar_one(self):
        # Used by the route's total-count query. The stub puts an int here.
        return self._rows[0] if self._rows else 0

    def all(self):
        return list(self._rows)


class _FakeSession:
    """Routes the synthetic queries to canned row sets keyed on the WHERE
    column the production code uses. We don't parse the SQL — we look at the
    compiled query's first WHERE column / table to decide which bucket of
    canned data to return.
    """

    def __init__(self, *, by_status=None, review_rows=None, track_by_id=None):
        self.by_status = by_status or {}
        self.review_rows = list(review_rows or [])
        self.track_by_id = track_by_id or {}

    async def execute(self, stmt):
        compiled = str(stmt).lower()
        # Count-query path — the route runs `SELECT count(*) FROM ... WHERE`
        # separately to compute the bucket total. Return a one-element row
        # whose `scalar_one()` is the int.
        if "count(" in compiled:
            if "review_queue" in compiled:
                return _FakeResult([len(self.review_rows)])
            total = sum(len(v) for v in self.by_status.values())
            return _FakeResult([total])
        if "review_queue" in compiled:
            return _FakeResult(self.review_rows)
        if "tracks.id =" in compiled or "tracks.id=" in compiled:
            # caller passed a UUID literal; we won't parse it — return whatever
            # single track was prearranged.
            rows = list(self.track_by_id.values())
            return _FakeResult(rows[:1])
        if "where tracks.status in" in compiled:
            # Extract the statuses by sniffing bind values from the compiled
            # form is fragile; instead the test seeds exactly one status set
            # per call. We rely on a single status-filter keyword to pick.
            for status_val, rows in self.by_status.items():
                if f"'{status_val}'" in compiled.lower() or status_val in compiled.lower():
                    return _FakeResult(rows)
            # Fallback: return concatenation of every status bucket. Good for
            # the "list_pending_returns" case where the only status is the one
            # we seeded.
            joined = [r for rows in self.by_status.values() for r in rows]
            return _FakeResult(joined)
        return _FakeResult([])


def _make_track(**kwargs):
    return SimpleNamespace(
        id=kwargs.get("id", uuid.uuid4()),
        artist=kwargs["artist"],
        title=kwargs["title"],
        status=kwargs.get("status", TrackStatus.DISCOVERED),
        duration_ms=kwargs.get("duration_ms", 200_000),
        created_at=kwargs.get("created_at", datetime.now(timezone.utc)),
        bpm=kwargs.get("bpm"),
        camelot_key=kwargs.get("camelot_key"),
        playlist_id=kwargs.get("playlist_id"),
    )


class _NoopRedis:
    async def ping(self):
        return True


def _client_with(session: _FakeSession) -> TestClient:
    async def _override_session():
        yield session

    app.dependency_overrides[get_session] = _override_session
    app.dependency_overrides[get_redis] = lambda: _NoopRedis()
    return TestClient(app)


def teardown_function(_fn):
    app.dependency_overrides.clear()


def test_list_pending_returns_discovered_tracks():
    tracks = [
        _make_track(artist="Artist 0", title="Title 0"),
        _make_track(artist="Artist 1", title="Title 1"),
    ]
    session = _FakeSession(by_status={"discovered": tracks})
    client = _client_with(session)

    resp = client.get("/tracks", params={"bucket": "pending"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["bucket"] == "pending"
    assert body["total"] == 2
    titles = {item["title"] for item in body["items"]}
    assert titles == {"Title 0", "Title 1"}
    for item in body["items"]:
        assert item["bucket"] == "pending"
        assert item["status"] == "discovered"


def test_list_done_is_empty_when_no_exported_tracks():
    session = _FakeSession(by_status={})
    client = _client_with(session)
    resp = client.get("/tracks", params={"bucket": "done"})
    assert resp.status_code == 200
    assert resp.json() == {"bucket": "done", "total": 0, "items": []}


def test_list_review_pulls_from_review_queue():
    track = _make_track(
        artist="ReviewArtist", title="ReviewTitle", status=TrackStatus.SCORED
    )
    entry = SimpleNamespace(reason="confidence_gap")
    session = _FakeSession(review_rows=[(entry, track)])
    client = _client_with(session)

    resp = client.get("/tracks", params={"bucket": "review"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["bucket"] == "review"
    assert body["total"] == 1
    item = body["items"][0]
    assert item["id"] == str(track.id)
    assert item["bucket"] == "review"
    assert item["review_reason"] == "confidence_gap"


def test_list_unknown_bucket_is_422():
    session = _FakeSession()
    client = _client_with(session)
    resp = client.get("/tracks", params={"bucket": "garbage"})
    # Bucket is a Literal — pydantic responds 422 before our 400 branch.
    assert resp.status_code == 422

"""Unit tests for the stuck-download sweeper.

Two layers:

1. Pure-function tests for `_is_stuck` (Redis-only, no DB).
2. Integration tests for `sweep_stuck_downloads` against a fakeredis + a
   stubbed sessionmaker. We don't need real Postgres for the sweeper logic —
   the SQLAlchemy session is a thin protocol the sweeper drives, and we can
   verify the contract (delete candidates + reset status + publish event)
   by spying on the session.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Iterable, Optional

import fakeredis.aioredis
import pytest

from app.stuck_sweeper import (
    DEFAULT_STUCK_THRESHOLD_MINUTES,
    _is_stuck,
    sweep_stuck_downloads,
)
from db.enums import TrackStatus


# ----------------------------- _is_stuck ----------------------------------


@pytest.mark.asyncio
async def test_is_stuck_when_phase_key_missing():
    """No phase key → TTL expired or never written → consider stuck so the
    sweep doesn't sit on a wedged track forever."""
    redis = fakeredis.aioredis.FakeRedis()
    now = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    threshold = now - timedelta(minutes=30)
    track_id = uuid.uuid4()
    assert await _is_stuck(redis, track_id, threshold) is True


@pytest.mark.asyncio
async def test_is_stuck_when_phase_is_old():
    redis = fakeredis.aioredis.FakeRedis()
    now = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    threshold = now - timedelta(minutes=30)
    track_id = uuid.uuid4()
    # Phase touched 45 min ago — older than the 30-min threshold.
    old = (now - timedelta(minutes=45)).isoformat()
    await redis.hset(f"track:{track_id}:phase", mapping={"updated_at": old})
    assert await _is_stuck(redis, track_id, threshold) is True


@pytest.mark.asyncio
async def test_not_stuck_when_phase_is_fresh():
    redis = fakeredis.aioredis.FakeRedis()
    now = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    threshold = now - timedelta(minutes=30)
    track_id = uuid.uuid4()
    # Phase touched 5 min ago — well inside the 30-min window.
    fresh = (now - timedelta(minutes=5)).isoformat()
    await redis.hset(f"track:{track_id}:phase", mapping={"updated_at": fresh})
    assert await _is_stuck(redis, track_id, threshold) is False


@pytest.mark.asyncio
async def test_is_stuck_when_phase_timestamp_unparseable():
    """A corrupt phase value (someone wrote junk to Redis) shouldn't crash
    the sweep — treat it as stuck so the row gets recovered."""
    redis = fakeredis.aioredis.FakeRedis()
    threshold = datetime.now(timezone.utc) - timedelta(minutes=30)
    track_id = uuid.uuid4()
    await redis.hset(
        f"track:{track_id}:phase", mapping={"updated_at": "not-a-timestamp"}
    )
    assert await _is_stuck(redis, track_id, threshold) is True


@pytest.mark.asyncio
async def test_is_stuck_handles_naive_timestamp():
    """Pre-fix workers might have written a naive datetime. We add UTC and
    compare. Verifies the helper survives that legacy state."""
    redis = fakeredis.aioredis.FakeRedis()
    now = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    threshold = now - timedelta(minutes=30)
    track_id = uuid.uuid4()
    naive = (now - timedelta(minutes=45)).replace(tzinfo=None).isoformat()
    await redis.hset(f"track:{track_id}:phase", mapping={"updated_at": naive})
    assert await _is_stuck(redis, track_id, threshold) is True


# ------------------------ sweep_stuck_downloads ----------------------------


class _StubScalars:
    def __init__(self, items):
        self._items = items

    def all(self):
        return self._items


class _StubResult:
    def __init__(self, items):
        self._items = items

    def scalars(self):
        return _StubScalars(self._items)


class _StubSession:
    """Mimics enough of AsyncSession for the sweeper. Tracks every DELETE +
    UPDATE so tests can assert the right side-effects fired."""

    def __init__(self, tracks, downloads_by_track_id):
        self._tracks = list(tracks)
        self._downloads = dict(downloads_by_track_id)
        self.deleted_candidates_for: list[uuid.UUID] = []
        self.deleted_reviews_for: list[uuid.UUID] = []
        self.status_advances: list[tuple[uuid.UUID, TrackStatus]] = []
        self.committed = False

    async def scalar(self, stmt):
        compiled = str(stmt).lower()
        if "downloads.id" in compiled and "where downloads.track_id" in compiled:
            return next(iter(self._downloads.values()), None)
        return None

    async def execute(self, stmt):
        compiled = str(stmt).lower()
        if "delete from candidates" in compiled:
            # Sweeper passes a parameterised WHERE candidates.track_id = :id.
            # We can't easily extract the id from the compiled statement
            # without inspecting bindparams, but our test only has one
            # stuck track at a time so we record "something was deleted".
            self.deleted_candidates_for.append("any")
            return _StubResult([])
        if "delete from review_queue" in compiled:
            self.deleted_reviews_for.append("any")
            return _StubResult([])
        if "select" in compiled and "from tracks" in compiled and "where tracks.status =" in compiled:
            return _StubResult(self._tracks)
        if "delete from downloads" in compiled:
            return _StubResult([])
        if "update tracks set status" in compiled:
            # advance_track_status path
            self.status_advances.append("DOWNLOADING->DISCOVERED")
            return _UpdateResult(rowcount=1)
        return _StubResult([])

    async def commit(self):
        self.committed = True


class _SingletonResult:
    def __init__(self, value):
        self._value = value

    def scalar_one_or_none(self):
        return self._value


class _UpdateResult:
    def __init__(self, rowcount):
        self.rowcount = rowcount


class _StubSessionMaker:
    def __init__(self, session: _StubSession):
        self._session = session

    def __call__(self):
        return self

    async def __aenter__(self):
        return self._session

    async def __aexit__(self, *_):
        return False


class _SpyPublisher:
    def __init__(self):
        self.published = []

    async def publish(self, event):
        self.published.append(event)


def _make_track(*, status: TrackStatus = TrackStatus.DOWNLOADING):
    return SimpleNamespace(
        id=uuid.uuid4(),
        playlist_id=uuid.uuid4(),
        artist="Some Artist",
        title="A Track",
        duration_ms=200_000,
        spotify_uri="spotify:track:abc1234567890123456789",
        isrc=None,
        status=status,
    )


@pytest.mark.asyncio
async def test_sweep_resets_stuck_and_republishes():
    """A wedged track with an old phase + no Download row gets:
    delete candidates, delete review entry, status flip, track.discovered emit."""
    track = _make_track()
    redis = fakeredis.aioredis.FakeRedis()
    # Phase is 60 min old — older than the default 30-min threshold.
    old = (datetime.now(timezone.utc) - timedelta(minutes=60)).isoformat()
    await redis.hset(
        f"track:{track.id}:phase", mapping={"updated_at": old}
    )
    session = _StubSession(tracks=[track], downloads_by_track_id={})
    sm = _StubSessionMaker(session)
    publisher = _SpyPublisher()

    reset = await sweep_stuck_downloads(
        sessionmaker=sm,
        redis=redis,
        publisher=publisher,
        threshold_minutes=DEFAULT_STUCK_THRESHOLD_MINUTES,
    )

    assert reset == 1
    assert session.deleted_candidates_for == ["any"]
    assert session.deleted_reviews_for == ["any"]
    assert session.committed is True
    assert len(publisher.published) == 1
    event = publisher.published[0]
    assert event.track_id == track.id
    assert event.EVENT_TYPE == "track.discovered"


@pytest.mark.asyncio
async def test_sweep_skips_fresh_track():
    track = _make_track()
    redis = fakeredis.aioredis.FakeRedis()
    fresh = (datetime.now(timezone.utc) - timedelta(minutes=2)).isoformat()
    await redis.hset(
        f"track:{track.id}:phase", mapping={"updated_at": fresh}
    )
    session = _StubSession(tracks=[track], downloads_by_track_id={})
    publisher = _SpyPublisher()

    reset = await sweep_stuck_downloads(
        sessionmaker=_StubSessionMaker(session),
        redis=redis,
        publisher=publisher,
    )

    assert reset == 0
    assert session.deleted_candidates_for == []
    assert publisher.published == []


@pytest.mark.asyncio
async def test_sweep_skips_when_download_row_exists():
    """A Download row means the worker is mid-flight in the post-transfer
    write window. Don't reset — we'd lose the work."""
    track = _make_track()
    redis = fakeredis.aioredis.FakeRedis()
    old = (datetime.now(timezone.utc) - timedelta(minutes=60)).isoformat()
    await redis.hset(
        f"track:{track.id}:phase", mapping={"updated_at": old}
    )
    session = _StubSession(
        tracks=[track],
        downloads_by_track_id={track.id: uuid.uuid4()},
    )
    publisher = _SpyPublisher()

    reset = await sweep_stuck_downloads(
        sessionmaker=_StubSessionMaker(session),
        redis=redis,
        publisher=publisher,
    )

    assert reset == 0
    assert publisher.published == []

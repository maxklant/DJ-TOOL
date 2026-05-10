"""Shared fixtures: in-memory fakeredis, a controllable clock, and event factories.

fakeredis>=2 implements XADD, XREADGROUP, XACK, XPENDING/XCLAIM, plus EVAL
(via lupa, pulled in by the [lua] extra in requirements.txt). Each test gets
its own FakeRedis instance for full state isolation.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import AsyncIterator
from uuid import uuid4

import fakeredis.aioredis
import pytest

from shared.queue.events import (
    BaseEvent,
    PlaylistImported,
    TrackDiscovered,
    TrackNormalized,
)


@pytest.fixture
async def redis() -> AsyncIterator[fakeredis.aioredis.FakeRedis]:
    client = fakeredis.aioredis.FakeRedis(decode_responses=True)
    try:
        yield client
    finally:
        try:
            await client.flushall()
        finally:
            await client.aclose()


class FakeClock:
    """Manually-advanced UTC clock for deterministic retry/backoff assertions."""

    def __init__(self, start: datetime | None = None) -> None:
        self._t = start or datetime(2026, 5, 10, 12, 0, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self._t

    def advance(self, **kwargs) -> datetime:
        self._t = self._t + timedelta(**kwargs)
        return self._t


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


def make_track_discovered(**overrides) -> TrackDiscovered:
    base = dict(
        event_id=uuid4(),
        emitted_at=datetime(2026, 5, 10, 12, 0, 0, tzinfo=timezone.utc),
        emitter="spotify-worker",
        lane="hot",
        track_id=uuid4(),
        playlist_id=uuid4(),
        artist="Deadmau5",
        title="Strobe",
        duration_ms=634_000,
        spotify_uri="spotify:track:abc",
        isrc="USXX12345678",
    )
    base.update(overrides)
    return TrackDiscovered(**base)


def make_playlist_imported(**overrides) -> PlaylistImported:
    base = dict(
        event_id=uuid4(),
        emitted_at=datetime(2026, 5, 10, 12, 0, 0, tzinfo=timezone.utc),
        emitter="spotify-worker",
        lane="hot",
        playlist_id=uuid4(),
        spotify_id="37i9dQZF1DXcBWIGoYBM5M",
        name="Today's Top Hits",
        track_count=50,
        imported_at=datetime(2026, 5, 10, 12, 0, 0, tzinfo=timezone.utc),
    )
    base.update(overrides)
    return PlaylistImported(**base)


def make_track_normalized(**overrides) -> TrackNormalized:
    base = dict(
        event_id=uuid4(),
        emitted_at=datetime(2026, 5, 10, 12, 0, 0, tzinfo=timezone.utc),
        emitter="normalization-worker",
        lane="hot",
        track_id=uuid4(),
        normalized_query="deadmau5 strobe",
        mix_type="Original",
        aliases=["deadmau5 strobe original mix"],
    )
    base.update(overrides)
    return TrackNormalized(**base)

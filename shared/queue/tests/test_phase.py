"""Per-track phase tracker tests."""

from __future__ import annotations

import asyncio
from uuid import uuid4

import pytest

from shared.worker.phase import (
    DEFAULT_PHASE_TTL_S,
    PHASE_KEY_FMT,
    get_track_phase,
    set_track_phase,
)


async def test_set_and_get_round_trip(redis):
    track_id = uuid4()
    await set_track_phase(redis, track_id, "worker.hashing", worker="download-worker")

    got = await get_track_phase(redis, track_id)
    assert got is not None
    assert got["phase"] == "worker.hashing"
    assert got["worker"] == "download-worker"
    assert "updated_at" in got


async def test_get_returns_none_for_unknown_track(redis):
    assert await get_track_phase(redis, uuid4()) is None


async def test_set_overwrites_previous_phase(redis):
    track_id = uuid4()
    await set_track_phase(redis, track_id, "worker.received", worker="download-worker")
    await set_track_phase(redis, track_id, "worker.hashing", worker="download-worker")

    got = await get_track_phase(redis, track_id)
    assert got is not None
    assert got["phase"] == "worker.hashing"


async def test_set_applies_ttl(redis):
    track_id = uuid4()
    await set_track_phase(redis, track_id, "worker.received", worker="x")
    ttl = await redis.ttl(PHASE_KEY_FMT.format(track_id=track_id))
    assert 0 < ttl <= DEFAULT_PHASE_TTL_S


async def test_short_ttl_expires(redis):
    track_id = uuid4()
    await set_track_phase(redis, track_id, "worker.received", worker="x", ttl_s=1)

    await asyncio.sleep(1.2)

    assert await get_track_phase(redis, track_id) is None

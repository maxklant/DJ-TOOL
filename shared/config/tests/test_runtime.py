"""Tests for the runtime config module.

The contract: defaults live in code, overrides live in a Redis hash, and
`get()` returns the effective value. `set_value()` validates against the
registered range; `reset()` clears the override.
"""
from __future__ import annotations

import fakeredis.aioredis
import pytest

from shared.config import runtime as rc


@pytest.fixture
async def redis():
    client = fakeredis.aioredis.FakeRedis(decode_responses=True)
    try:
        yield client
    finally:
        await client.flushall()
        await client.aclose()


@pytest.mark.asyncio
async def test_get_returns_default_when_no_override(redis):
    """No override in Redis → return the compiled-in default."""
    assert await rc.get(redis, "G_AUTO") == 25
    assert await rc.get(redis, "S_MIN") == 60
    assert await rc.get(redis, "MIN_MP3_BITRATE_KBPS") == 320


@pytest.mark.asyncio
async def test_set_value_persists_and_get_reads_it_back(redis):
    await rc.set_value(redis, "G_AUTO", 40)
    assert await rc.get(redis, "G_AUTO") == 40


@pytest.mark.asyncio
async def test_set_value_rejects_out_of_range(redis):
    setting = rc.SETTINGS["G_AUTO"]
    with pytest.raises(ValueError, match="outside allowed range"):
        await rc.set_value(redis, "G_AUTO", setting.max_value + 1)
    # And the lower bound:
    with pytest.raises(ValueError, match="outside allowed range"):
        await rc.set_value(redis, "G_AUTO", setting.min_value - 1)


@pytest.mark.asyncio
async def test_set_value_rejects_unknown_key(redis):
    with pytest.raises(ValueError, match="unknown setting"):
        await rc.set_value(redis, "NOT_A_SETTING", 1)


@pytest.mark.asyncio
async def test_reset_removes_override_so_default_returns(redis):
    await rc.set_value(redis, "G_AUTO", 50)
    assert await rc.get(redis, "G_AUTO") == 50
    await rc.reset(redis, "G_AUTO")
    assert await rc.get(redis, "G_AUTO") == 25


@pytest.mark.asyncio
async def test_load_overrides_returns_only_overridden_keys(redis):
    """An empty Redis hash yields an empty dict — defaults aren't faked
    into the override list."""
    assert await rc.load_overrides(redis) == {}
    await rc.set_value(redis, "G_AUTO", 30)
    await rc.set_value(redis, "S_MIN", 70)
    out = await rc.load_overrides(redis)
    assert out == {"G_AUTO": 30, "S_MIN": 70}


@pytest.mark.asyncio
async def test_load_overrides_drops_unknown_keys(redis):
    """If the registry shrinks (a setting is deleted from SETTINGS) but a
    stale override is still in Redis, load_overrides must skip it instead
    of crashing every caller."""
    await redis.hset(rc.CONFIG_KEY, "RETIRED_KNOB", "42")
    await rc.set_value(redis, "G_AUTO", 30)
    out = await rc.load_overrides(redis)
    assert "RETIRED_KNOB" not in out
    assert out["G_AUTO"] == 30


@pytest.mark.asyncio
async def test_get_falls_back_to_default_on_garbage_override(redis):
    """If Redis somehow holds a non-numeric value, return the default
    rather than crashing the worker on every event."""
    await redis.hset(rc.CONFIG_KEY, "G_AUTO", "not-a-number")
    assert await rc.get(redis, "G_AUTO") == 25


@pytest.mark.asyncio
async def test_set_value_casts_floats_for_int_kind(redis):
    """A float passed to an int setting must round and persist as int."""
    stored = await rc.set_value(redis, "G_AUTO", 33.6)
    assert stored == 34
    assert await rc.get(redis, "G_AUTO") == 34

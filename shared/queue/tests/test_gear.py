"""Gear lever: cap math, atomic acquire, system:gear=quiet causes wait."""

from __future__ import annotations

import pytest

from shared.queue.gear import (
    ACTIVE_KEY_FMT,
    DEFAULT_GEAR,
    GEAR_CAPS,
    GEAR_KEY,
    LANE_ACTIVE_TTL_S,
    GearLever,
)


async def test_default_gear_is_normal_when_unset(redis):
    lever = GearLever(redis)
    assert await lever.get_gear() == DEFAULT_GEAR


async def test_unknown_gear_value_falls_back_to_default(redis):
    await redis.set(GEAR_KEY, "ludicrous")
    lever = GearLever(redis)
    assert await lever.get_gear() == DEFAULT_GEAR


async def test_get_cap_per_gear_matches_domain_rules(redis):
    lever = GearLever(redis)
    for gear, expected in GEAR_CAPS.items():
        await lever.set_gear(gear)
        assert await lever.get_cap("hot") == expected["hot"]
        assert await lever.get_cap("cold") == expected["cold"]


async def test_acquire_respects_quiet_hot_cap_of_one(redis):
    """Per DOMAIN_RULES.md: quiet gear, hot cap = 1 -> second acquire fails."""
    lever = GearLever(redis)
    await lever.set_gear("quiet")

    assert await lever.try_acquire("hot") is True
    assert await lever.try_acquire("hot") is False
    assert await lever.active_count("hot") == 1

    await lever.release("hot")
    assert await lever.active_count("hot") == 0
    assert await lever.try_acquire("hot") is True


async def test_quiet_blocks_cold_lane_entirely(redis):
    lever = GearLever(redis)
    await lever.set_gear("quiet")
    assert await lever.try_acquire("cold") is False
    assert await lever.active_count("cold") == 0


async def test_normal_allows_two_hot_one_cold(redis):
    lever = GearLever(redis)
    await lever.set_gear("normal")
    assert await lever.try_acquire("hot") is True
    assert await lever.try_acquire("hot") is True
    assert await lever.try_acquire("hot") is False  # cap 2

    assert await lever.try_acquire("cold") is True
    assert await lever.try_acquire("cold") is False  # cap 1


async def test_turbo_allows_six_per_lane(redis):
    """Turbo gear cap bumped 2026-06-07 from 4 → 6 to relieve the local
    throughput floor with rev-2 search expansion + #2 fallback live."""
    lever = GearLever(redis)
    await lever.set_gear("turbo")
    for _ in range(6):
        assert await lever.try_acquire("hot") is True
    assert await lever.try_acquire("hot") is False


async def test_release_clamps_at_zero(redis):
    lever = GearLever(redis)
    await lever.release("hot")  # over-release with no acquire
    assert await lever.active_count("hot") == 0


async def test_set_gear_rejects_unknown_value(redis):
    lever = GearLever(redis)
    with pytest.raises(ValueError):
        await lever.set_gear("ludicrous")  # type: ignore[arg-type]


# ---------------------------------------------------------------- leak recovery

async def test_try_acquire_sets_ttl_on_active_key(redis):
    """A successful acquire must set TTL so a leaked slot can't pin the lane
    forever. Without this, a SIGKILL'd worker between INCR and the finally:
    DECR would starve the lane permanently."""
    lever = GearLever(redis)
    await lever.set_gear("normal")
    assert await lever.try_acquire("hot") is True

    ttl = await redis.ttl(ACTIVE_KEY_FMT.format(lane="hot"))
    assert 0 < ttl <= LANE_ACTIVE_TTL_S


async def test_leaked_slot_recovers_after_ttl(redis):
    """Simulate the leak: counter is at cap with no live worker. After the
    TTL elapses the key is gone and the lane is acquirable again."""
    lever = GearLever(redis, active_ttl_s=1)
    await lever.set_gear("quiet")  # hot cap = 1

    # Simulate a leaked slot — worker died after INCR.
    assert await lever.try_acquire("hot") is True
    assert await lever.try_acquire("hot") is False  # cap reached

    # Wait past TTL. fakeredis uses real-time TTLs.
    import asyncio
    await asyncio.sleep(1.2)

    # Slot is reclaimable.
    assert await lever.try_acquire("hot") is True


async def test_refresh_extends_ttl_on_held_slot(redis):
    """A long batch must be able to keep its slot alive past the initial TTL
    by calling refresh() between messages."""
    lever = GearLever(redis, active_ttl_s=2)
    await lever.set_gear("normal")
    assert await lever.try_acquire("hot") is True

    import asyncio
    await asyncio.sleep(1.0)  # halfway through TTL

    await lever.refresh("hot")
    ttl_after = await redis.ttl(ACTIVE_KEY_FMT.format(lane="hot"))
    # Refresh should have pushed TTL back near the full window.
    assert ttl_after >= 1


async def test_refresh_noop_when_key_absent(redis):
    """refresh() called after release (or expiry) must not resurrect the key."""
    lever = GearLever(redis)
    await lever.refresh("hot")  # never acquired
    exists = await redis.exists(ACTIVE_KEY_FMT.format(lane="hot"))
    assert exists == 0


async def test_release_after_ttl_expiry_does_not_underflow(redis):
    """If a slot's TTL expired while held, the worker's eventual release must
    not push the counter negative (DECR on missing key → -1 → clamped to 0)."""
    lever = GearLever(redis, active_ttl_s=1)
    await lever.set_gear("normal")
    assert await lever.try_acquire("hot") is True

    import asyncio
    await asyncio.sleep(1.2)  # TTL expires

    # Worker eventually finishes and releases; must be safe.
    result = await lever.release("hot")
    assert result == 0
    assert await lever.active_count("hot") == 0

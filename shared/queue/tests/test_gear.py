"""Gear lever: cap math, atomic acquire, system:gear=quiet causes wait."""

from __future__ import annotations

import pytest

from shared.queue.gear import (
    DEFAULT_GEAR,
    GEAR_CAPS,
    GEAR_KEY,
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


async def test_turbo_allows_four_per_lane(redis):
    lever = GearLever(redis)
    await lever.set_gear("turbo")
    for _ in range(4):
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

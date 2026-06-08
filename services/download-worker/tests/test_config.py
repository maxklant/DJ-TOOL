"""Tests for the per-gear download concurrency cap table."""
from __future__ import annotations

from app.config import (
    DEFAULT_GEAR,
    MAX_CONCURRENT_DOWNLOADS_PER_GEAR,
    cap_for_gear,
)


def test_caps_match_resolved_values() -> None:
    """Resolved 2026-05-11: quiet=1, normal=3, turbo=6. Bumped 2026-06 to
    turbo=8 after parallel-tick refactor (B). Re-bumped 2026-06-07 to
    turbo=12 after rev-2 search + #2 fallback made the per-worker semaphore
    the active bottleneck on well-seeded tracks."""
    assert MAX_CONCURRENT_DOWNLOADS_PER_GEAR["quiet"] == 1
    assert MAX_CONCURRENT_DOWNLOADS_PER_GEAR["normal"] == 3
    assert MAX_CONCURRENT_DOWNLOADS_PER_GEAR["turbo"] == 12


def test_caps_increase_monotonically_by_gear() -> None:
    """Faster gears must not have stricter caps than slower ones."""
    q = MAX_CONCURRENT_DOWNLOADS_PER_GEAR["quiet"]
    n = MAX_CONCURRENT_DOWNLOADS_PER_GEAR["normal"]
    t = MAX_CONCURRENT_DOWNLOADS_PER_GEAR["turbo"]
    assert q <= n <= t


def test_cap_for_gear_known_values() -> None:
    assert cap_for_gear("quiet") == 1
    assert cap_for_gear("normal") == 3
    assert cap_for_gear("turbo") == 12


def test_cap_for_gear_unknown_falls_back_to_default() -> None:
    """Mirrors GearLever's defensive default. Unknown gear → DEFAULT_GEAR's cap."""
    assert cap_for_gear("garbage") == MAX_CONCURRENT_DOWNLOADS_PER_GEAR[DEFAULT_GEAR]
    assert cap_for_gear("") == MAX_CONCURRENT_DOWNLOADS_PER_GEAR[DEFAULT_GEAR]

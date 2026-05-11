"""Tests for the per-gear Stage-2 parallel-analysis cap table."""
from __future__ import annotations

from app.config import (
    DEFAULT_GEAR,
    STAGE2_PARALLEL_ANALYSES_PER_GEAR,
    stage2_cap_for_gear,
)


def test_caps_match_resolved_values() -> None:
    """Resolved 2026-05-11: quiet=0, normal=1, turbo=2."""
    assert STAGE2_PARALLEL_ANALYSES_PER_GEAR["quiet"] == 0
    assert STAGE2_PARALLEL_ANALYSES_PER_GEAR["normal"] == 1
    assert STAGE2_PARALLEL_ANALYSES_PER_GEAR["turbo"] == 2


def test_quiet_is_zero() -> None:
    """Quiet mode pauses the cold lane entirely per DOMAIN_RULES.md."""
    assert STAGE2_PARALLEL_ANALYSES_PER_GEAR["quiet"] == 0


def test_caps_monotonic_by_gear() -> None:
    q = STAGE2_PARALLEL_ANALYSES_PER_GEAR["quiet"]
    n = STAGE2_PARALLEL_ANALYSES_PER_GEAR["normal"]
    t = STAGE2_PARALLEL_ANALYSES_PER_GEAR["turbo"]
    assert q <= n <= t


def test_unknown_gear_falls_back_to_default() -> None:
    assert stage2_cap_for_gear("garbage") == STAGE2_PARALLEL_ANALYSES_PER_GEAR[DEFAULT_GEAR]
    assert stage2_cap_for_gear("") == STAGE2_PARALLEL_ANALYSES_PER_GEAR[DEFAULT_GEAR]

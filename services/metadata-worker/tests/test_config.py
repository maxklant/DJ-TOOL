"""Per-gear concurrency table for metadata-worker."""
from __future__ import annotations

from app.config import (
    METADATA_PARALLEL_ANALYSES_PER_GEAR,
    metadata_cap_for_gear,
)


def test_quiet_cap_zero() -> None:
    assert METADATA_PARALLEL_ANALYSES_PER_GEAR["quiet"] == 0
    assert metadata_cap_for_gear("quiet") == 0


def test_normal_cap_one() -> None:
    assert metadata_cap_for_gear("normal") == 1


def test_turbo_cap_two() -> None:
    assert metadata_cap_for_gear("turbo") == 2


def test_unknown_gear_falls_back_to_normal() -> None:
    assert metadata_cap_for_gear("warp-9") == 1

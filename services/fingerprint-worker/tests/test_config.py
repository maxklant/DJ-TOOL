from __future__ import annotations

from app.config import (
    FINGERPRINT_PARALLEL_ANALYSES_PER_GEAR,
    fingerprint_cap_for_gear,
)


def test_quiet_cap_zero() -> None:
    assert fingerprint_cap_for_gear("quiet") == 0
    assert FINGERPRINT_PARALLEL_ANALYSES_PER_GEAR["quiet"] == 0


def test_normal_cap_one() -> None:
    assert fingerprint_cap_for_gear("normal") == 1


def test_turbo_cap_three() -> None:
    assert fingerprint_cap_for_gear("turbo") == 3


def test_unknown_gear_falls_back_to_normal() -> None:
    assert fingerprint_cap_for_gear("warp-9") == 1

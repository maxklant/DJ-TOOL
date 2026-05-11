"""Sanity-check the wire-stable constants. If anything here changes the
behavior is observable on the wire (downstream events change), so a freeze
test catches accidental edits during refactors.
"""
from __future__ import annotations

from shared.validation.constants import (
    BITRATE_TOLERANCE_KBPS,
    CLIPPING_MAGNITUDE,
    CLIPPING_SAMPLE_RATIO_THRESHOLD,
    DURATION_TOLERANCE_RATIO,
    FAKE_FLAC_BRICKWALL_DB,
    FAKE_FLAC_MAX_CUTOFF_HZ,
    FLAC_SUSPICIOUS_CUTOFF_HZ,
    LIBRARY_BUDGET_GB,
    LIBRARY_BUDGET_HARD_STOP_RATIO,
    LIBRARY_BUDGET_SOFT_WARN_RATIO,
    MIN_ACCEPTED_MP3_BITRATE_KBPS,
    MP3_320_SUSPICIOUS_CUTOFF_HZ,
    QUICK_SCAN_SECONDS,
    SPECTRAL_THRESHOLD_DB,
)


def test_spectral_cutoffs_match_resolved_values() -> None:
    """Resolved 2026-05-11: FLAC < 17kHz, MP3-320 < 16kHz."""
    assert FLAC_SUSPICIOUS_CUTOFF_HZ == 17_000
    assert MP3_320_SUSPICIOUS_CUTOFF_HZ == 16_000


def test_library_budget_is_two_terabytes() -> None:
    """Resolved 2026-05-11: 2 TB with 80% soft / 95% hard."""
    assert LIBRARY_BUDGET_GB == 2_000
    assert LIBRARY_BUDGET_SOFT_WARN_RATIO == 0.80
    assert LIBRARY_BUDGET_HARD_STOP_RATIO == 0.95
    assert LIBRARY_BUDGET_SOFT_WARN_RATIO < LIBRARY_BUDGET_HARD_STOP_RATIO


def test_duration_tolerance_is_five_percent() -> None:
    assert DURATION_TOLERANCE_RATIO == 0.05


def test_quick_scan_window_is_five_seconds() -> None:
    assert QUICK_SCAN_SECONDS == 5.0


def test_spectral_threshold_is_negative_db() -> None:
    """A POSITIVE value here would mean 'above peak' which is impossible —
    threshold must be a NEGATIVE dB offset from peak."""
    assert SPECTRAL_THRESHOLD_DB < 0


def test_fake_flac_max_cutoff_exceeds_stage1_threshold() -> None:
    """Stage 2's fake-FLAC heuristic only fires below FAKE_FLAC_MAX_CUTOFF_HZ.
    That ceiling must exceed Stage 1's FLAC threshold or Stage 2 will silently
    vindicate every Stage-1-suspicious file."""
    assert FAKE_FLAC_MAX_CUTOFF_HZ > FLAC_SUSPICIOUS_CUTOFF_HZ


def test_fake_flac_brickwall_db_is_positive() -> None:
    """The brickwall threshold is a POSITIVE drop (signal_power / noise_power
    > brickwall) — a negative value would falsely flag every signal."""
    assert FAKE_FLAC_BRICKWALL_DB > 0


def test_clipping_thresholds_are_in_unit_range() -> None:
    assert 0 < CLIPPING_MAGNITUDE <= 1.0
    assert 0 < CLIPPING_SAMPLE_RATIO_THRESHOLD < 1.0


def test_min_mp3_bitrate_matches_scoring_floor() -> None:
    """Scoring pre-rejects bitrates 128/160/192/224; the next tier up is 256.
    Validation must agree."""
    assert MIN_ACCEPTED_MP3_BITRATE_KBPS == 256


def test_bitrate_tolerance_is_reasonable() -> None:
    assert 0 < BITRATE_TOLERANCE_KBPS < 64

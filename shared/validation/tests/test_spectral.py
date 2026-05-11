"""Spectral cutoff estimator tests.

Verifies the algorithm against synthesized signals with known properties.
"""
from __future__ import annotations

import numpy as np
import pytest

from shared.validation.constants import (
    FLAC_SUSPICIOUS_CUTOFF_HZ,
    MP3_320_SUSPICIOUS_CUTOFF_HZ,
)
from shared.validation.spectral import (
    estimate_spectral_cutoff_hz,
    is_suspicious_cutoff,
)
from shared.validation.tests.conftest import (
    DEFAULT_SR,
    make_bandlimited_signal,
    make_wideband_signal,
)


class TestEstimateSpectralCutoff:
    """The estimator should report a cutoff matching the synthesis cutoff
    within bin resolution (~10-20 Hz at 44.1 kHz / 1s)."""

    def test_wideband_signal_reports_near_nyquist(self) -> None:
        sig = make_wideband_signal()
        cutoff = estimate_spectral_cutoff_hz(sig, DEFAULT_SR)
        # Should be within 200 Hz of Nyquist (22050).
        assert cutoff >= DEFAULT_SR // 2 - 200

    @pytest.mark.parametrize(
        "cutoff_hz", [10_000, 12_000, 14_000, 16_000, 18_000, 20_000]
    )
    def test_bandlimited_signal_reports_synthesis_cutoff(
        self, cutoff_hz: int
    ) -> None:
        sig = make_bandlimited_signal(cutoff_hz=cutoff_hz)
        measured = estimate_spectral_cutoff_hz(sig, DEFAULT_SR)
        # Within 500 Hz of the synthesis cutoff. The hard FFT-zero brickwall
        # used by the synthesizer is a near-perfect cliff so the estimator
        # should land tight.
        assert abs(measured - cutoff_hz) < 500, (
            f"measured {measured} Hz, expected ~{cutoff_hz} Hz"
        )

    def test_silence_reports_zero(self) -> None:
        sig = np.zeros(44_100, dtype=np.float32)
        assert estimate_spectral_cutoff_hz(sig, DEFAULT_SR) == 0

    def test_empty_input_reports_zero(self) -> None:
        sig = np.array([], dtype=np.float32)
        assert estimate_spectral_cutoff_hz(sig, DEFAULT_SR) == 0

    def test_invalid_sample_rate_raises(self) -> None:
        sig = make_wideband_signal()
        with pytest.raises(ValueError):
            estimate_spectral_cutoff_hz(sig, 0)
        with pytest.raises(ValueError):
            estimate_spectral_cutoff_hz(sig, -1)

    def test_threshold_db_affects_cutoff(self) -> None:
        """A higher (less negative) threshold should report a LOWER cutoff
        because more bins fall under the bar."""
        sig = make_bandlimited_signal(cutoff_hz=15_000, brickwall_db=40.0)
        loose = estimate_spectral_cutoff_hz(sig, DEFAULT_SR, threshold_db=-30.0)
        tight = estimate_spectral_cutoff_hz(sig, DEFAULT_SR, threshold_db=-80.0)
        # -30 dB is a higher bar than -80 dB → fewer bins exceed it → cutoff
        # falls at a lower frequency.
        assert loose <= tight

    def test_deterministic_across_runs(self) -> None:
        sig = make_bandlimited_signal(cutoff_hz=16_000)
        a = estimate_spectral_cutoff_hz(sig, DEFAULT_SR)
        b = estimate_spectral_cutoff_hz(sig, DEFAULT_SR)
        assert a == b


class TestIsSuspiciousCutoff:
    """Routes Stage 1 cutoffs to the right codec-specific threshold."""

    def test_flac_below_threshold_is_suspicious(self) -> None:
        assert is_suspicious_cutoff("flac", FLAC_SUSPICIOUS_CUTOFF_HZ - 1)

    def test_flac_at_threshold_is_not_suspicious(self) -> None:
        # `<` not `<=` per DOMAIN_RULES wording.
        assert not is_suspicious_cutoff("flac", FLAC_SUSPICIOUS_CUTOFF_HZ)

    def test_flac_above_threshold_is_not_suspicious(self) -> None:
        assert not is_suspicious_cutoff("flac", 20_000)

    def test_mp3_320_below_threshold_is_suspicious(self) -> None:
        assert is_suspicious_cutoff(
            "mp3", MP3_320_SUSPICIOUS_CUTOFF_HZ - 1, bitrate_kbps=320
        )

    def test_mp3_320_at_threshold_is_not_suspicious(self) -> None:
        assert not is_suspicious_cutoff(
            "mp3", MP3_320_SUSPICIOUS_CUTOFF_HZ, bitrate_kbps=320
        )

    def test_mp3_256_is_never_suspicious(self) -> None:
        """Only the 320 tier has a spectral threshold (other tiers are
        accepted-but-down-scored or pre-rejected)."""
        assert not is_suspicious_cutoff("mp3", 12_000, bitrate_kbps=256)

    def test_mp3_without_bitrate_is_not_suspicious(self) -> None:
        """Need bitrate to know which tier — without it, no judgment."""
        assert not is_suspicious_cutoff("mp3", 12_000, bitrate_kbps=None)

    def test_unknown_codec_is_not_suspicious(self) -> None:
        assert not is_suspicious_cutoff("wav", 10_000)
        assert not is_suspicious_cutoff("aac", 10_000)
        assert not is_suspicious_cutoff("ogg", 10_000)
        assert not is_suspicious_cutoff("", 10_000)

    def test_case_insensitive_codec(self) -> None:
        assert is_suspicious_cutoff("FLAC", FLAC_SUSPICIOUS_CUTOFF_HZ - 1)
        assert is_suspicious_cutoff(
            "MP3", MP3_320_SUSPICIOUS_CUTOFF_HZ - 1, bitrate_kbps=320
        )

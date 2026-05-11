"""Fake-FLAC heuristic tests.

The detector should flip True ONLY for FLAC-declared files exhibiting a low
spectral cutoff AND a sharp brickwall transition.
"""
from __future__ import annotations

import numpy as np

from shared.validation.fakeflac import detect_fake_flac
from shared.validation.tests.conftest import (
    DEFAULT_SR,
    make_bandlimited_signal,
    make_wideband_signal,
)


class TestDetectFakeFlac:

    def test_wideband_flac_is_genuine(self) -> None:
        sig = make_wideband_signal()
        is_fake, reason = detect_fake_flac(sig, DEFAULT_SR, "flac")
        assert is_fake is False
        assert reason is None

    def test_bandlimited_flac_with_brickwall_is_fake(self) -> None:
        """16 kHz cutoff with a steep brickwall = unambiguous lossy transcode."""
        sig = make_bandlimited_signal(cutoff_hz=16_000)
        is_fake, reason = detect_fake_flac(sig, DEFAULT_SR, "flac")
        assert is_fake is True
        assert reason is not None
        assert "fake_flac" in reason

    def test_bandlimited_flac_with_soft_rolloff_is_genuine(self) -> None:
        """A genuine master can be gently lowpass'd (intentional production
        choice). A SHALLOW transition should NOT trigger fake-FLAC."""
        sig = make_bandlimited_signal(cutoff_hz=15_000, brickwall_db=6.0)
        is_fake, _ = detect_fake_flac(sig, DEFAULT_SR, "flac")
        # 6 dB drop is below the FAKE_FLAC_BRICKWALL_DB threshold (30 dB).
        assert is_fake is False

    def test_non_flac_codec_never_flags(self) -> None:
        """The fake-FLAC heuristic only applies to FLAC-declared files."""
        sig = make_bandlimited_signal(cutoff_hz=15_000)
        is_fake, _ = detect_fake_flac(sig, DEFAULT_SR, "mp3")
        assert is_fake is False
        is_fake, _ = detect_fake_flac(sig, DEFAULT_SR, "wav")
        assert is_fake is False

    def test_high_cutoff_flac_never_flags(self) -> None:
        """Cutoff at or above FAKE_FLAC_MAX_CUTOFF_HZ exits early without
        even measuring the brickwall."""
        sig = make_bandlimited_signal(cutoff_hz=20_000)
        is_fake, _ = detect_fake_flac(sig, DEFAULT_SR, "flac")
        # 20 kHz > FAKE_FLAC_MAX_CUTOFF_HZ (19 kHz) → genuine
        assert is_fake is False

    def test_silence_does_not_flag(self) -> None:
        sig = np.zeros(DEFAULT_SR, dtype=np.float32)
        is_fake, _ = detect_fake_flac(sig, DEFAULT_SR, "flac")
        assert is_fake is False

    def test_empty_input_does_not_flag(self) -> None:
        sig = np.array([], dtype=np.float32)
        is_fake, _ = detect_fake_flac(sig, DEFAULT_SR, "flac")
        assert is_fake is False

    def test_case_insensitive_codec(self) -> None:
        sig = make_bandlimited_signal(cutoff_hz=16_000)
        is_fake, _ = detect_fake_flac(sig, DEFAULT_SR, "FLAC")
        assert is_fake is True

    def test_reason_includes_cutoff_frequency(self) -> None:
        sig = make_bandlimited_signal(cutoff_hz=15_500)
        _, reason = detect_fake_flac(sig, DEFAULT_SR, "flac")
        assert reason is not None
        # The exact bin-rounded cutoff varies; just confirm the field is present.
        assert "cutoff=" in reason
        assert "Hz" in reason

    def test_deterministic_across_runs(self) -> None:
        sig = make_bandlimited_signal(cutoff_hz=16_000)
        a = detect_fake_flac(sig, DEFAULT_SR, "flac")
        b = detect_fake_flac(sig, DEFAULT_SR, "flac")
        assert a == b

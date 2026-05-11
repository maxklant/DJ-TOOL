"""Clipping detector tests."""
from __future__ import annotations

import numpy as np

from shared.validation.clipping import detect_clipping
from shared.validation.tests.conftest import (
    DEFAULT_SR,
    make_clipped_signal,
)


class TestDetectClipping:

    def test_clean_signal_not_clipped(self) -> None:
        # Clip the Gaussian tails to [-0.5, 0.5] so the organic noise contributes
        # zero clipped samples — otherwise standard-normal 3.3-sigma outliers
        # accidentally count as clipping at the 0.999 magnitude threshold.
        raw = np.random.default_rng(1).standard_normal(DEFAULT_SR).astype(np.float32) * 0.3
        sig = np.clip(raw, -0.5, 0.5)
        clipped, ratio = detect_clipping(sig)
        assert clipped is False
        assert ratio == 0.0

    def test_heavily_clipped_signal_flagged(self) -> None:
        sig = make_clipped_signal(clipped_fraction=0.05)
        clipped, ratio = detect_clipping(sig)
        assert clipped is True
        assert ratio >= 0.05 * 0.9  # tolerate seed-dependent jitter

    def test_borderline_clipping_at_default_threshold(self) -> None:
        """Default ratio threshold is 0.001 (0.1%). A signal with exactly
        0.05% clipped samples should NOT flip."""
        sig = make_clipped_signal(clipped_fraction=0.0005)
        clipped, _ = detect_clipping(sig)
        assert clipped is False

    def test_magnitude_threshold_respected(self) -> None:
        """Samples below `magnitude_threshold` should NOT count."""
        sig = np.full(1000, 0.998, dtype=np.float32)
        clipped, ratio = detect_clipping(sig, magnitude_threshold=0.999)
        assert clipped is False
        assert ratio == 0.0

    def test_custom_thresholds(self) -> None:
        sig = make_clipped_signal(clipped_fraction=0.01)
        # Tighter threshold → still flagged.
        clipped, _ = detect_clipping(sig, ratio_threshold=0.005)
        assert clipped is True
        # Much looser threshold → not flagged.
        clipped, _ = detect_clipping(sig, ratio_threshold=0.1)
        assert clipped is False

    def test_empty_input_not_clipped(self) -> None:
        sig = np.array([], dtype=np.float32)
        clipped, ratio = detect_clipping(sig)
        assert clipped is False
        assert ratio == 0.0

    def test_negative_full_scale_counts(self) -> None:
        """Samples at -1.0 are just as clipped as those at +1.0."""
        sig = np.full(1000, -1.0, dtype=np.float32)
        clipped, ratio = detect_clipping(sig)
        assert clipped is True
        assert ratio == 1.0

    def test_deterministic(self) -> None:
        sig = make_clipped_signal(clipped_fraction=0.02, seed=42)
        a = detect_clipping(sig)
        b = detect_clipping(sig)
        assert a == b

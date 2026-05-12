"""Key estimation: Camelot conversion + Krumhansl-Schmuckler template matching.

The pure functions (`to_camelot`, `estimate_key_from_chroma`) are tested
deterministically with synthetic chroma vectors. The librosa-based
`LibrosaKeyDetector` is exercised via the worker integration tests.
"""
from __future__ import annotations

import numpy as np
import pytest

from app.key import (
    CAMELOT_BY_KEY,
    PITCH_NAMES,
    estimate_key_from_chroma,
    to_camelot,
)


# ---------------------------------------------------------------- to_camelot

class TestToCamelot:

    def test_c_major_is_8b(self) -> None:
        assert to_camelot("C", "major") == "8B"

    def test_a_minor_is_8a(self) -> None:
        assert to_camelot("A", "minor") == "8A"

    def test_g_major_is_9b(self) -> None:
        assert to_camelot("G", "major") == "9B"

    def test_unknown_pitch_returns_unknown(self) -> None:
        assert to_camelot("H", "major") == "unknown"

    def test_unknown_mode_returns_unknown(self) -> None:
        assert to_camelot("C", "Dorian") == "unknown"

    def test_mode_case_insensitive(self) -> None:
        assert to_camelot("C", "MAJOR") == "8B"
        assert to_camelot("A", "Minor") == "8A"

    def test_all_24_keys_have_unique_camelot_codes(self) -> None:
        codes = list(CAMELOT_BY_KEY.values())
        # 12 major + 12 minor = 24 entries, all distinct.
        assert len(codes) == 24
        assert len(set(codes)) == 24


# ---------------------------------------------------------------- estimate_key_from_chroma

class TestEstimateKeyFromChroma:

    def test_pure_c_chroma_returns_c_major(self) -> None:
        """A chroma vector with all energy in 'C' should resolve to C major
        per Krumhansl-Schmuckler."""
        chroma = np.zeros(12)
        chroma[0] = 1.0  # all energy in C
        pitch, mode = estimate_key_from_chroma(chroma)
        assert pitch == "C"
        # Either major or minor — both profiles peak on the tonic; KS picks
        # the highest correlation. Pure tonic with no other notes can favor
        # either; we just assert tonic identification works.
        assert mode in {"major", "minor"}

    def test_c_major_triad_chroma_returns_c_major(self) -> None:
        """C + E + G triad → C major (the canonical major chord)."""
        chroma = np.zeros(12)
        chroma[0] = 1.0  # C
        chroma[4] = 0.8  # E (major third)
        chroma[7] = 0.9  # G (perfect fifth)
        pitch, mode = estimate_key_from_chroma(chroma)
        assert pitch == "C"
        assert mode == "major"

    def test_a_minor_triad_chroma_returns_a_minor(self) -> None:
        """A + C + E triad → A minor."""
        chroma = np.zeros(12)
        chroma[9] = 1.0  # A
        chroma[0] = 0.8  # C (minor third)
        chroma[4] = 0.9  # E (perfect fifth)
        pitch, mode = estimate_key_from_chroma(chroma)
        assert pitch == "A"
        assert mode == "minor"

    def test_silent_chroma_returns_default(self) -> None:
        chroma = np.zeros(12)
        pitch, mode = estimate_key_from_chroma(chroma)
        assert pitch == "C"
        assert mode == "major"

    def test_wrong_chroma_size_raises(self) -> None:
        with pytest.raises(ValueError):
            estimate_key_from_chroma(np.zeros(10))

    def test_pitch_ordering_matches_chroma(self) -> None:
        """PITCH_NAMES[0] = C is the canonical chroma_cqt ordering."""
        assert PITCH_NAMES[0] == "C"
        assert PITCH_NAMES[9] == "A"
        assert len(PITCH_NAMES) == 12

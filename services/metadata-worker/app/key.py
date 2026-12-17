"""Musical-key detection and Camelot-wheel conversion for the metadata-worker.

The algorithm (Krumhansl-Schmuckler on a librosa chroma vector) and the
Camelot table were promoted to `shared/audio_io/key.py` in Chain 13 so the
library-analyzer can reuse them. This module keeps the metadata-worker's
public names and its analysis sample rate default.
"""
from __future__ import annotations

from shared.audio_io.key import (
    CAMELOT_BY_KEY,
    PITCH_NAMES,
    KeyDetector,
    estimate_key_from_chroma,
    to_camelot,
)
from shared.audio_io.key import LibrosaKeyDetector as _SharedLibrosaKeyDetector

from app.config import ANALYSIS_SAMPLE_RATE


class LibrosaKeyDetector(_SharedLibrosaKeyDetector):
    """Whole-file analysis at the metadata-worker's sample rate (unchanged
    behaviour from Chain 9)."""

    def __init__(self, sample_rate: int = ANALYSIS_SAMPLE_RATE) -> None:
        super().__init__(sample_rate=sample_rate)


__all__ = [
    "CAMELOT_BY_KEY",
    "KeyDetector",
    "LibrosaKeyDetector",
    "PITCH_NAMES",
    "estimate_key_from_chroma",
    "to_camelot",
]

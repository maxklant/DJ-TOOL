"""BPM detection via librosa, with a Protocol for test injection.

`LibrosaBpmDetector` is the production path: loads the file via librosa
(which uses audioread + ffmpeg for MP3/AAC and libsndfile for FLAC/WAV),
runs onset-based beat tracking, returns the median tempo. Tests inject a
`StubBpmDetector` from conftest.py.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Protocol

from app.config import ANALYSIS_SAMPLE_RATE

logger = logging.getLogger("metadata-worker.bpm")


class BpmDetector(Protocol):
    """Adapter contract for BPM detection. Returns the detected BPM as a
    float, rounded to one decimal place by convention. Negative or zero on
    failure (e.g., silence) — the worker treats <= 0 as "unknown" and routes
    accordingly."""

    def detect(self, path: Path) -> float: ...


class LibrosaBpmDetector:
    """Production BPM detector. Uses `librosa.feature.tempo` (autocorrelation
    on the onset-strength envelope) which is more robust on EDM than the
    dynamic-programming beat tracker — particularly when the signal has long
    silent intervals or unusual onset shapes (e.g. synthesized clicks).

    Returns the static (median) tempo — adequate for EDM where tempo is
    mostly constant. Tempo-changing tracks would need a per-frame estimate
    via `librosa.feature.tempogram`, deferred to V2.
    """

    def __init__(self, sample_rate: int = ANALYSIS_SAMPLE_RATE) -> None:
        self._sample_rate = sample_rate

    def detect(self, path: Path) -> float:
        # Lazy import — librosa pulls in scipy/numba/audioread; tests that
        # don't use this class don't pay the import cost.
        import librosa  # type: ignore[import-not-found]

        try:
            y, _ = librosa.load(str(path), sr=self._sample_rate, mono=True)
        except Exception as exc:
            logger.warning(
                "bpm_load_failed",
                extra={"path": str(path), "error": str(exc)},
            )
            return 0.0

        if y is None or len(y) == 0:
            return 0.0

        try:
            tempo = librosa.feature.tempo(y=y, sr=self._sample_rate)
        except Exception as exc:
            logger.warning(
                "bpm_track_failed",
                extra={"path": str(path), "error": str(exc)},
            )
            return 0.0

        # `librosa.feature.tempo` always returns a 1-element ndarray.
        try:
            bpm = float(tempo[0]) if len(tempo) else 0.0
        except (TypeError, IndexError):
            bpm = float(tempo)

        return round(bpm, 1)


__all__ = [
    "BpmDetector",
    "LibrosaBpmDetector",
]

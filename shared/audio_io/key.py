"""Musical-key estimation shared by the metadata-worker and the
library-analyzer (Chain 13).

Promoted from `services/metadata-worker/app/key.py`: same Krumhansl-Schmuckler
template matching on a librosa chroma vector, same Camelot table. The
detector can optionally analyse only an excerpt (`offset_fraction`,
`max_seconds`) so long tracks on a slow CPU stay cheap.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional, Protocol, Tuple

import numpy as np

logger = logging.getLogger("shared.audio_io.key")

DEFAULT_SAMPLE_RATE = 22_050


# Krumhansl-Schmuckler tonal hierarchy profiles. Original values from
# Krumhansl & Kessler (1982); these are the canonical reference key
# profiles used by every academic key-estimation paper since.
_MAJOR_PROFILE = np.array(
    [6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88],
    dtype=np.float64,
)
_MINOR_PROFILE = np.array(
    [6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17],
    dtype=np.float64,
)

# Chroma pitch ordering: C, C#, D, D#, E, F, F#, G, G#, A, A#, B.
PITCH_NAMES: Tuple[str, ...] = (
    "C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B",
)


# Camelot wheel: each (pitch, mode) → "<N><letter>", where letter is "B" for
# major and "A" for minor. Adjacent numbers and same letter are harmonically
# compatible. Source: standard Mixed-In-Key / Camelot wheel.
CAMELOT_BY_KEY: dict[Tuple[str, str], str] = {
    # Major (B side)
    ("C",  "major"): "8B",
    ("G",  "major"): "9B",
    ("D",  "major"): "10B",
    ("A",  "major"): "11B",
    ("E",  "major"): "12B",
    ("B",  "major"): "1B",
    ("F#", "major"): "2B",
    ("C#", "major"): "3B",
    ("G#", "major"): "4B",   # G# major == Ab major
    ("D#", "major"): "5B",   # D# major == Eb major
    ("A#", "major"): "6B",   # A# major == Bb major
    ("F",  "major"): "7B",
    # Minor (A side)
    ("A",  "minor"): "8A",
    ("E",  "minor"): "9A",
    ("B",  "minor"): "10A",
    ("F#", "minor"): "11A",
    ("C#", "minor"): "12A",
    ("G#", "minor"): "1A",
    ("D#", "minor"): "2A",   # D# minor == Eb minor
    ("A#", "minor"): "3A",   # A# minor == Bb minor
    ("F",  "minor"): "4A",
    ("C",  "minor"): "5A",
    ("G",  "minor"): "6A",
    ("D",  "minor"): "7A",
}


def to_camelot(pitch: str, mode: str) -> str:
    """Convert `("<pitch>", "<mode>")` to Camelot-wheel notation.

    Returns `"unknown"` if the pair isn't in the wheel (defensive — every
    valid 24-key tuple is covered above; this guard only triggers on bugs).
    """
    return CAMELOT_BY_KEY.get((pitch, mode.lower()), "unknown")


def estimate_key_from_chroma(chroma: np.ndarray) -> Tuple[str, str]:
    """Pure: take a 12-element chroma vector (sums of chroma energy per pitch
    class) and return the best-fit `(pitch, mode)` via correlation with the
    Krumhansl-Schmuckler profiles.

    Implementation: for each of the 24 candidate keys, rotate the canonical
    profile to align with the candidate's tonic, then compute the Pearson
    correlation against the input chroma. Highest score wins.
    """
    if chroma.size != 12:
        raise ValueError(f"chroma must be 12-element, got {chroma.size}")
    if not np.any(chroma):
        return ("C", "major")  # silent input — arbitrary default

    chroma_normed = chroma - chroma.mean()
    best_score = -np.inf
    best_key: Tuple[str, str] = ("C", "major")

    for tonic_idx, pitch in enumerate(PITCH_NAMES):
        for profile, mode in ((_MAJOR_PROFILE, "major"), (_MINOR_PROFILE, "minor")):
            rotated = np.roll(profile, tonic_idx)
            rotated_normed = rotated - rotated.mean()
            denom = np.linalg.norm(chroma_normed) * np.linalg.norm(rotated_normed)
            if denom == 0:
                continue
            score = float(np.dot(chroma_normed, rotated_normed) / denom)
            if score > best_score:
                best_score = score
                best_key = (pitch, mode)

    return best_key


class KeyDetector(Protocol):
    """Adapter contract. Returns `(pitch, mode)` or None on failure."""

    def detect(self, path: Path) -> Optional[Tuple[str, str]]: ...


class LibrosaKeyDetector:
    """chroma_cqt + Krumhansl-Schmuckler. With `max_seconds` set, only that
    much audio is read, starting at `offset_fraction` of the track."""

    def __init__(
        self,
        sample_rate: int = DEFAULT_SAMPLE_RATE,
        *,
        offset_fraction: Optional[float] = None,
        max_seconds: Optional[float] = None,
    ) -> None:
        self._sample_rate = sample_rate
        self._offset_fraction = offset_fraction
        self._max_seconds = max_seconds

    def _offset(self, path: Path) -> float:
        if not self._offset_fraction:
            return 0.0
        try:
            from mutagen import File as MutagenFile  # type: ignore[import-not-found]

            info = MutagenFile(path)
            length = float(getattr(getattr(info, "info", None), "length", 0) or 0)
        except Exception:
            return 0.0
        if self._max_seconds and length <= self._max_seconds:
            return 0.0
        return max(0.0, length * self._offset_fraction)

    def detect(self, path: Path) -> Optional[Tuple[str, str]]:
        import librosa  # type: ignore[import-not-found]

        try:
            y, _ = librosa.load(
                str(path),
                sr=self._sample_rate,
                mono=True,
                offset=self._offset(path),
                duration=self._max_seconds,
            )
        except Exception as exc:
            logger.warning("key_load_failed", extra={"path": str(path), "error": str(exc)})
            return None

        if y is None or len(y) == 0:
            return None

        try:
            chroma_matrix = librosa.feature.chroma_cqt(y=y, sr=self._sample_rate)
        except Exception as exc:
            logger.warning("key_chroma_failed", extra={"path": str(path), "error": str(exc)})
            return None

        # Sum the chroma time-series into one 12-element vector, the
        # canonical Krumhansl-Schmuckler input.
        return estimate_key_from_chroma(chroma_matrix.sum(axis=1))


__all__ = [
    "CAMELOT_BY_KEY",
    "DEFAULT_SAMPLE_RATE",
    "KeyDetector",
    "LibrosaKeyDetector",
    "PITCH_NAMES",
    "estimate_key_from_chroma",
    "to_camelot",
]

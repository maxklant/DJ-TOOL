"""Frozen-slot dataclasses + I/O Protocols for the validation library.

`Stage1Result` and `Stage2Result` mirror the on-the-wire `validation.completed`
payload — converting one into the other is a field-by-field copy at the worker
boundary. Keeping them as plain dataclasses (not pydantic) lets the pure
library stay free of pydantic at the algorithmic layer.

`AudioReader` and `Fingerprinter` are Protocols so worker tests can inject
stubs without touching mutagen / soundfile / fpcalc. The production wiring
lives in `services/validation-worker/app/audio_io.py` (Chain 8) which
implements both.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Protocol

import numpy as np


@dataclass(slots=True, frozen=True)
class AudioMetadata:
    """File-level metadata extracted via mutagen (or any equivalent reader).

    `codec` is lowercase and matches what `infer_codec` returns in the
    search-worker — i.e. `"flac"`, `"mp3"`, `"wav"`, `"aac"`, `"ogg"`.
    `bitrate_kbps` may be None for lossless codecs (FLAC has no constant
    bitrate concept) or when the reader can't determine it.
    """

    codec: str
    bitrate_kbps: Optional[int]
    duration_ms: int
    sample_rate: int
    channels: int


@dataclass(slots=True, frozen=True)
class Stage1Result:
    """Hot-lane Stage 1 verdict.

    Mirrors `validation.completed` (stage=1) payload fields one-to-one:
      - `valid`: passes the codec/bitrate/duration/metadata sanity checks
      - `suspicious`: spectral cutoff below the codec's threshold; fans out
        to Stage 2 for deeper analysis (Stage 2 may still mark the file valid)
      - `fake_flac`: ALWAYS False at Stage 1; Stage 2 owns the verdict
      - `spectral_cutoff_hz`: integer Hz; the highest frequency with
        meaningful energy on the quick-scan slice
      - `bitrate`: file's actual reported bitrate in kbps (None for FLAC)
      - `validation_score`: 0-100; 100 if all checks pass; subtractive for
        each failed check (durability, codec match, bitrate floor) — drives
        the validations row + future uploader-reputation adjustments
      - `reason`: human-readable description of failure / suspicion, or None
    """

    valid: bool
    suspicious: bool
    fake_flac: bool
    spectral_cutoff_hz: int
    bitrate: Optional[int]
    validation_score: int
    reason: Optional[str]


@dataclass(slots=True, frozen=True)
class Stage2Result:
    """Cold-lane Stage 2 verdict.

    Stage 2 supersedes Stage 1's `suspicious` flag with a final decision.
    Same field shape as Stage 1 plus `clipped` and `chromaprint_hash`
    (Chromaprint generation runs here per WORKER_CONTRACTS.md).
    """

    valid: bool
    fake_flac: bool
    clipped: bool
    spectral_cutoff_hz: int
    bitrate: Optional[int]
    validation_score: int
    reason: Optional[str]
    chromaprint_hash: Optional[str]


class AudioReader(Protocol):
    """Adapter contract for reading audio files.

    Production implementations use mutagen (metadata) + soundfile (samples).
    Worker tests inject a stub that returns canned values without touching
    the filesystem. The shared/validation/ library never imports mutagen or
    soundfile directly — they're production-only dependencies wired up at
    the worker layer.
    """

    def read_metadata(self, path: Path) -> AudioMetadata: ...

    def load_samples(
        self, path: Path, *, max_seconds: Optional[float] = None
    ) -> tuple[np.ndarray, int]:
        """Return (mono samples in [-1, 1] float32, sample_rate)."""


class Fingerprinter(Protocol):
    """Adapter contract for Chromaprint hash generation.

    Production implementation shells out to `fpcalc` (the Chromaprint binary).
    Tests stub it. The Protocol takes a file path rather than samples because
    fpcalc is itself a separate decoder — handing it the path avoids a
    duplicate decode pass and matches the binary's interface.
    """

    def fingerprint(self, path: Path) -> str: ...


__all__ = [
    "AudioMetadata",
    "AudioReader",
    "Fingerprinter",
    "Stage1Result",
    "Stage2Result",
]

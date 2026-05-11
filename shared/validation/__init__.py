"""Deterministic audio-validation library for the EDM pipeline.

Public API consumed by `services/validation-worker/` (Chain 8):

    run_stage1(file_path, expected_duration_ms, *, audio_reader) -> Stage1Result
        Hot-lane cheap checks: codec/bitrate/duration sanity + spectral
        quick-scan on a 5-second slice. Decides whether Stage 2 needs to run
        (`suspicious=True`).

    run_stage2(file_path, *, audio_reader, fingerprinter) -> Stage2Result
        Cold-lane deep analysis: full-spectrogram cutoff, clipping detection,
        fake-FLAC heuristic, Chromaprint generation.

    estimate_spectral_cutoff_hz(samples, sample_rate, *, threshold_db) -> int
        Pure: power-spectrum cutoff using the spek/audiochecker convention
        (highest frequency above peak_energy * 10^(threshold_db/10)).

    detect_fake_flac(samples, sample_rate, declared_codec) -> tuple[bool, reason]
        Pure: brickwall + low-cutoff heuristic. Only meaningful for files
        declared as FLAC; non-FLAC inputs return (False, None).

    detect_clipping(samples, *, magnitude_threshold, ratio_threshold) -> tuple[bool, ratio]
        Pure: counts samples at or above magnitude_threshold; flags if the
        ratio exceeds ratio_threshold.

Constants (cutoffs, library budget, tolerances) live in `shared.validation.constants`.
Values were resolved 2026-05-11 in `open-questions.md`. Rules trace to
`DOMAIN_RULES.md` (Quality priority, Spectral validation, Validation stages).
This module is the literal mapping — if the spec changes, this changes.
"""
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
from shared.validation.clipping import detect_clipping
from shared.validation.fakeflac import detect_fake_flac
from shared.validation.models import (
    AudioMetadata,
    AudioReader,
    Fingerprinter,
    Stage1Result,
    Stage2Result,
)
from shared.validation.spectral import (
    estimate_spectral_cutoff_hz,
    is_suspicious_cutoff,
)
from shared.validation.stage1 import run_stage1
from shared.validation.stage2 import run_stage2

__all__ = [
    "BITRATE_TOLERANCE_KBPS",
    "CLIPPING_MAGNITUDE",
    "CLIPPING_SAMPLE_RATIO_THRESHOLD",
    "DURATION_TOLERANCE_RATIO",
    "FAKE_FLAC_BRICKWALL_DB",
    "FAKE_FLAC_MAX_CUTOFF_HZ",
    "FLAC_SUSPICIOUS_CUTOFF_HZ",
    "LIBRARY_BUDGET_GB",
    "LIBRARY_BUDGET_HARD_STOP_RATIO",
    "LIBRARY_BUDGET_SOFT_WARN_RATIO",
    "MIN_ACCEPTED_MP3_BITRATE_KBPS",
    "MP3_320_SUSPICIOUS_CUTOFF_HZ",
    "QUICK_SCAN_SECONDS",
    "SPECTRAL_THRESHOLD_DB",
    "AudioMetadata",
    "AudioReader",
    "Fingerprinter",
    "Stage1Result",
    "Stage2Result",
    "detect_clipping",
    "detect_fake_flac",
    "estimate_spectral_cutoff_hz",
    "is_suspicious_cutoff",
    "run_stage1",
    "run_stage2",
]

"""Stage 2 orchestrator — cold-lane deep analysis.

Per WORKER_CONTRACTS.md > validation-worker (Stage 2):

  - Full spectrogram analysis (cutoff re-measured on the whole file, not a
    5-second slice)
  - Clipping detection
  - Transcode detection (fake-FLAC heuristics)
  - Chromaprint fingerprint generation

Stage 2 supersedes Stage 1's `suspicious` flag with a final `valid` outcome.
A file flagged suspicious in Stage 1 that Stage 2 vindicates (i.e., the
brickwall check fails) gets `valid=True` and continues downstream. A file
Stage 2 confirms as fake-FLAC OR clipped above threshold gets `valid=False`
and surfaces via `review.requested` with `reason="stage_2_inconclusive"` if
appropriate (worker-level decision, not here).

`Fingerprinter` is injected so tests can stub it without requiring fpcalc on
the test machine.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

import numpy as np

from shared.validation.clipping import detect_clipping
from shared.validation.constants import SPECTRAL_THRESHOLD_DB
from shared.validation.fakeflac import detect_fake_flac
from shared.validation.models import AudioReader, Fingerprinter, Stage2Result
from shared.validation.spectral import estimate_spectral_cutoff_hz


_SCORE_START = 100
_PENALTY_FAKE_FLAC = 100  # one strike → invalid
_PENALTY_CLIPPED = 30


def run_stage2(
    *,
    file_path: Path,
    audio_reader: AudioReader,
    fingerprinter: Optional[Fingerprinter] = None,
    spectral_threshold_db: float = SPECTRAL_THRESHOLD_DB,
) -> Stage2Result:
    """Run Stage 2 validation on a Stage-1-suspicious file.

    Loads the FULL signal (no `max_seconds` cap) so spectral and clipping
    measurements are over the entire track. Chromaprint generation is
    delegated to the injected fingerprinter; when None, the result's
    `chromaprint_hash` is None (fingerprint-worker Chain 9 will pick it up).
    """
    metadata = audio_reader.read_metadata(file_path)
    samples, sample_rate = audio_reader.load_samples(file_path, max_seconds=None)
    samples = _to_mono(samples)

    reasons: list[str] = []
    score = _SCORE_START
    valid = True

    cutoff_hz = estimate_spectral_cutoff_hz(
        samples, sample_rate, threshold_db=spectral_threshold_db
    )

    fake_flac, fake_reason = detect_fake_flac(
        samples, sample_rate, metadata.codec
    )
    if fake_flac:
        reasons.append(fake_reason or "fake_flac")
        score -= _PENALTY_FAKE_FLAC
        valid = False

    clipped, clip_ratio = detect_clipping(samples)
    if clipped:
        reasons.append(f"clipped: {clip_ratio:.4f} of samples at full scale")
        score -= _PENALTY_CLIPPED
        # Clipping alone doesn't fail the file — it's a quality red flag
        # but the track is still usable. We surface it; the dashboard /
        # uploader-reputation logic decides what to do.

    chromaprint_hash: Optional[str] = None
    if fingerprinter is not None:
        try:
            chromaprint_hash = fingerprinter.fingerprint(file_path)
        except Exception as exc:
            reasons.append(f"fingerprint_failed: {exc}")
            # Don't invalidate the file just because fpcalc choked.
            # fingerprint-worker (Chain 9) may retry; for V1 the field is
            # nullable in the result.

    return Stage2Result(
        valid=valid,
        fake_flac=fake_flac,
        clipped=clipped,
        spectral_cutoff_hz=cutoff_hz,
        bitrate=metadata.bitrate_kbps,
        validation_score=max(0, score),
        reason=_join_reasons(reasons),
        chromaprint_hash=chromaprint_hash,
    )


def _to_mono(samples: np.ndarray) -> np.ndarray:
    if samples.ndim == 1:
        return samples
    if samples.ndim == 2:
        return samples.mean(axis=1)
    raise ValueError(f"unexpected samples shape: {samples.shape}")


def _join_reasons(reasons: list[str]) -> str | None:
    if not reasons:
        return None
    return "; ".join(reasons)


__all__ = ["run_stage2"]

"""Stage 1 orchestrator — hot-lane cheap checks.

Per WORKER_CONTRACTS.md > validation-worker (Stage 1):

  - Bitrate check (matches expected tier for codec)
  - Codec validation (file is what it claims to be)
  - Duration sanity (within ±5% of Spotify's `duration_ms`)
  - Metadata sanity (artist, title parse — deferred to the worker, not this
    library, since the parse is filename-based and orthogonal to audio)
  - Spectral quick-scan (FFT on a 5-second slice)

The function is pure-ish: it takes an `AudioReader` adapter (injected by the
worker) so unit tests can stub out the file I/O without touching mutagen or
soundfile. The library itself doesn't import them.

Return value: `Stage1Result` whose fields map 1:1 onto the
`validation.completed` event payload (stage=1).
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

from shared.validation.constants import (
    BITRATE_TOLERANCE_KBPS,
    DURATION_LONGER_MAX_RATIO,
    DURATION_TOLERANCE_RATIO,
    MIN_ACCEPTED_MP3_BITRATE_KBPS,
    QUICK_SCAN_SECONDS,
    SPECTRAL_THRESHOLD_DB,
)
from shared.validation.models import AudioReader, Stage1Result
from shared.validation.spectral import (
    estimate_spectral_cutoff_hz,
    is_suspicious_cutoff,
)


# Validation score model. Stage 1 starts every file at 100 and subtracts
# per failed check. The integer ends up in `validations.validation_score`
# and drives the uploader-reputation update (a recurring-low-score uploader
# loses trust).
_SCORE_START = 100
_PENALTY_CODEC_MISMATCH = 50
_PENALTY_BITRATE_FLOOR = 40
_PENALTY_DURATION_MISMATCH = 40
_PENALTY_METADATA = 20

# Codec → expected file extensions. mutagen returns the codec from the
# *contents*, not the extension; if the extension disagrees, the file lies
# about itself (a mislabeled rename, NOT a fake-FLAC — fake-FLAC is detected
# at Stage 2 by signal analysis).
_CODEC_EXTENSIONS = {
    "flac": {".flac"},
    "mp3":  {".mp3"},
    "wav":  {".wav"},
    "aac":  {".m4a", ".aac"},
    "ogg":  {".ogg", ".opus"},
}


def run_stage1(
    *,
    file_path: Path,
    expected_duration_ms: int,
    audio_reader: AudioReader,
    quick_scan_seconds: float = QUICK_SCAN_SECONDS,
    duration_tolerance_ratio: float = DURATION_TOLERANCE_RATIO,
    duration_longer_max_ratio: float = DURATION_LONGER_MAX_RATIO,
    spectral_threshold_db: float = SPECTRAL_THRESHOLD_DB,
    min_mp3_bitrate_kbps: int = MIN_ACCEPTED_MP3_BITRATE_KBPS,
) -> Stage1Result:
    """Run Stage 1 validation on a downloaded file.

    Failures are non-fatal — every check is recorded, the validation_score
    accumulates penalties, and a `valid=False` verdict bubbles up only if
    one or more HARD checks fail (codec mismatch, bitrate floor, duration
    way off). Spectral cutoff alone never invalidates a Stage 1 result;
    that's exactly when we route to Stage 2.
    """
    metadata = audio_reader.read_metadata(file_path)
    reasons: list[str] = []
    score = _SCORE_START
    valid = True

    # --- codec consistency check ---------------------------------------------
    expected_exts = _CODEC_EXTENSIONS.get(metadata.codec.lower())
    if expected_exts and file_path.suffix.lower() not in expected_exts:
        reasons.append(
            f"codec_mismatch: file says {metadata.codec} "
            f"but extension is {file_path.suffix}"
        )
        score -= _PENALTY_CODEC_MISMATCH
        valid = False

    # --- bitrate floor (MP3 only — FLAC has no bitrate concept) --------------
    if metadata.codec.lower() == "mp3":
        if metadata.bitrate_kbps is None:
            reasons.append("bitrate_unreported")
            score -= _PENALTY_BITRATE_FLOOR
            valid = False
        elif metadata.bitrate_kbps + BITRATE_TOLERANCE_KBPS < min_mp3_bitrate_kbps:
            reasons.append(
                f"bitrate_below_floor: {metadata.bitrate_kbps} < "
                f"{min_mp3_bitrate_kbps}"
            )
            score -= _PENALTY_BITRATE_FLOOR
            valid = False

    # --- duration sanity (asymmetric against Spotify-reported duration) -----
    #
    # Spotify reports the radio/album duration; EDM Extended Mixes (V1
    # target) are routinely 2-3× longer. A shorter file is almost always
    # a wrong/clipped upload — so we keep ±5% on the "shorter" side and
    # allow up to N× on the "longer" side.
    if expected_duration_ms > 0:
        short_tolerance_ms = int(expected_duration_ms * duration_tolerance_ratio)
        long_ceiling_ms = int(expected_duration_ms * duration_longer_max_ratio)
        actual_ms = metadata.duration_ms
        too_short = actual_ms < expected_duration_ms - short_tolerance_ms
        too_long = actual_ms > long_ceiling_ms
        if too_short or too_long:
            reasons.append(
                f"duration_mismatch: {actual_ms}ms vs expected "
                f"{expected_duration_ms}ms "
                f"(allowed [{expected_duration_ms - short_tolerance_ms}, "
                f"{long_ceiling_ms}])"
            )
            score -= _PENALTY_DURATION_MISMATCH
            valid = False

    # --- spectral quick-scan -------------------------------------------------
    samples, sample_rate = audio_reader.load_samples(
        file_path, max_seconds=quick_scan_seconds
    )
    samples = _to_mono(samples)
    cutoff_hz = estimate_spectral_cutoff_hz(
        samples, sample_rate, threshold_db=spectral_threshold_db
    )
    suspicious = is_suspicious_cutoff(
        metadata.codec, cutoff_hz, bitrate_kbps=metadata.bitrate_kbps
    )
    if suspicious:
        reasons.append(
            f"suspicious_cutoff: {cutoff_hz}Hz for {metadata.codec} "
            f"@ {metadata.bitrate_kbps or 'lossless'}kbps"
        )

    return Stage1Result(
        valid=valid,
        suspicious=suspicious,
        fake_flac=False,  # Stage 2 owns this verdict
        spectral_cutoff_hz=cutoff_hz,
        bitrate=metadata.bitrate_kbps,
        validation_score=max(0, score),
        reason=_join_reasons(reasons),
    )


def _to_mono(samples: np.ndarray) -> np.ndarray:
    """Collapse a 2-D stereo array to mono. 1-D inputs pass through."""
    if samples.ndim == 1:
        return samples
    if samples.ndim == 2:
        # soundfile returns (frames, channels). Average across channels.
        return samples.mean(axis=1)
    raise ValueError(f"unexpected samples shape: {samples.shape}")


def _join_reasons(reasons: list[str]) -> str | None:
    if not reasons:
        return None
    return "; ".join(reasons)


__all__ = ["run_stage1"]

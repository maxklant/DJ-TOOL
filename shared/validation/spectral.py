"""Spectral cutoff estimation.

The "spectral cutoff" of an audio signal is the highest frequency at which
energy is meaningfully present. For a clean lossless master sampled at 44.1
or 48 kHz, the cutoff approaches Nyquist (~22 kHz). For a track transcoded
from MP3 320 the cutoff sits near 20-21 kHz; for MP3 192 around 17.5 kHz;
for YouTube rips often below 16 kHz. That's the signal we exploit.

Algorithm (spek / audiochecker convention):
  1. FFT the signal → magnitude spectrum.
  2. Convert to power (magnitude squared).
  3. Find the peak power in the spectrum.
  4. Walk from Nyquist DOWN to DC; return the first bin whose power exceeds
     `peak_power * 10^(threshold_db / 10)` (i.e. is within `threshold_db`
     of the peak).

`threshold_db` is negative; the default (-60 dB) is the audiochecker default.

Pure function — same input → same output. No filesystem, no globals.
"""
from __future__ import annotations

import logging

import numpy as np

from shared.validation.constants import (
    FLAC_SUSPICIOUS_CUTOFF_HZ,
    MP3_320_SUSPICIOUS_CUTOFF_HZ,
    SPECTRAL_THRESHOLD_DB,
)

logger = logging.getLogger("shared.validation.spectral")


def estimate_spectral_cutoff_hz(
    samples: np.ndarray,
    sample_rate: int,
    *,
    threshold_db: float = SPECTRAL_THRESHOLD_DB,
) -> int:
    """Estimate the spectral cutoff frequency of `samples` in Hz.

    Returns 0 for empty / silent input. Returns Nyquist if no bin falls below
    the threshold (a flat noise floor or a very long DFT — won't happen for
    real audio).

    `samples` is expected to be mono, float in [-1, 1]. Stereo callers must
    downmix first. The algorithm is robust to length — a 5-second slice at
    44.1 kHz gives ~10 Hz bin resolution which is plenty for kilohertz-scale
    cutoff measurement.
    """
    if samples.size == 0:
        return 0
    if sample_rate <= 0:
        raise ValueError(f"sample_rate must be positive, got {sample_rate}")

    # Real FFT on mono input. rfft is ~2x faster than fft for real signals
    # and gives non-negative frequencies only.
    spectrum = np.fft.rfft(np.ascontiguousarray(samples, dtype=np.float64))
    power = np.abs(spectrum) ** 2

    peak = float(power.max())
    if peak <= 0.0:
        # Pure silence. No meaningful cutoff.
        return 0

    threshold = peak * (10.0 ** (threshold_db / 10.0))

    # Walk from highest frequency down. argmax on reversed boolean array picks
    # the FIRST index (from the high-frequency end) where power > threshold;
    # we convert that back into the forward-index space.
    above = power > threshold
    if not above.any():
        return 0

    # np.argmax returns the first True in the reversed array. The original
    # index is len-1-i.
    last_idx = power.size - 1 - int(np.argmax(above[::-1]))
    # Bin spacing for rfft on a length-N signal: sample_rate / N. Note that
    # rfft returns N//2 + 1 bins; the last bin sits at exactly Nyquist.
    bin_hz = sample_rate / (2.0 * (power.size - 1)) if power.size > 1 else 0.0
    cutoff_hz = int(round(last_idx * bin_hz))
    # Clamp to [0, Nyquist] for safety; rfft can give a last bin slightly
    # above Nyquist due to rounding in some numpy versions.
    nyquist = sample_rate // 2
    if cutoff_hz > nyquist:
        cutoff_hz = nyquist
    return cutoff_hz


def is_suspicious_cutoff(codec: str, cutoff_hz: int, *, bitrate_kbps: int | None = None) -> bool:
    """Decide whether a spectral cutoff is suspicious enough to fan out to Stage 2.

    Per DOMAIN_RULES.md:
      - FLAC files with cutoff < 17 kHz are suspicious (likely fake-FLAC
        transcoded from a lossy source).
      - MP3 320 with cutoff < 16 kHz is suspicious (the bitrate tier says
        wideband but the signal is clearly bandlimited — likely a YouTube
        rip or an even-lower-bitrate file re-encoded to 320).

    Lower-bitrate MP3 tiers (256) are NOT checked for suspicion — their
    cutoff is expected to be lower. They're either accepted as-is by scoring
    or pre-rejected upstream.

    Non-MP3 / non-FLAC codecs (WAV, AAC, OGG, etc.) return False — V1
    doesn't have spectral thresholds for them. Higher-level worker logic
    may still reject them at the bitrate/codec stage.
    """
    codec_lc = (codec or "").lower()
    if codec_lc == "flac":
        return cutoff_hz < FLAC_SUSPICIOUS_CUTOFF_HZ
    if codec_lc == "mp3" and bitrate_kbps is not None and bitrate_kbps >= 320:
        return cutoff_hz < MP3_320_SUSPICIOUS_CUTOFF_HZ
    return False


__all__ = [
    "estimate_spectral_cutoff_hz",
    "is_suspicious_cutoff",
]

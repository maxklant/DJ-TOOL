"""Fake-FLAC detection — Stage 2 only.

A "fake FLAC" is a file labeled `.flac` that was actually transcoded from a
lossy source. The signal carries the lossy codec's signature even though the
container is lossless. We detect it via two combined heuristics:

  1. **Low spectral cutoff.** A genuine FLAC of contemporary EDM has content
     up to or near Nyquist. A fake-FLAC inherits the source codec's brickwall
     — typically 16-21 kHz depending on what it was transcoded from.

  2. **Brickwall transition.** Lossy codecs bandlimit by zeroing out the
     transform coefficients above the cutoff, producing a SHARP drop in
     spectral energy at the cutoff frequency (typically 30+ dB across a
     narrow band). A genuine lowpass'd master, by contrast, rolls off
     gently — the high frequencies were attenuated, not surgically removed.

Both conditions must hold to flag fake-FLAC. The low-cutoff-only case is
ambiguous (could be a genuinely bandlimited mix), so Stage 2 vindicates such
files by checking the brickwall slope.

Non-FLAC inputs return `(False, None)` — this heuristic only applies to FLAC.

Pure function — no filesystem, no globals.
"""
from __future__ import annotations

from typing import Optional

import numpy as np

from shared.validation.constants import (
    FAKE_FLAC_BRICKWALL_DB,
    FAKE_FLAC_MAX_CUTOFF_HZ,
    SPECTRAL_THRESHOLD_DB,
)
from shared.validation.spectral import estimate_spectral_cutoff_hz


def detect_fake_flac(
    samples: np.ndarray,
    sample_rate: int,
    declared_codec: str,
    *,
    threshold_db: float = SPECTRAL_THRESHOLD_DB,
    max_cutoff_hz: int = FAKE_FLAC_MAX_CUTOFF_HZ,
    brickwall_db: float = FAKE_FLAC_BRICKWALL_DB,
) -> tuple[bool, Optional[str]]:
    """Heuristic fake-FLAC detection.

    Returns (is_fake, reason). `reason` is None on a genuine-FLAC verdict
    and a short human-readable string on a fake verdict.

    The brickwall check measures the drop in average power between two
    1.5-kHz wide windows: one ending 250 Hz BELOW the measured cutoff
    (signal side) and one starting 250 Hz ABOVE (noise floor side). A drop
    of ≥ `brickwall_db` is the signature of lossy bandlimiting.
    """
    if (declared_codec or "").lower() != "flac":
        return (False, None)
    if samples.size == 0 or sample_rate <= 0:
        return (False, None)

    cutoff_hz = estimate_spectral_cutoff_hz(
        samples, sample_rate, threshold_db=threshold_db
    )
    if cutoff_hz <= 0 or cutoff_hz >= max_cutoff_hz:
        # Genuine wideband content. Genuine.
        return (False, None)

    # Brickwall slope: average power in a window just below the cutoff vs a
    # window just above. Skip a 250-Hz guard band so we measure the asymptotic
    # signal/noise sides, not the transition itself.
    spectrum = np.fft.rfft(np.ascontiguousarray(samples, dtype=np.float64))
    power = np.abs(spectrum) ** 2
    n_bins = power.size
    if n_bins < 4:
        return (False, None)
    bin_hz = sample_rate / (2.0 * (n_bins - 1))
    if bin_hz <= 0:
        return (False, None)

    guard_hz = 250.0
    window_hz = 1_500.0
    nyquist = sample_rate / 2.0

    sig_hi = max(0.0, cutoff_hz - guard_hz)
    sig_lo = max(0.0, sig_hi - window_hz)
    noise_lo = min(nyquist, cutoff_hz + guard_hz)
    noise_hi = min(nyquist, noise_lo + window_hz)

    if noise_hi - noise_lo < bin_hz or sig_hi - sig_lo < bin_hz:
        # Not enough room above or below for a meaningful slope measurement.
        return (False, None)

    sig_power = _mean_power_in_band(power, bin_hz, sig_lo, sig_hi)
    noise_power = _mean_power_in_band(power, bin_hz, noise_lo, noise_hi)

    if sig_power <= 0:
        return (False, None)
    if noise_power <= 0:
        # Genuinely silent noise floor above the cutoff → unambiguous brickwall.
        return (
            True,
            f"fake_flac: cutoff={cutoff_hz}Hz, brickwall (noise floor zero)",
        )

    drop_db = 10.0 * np.log10(sig_power / noise_power)
    if drop_db >= brickwall_db:
        return (
            True,
            f"fake_flac: cutoff={cutoff_hz}Hz, brickwall={drop_db:.1f}dB",
        )

    return (False, None)


def _mean_power_in_band(
    power: np.ndarray, bin_hz: float, lo_hz: float, hi_hz: float
) -> float:
    lo_idx = max(0, int(round(lo_hz / bin_hz)))
    hi_idx = min(power.size, int(round(hi_hz / bin_hz)))
    if hi_idx <= lo_idx:
        return 0.0
    return float(power[lo_idx:hi_idx].mean())


__all__ = ["detect_fake_flac"]

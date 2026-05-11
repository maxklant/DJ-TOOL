"""Audio-fixture synthesizer for validation-worker tests.

Generates small FLAC and WAV files representing known-good and known-bad
audio at session start. Files are written to a session-scoped tmp dir so
nothing is committed to the repo (per chain-prompt: keep fixtures ≤2 MB
each; synthesizing at session start keeps the binary footprint at zero).

Three canonical fixtures:

  - `clean.flac`  — 2 s of wideband white noise → genuine FLAC, ~22 kHz cutoff
  - `fake.flac`   — 2 s of bandlimited brickwall at 15 kHz → fake-FLAC pattern
  - `silence.flac` — 0.5 s of silence → edge case for spectral detector

A `clean.wav` is also produced for the audio-IO tests that need to verify
the reader handles WAV.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import soundfile as sf


# Sample rate matches the shared/validation tests so spectral measurements
# are comparable. 44.1 kHz is the canonical CD/streaming rate.
SAMPLE_RATE = 44_100


@dataclass(frozen=True)
class FixtureSet:
    """Bundle of canonical fixture paths produced by `generate_fixtures`."""

    clean_flac: Path
    fake_flac: Path
    silence_flac: Path
    clean_wav: Path
    fake_wav: Path


def generate_fixtures(dest_dir: Path) -> FixtureSet:
    """Synthesize the canonical test corpus into `dest_dir`. Returns the
    `FixtureSet` of paths. Files smaller than ~200 KB each.
    """
    dest_dir.mkdir(parents=True, exist_ok=True)

    clean = _make_wideband(duration_s=2.0)
    fake = _make_bandlimited(cutoff_hz=15_000, duration_s=2.0)
    silence = np.zeros(int(SAMPLE_RATE * 0.5), dtype=np.float32)

    clean_flac = dest_dir / "clean.flac"
    fake_flac = dest_dir / "fake.flac"
    silence_flac = dest_dir / "silence.flac"
    clean_wav = dest_dir / "clean.wav"
    fake_wav = dest_dir / "fake.wav"

    sf.write(str(clean_flac), clean, SAMPLE_RATE, format="FLAC")
    sf.write(str(fake_flac), fake, SAMPLE_RATE, format="FLAC")
    sf.write(str(silence_flac), silence, SAMPLE_RATE, format="FLAC")
    sf.write(str(clean_wav), clean, SAMPLE_RATE, format="WAV")
    sf.write(str(fake_wav), fake, SAMPLE_RATE, format="WAV")

    return FixtureSet(
        clean_flac=clean_flac,
        fake_flac=fake_flac,
        silence_flac=silence_flac,
        clean_wav=clean_wav,
        fake_wav=fake_wav,
    )


def _make_wideband(*, duration_s: float, seed: int = 1) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n = int(round(duration_s * SAMPLE_RATE))
    # Scale to a polite level — leaves headroom so soundfile's float→PCM
    # conversion doesn't accidentally clip on the tails.
    raw = rng.standard_normal(n).astype(np.float32) * 0.15
    return np.clip(raw, -0.9, 0.9)


def _make_bandlimited(
    *, cutoff_hz: int, duration_s: float, seed: int = 1
) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n = int(round(duration_s * SAMPLE_RATE))
    raw = rng.standard_normal(n).astype(np.float64) * 0.15
    spectrum = np.fft.rfft(raw)
    bin_hz = SAMPLE_RATE / (2.0 * (spectrum.size - 1))
    cutoff_idx = int(round(cutoff_hz / bin_hz))
    # 90 dB brickwall — comfortably below the detector's -60 dB threshold.
    spectrum[cutoff_idx:] *= 10.0 ** (-90.0 / 20.0)
    sig = np.fft.irfft(spectrum, n=n).astype(np.float32)
    return np.clip(sig, -0.9, 0.9)


__all__ = [
    "FixtureSet",
    "SAMPLE_RATE",
    "generate_fixtures",
]

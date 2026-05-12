"""Synthesized audio fixtures for worker tests.

Promoted in Chain 9 from `services/validation-worker/tests/fixtures/generator.py`
so metadata-worker, fingerprint-worker, and export-worker tests can reuse
the same corpus without committing binary files.

Three canonical fixtures (from Chain 8) plus a known-BPM click track added in
Chain 9 for metadata-worker's BPM-detection tests:

  - `clean.flac`     2 s wideband white noise           (genuine FLAC pattern)
  - `fake.flac`      2 s bandlimited at 15 kHz brickwall (fake-FLAC pattern)
  - `silence.flac`   0.5 s of silence                    (edge case)
  - `clean.wav`      same wideband signal as WAV
  - `fake.wav`       same bandlimited signal as WAV
  - `click_120.flac` 4 s click track at 120 BPM          (metadata-worker BPM)
  - `click_140.flac` 4 s click track at 140 BPM          (metadata-worker BPM)

Click tracks are short impulses at known beat intervals — librosa's beat
tracker locks onto these reliably. 120 and 140 cover the typical EDM range.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import soundfile as sf


# 44.1 kHz is canonical CD/streaming rate and matches Chain 8's tests so
# spectral measurements stay comparable.
SAMPLE_RATE = 44_100


@dataclass(frozen=True)
class FixtureSet:
    """Bundle of canonical fixture paths produced by `generate_fixtures`."""

    clean_flac: Path
    fake_flac: Path
    silence_flac: Path
    clean_wav: Path
    fake_wav: Path
    click_120_flac: Path
    click_140_flac: Path


def generate_fixtures(dest_dir: Path) -> FixtureSet:
    """Synthesize the canonical test corpus into `dest_dir`. Returns the
    `FixtureSet` of paths. Files are each smaller than ~700 KB.
    """
    dest_dir.mkdir(parents=True, exist_ok=True)

    clean = _make_wideband(duration_s=2.0)
    fake = _make_bandlimited(cutoff_hz=15_000, duration_s=2.0)
    silence = np.zeros(int(SAMPLE_RATE * 0.5), dtype=np.float32)
    # 10 s gives librosa.feature.tempo enough beats to lock on (≥10 beats at
    # the slowest typical EDM tempo). Shorter tracks produce unreliable
    # autocorrelation maxima.
    click_120 = make_click_track(bpm=120, duration_s=10.0)
    click_140 = make_click_track(bpm=140, duration_s=10.0)

    clean_flac = dest_dir / "clean.flac"
    fake_flac = dest_dir / "fake.flac"
    silence_flac = dest_dir / "silence.flac"
    clean_wav = dest_dir / "clean.wav"
    fake_wav = dest_dir / "fake.wav"
    click_120_flac = dest_dir / "click_120.flac"
    click_140_flac = dest_dir / "click_140.flac"

    sf.write(str(clean_flac), clean, SAMPLE_RATE, format="FLAC")
    sf.write(str(fake_flac), fake, SAMPLE_RATE, format="FLAC")
    sf.write(str(silence_flac), silence, SAMPLE_RATE, format="FLAC")
    sf.write(str(clean_wav), clean, SAMPLE_RATE, format="WAV")
    sf.write(str(fake_wav), fake, SAMPLE_RATE, format="WAV")
    sf.write(str(click_120_flac), click_120, SAMPLE_RATE, format="FLAC")
    sf.write(str(click_140_flac), click_140, SAMPLE_RATE, format="FLAC")

    return FixtureSet(
        clean_flac=clean_flac,
        fake_flac=fake_flac,
        silence_flac=silence_flac,
        clean_wav=clean_wav,
        fake_wav=fake_wav,
        click_120_flac=click_120_flac,
        click_140_flac=click_140_flac,
    )


def make_click_track(
    *,
    bpm: int,
    duration_s: float,
    sample_rate: int = SAMPLE_RATE,
    click_freq_hz: int = 2_000,
    click_duration_ms: int = 20,
) -> np.ndarray:
    """Generate a short tone-burst click track at a known BPM.

    Each beat is a short sine burst (default 20 ms @ 2 kHz) with a Hann
    envelope. The click pattern is what beat-tracking algorithms (librosa's
    `beat.beat_track`, Essentia's `RhythmExtractor2013`) lock onto most
    reliably — a sustained tone or pure click gives ambiguous BPM, but
    enveloped bursts at strict intervals do not.

    Returns a 1-D float32 array of length `int(duration_s * sample_rate)`.
    """
    n_total = int(round(duration_s * sample_rate))
    beat_period_s = 60.0 / bpm
    click_samples = int(round((click_duration_ms / 1000.0) * sample_rate))
    t_click = np.arange(click_samples) / sample_rate
    tone = np.sin(2.0 * np.pi * click_freq_hz * t_click)
    # Hann envelope removes hard edges that would smear the spectrum.
    envelope = 0.5 - 0.5 * np.cos(2.0 * np.pi * np.arange(click_samples) / max(click_samples - 1, 1))
    click = (tone * envelope * 0.6).astype(np.float32)

    out = np.zeros(n_total, dtype=np.float32)
    beat_period_samples = int(round(beat_period_s * sample_rate))
    pos = 0
    while pos < n_total:
        end = min(pos + click_samples, n_total)
        out[pos:end] += click[: end - pos]
        pos += beat_period_samples
    return np.clip(out, -0.9, 0.9)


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
    "make_click_track",
]

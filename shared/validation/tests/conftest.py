"""Signal-synthesis helpers for the shared/validation tests.

The shared library is pure: it operates on numpy arrays + a small Protocol
adapter for file I/O. Tests synthesize signals directly so there's no file
system involvement at this layer (the worker layer has its own fixtures with
real audio files).

`make_bandlimited_signal` generates a tone-and-noise mixture with a hard cutoff
at a chosen frequency — the canonical "fake-FLAC" signature.
`make_wideband_signal` puts content up to Nyquist — the canonical "genuine
master" signature.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import numpy as np
import pytest

from shared.validation.models import AudioMetadata, AudioReader


# Default test sample rate — high enough for 22 kHz cutoff measurements,
# typical of CD/streaming.
DEFAULT_SR = 44_100


def make_wideband_signal(
    *,
    duration_s: float = 1.0,
    sample_rate: int = DEFAULT_SR,
    seed: int = 1,
) -> np.ndarray:
    """White-noise signal: spectrally flat up to Nyquist. Genuine wideband."""
    rng = np.random.default_rng(seed)
    n = int(round(duration_s * sample_rate))
    return rng.standard_normal(n).astype(np.float32) * 0.1


def make_bandlimited_signal(
    *,
    cutoff_hz: int,
    duration_s: float = 1.0,
    sample_rate: int = DEFAULT_SR,
    seed: int = 1,
    brickwall_db: float = 90.0,
) -> np.ndarray:
    """White-noise with a hard FFT-domain brickwall at `cutoff_hz`.

    The brickwall is created by zeroing all FFT bins above the cutoff, so the
    resulting signal has the exact spectral signature of a lossy-codec
    transcode (sharp cliff, near-zero energy above).

    `brickwall_db` is the *post-attenuation* gap between in-band and out-of-band
    spectral energy. Default is 90 dB — comfortably below the detector's -60 dB
    threshold so the above-cutoff bins land clearly under the floor regardless
    of random noise variation. Tests that want to simulate a SOFT rolloff (a
    genuinely lowpass'd master) should pass a smaller value (e.g. 6.0).
    """
    rng = np.random.default_rng(seed)
    n = int(round(duration_s * sample_rate))
    sig = rng.standard_normal(n).astype(np.float64) * 0.1
    spectrum = np.fft.rfft(sig)
    bin_hz = sample_rate / (2.0 * (spectrum.size - 1))
    cutoff_idx = int(round(cutoff_hz / bin_hz))
    # Floor for residual above cutoff. linear factor = 10^(-brickwall_db/20)
    residual = 10.0 ** (-brickwall_db / 20.0)
    spectrum[cutoff_idx:] *= residual
    return np.fft.irfft(spectrum, n=n).astype(np.float32)


def make_clipped_signal(
    *,
    duration_s: float = 1.0,
    sample_rate: int = DEFAULT_SR,
    clipped_fraction: float = 0.05,
    seed: int = 1,
) -> np.ndarray:
    """Random noise where `clipped_fraction` of samples are forced to ±1.0.

    Base noise is hard-capped to [-0.5, 0.5] BEFORE the forced clipping so the
    organic standard-normal tails don't accidentally add their own clipped
    samples to the ratio. Without that cap, a 44.1 kHz / 1 s signal at scale
    0.3 contributes ~0.09% organically-clipped samples just from the 3.3-sigma
    Gaussian tail — enough to corrupt borderline tests.
    """
    rng = np.random.default_rng(seed)
    n = int(round(duration_s * sample_rate))
    raw = rng.standard_normal(n).astype(np.float32) * 0.2
    sig = np.clip(raw, -0.5, 0.5)
    if clipped_fraction <= 0:
        return sig
    n_clip = max(1, int(round(n * clipped_fraction)))
    idx = rng.choice(n, size=n_clip, replace=False)
    signs = rng.choice([-1.0, 1.0], size=n_clip).astype(np.float32)
    sig[idx] = signs
    return sig


# ----------------------------------------------------------------- stub reader

@dataclass
class StubAudioReader:
    """Test-only AudioReader. Returns canned metadata + samples per path key.

    The worker layer's tests use a similar shape with real adapters; this stub
    keeps the shared-library tests free of mutagen / soundfile imports.
    """

    metadata: dict[Path, AudioMetadata]
    samples: dict[Path, tuple[np.ndarray, int]]

    def read_metadata(self, path: Path) -> AudioMetadata:
        return self.metadata[path]

    def load_samples(
        self, path: Path, *, max_seconds: Optional[float] = None
    ) -> tuple[np.ndarray, int]:
        sig, sr = self.samples[path]
        if max_seconds is None:
            return sig, sr
        n = int(round(max_seconds * sr))
        return sig[:n], sr


@pytest.fixture
def stub_reader_factory():
    """Returns a callable that builds a `StubAudioReader` from kwargs.

    Usage:
        reader = stub_reader_factory(
            path=Path("/x.flac"),
            metadata=AudioMetadata(codec="flac", bitrate_kbps=None, ...),
            samples=make_wideband_signal(),
            sample_rate=44_100,
        )
    """

    def _make(
        *,
        path: Path,
        metadata: AudioMetadata,
        samples: np.ndarray,
        sample_rate: int = DEFAULT_SR,
    ) -> StubAudioReader:
        return StubAudioReader(
            metadata={path: metadata},
            samples={path: (samples, sample_rate)},
        )

    return _make

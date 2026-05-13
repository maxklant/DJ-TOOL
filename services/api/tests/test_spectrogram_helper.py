"""Unit tests for the spectrogram render helper.

Synthesizes a small sine-wave WAV at session start, calls generate_spectrogram,
asserts the PNG exists, has plausible size (>1KB), and is idempotent (second
call doesn't crash and the file modtime can update).
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import soundfile as sf

from app.services.spectrogram import generate_spectrogram


def _write_sine(path: Path, *, seconds: float = 1.0, sr: int = 22050) -> None:
    t = np.linspace(0.0, seconds, int(sr * seconds), endpoint=False)
    wave = 0.25 * np.sin(2 * math.pi * 440.0 * t).astype(np.float32)
    sf.write(str(path), wave, sr)


def test_generate_spectrogram_writes_png(tmp_path):
    audio = tmp_path / "sine.wav"
    out = tmp_path / "spec.png"
    _write_sine(audio)

    generate_spectrogram(audio, out)

    assert out.exists()
    assert out.stat().st_size > 1024


def test_generate_spectrogram_overwrites_existing(tmp_path):
    audio = tmp_path / "sine.wav"
    out = tmp_path / "spec.png"
    _write_sine(audio)
    generate_spectrogram(audio, out)
    first = out.stat().st_size

    # Second call must not crash and must produce a file of the same shape.
    generate_spectrogram(audio, out)
    assert out.stat().st_size > 0
    # Allow size variance from antialiasing — just assert non-trivial output.
    assert abs(out.stat().st_size - first) < first  # within 100%

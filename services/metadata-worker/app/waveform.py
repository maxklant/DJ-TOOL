"""Wavesurfer.js peaks-file generator.

Pure function: given a mono float32 sample array, produce a JSON-serializable
dict in the Wavesurfer.js peaks format. The dashboard (Chain 10) reads these
files to draw the track waveform without re-decoding audio in the browser.

Format reference: https://wavesurfer-js.org/docs/options
(`peaks` array of normalized floats in [-1, 1]).

Stereo input is collapsed to mono via the channel-axis mean BEFORE peaks
computation — matches what the validation worker does in stage1/stage2.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np


def compute_peaks(
    samples: np.ndarray,
    *,
    samples_per_pixel: int,
) -> list[float]:
    """Compute the alternating min/max peaks array.

    For each bucket of `samples_per_pixel` samples, emit the bucket's min
    then max — the standard Wavesurfer.js layout. Output length is roughly
    `2 * ceil(len(samples) / samples_per_pixel)`.

    Samples are assumed to be in [-1, 1] (libsndfile float32 convention).
    Buckets at the tail with fewer than `samples_per_pixel` samples are
    still emitted with their actual min/max.
    """
    if samples.ndim == 2:
        samples = samples.mean(axis=samples.shape.index(min(samples.shape)))
    if len(samples) == 0:
        return []

    n_buckets = int(np.ceil(len(samples) / samples_per_pixel))
    peaks: list[float] = []
    for i in range(n_buckets):
        start = i * samples_per_pixel
        end = min(start + samples_per_pixel, len(samples))
        bucket = samples[start:end]
        peaks.append(float(bucket.min()))
        peaks.append(float(bucket.max()))
    return peaks


def generate_peaks_payload(
    samples: np.ndarray,
    sample_rate: int,
    *,
    samples_per_pixel: int,
) -> dict[str, Any]:
    """Return the JSON-serializable Wavesurfer.js peaks payload."""
    peaks = compute_peaks(samples, samples_per_pixel=samples_per_pixel)
    return {
        "version": 2,
        "channels": 1,
        "sample_rate": sample_rate,
        "samples_per_pixel": samples_per_pixel,
        "bits": 32,
        "length": len(peaks) // 2,
        "data": peaks,
    }


def write_peaks_file(
    samples: np.ndarray,
    sample_rate: int,
    *,
    dest_path: Path,
    samples_per_pixel: int,
) -> Path:
    """Compute peaks and write the JSON payload to `dest_path`.

    Creates `dest_path.parent` if missing. Idempotent: writes a fresh file
    every call (peaks computation is deterministic for the same input, so
    the on-disk bytes are stable across replays).
    """
    payload = generate_peaks_payload(
        samples, sample_rate, samples_per_pixel=samples_per_pixel
    )
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    dest_path.write_text(json.dumps(payload), encoding="utf-8")
    return dest_path


__all__ = [
    "compute_peaks",
    "generate_peaks_payload",
    "write_peaks_file",
]

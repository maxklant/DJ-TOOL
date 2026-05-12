"""Wavesurfer.js peaks-file generator."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from app.waveform import compute_peaks, generate_peaks_payload, write_peaks_file


class TestComputePeaks:

    def test_empty_input_returns_empty(self) -> None:
        assert compute_peaks(np.array([], dtype=np.float32), samples_per_pixel=10) == []

    def test_single_bucket_min_then_max(self) -> None:
        samples = np.array([-0.5, 0.5, 0.2, -0.3], dtype=np.float32)
        peaks = compute_peaks(samples, samples_per_pixel=4)
        assert peaks == [-0.5, 0.5]

    def test_two_buckets_alternate_min_max(self) -> None:
        samples = np.array([-0.5, 0.5, 0.1, -0.9, 0.3], dtype=np.float32)
        peaks = compute_peaks(samples, samples_per_pixel=2)
        # bucket 0 = [-0.5, 0.5] → min=-0.5, max=0.5
        # bucket 1 = [0.1, -0.9] → min=-0.9, max=0.1
        # bucket 2 (partial) = [0.3] → min=0.3, max=0.3
        assert peaks[:4] == [-0.5, 0.5, pytest.approx(-0.9), pytest.approx(0.1)]
        assert peaks[4:6] == [pytest.approx(0.3), pytest.approx(0.3)]

    def test_stereo_collapsed_to_mono(self) -> None:
        # Two channels: stereo input shape (2, N). The function takes the
        # mean across the channel axis (the SMALLER dimension).
        samples = np.array([[-1.0, 0.0, 1.0], [1.0, 0.0, -1.0]], dtype=np.float32)
        peaks = compute_peaks(samples, samples_per_pixel=3)
        # After collapse: mean per sample = [0.0, 0.0, 0.0] → min=max=0
        assert peaks == [pytest.approx(0.0), pytest.approx(0.0)]


class TestGeneratePeaksPayload:

    def test_payload_has_expected_keys(self) -> None:
        samples = np.linspace(-1.0, 1.0, 1000, dtype=np.float32)
        payload = generate_peaks_payload(samples, 44_100, samples_per_pixel=100)
        assert set(payload.keys()) == {
            "version", "channels", "sample_rate", "samples_per_pixel",
            "bits", "length", "data",
        }
        assert payload["version"] == 2
        assert payload["sample_rate"] == 44_100
        assert payload["samples_per_pixel"] == 100
        assert payload["length"] == 10  # 1000 samples / 100 per pixel
        assert len(payload["data"]) == 20  # 2 (min/max) per bucket

    def test_payload_is_json_serializable(self) -> None:
        samples = np.array([-0.5, 0.5], dtype=np.float32)
        payload = generate_peaks_payload(samples, 44_100, samples_per_pixel=2)
        serialized = json.dumps(payload)
        round_tripped = json.loads(serialized)
        assert round_tripped["sample_rate"] == 44_100

    def test_payload_deterministic_across_calls(self) -> None:
        rng = np.random.default_rng(42)
        samples = rng.standard_normal(1000).astype(np.float32) * 0.5
        p1 = generate_peaks_payload(samples, 44_100, samples_per_pixel=128)
        p2 = generate_peaks_payload(samples, 44_100, samples_per_pixel=128)
        assert p1 == p2


class TestWritePeaksFile:

    def test_writes_file(self, tmp_path: Path) -> None:
        samples = np.array([-0.5, 0.5, 0.1, -0.3], dtype=np.float32)
        dest = tmp_path / "x" / "peaks.json"
        result = write_peaks_file(
            samples, 44_100, dest_path=dest, samples_per_pixel=4
        )
        assert result == dest
        assert dest.exists()
        loaded = json.loads(dest.read_text(encoding="utf-8"))
        assert loaded["sample_rate"] == 44_100
        assert loaded["length"] == 1

    def test_creates_parent_dir(self, tmp_path: Path) -> None:
        samples = np.array([0.0], dtype=np.float32)
        dest = tmp_path / "new" / "nested" / "peaks.json"
        write_peaks_file(samples, 44_100, dest_path=dest, samples_per_pixel=1)
        assert dest.parent.exists()
        assert dest.exists()

    def test_overwrites_existing_file(self, tmp_path: Path) -> None:
        dest = tmp_path / "peaks.json"
        write_peaks_file(
            np.array([0.0], dtype=np.float32),
            44_100,
            dest_path=dest,
            samples_per_pixel=1,
        )
        # Rewrite with different samples.
        write_peaks_file(
            np.array([0.5, -0.5], dtype=np.float32),
            44_100,
            dest_path=dest,
            samples_per_pixel=2,
        )
        loaded = json.loads(dest.read_text(encoding="utf-8"))
        assert loaded["length"] == 1

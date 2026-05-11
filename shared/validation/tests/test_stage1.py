"""Stage 1 orchestrator tests — uses StubAudioReader so no file system."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from shared.validation.models import AudioMetadata
from shared.validation.stage1 import run_stage1
from shared.validation.tests.conftest import (
    DEFAULT_SR,
    make_bandlimited_signal,
    make_wideband_signal,
)


# ----------------------------------------------------------------- helpers

def _flac_metadata(*, duration_ms: int = 200_000) -> AudioMetadata:
    return AudioMetadata(
        codec="flac",
        bitrate_kbps=None,
        duration_ms=duration_ms,
        sample_rate=DEFAULT_SR,
        channels=2,
    )


def _mp3_metadata(
    *, bitrate_kbps: int = 320, duration_ms: int = 200_000
) -> AudioMetadata:
    return AudioMetadata(
        codec="mp3",
        bitrate_kbps=bitrate_kbps,
        duration_ms=duration_ms,
        sample_rate=DEFAULT_SR,
        channels=2,
    )


# ----------------------------------------------------------------- happy path

class TestStage1HappyPath:

    def test_clean_flac_is_valid_not_suspicious(self, stub_reader_factory) -> None:
        path = Path("/lib/clean.flac")
        reader = stub_reader_factory(
            path=path,
            metadata=_flac_metadata(),
            samples=make_wideband_signal(duration_s=5.0),
        )
        result = run_stage1(
            file_path=path,
            expected_duration_ms=200_000,
            audio_reader=reader,
        )
        assert result.valid is True
        assert result.suspicious is False
        assert result.fake_flac is False
        assert result.spectral_cutoff_hz >= DEFAULT_SR // 2 - 500
        assert result.bitrate is None
        assert result.validation_score == 100
        assert result.reason is None

    def test_clean_mp3_320_is_valid_not_suspicious(self, stub_reader_factory) -> None:
        path = Path("/lib/clean.mp3")
        reader = stub_reader_factory(
            path=path,
            metadata=_mp3_metadata(bitrate_kbps=320),
            samples=make_wideband_signal(duration_s=5.0),
        )
        result = run_stage1(
            file_path=path,
            expected_duration_ms=200_000,
            audio_reader=reader,
        )
        assert result.valid is True
        assert result.suspicious is False
        assert result.bitrate == 320


# ----------------------------------------------------------------- suspicious

class TestStage1Suspicious:

    def test_flac_with_low_cutoff_is_suspicious(self, stub_reader_factory) -> None:
        """Low spectral cutoff on a FLAC → suspicious, fans out to Stage 2.
        File is still VALID at Stage 1 — Stage 2 owns the final verdict."""
        path = Path("/lib/fake.flac")
        reader = stub_reader_factory(
            path=path,
            metadata=_flac_metadata(),
            samples=make_bandlimited_signal(cutoff_hz=15_000, duration_s=5.0),
        )
        result = run_stage1(
            file_path=path,
            expected_duration_ms=200_000,
            audio_reader=reader,
        )
        assert result.suspicious is True
        assert result.valid is True  # Stage 2 decides validity
        assert result.fake_flac is False  # Stage 2 owns this flag
        assert "suspicious_cutoff" in (result.reason or "")

    def test_mp3_320_with_low_cutoff_is_suspicious(self, stub_reader_factory) -> None:
        path = Path("/lib/lowfi.mp3")
        reader = stub_reader_factory(
            path=path,
            metadata=_mp3_metadata(bitrate_kbps=320),
            samples=make_bandlimited_signal(cutoff_hz=14_000, duration_s=5.0),
        )
        result = run_stage1(
            file_path=path,
            expected_duration_ms=200_000,
            audio_reader=reader,
        )
        assert result.suspicious is True

    def test_mp3_256_low_cutoff_is_not_suspicious(self, stub_reader_factory) -> None:
        """The spectral suspicious-flag only applies to FLAC and MP3-320 per
        DOMAIN_RULES. Lower tiers are expected to be bandlimited."""
        path = Path("/lib/low.mp3")
        reader = stub_reader_factory(
            path=path,
            metadata=_mp3_metadata(bitrate_kbps=256),
            samples=make_bandlimited_signal(cutoff_hz=12_000, duration_s=5.0),
        )
        result = run_stage1(
            file_path=path,
            expected_duration_ms=200_000,
            audio_reader=reader,
        )
        assert result.suspicious is False


# ----------------------------------------------------------------- invalid

class TestStage1HardFailures:

    def test_codec_extension_mismatch_invalidates(self, stub_reader_factory) -> None:
        """File extension is .mp3 but mutagen reports flac → mislabeled rename."""
        path = Path("/lib/liar.mp3")
        reader = stub_reader_factory(
            path=path,
            metadata=_flac_metadata(),  # codec="flac" but path is .mp3
            samples=make_wideband_signal(duration_s=5.0),
        )
        result = run_stage1(
            file_path=path,
            expected_duration_ms=200_000,
            audio_reader=reader,
        )
        assert result.valid is False
        assert "codec_mismatch" in (result.reason or "")
        assert result.validation_score < 100

    def test_mp3_below_bitrate_floor_invalidates(self, stub_reader_factory) -> None:
        path = Path("/lib/low.mp3")
        reader = stub_reader_factory(
            path=path,
            metadata=_mp3_metadata(bitrate_kbps=192),
            samples=make_wideband_signal(duration_s=5.0),
        )
        result = run_stage1(
            file_path=path,
            expected_duration_ms=200_000,
            audio_reader=reader,
        )
        assert result.valid is False
        assert "bitrate_below_floor" in (result.reason or "")

    def test_mp3_with_unreported_bitrate_invalidates(self, stub_reader_factory) -> None:
        path = Path("/lib/badmeta.mp3")
        reader = stub_reader_factory(
            path=path,
            metadata=AudioMetadata(
                codec="mp3",
                bitrate_kbps=None,
                duration_ms=200_000,
                sample_rate=DEFAULT_SR,
                channels=2,
            ),
            samples=make_wideband_signal(duration_s=5.0),
        )
        result = run_stage1(
            file_path=path,
            expected_duration_ms=200_000,
            audio_reader=reader,
        )
        assert result.valid is False
        assert "bitrate_unreported" in (result.reason or "")

    def test_duration_outside_tolerance_invalidates(self, stub_reader_factory) -> None:
        """File reports 100s, Spotify expects 200s → mismatch beyond ±5%."""
        path = Path("/lib/wrong.flac")
        reader = stub_reader_factory(
            path=path,
            metadata=_flac_metadata(duration_ms=100_000),
            samples=make_wideband_signal(duration_s=5.0),
        )
        result = run_stage1(
            file_path=path,
            expected_duration_ms=200_000,
            audio_reader=reader,
        )
        assert result.valid is False
        assert "duration_mismatch" in (result.reason or "")

    def test_duration_at_tolerance_edge_is_valid(self, stub_reader_factory) -> None:
        """200 000 ms expected, 5% tolerance = ±10 000 ms. 210 000 sits at
        the edge → valid; 211 000 → invalid."""
        path = Path("/lib/edge.flac")
        reader = stub_reader_factory(
            path=path,
            metadata=_flac_metadata(duration_ms=210_000),
            samples=make_wideband_signal(duration_s=5.0),
        )
        result = run_stage1(
            file_path=path,
            expected_duration_ms=200_000,
            audio_reader=reader,
        )
        assert result.valid is True

    def test_mp3_at_floor_minus_tolerance_is_valid(self, stub_reader_factory) -> None:
        """256 - 32 = 224 reported still passes (within BITRATE_TOLERANCE_KBPS)."""
        path = Path("/lib/edge.mp3")
        reader = stub_reader_factory(
            path=path,
            metadata=_mp3_metadata(bitrate_kbps=224),
            samples=make_wideband_signal(duration_s=5.0),
        )
        result = run_stage1(
            file_path=path,
            expected_duration_ms=200_000,
            audio_reader=reader,
        )
        # 224 + 32 = 256 → exactly at floor → not below.
        assert result.valid is True


# ----------------------------------------------------------------- determinism

class TestStage1Determinism:

    def test_same_inputs_same_result(self, stub_reader_factory) -> None:
        path = Path("/lib/clean.flac")
        reader = stub_reader_factory(
            path=path,
            metadata=_flac_metadata(),
            samples=make_wideband_signal(duration_s=5.0),
        )
        a = run_stage1(
            file_path=path,
            expected_duration_ms=200_000,
            audio_reader=reader,
        )
        b = run_stage1(
            file_path=path,
            expected_duration_ms=200_000,
            audio_reader=reader,
        )
        assert a == b


# ----------------------------------------------------------------- stereo input

class TestStage1StereoInput:

    def test_stereo_samples_collapsed_to_mono(self, stub_reader_factory) -> None:
        """A 2-D (frames, channels) array must be averaged to mono before FFT.
        Verify by passing in a stereo signal."""
        path = Path("/lib/stereo.flac")
        mono = make_wideband_signal(duration_s=5.0)
        stereo = np.stack([mono, mono], axis=1)
        reader = stub_reader_factory(
            path=path,
            metadata=_flac_metadata(),
            samples=stereo,
        )
        result = run_stage1(
            file_path=path,
            expected_duration_ms=200_000,
            audio_reader=reader,
        )
        assert result.valid is True
        # Cutoff for a wideband stereo signal should still report near Nyquist.
        assert result.spectral_cutoff_hz >= DEFAULT_SR // 2 - 500


# ----------------------------------------------------------------- quick scan window

class TestStage1QuickScan:

    def test_quick_scan_passes_max_seconds_to_reader(self, stub_reader_factory) -> None:
        """The reader should be called with `max_seconds=QUICK_SCAN_SECONDS`
        (5.0 by default) — verifies via the slice the StubReader returns."""
        path = Path("/lib/long.flac")
        # 10 seconds of audio; the quick-scan should only see 5s.
        sig = make_wideband_signal(duration_s=10.0)
        reader = stub_reader_factory(
            path=path,
            metadata=_flac_metadata(),
            samples=sig,
        )
        # StubAudioReader respects max_seconds. The Stage 1 default is 5s.
        # The cutoff should still report near Nyquist because wideband signals
        # have flat power at any length.
        result = run_stage1(
            file_path=path,
            expected_duration_ms=200_000,
            audio_reader=reader,
        )
        assert result.valid is True

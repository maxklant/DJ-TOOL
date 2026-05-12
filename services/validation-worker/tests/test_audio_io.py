"""Production AudioReader + Fingerprinter tests.

Uses the synthesized audio corpus from `tests.fixtures.generator`. The corpus
is materialized at session start (no committed binaries).
"""
from __future__ import annotations

from pathlib import Path

import pytest

from shared.audio_io import MutagenSoundfileReader
from shared.validation import (
    FLAC_SUSPICIOUS_CUTOFF_HZ,
    estimate_spectral_cutoff_hz,
    run_stage1,
    run_stage2,
)


@pytest.fixture
def reader() -> MutagenSoundfileReader:
    return MutagenSoundfileReader()


# ---------------------------------------------------------------- metadata

class TestMutagenSoundfileReaderMetadata:

    def test_reads_flac_metadata(self, reader, audio_fixtures) -> None:
        md = reader.read_metadata(audio_fixtures.clean_flac)
        assert md.codec == "flac"
        assert md.bitrate_kbps is None or md.bitrate_kbps > 0
        # 2s @ 44.1kHz
        assert 1900 <= md.duration_ms <= 2100
        assert md.sample_rate == 44_100
        assert md.channels == 1

    def test_reads_wav_metadata(self, reader, audio_fixtures) -> None:
        md = reader.read_metadata(audio_fixtures.clean_wav)
        assert md.codec == "wav"
        assert 1900 <= md.duration_ms <= 2100
        assert md.sample_rate == 44_100
        assert md.channels == 1


# ---------------------------------------------------------------- samples

class TestMutagenSoundfileReaderSamples:

    def test_loads_full_flac(self, reader, audio_fixtures) -> None:
        samples, sr = reader.load_samples(audio_fixtures.clean_flac)
        assert sr == 44_100
        # 2s @ 44.1kHz = 88_200 samples
        assert 87_000 <= len(samples) <= 89_000

    def test_loads_partial_flac(self, reader, audio_fixtures) -> None:
        samples, sr = reader.load_samples(
            audio_fixtures.clean_flac, max_seconds=1.0
        )
        assert sr == 44_100
        # 1s @ 44.1kHz = 44_100 samples
        assert 43_000 <= len(samples) <= 45_000

    def test_loads_wav(self, reader, audio_fixtures) -> None:
        samples, sr = reader.load_samples(audio_fixtures.clean_wav)
        assert sr == 44_100
        assert len(samples) > 0


# ---------------------------------------------------------------- integration

class TestRealAudioIntegration:
    """End-to-end against the synthesized FLAC corpus. Verifies that the
    shared/validation pipeline (which is library-tested with numpy arrays)
    also works against real audio files going through libsndfile."""

    def test_clean_flac_is_wideband(self, reader, audio_fixtures) -> None:
        samples, sr = reader.load_samples(audio_fixtures.clean_flac)
        cutoff = estimate_spectral_cutoff_hz(samples, sr)
        # Clean FLAC retains wideband content.
        assert cutoff >= sr // 2 - 500

    def test_fake_flac_has_low_cutoff(self, reader, audio_fixtures) -> None:
        samples, sr = reader.load_samples(audio_fixtures.fake_flac)
        cutoff = estimate_spectral_cutoff_hz(samples, sr)
        # Bandlimited to 15 kHz → cutoff measured within ~1 kHz of synthesis.
        assert 14_000 <= cutoff <= 16_000

    def test_clean_flac_stage1_valid_not_suspicious(
        self, reader, audio_fixtures
    ) -> None:
        # Stage 1 needs an expected duration — we know clean.flac is ~2s.
        result = run_stage1(
            file_path=audio_fixtures.clean_flac,
            expected_duration_ms=2000,
            audio_reader=reader,
        )
        assert result.valid is True
        assert result.suspicious is False

    def test_fake_flac_stage1_is_suspicious(self, reader, audio_fixtures) -> None:
        result = run_stage1(
            file_path=audio_fixtures.fake_flac,
            expected_duration_ms=2000,
            audio_reader=reader,
        )
        assert result.suspicious is True
        # Stage 1 leaves fake_flac=False; Stage 2 owns the verdict.
        assert result.fake_flac is False

    def test_fake_flac_stage2_flags_fake(self, reader, audio_fixtures) -> None:
        result = run_stage2(
            file_path=audio_fixtures.fake_flac,
            audio_reader=reader,
            fingerprinter=None,
        )
        assert result.fake_flac is True
        assert result.valid is False

    def test_clean_flac_stage2_is_valid(self, reader, audio_fixtures) -> None:
        result = run_stage2(
            file_path=audio_fixtures.clean_flac,
            audio_reader=reader,
            fingerprinter=None,
        )
        assert result.valid is True
        assert result.fake_flac is False

    def test_silence_flac_does_not_crash(self, reader, audio_fixtures) -> None:
        """0.5s of pure silence used to be a crashy edge case for FFT-based
        cutoff detection. Confirm the pipeline handles it gracefully."""
        result = run_stage2(
            file_path=audio_fixtures.silence_flac,
            audio_reader=reader,
            fingerprinter=None,
        )
        # Silent: cutoff = 0, fake_flac = False (no signal to brickwall on).
        assert result.spectral_cutoff_hz == 0
        assert result.fake_flac is False

    def test_stage1_fast_path_under_3_seconds(self, reader, audio_fixtures) -> None:
        """Chain prompt success criterion: clean FLAC < 100 MB validates
        under 3 seconds. Our test fixture is ~200 KB so this is a wide
        margin; the real check is that the algorithm doesn't have hidden
        O(file size) costs."""
        import time
        start = time.monotonic()
        run_stage1(
            file_path=audio_fixtures.clean_flac,
            expected_duration_ms=2000,
            audio_reader=reader,
        )
        elapsed = time.monotonic() - start
        assert elapsed < 3.0

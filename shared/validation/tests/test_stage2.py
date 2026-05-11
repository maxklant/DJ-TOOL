"""Stage 2 orchestrator tests — uses StubAudioReader + stub fingerprinter."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest

from shared.validation.models import AudioMetadata, Fingerprinter
from shared.validation.stage2 import run_stage2
from shared.validation.tests.conftest import (
    DEFAULT_SR,
    make_bandlimited_signal,
    make_clipped_signal,
    make_wideband_signal,
)


def _flac_metadata() -> AudioMetadata:
    return AudioMetadata(
        codec="flac",
        bitrate_kbps=None,
        duration_ms=200_000,
        sample_rate=DEFAULT_SR,
        channels=2,
    )


@dataclass
class StubFingerprinter:
    canned_hash: str = "deadbeefcafefeedbabebabe"
    fail: bool = False

    def fingerprint(self, path: Path) -> str:
        if self.fail:
            raise RuntimeError("fpcalc not available")
        return self.canned_hash


class TestStage2:

    def test_wideband_flac_is_valid_not_fake(self, stub_reader_factory) -> None:
        path = Path("/lib/clean.flac")
        reader = stub_reader_factory(
            path=path,
            metadata=_flac_metadata(),
            samples=make_wideband_signal(duration_s=2.0),
        )
        result = run_stage2(
            file_path=path,
            audio_reader=reader,
            fingerprinter=StubFingerprinter(),
        )
        assert result.valid is True
        assert result.fake_flac is False
        assert result.clipped is False
        assert result.chromaprint_hash == "deadbeefcafefeedbabebabe"
        assert result.validation_score == 100
        assert result.reason is None

    def test_fake_flac_invalidates(self, stub_reader_factory) -> None:
        path = Path("/lib/fake.flac")
        reader = stub_reader_factory(
            path=path,
            metadata=_flac_metadata(),
            samples=make_bandlimited_signal(
                cutoff_hz=15_000, duration_s=2.0
            ),
        )
        result = run_stage2(
            file_path=path,
            audio_reader=reader,
            fingerprinter=StubFingerprinter(),
        )
        assert result.valid is False
        assert result.fake_flac is True
        assert "fake_flac" in (result.reason or "")
        assert result.validation_score == 0

    def test_clipping_flagged_but_does_not_invalidate(
        self, stub_reader_factory
    ) -> None:
        """Clipping is a quality red flag but the file is still usable."""
        path = Path("/lib/loud.flac")
        reader = stub_reader_factory(
            path=path,
            metadata=_flac_metadata(),
            # Use wideband signal first then clip — `make_clipped_signal` is
            # wideband by construction.
            samples=make_clipped_signal(duration_s=2.0, clipped_fraction=0.05),
        )
        result = run_stage2(
            file_path=path,
            audio_reader=reader,
            fingerprinter=StubFingerprinter(),
        )
        assert result.clipped is True
        # Clipping subtracts validation_score but does NOT flip valid=False.
        assert result.valid is True
        assert result.validation_score < 100
        assert "clipped" in (result.reason or "")

    def test_fingerprinter_none_returns_none_hash(self, stub_reader_factory) -> None:
        path = Path("/lib/clean.flac")
        reader = stub_reader_factory(
            path=path,
            metadata=_flac_metadata(),
            samples=make_wideband_signal(duration_s=2.0),
        )
        result = run_stage2(
            file_path=path,
            audio_reader=reader,
            fingerprinter=None,
        )
        assert result.chromaprint_hash is None
        assert result.valid is True

    def test_fingerprinter_failure_does_not_invalidate(self, stub_reader_factory) -> None:
        """If fpcalc errors, the file's audio verdict is unaffected — the hash
        is just None and a reason is appended."""
        path = Path("/lib/clean.flac")
        reader = stub_reader_factory(
            path=path,
            metadata=_flac_metadata(),
            samples=make_wideband_signal(duration_s=2.0),
        )
        result = run_stage2(
            file_path=path,
            audio_reader=reader,
            fingerprinter=StubFingerprinter(fail=True),
        )
        assert result.chromaprint_hash is None
        assert result.valid is True
        assert "fingerprint_failed" in (result.reason or "")

    def test_full_signal_loaded_not_quick_scan(self, stub_reader_factory) -> None:
        """Stage 2 must request max_seconds=None to get the entire file.
        Verify via spectral cutoff: a 10s wideband signal cutoff is still
        near Nyquist."""
        path = Path("/lib/long.flac")
        reader = stub_reader_factory(
            path=path,
            metadata=_flac_metadata(),
            samples=make_wideband_signal(duration_s=10.0),
        )
        result = run_stage2(
            file_path=path,
            audio_reader=reader,
            fingerprinter=StubFingerprinter(),
        )
        assert result.spectral_cutoff_hz >= DEFAULT_SR // 2 - 500

    def test_deterministic(self, stub_reader_factory) -> None:
        path = Path("/lib/clean.flac")
        reader = stub_reader_factory(
            path=path,
            metadata=_flac_metadata(),
            samples=make_wideband_signal(duration_s=2.0),
        )
        fp = StubFingerprinter()
        a = run_stage2(file_path=path, audio_reader=reader, fingerprinter=fp)
        b = run_stage2(file_path=path, audio_reader=reader, fingerprinter=fp)
        assert a == b

    def test_non_flac_skips_fake_check(self, stub_reader_factory) -> None:
        """A bandlimited MP3 should NOT flip fake_flac (heuristic is FLAC-only)."""
        path = Path("/lib/sample.mp3")
        reader = stub_reader_factory(
            path=path,
            metadata=AudioMetadata(
                codec="mp3",
                bitrate_kbps=320,
                duration_ms=200_000,
                sample_rate=DEFAULT_SR,
                channels=2,
            ),
            samples=make_bandlimited_signal(cutoff_hz=15_000, duration_s=2.0),
        )
        result = run_stage2(
            file_path=path,
            audio_reader=reader,
            fingerprinter=StubFingerprinter(),
        )
        assert result.fake_flac is False
        assert result.valid is True

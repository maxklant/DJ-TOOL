"""Tag embedding via mutagen.

Uses the synthesized FLAC corpus from `shared.audio_io.fixtures` — these
are real on-disk FLAC files so mutagen actually runs its tag-write path.
"""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from app.tag_writer import embed_metadata, read_existing_tags


@pytest.fixture
def copy_flac(audio_fixtures, tmp_path: Path):
    """Copy the clean FLAC into a per-test tmp dir so embed_metadata can
    mutate it without polluting the session-scoped corpus."""

    def _copy(name: str = "clean.flac") -> Path:
        src_map = {
            "clean.flac": audio_fixtures.clean_flac,
            "click_120.flac": audio_fixtures.click_120_flac,
        }
        src = src_map[name]
        dest = tmp_path / src.name
        shutil.copyfile(src, dest)
        return dest

    return _copy


class TestEmbedMetadataFlac:

    def test_writes_bpm_and_key(self, copy_flac) -> None:
        path = copy_flac()
        embed_metadata(path, bpm=128.0, camelot_key="8B")

        existing = read_existing_tags(path)
        assert existing.bpm == pytest.approx(128.0)
        assert existing.camelot_key == "8B"

    def test_overwrites_existing_tags(self, copy_flac) -> None:
        path = copy_flac()
        embed_metadata(path, bpm=120.0, camelot_key="8B")
        embed_metadata(path, bpm=140.0, camelot_key="5A")

        existing = read_existing_tags(path)
        assert existing.bpm == pytest.approx(140.0)
        assert existing.camelot_key == "5A"

    def test_decimal_bpm_round_trips(self, copy_flac) -> None:
        path = copy_flac()
        embed_metadata(path, bpm=128.4, camelot_key="11A")

        existing = read_existing_tags(path)
        assert existing.bpm == pytest.approx(128.4)


class TestReadExistingTagsMissing:

    def test_returns_none_when_no_tags(self, copy_flac) -> None:
        path = copy_flac()
        existing = read_existing_tags(path)
        assert existing.bpm is None
        assert existing.camelot_key is None

    def test_returns_none_on_unreadable_file(self, tmp_path: Path) -> None:
        bogus = tmp_path / "not-an-audio-file.flac"
        bogus.write_bytes(b"not a flac")
        existing = read_existing_tags(bogus)
        assert existing.bpm is None
        assert existing.camelot_key is None


class TestEmbedMetadataUnsupported:

    def test_raises_on_unknown_extension(self, tmp_path: Path) -> None:
        path = tmp_path / "song.xyz"
        path.write_bytes(b"x")
        with pytest.raises(ValueError):
            embed_metadata(path, bpm=120.0, camelot_key="8B")

"""Export tag-embedding via mutagen."""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from app.tag_writer import embed_export_tags


@pytest.fixture
def copy_flac(audio_fixtures, tmp_path: Path):
    def _copy(name: str = "clean.flac") -> Path:
        src_map = {"clean.flac": audio_fixtures.clean_flac}
        src = src_map[name]
        dest = tmp_path / src.name
        shutil.copyfile(src, dest)
        return dest

    return _copy


class TestEmbedExportTagsFlac:

    def test_writes_artist_and_title(self, copy_flac) -> None:
        path = copy_flac()
        embed_export_tags(path, artist="Daft Punk", title="One More Time")

        from mutagen.flac import FLAC
        audio = FLAC(path)
        assert audio["ARTIST"][0] == "Daft Punk"
        assert audio["TITLE"][0] == "One More Time"

    def test_writes_album_when_provided(self, copy_flac) -> None:
        path = copy_flac()
        embed_export_tags(path, artist="A", title="T", album="Discovery")

        from mutagen.flac import FLAC
        audio = FLAC(path)
        assert audio["ALBUM"][0] == "Discovery"

    def test_overwrites_existing_artist(self, copy_flac) -> None:
        path = copy_flac()
        embed_export_tags(path, artist="Old", title="T")
        embed_export_tags(path, artist="New", title="T")

        from mutagen.flac import FLAC
        audio = FLAC(path)
        assert audio["ARTIST"][0] == "New"

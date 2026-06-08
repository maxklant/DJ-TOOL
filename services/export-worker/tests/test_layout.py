"""Export path layout helpers."""
from __future__ import annotations

from pathlib import Path

from app.layout import build_export_path, build_playlist_folder, safe_name


class TestSafeName:

    def test_replaces_illegal_chars(self) -> None:
        assert safe_name("Foo: Bar?") == "Foo_ Bar_"

    def test_preserves_alnum_and_dashes(self) -> None:
        assert safe_name("Artist - Title") == "Artist - Title"

    def test_collapses_whitespace(self) -> None:
        assert safe_name("Foo    Bar") == "Foo Bar"

    def test_strips_trailing_dots_and_spaces(self) -> None:
        assert safe_name("Foo.   ") == "Foo"

    def test_truncates_long_names(self) -> None:
        result = safe_name("x" * 500)
        assert len(result) == 200

    def test_empty_returns_underscore(self) -> None:
        assert safe_name("") == "_"

    def test_only_illegal_returns_underscores(self) -> None:
        assert safe_name("///") == "___"


class TestBuildPlaylistFolder:

    def test_uses_playlist_name(self) -> None:
        folder = build_playlist_folder(Path("/exp"), "EDM Workout")
        assert folder == Path("/exp/EDM Workout")

    def test_sanitizes_playlist_name(self) -> None:
        folder = build_playlist_folder(Path("/exp"), "EDM / Workout?")
        assert folder == Path("/exp/EDM _ Workout_")


class TestBuildExportPath:

    def test_canonical_layout(self) -> None:
        path = build_export_path(
            export_root=Path("/exp"),
            playlist_name="EDM Workout",
            artist="ArtistName",
            title="TrackTitle",
            source_ext=".flac",
        )
        assert path == Path("/exp/EDM Workout/ArtistName - TrackTitle.flac")

    def test_ext_normalized(self) -> None:
        path = build_export_path(
            export_root=Path("/exp"),
            playlist_name="P",
            artist="A", title="T",
            source_ext="FLAC",
        )
        assert path.suffix == ".flac"

    def test_no_ext_falls_back_to_bin(self) -> None:
        path = build_export_path(
            export_root=Path("/exp"),
            playlist_name="P",
            artist="A", title="T",
            source_ext="",
        )
        assert path.suffix == ".bin"

    def test_playlist_in_folder_name(self) -> None:
        path = build_export_path(
            export_root=Path("/exp"),
            playlist_name="My Mix",
            artist="A",
            title="T",
            source_ext=".flac",
        )
        assert path.parent.name == "My Mix"

    def test_sanitizes_playlist_artist_and_title(self) -> None:
        path = build_export_path(
            export_root=Path("/exp"),
            playlist_name="Mix/2026?",
            artist="Art/ist:",
            title="Tit*le?",
            source_ext=".flac",
        )
        assert path == Path("/exp/Mix_2026_/Art_ist_ - Tit_le_.flac")

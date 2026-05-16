"""Pure-python extractor tests. Cover every normalization-relevant edge case
the chain prompt names: multi-artist, collaborations, remix in title, missing
ISRC. Plus skip cases (local files, podcasts, removed entries)."""
from __future__ import annotations

from shared.spotify_ingest.extractor import extract_track, extract_tracks
from tests.conftest import make_track_item


def test_single_artist_track():
    item = make_track_item(
        uri="spotify:track:1",
        title="Strobe",
        artists=["Deadmau5"],
        isrc="USXX12345678",
    )
    out = extract_track(item)
    assert out is not None
    assert out["artist"] == "Deadmau5"
    assert out["title"] == "Strobe"
    assert out["spotify_uri"] == "spotify:track:1"
    assert out["isrc"] == "USXX12345678"


def test_multi_artist_track_joined_with_comma_space():
    """Success criterion: multi-artist tracks include all artists joined with ', '."""
    item = make_track_item(
        uri="spotify:track:2",
        title="Get Lucky",
        artists=["Daft Punk", "Pharrell Williams", "Nile Rodgers"],
        isrc="FRXX12345678",
    )
    out = extract_track(item)
    assert out is not None
    assert out["artist"] == "Daft Punk, Pharrell Williams, Nile Rodgers"


def test_collaboration_keeps_feature_naming_as_is():
    """Spotify often models 'Artist feat. X' as two separate artists; we
    preserve both via the comma-join and don't try to detect 'feat.'."""
    item = make_track_item(
        uri="spotify:track:3",
        title="One More Time",
        artists=["Artist A", "Artist B"],
    )
    out = extract_track(item)
    assert out is not None
    assert out["artist"] == "Artist A, Artist B"


def test_remix_in_title_preserved_verbatim():
    """Mix-detection is normalization-worker's job (Chain 5). Extractor must
    NOT touch the title — just pass it through."""
    item = make_track_item(
        uri="spotify:track:4",
        title="Strobe - Eric Prydz Remix",
        artists=["Deadmau5"],
    )
    out = extract_track(item)
    assert out is not None
    assert out["title"] == "Strobe - Eric Prydz Remix"


def test_missing_isrc_extracts_as_none():
    item = make_track_item(
        uri="spotify:track:5",
        title="No ISRC Here",
        artists=["Indie Artist"],
        isrc=None,
    )
    out = extract_track(item)
    assert out is not None
    assert out["isrc"] is None


def test_blank_isrc_treated_as_missing():
    item = make_track_item(uri="spotify:track:6", title="t", artists=["a"], isrc="   ")
    out = extract_track(item)
    assert out is not None
    assert out["isrc"] is None


def test_local_file_skipped():
    item = make_track_item(
        uri="spotify:local:abc",
        title="local",
        artists=["someone"],
        is_local=True,
    )
    assert extract_track(item) is None


def test_removed_track_returns_none():
    """Spotify represents removed/unavailable items as {'track': null}."""
    assert extract_track({"track": None}) is None


def test_episode_skipped():
    item = make_track_item(
        uri="spotify:episode:1", title="A Podcast", artists=["host"], type_="episode"
    )
    assert extract_track(item) is None


def test_missing_required_field_returns_none():
    item = {"track": {"uri": "spotify:track:7", "name": "no artists", "artists": []}}
    assert extract_track(item) is None


def test_extract_tracks_filters_skipped_items():
    items = [
        make_track_item(uri="spotify:track:1", title="A", artists=["x"]),
        {"track": None},  # removed
        make_track_item(
            uri="spotify:local:2", title="local", artists=["y"], is_local=True
        ),
        make_track_item(uri="spotify:track:3", title="B", artists=["z"]),
    ]
    out = extract_tracks(items)
    assert [t["spotify_uri"] for t in out] == ["spotify:track:1", "spotify:track:3"]


def test_duration_ms_coerced_to_int():
    item = make_track_item(
        uri="spotify:track:8", title="X", artists=["y"], duration_ms=240_000
    )
    out = extract_track(item)
    assert out is not None
    assert isinstance(out["duration_ms"], int)
    assert out["duration_ms"] == 240_000

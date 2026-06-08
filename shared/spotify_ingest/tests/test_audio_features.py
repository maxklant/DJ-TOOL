"""Pure-function tests for the Spotify audio-features helpers + the
end-to-end enrichment path with a mocked Spotify client.

These cover the conversion code that the ingest hot path runs on every
imported playlist and the backfill endpoint runs on demand.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from shared.spotify_ingest.audio_features import (
    enrich_tracks_with_audio_features,
    extract_track_id_from_uri,
    normalize_bpm,
    spotify_to_camelot,
)


# ---------------------------- spotify_to_camelot ----------------------------


@pytest.mark.parametrize(
    "pitch_idx,mode,expected",
    [
        # Canonical anchors from the Camelot wheel.
        (0, 1, "8B"),   # C major
        (9, 0, "8A"),   # A minor
        (7, 1, "9B"),   # G major
        (4, 0, "9A"),   # E minor
        (11, 1, "1B"),  # B major
        (8, 0, "1A"),   # G# minor
        # Enharmonic equivalents
        (1, 1, "3B"),   # C#/Db major
        (3, 1, "5B"),   # D#/Eb major
        (6, 0, "11A"),  # F# minor
    ],
)
def test_spotify_to_camelot_known_anchors(pitch_idx, mode, expected):
    assert spotify_to_camelot(pitch_idx, mode) == expected


@pytest.mark.parametrize(
    "pitch_idx,mode",
    [
        (-1, 1),    # Spotify "no key detected"
        (12, 0),    # out of range
        (None, 1),  # missing
        (5, 2),     # invalid mode
        (5, None),  # missing mode
    ],
)
def test_spotify_to_camelot_invalid(pitch_idx, mode):
    assert spotify_to_camelot(pitch_idx, mode) is None


def test_camelot_table_covers_all_24_keys():
    # All (pitch, mode) combinations should produce a distinct Camelot label.
    labels = set()
    for pitch in range(12):
        for mode in (0, 1):
            label = spotify_to_camelot(pitch, mode)
            assert label is not None
            labels.add(label)
    assert len(labels) == 24


# ------------------------------- normalize_bpm ------------------------------


@pytest.mark.parametrize(
    "raw,expected",
    [
        (128.0, 128.0),
        (128.7, 128.7),
        (40.0, 40.0),    # boundary
        (250.0, 250.0),  # boundary
        (None, None),
        (0, None),       # Spotify detection failure
        (39.9, None),    # below floor
        (250.1, None),   # above ceiling
        (1000, None),    # garbage
        (-5, None),
    ],
)
def test_normalize_bpm(raw, expected):
    assert normalize_bpm(raw) == expected


def test_normalize_bpm_rounds_to_one_decimal():
    assert normalize_bpm(127.456) == 127.5
    assert normalize_bpm(127.444) == 127.4


# --------------------------- extract_track_id_from_uri ----------------------


@pytest.mark.parametrize(
    "uri,expected",
    [
        ("spotify:track:69kOkLUCkxIZYexIgSG8rq", "69kOkLUCkxIZYexIgSG8rq"),
        # Bare 22-char ID also accepted (test fixtures use it).
        ("69kOkLUCkxIZYexIgSG8rq", "69kOkLUCkxIZYexIgSG8rq"),
        # Malformed inputs return None rather than crash.
        ("", None),
        ("spotify:album:69kOkLUCkxIZYexIgSG8rq", None),
        ("https://open.spotify.com/track/69kOkLUCkxIZYexIgSG8rq", None),
    ],
)
def test_extract_track_id_from_uri(uri, expected):
    assert extract_track_id_from_uri(uri) == expected


# ------------------ enrich_tracks_with_audio_features ----------------------


class _FakeSpotify:
    """Minimal SpotifyClient stub. Records the IDs requested and returns
    pre-canned audio-features payloads."""

    def __init__(self, features: dict):
        self.features = features
        self.requested_ids: list[list[str]] = []

    async def get_audio_features_batch(self, ids):
        self.requested_ids.append(list(ids))
        return {tid: feat for tid, feat in self.features.items() if tid in ids}


def _fake_track(spotify_uri: str):
    """Stand-in for db.models.Track — only `spotify_uri`, `bpm`,
    `camelot_key` matter to the helper."""
    return SimpleNamespace(spotify_uri=spotify_uri, bpm=None, camelot_key=None)


@pytest.mark.asyncio
async def test_enrich_populates_bpm_and_key():
    t = _fake_track("spotify:track:abc1234567890123456789")
    spotify = _FakeSpotify(
        {
            "abc1234567890123456789": {
                "id": "abc1234567890123456789",
                "tempo": 128.4,
                "key": 9,
                "mode": 0,
            }
        }
    )
    summary = await enrich_tracks_with_audio_features(
        spotify=spotify, tracks=[t]
    )
    assert summary == {"requested": 1, "received": 1, "populated": 1}
    assert t.bpm == 128.4
    assert t.camelot_key == "8A"


@pytest.mark.asyncio
async def test_enrich_skips_tracks_with_unparseable_uri():
    t_good = _fake_track("spotify:track:abc1234567890123456789")
    t_bad = _fake_track("not-a-uri")
    spotify = _FakeSpotify(
        {
            "abc1234567890123456789": {
                "id": "abc1234567890123456789",
                "tempo": 130,
                "key": 0,
                "mode": 1,
            }
        }
    )
    summary = await enrich_tracks_with_audio_features(
        spotify=spotify, tracks=[t_good, t_bad]
    )
    assert summary["requested"] == 1
    assert t_good.bpm == 130.0
    assert t_bad.bpm is None  # never touched


@pytest.mark.asyncio
async def test_enrich_handles_partial_spotify_response():
    """Spotify drops tracks it can't analyze. Our helper must not blow up;
    requested counts received-not-found cleanly."""
    t = _fake_track("spotify:track:abc1234567890123456789")
    spotify = _FakeSpotify({})  # Spotify returned no features at all
    summary = await enrich_tracks_with_audio_features(
        spotify=spotify, tracks=[t]
    )
    assert summary == {"requested": 1, "received": 0, "populated": 0}
    assert t.bpm is None
    assert t.camelot_key is None


@pytest.mark.asyncio
async def test_enrich_skips_garbage_features():
    """When tempo/key are out of range we don't overwrite — leaving librosa
    a clean slate to fill in later."""
    t = _fake_track("spotify:track:abc1234567890123456789")
    spotify = _FakeSpotify(
        {
            "abc1234567890123456789": {
                "id": "abc1234567890123456789",
                "tempo": 0,   # detection failure
                "key": -1,    # detection failure
                "mode": 1,
            }
        }
    )
    summary = await enrich_tracks_with_audio_features(
        spotify=spotify, tracks=[t]
    )
    assert summary["populated"] == 0
    assert t.bpm is None
    assert t.camelot_key is None


@pytest.mark.asyncio
async def test_enrich_swallows_spotify_api_error():
    """A Spotify outage on enrichment must NEVER block ingest — the helper
    returns a summary with received=0 instead of raising."""
    from shared.spotify_ingest.spotify_client import SpotifyAPIError

    class _BoomSpotify:
        async def get_audio_features_batch(self, ids):
            raise SpotifyAPIError("503 from spotify")

    t = _fake_track("spotify:track:abc1234567890123456789")
    summary = await enrich_tracks_with_audio_features(
        spotify=_BoomSpotify(), tracks=[t]
    )
    assert summary == {"requested": 1, "received": 0, "populated": 0}
    assert t.bpm is None

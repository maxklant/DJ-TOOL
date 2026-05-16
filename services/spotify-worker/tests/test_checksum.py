"""Checksum determinism + delta-detection semantics."""
from __future__ import annotations

from shared.spotify_ingest.checksum import checksum_from_snapshot, checksum_from_uris


def test_snapshot_passthrough():
    assert checksum_from_snapshot("snap-abc") == "snap-abc"


def test_blank_snapshot_returns_none():
    assert checksum_from_snapshot("") is None
    assert checksum_from_snapshot("   ") is None
    assert checksum_from_snapshot(None) is None


def test_uri_hash_deterministic():
    """Same input -> same output (deterministic-output rule from CLAUDE_RULES.md)."""
    uris = ["spotify:track:1", "spotify:track:2", "spotify:track:3"]
    assert checksum_from_uris(uris) == checksum_from_uris(uris)


def test_uri_hash_changes_on_reorder():
    """Reorder = new snapshot. Match Spotify's snapshot semantics."""
    a = checksum_from_uris(["spotify:track:1", "spotify:track:2"])
    b = checksum_from_uris(["spotify:track:2", "spotify:track:1"])
    assert a != b


def test_uri_hash_changes_on_addition():
    a = checksum_from_uris(["spotify:track:1"])
    b = checksum_from_uris(["spotify:track:1", "spotify:track:2"])
    assert a != b


def test_empty_iterator_produces_a_value():
    """An empty playlist is a valid state — the hash should be defined, just
    a constant for empty input."""
    assert checksum_from_uris([]) == checksum_from_uris(())

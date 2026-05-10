"""Every EVENT_SCHEMAS.md event has a Pydantic model and round-trips JSON cleanly."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

import pytest

from shared.queue.events import (
    EVENT_REGISTRY,
    BaseEvent,
    CandidateScored,
    DownloadCompleted,
    FingerprintCompleted,
    LibraryExported,
    MetadataEnriched,
    MixType,
    PlaylistImported,
    RetryScheduled,
    ReviewRequested,
    SearchCompleted,
    TrackDiscovered,
    TrackNormalized,
    ValidationCompleted,
    parse_event,
)


# Every event type referenced by EVENT_SCHEMAS.md must be in the registry. If
# this list grows, mirror it in EVENT_SCHEMAS.md (and bump the revision).
EXPECTED_EVENT_TYPES = {
    "playlist.imported",
    "track.discovered",
    "track.normalized",
    "search.completed",
    "candidate.scored",
    "download.completed",
    "validation.completed",
    "metadata.enriched",
    "fingerprint.completed",
    "library.exported",
    "retry.scheduled",
    "review.requested",
}


def test_registry_covers_every_event_schema():
    assert set(EVENT_REGISTRY.keys()) == EXPECTED_EVENT_TYPES


def test_stream_name_is_queue_prefixed():
    assert PlaylistImported.stream_name() == "queue:playlist.imported"
    assert TrackNormalized.stream_name() == "queue:track.normalized"


def _envelope(emitter: str = "test", lane: str = "hot") -> dict:
    return {
        "event_id": uuid4(),
        "emitted_at": datetime(2026, 5, 10, 12, 0, 0, tzinfo=timezone.utc),
        "emitter": emitter,
        "lane": lane,
    }


@pytest.mark.parametrize(
    "cls,payload",
    [
        (
            PlaylistImported,
            {
                "playlist_id": uuid4(),
                "spotify_id": "abc",
                "name": "n",
                "track_count": 1,
                "imported_at": datetime(2026, 5, 10, tzinfo=timezone.utc),
            },
        ),
        (
            TrackDiscovered,
            {
                "track_id": uuid4(),
                "playlist_id": uuid4(),
                "artist": "a",
                "title": "t",
                "duration_ms": 100,
                "spotify_uri": "spotify:x",
                "isrc": None,
            },
        ),
        (
            TrackNormalized,
            {
                "track_id": uuid4(),
                "normalized_query": "q",
                "mix_type": MixType.EXTENDED,
                "aliases": ["a"],
            },
        ),
        (
            SearchCompleted,
            {
                "track_id": uuid4(),
                "candidate_count": 3,
                "search_time_ms": 250,
            },
        ),
        (
            CandidateScored,
            {
                "track_id": uuid4(),
                "candidate_id": uuid4(),
                "score": 75.5,
                "confidence": 0.91,
                "decision": "auto",
                "gap_to_runner_up": 12.0,
            },
        ),
        (
            DownloadCompleted,
            {
                "track_id": uuid4(),
                "candidate_id": uuid4(),
                "path": "/x/y.flac",
                "filesize": 50_000_000,
                "hash_sha256": "f" * 64,
            },
        ),
        (
            ValidationCompleted,
            {
                "track_id": uuid4(),
                "stage": 1,
                "valid": True,
                "fake_flac": False,
                "spectral_cutoff_hz": 21_000,
                "bitrate": 1411,
                "suspicious": False,
                "reason": None,
            },
        ),
        (
            MetadataEnriched,
            {
                "track_id": uuid4(),
                "bpm": 128.0,
                "camelot_key": "8A",
                "waveform_path": "/wf/x.json",
                "waveform_generated": True,
            },
        ),
        (
            FingerprintCompleted,
            {
                "track_id": uuid4(),
                "chromaprint_hash": "abc",
                "duplicate_of_track_id": None,
                "kept": True,
            },
        ),
        (
            LibraryExported,
            {
                "track_id": uuid4(),
                "export_path": "/exp/x.flac",
                "exported_at": datetime(2026, 5, 10, tzinfo=timezone.utc),
            },
        ),
        (
            RetryScheduled,
            {
                "track_id": uuid4(),
                "stage": "search",
                "attempt": 1,
                "next_attempt_at": datetime(2026, 5, 10, 13, 0, 0, tzinfo=timezone.utc),
                "reason": "timeout",
            },
        ),
        (
            ReviewRequested,
            {
                "track_id": uuid4(),
                "candidate_ids": [uuid4(), uuid4()],
                "reason": "confidence_gap",
                "queued_at": datetime(2026, 5, 10, tzinfo=timezone.utc),
            },
        ),
    ],
)
def test_event_round_trip_via_json(cls: type[BaseEvent], payload: dict):
    event = cls(**_envelope(), **payload)
    raw = event.model_dump_json()
    parsed = parse_event(cls.EVENT_TYPE, raw)
    assert parsed == event
    assert parsed.EVENT_TYPE == cls.EVENT_TYPE


def test_parse_event_rejects_unknown_type():
    with pytest.raises(ValueError, match="unknown event type"):
        parse_event("not.a.real.event", "{}")


def test_extra_fields_rejected():
    payload = {
        **_envelope(),
        "playlist_id": uuid4(),
        "spotify_id": "abc",
        "name": "n",
        "track_count": 1,
        "imported_at": datetime(2026, 5, 10, tzinfo=timezone.utc),
        "unexpected_extra": "x",
    }
    with pytest.raises(Exception):
        PlaylistImported(**payload)

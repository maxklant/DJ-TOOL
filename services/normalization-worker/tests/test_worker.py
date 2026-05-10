"""End-to-end tests for the normalization-worker.

Exercises the chain's success criteria for the worker layer:
- Consume `track.discovered` → emit `track.normalized` round-trip.
- Update `tracks.normalized_name` and advance status to `normalized`.
- Idempotent on replay (same input event_id → no duplicate stream entries).
- Mix-type detection wired through to the emitted event.
- Inherits BaseWorker plumbing (gear-cap, retry, DLQ — already covered in
  shared/queue/tests/test_base_worker.py; here we only check the wiring).
"""
from __future__ import annotations

import json
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.worker import NORMALIZATION_NAMESPACE, NormalizationWorker, derive_normalized_event_id
from db.enums import TrackStatus
from db.models import Playlist, Track
from shared.queue.events import MixType, TrackNormalized, parse_event
from shared.queue.publisher import EventPublisher
from tests.conftest import make_track_discovered


# ---------------------------------------------------------------- DB seeding helper

async def _seed_track(
    session: AsyncSession,
    *,
    artist: str = "Deadmau5",
    title: str = "Strobe",
    spotify_uri: str = "spotify:track:abcDEF1234567890123456",
    duration_ms: int = 634_000,
) -> Track:
    """Insert one playlist + one track in DISCOVERED status. Commits via the
    test's outer SAVEPOINT so subsequent SELECTs in the same test see it."""
    playlist = Playlist(
        spotify_id=f"pl_{uuid4().hex[:12]}",
        name="Test Playlist",
        checksum="seed-checksum",
    )
    session.add(playlist)
    await session.flush()
    track = Track(
        playlist_id=playlist.id,
        artist=artist,
        title=title,
        duration_ms=duration_ms,
        spotify_uri=spotify_uri,
        isrc=None,
        status=TrackStatus.DISCOVERED,
    )
    session.add(track)
    await session.flush()
    await session.commit()  # release seed savepoint so handle() sees the row
    return track


# ---------------------------------------------------------------- determinism of event_id

def test_derive_event_id_is_deterministic() -> None:
    e1 = uuid4()
    a = derive_normalized_event_id(e1)
    b = derive_normalized_event_id(e1)
    assert a == b
    assert a != e1  # not the same as input


def test_derive_event_id_uses_uuid5_namespace() -> None:
    """Same namespace + name → same UUID. Confirms we are using uuid5 with the
    declared namespace constant (so a future refactor can't silently change
    the derivation and break downstream dedup)."""
    import uuid

    input_id = uuid.UUID("11111111-2222-3333-4444-555555555555")
    expected = uuid.uuid5(NORMALIZATION_NAMESPACE, f"track.normalized:{input_id}")
    assert derive_normalized_event_id(input_id) == expected


def test_derive_event_id_different_inputs_produce_different_outputs() -> None:
    a = derive_normalized_event_id(uuid4())
    b = derive_normalized_event_id(uuid4())
    assert a != b


# ---------------------------------------------------------------- end-to-end (DB + Redis)

@pytest.fixture
def worker(redis, clock, db_sessionmaker: async_sessionmaker[AsyncSession]) -> NormalizationWorker:
    return NormalizationWorker(
        redis,
        sessionmaker=db_sessionmaker,
        now=clock,
        gear_backoff_seconds=0,
    )


async def test_handle_emits_track_normalized_with_correct_payload(
    db_session, redis, worker
):
    track = await _seed_track(db_session, artist="Deadmau5", title="Strobe (Extended Mix)")
    event = make_track_discovered(
        track_id=track.id,
        playlist_id=track.playlist_id,
        artist="Deadmau5",
        title="Strobe (Extended Mix)",
    )

    await worker.handle(event)

    msgs = await redis.xrange("queue:track.normalized")
    assert len(msgs) == 1
    payload = json.loads(msgs[0][1]["payload"])
    assert payload["track_id"] == str(track.id)
    assert payload["normalized_query"] == "deadmau5 strobe extended mix"
    assert payload["mix_type"] == MixType.EXTENDED.value
    assert isinstance(payload["aliases"], list)
    assert 3 <= len(payload["aliases"]) <= 5
    assert payload["emitter"] == "normalization-worker"
    assert payload["lane"] == "hot"


async def test_handle_updates_db_normalized_name_and_status(db_session, redis, worker):
    track = await _seed_track(db_session, artist="Deadmau5", title="Strobe (Extended Mix)")
    event = make_track_discovered(
        track_id=track.id,
        playlist_id=track.playlist_id,
        artist="Deadmau5",
        title="Strobe (Extended Mix)",
    )
    await worker.handle(event)

    # Read back via a fresh session-scoped query (separate session in the same
    # outer transaction) to confirm the commit reached the test connection.
    result = await db_session.execute(select(Track).where(Track.id == track.id))
    refreshed = result.scalar_one()
    await db_session.refresh(refreshed)
    assert refreshed.normalized_name == "deadmau5 strobe extended mix"
    assert refreshed.status == TrackStatus.NORMALIZED


async def test_handle_event_payload_round_trips_through_track_normalized_model(
    db_session, redis, worker
):
    """`extra='forbid'` on BaseEvent guards against drift between model and emit."""
    track = await _seed_track(db_session, artist="Justice & Daft Punk", title="D.A.N.C.E.")
    event = make_track_discovered(
        track_id=track.id,
        playlist_id=track.playlist_id,
        artist="Justice & Daft Punk",
        title="D.A.N.C.E.",
    )
    await worker.handle(event)

    msgs = await redis.xrange("queue:track.normalized")
    parsed = parse_event("track.normalized", msgs[0][1]["payload"])
    assert isinstance(parsed, TrackNormalized)
    assert parsed.track_id == track.id
    assert parsed.normalized_query == "daft punk justice dance"
    assert parsed.mix_type is MixType.UNKNOWN


async def test_handle_idempotent_no_duplicate_stream_entries(
    db_session, redis, worker
):
    """Replay the same event twice. Same output event_id → downstream can dedup;
    DB ends up in the same state."""
    track = await _seed_track(db_session, artist="Deadmau5", title="Strobe")
    event = make_track_discovered(
        track_id=track.id,
        playlist_id=track.playlist_id,
        artist="Deadmau5",
        title="Strobe",
    )

    await worker.handle(event)
    await worker.handle(event)  # replay

    msgs = await redis.xrange("queue:track.normalized")
    payloads = [json.loads(fields["payload"]) for _id, fields in msgs]
    event_ids = {p["event_id"] for p in payloads}
    # Both emissions share the same event_id (uuid5 of input event_id), so
    # downstream consumers can ignore the duplicate via event_id dedup.
    assert len(event_ids) == 1
    assert event_ids.pop() == str(derive_normalized_event_id(event.event_id))


async def test_handle_for_radio_edit_title(db_session, redis, worker):
    track = await _seed_track(db_session, artist="Daft Punk", title="Get Lucky (Radio Edit)")
    event = make_track_discovered(
        track_id=track.id,
        playlist_id=track.playlist_id,
        artist="Daft Punk",
        title="Get Lucky (Radio Edit)",
    )
    await worker.handle(event)

    msgs = await redis.xrange("queue:track.normalized")
    payload = json.loads(msgs[0][1]["payload"])
    assert payload["mix_type"] == MixType.RADIO.value
    assert payload["normalized_query"] == "daft punk get lucky radio edit"


async def test_handle_for_remix_with_feat(db_session, redis, worker):
    track = await _seed_track(
        db_session, artist="Deadmau5", title="Strobe (feat. Sasha) (Eric Prydz Remix)"
    )
    event = make_track_discovered(
        track_id=track.id,
        playlist_id=track.playlist_id,
        artist="Deadmau5",
        title="Strobe (feat. Sasha) (Eric Prydz Remix)",
    )
    await worker.handle(event)

    msgs = await redis.xrange("queue:track.normalized")
    payload = json.loads(msgs[0][1]["payload"])
    assert payload["normalized_query"] == "deadmau5 strobe eric prydz remix"
    # Remixes are not a mix-type category in the spec — should be UNKNOWN.
    assert payload["mix_type"] == MixType.UNKNOWN.value


async def test_handle_raises_when_track_missing_from_db(db_session, redis, worker):
    """No DB row → raise. BaseWorker's retry path handles the rest."""
    event = make_track_discovered()  # random track_id never in DB
    with pytest.raises(LookupError):
        await worker.handle(event)


async def test_run_once_consumes_track_discovered_and_emits_track_normalized(
    db_session, redis, worker
):
    """Full BaseWorker round-trip: publish to queue:track.discovered, run_once,
    confirm queue:track.normalized has one entry and the message was acked."""
    track = await _seed_track(
        db_session, artist="Deadmau5", title="Strobe (Extended Mix)"
    )
    event = make_track_discovered(
        track_id=track.id,
        playlist_id=track.playlist_id,
        artist="Deadmau5",
        title="Strobe (Extended Mix)",
    )

    publisher = EventPublisher(redis)
    await publisher.publish(event)

    n = await worker.run_once()
    assert n == 1

    # Output stream has one entry with the right shape.
    out_msgs = await redis.xrange("queue:track.normalized")
    assert len(out_msgs) == 1
    payload = json.loads(out_msgs[0][1]["payload"])
    assert payload["normalized_query"] == "deadmau5 strobe extended mix"
    # Input message was acked (PEL empty).
    pending = await worker.consumer.read_pending(count=10)
    assert pending == []

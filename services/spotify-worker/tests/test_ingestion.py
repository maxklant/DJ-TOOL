"""End-to-end ingestion: real Postgres + fakeredis + FakeSpotifyClient.

Exercises the chain's success criteria:
- N tracks -> N track.discovered events.
- Re-import unchanged -> zero events.
- Multi-artist tracks: artist field is comma-joined.
- Snapshot change with new tracks: only the new tracks emit events.
"""
from __future__ import annotations

import json
from uuid import UUID

import pytest
from sqlalchemy import select

from shared.spotify_ingest.ingestion import PlaylistIngestionService, parse_playlist_id
from shared.spotify_ingest.spotify_client import PlaylistTooLarge
from db.models import Playlist, Track
from shared.queue.publisher import EventPublisher
from tests.conftest import FakeSpotifyClient, make_playlist_meta, make_track_item


# ---------------------------------------------------------------- parse_playlist_id

def test_parse_playlist_id_from_uri():
    assert (
        parse_playlist_id("spotify:playlist:37i9dQZF1DXcBWIGoYBM5M")
        == "37i9dQZF1DXcBWIGoYBM5M"
    )


def test_parse_playlist_id_from_share_url():
    assert (
        parse_playlist_id("https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M?si=x")
        == "37i9dQZF1DXcBWIGoYBM5M"
    )


def test_parse_playlist_id_bare_id():
    assert parse_playlist_id("37i9dQZF1DXcBWIGoYBM5M") == "37i9dQZF1DXcBWIGoYBM5M"


def test_parse_playlist_id_invalid_raises():
    with pytest.raises(ValueError):
        parse_playlist_id("not-a-spotify-id")


# ---------------------------------------------------------------- ingestion fixture

@pytest.fixture
def items_50():
    return [
        make_track_item(
            uri=f"spotify:track:{i:022d}",
            title=f"Track {i}",
            artists=[f"Artist {i}"],
            isrc=f"USXX{i:08d}",
        )
        for i in range(50)
    ]


@pytest.fixture
def playlist_meta_50():
    return make_playlist_meta(
        spotify_id="37i9dQZF1DXcBWIGoYBM5M",
        name="Today's Top Hits",
        snapshot_id="snap-v1",
        total=50,
    )


# ---------------------------------------------------------------- success criteria

async def test_first_import_emits_n_track_discovered_events(
    db_session, redis, items_50, playlist_meta_50
):
    """50 tracks -> 50 track.discovered + 1 playlist.imported."""
    spotify = FakeSpotifyClient(playlist_meta=playlist_meta_50, items=items_50)
    publisher = EventPublisher(redis)
    service = PlaylistIngestionService(spotify=spotify, publisher=publisher)

    result = await service.import_playlist(
        "37i9dQZF1DXcBWIGoYBM5M", session=db_session
    )
    await db_session.commit()

    assert result.snapshot_changed is True
    assert result.track_count == 50
    assert result.new_track_count == 50
    assert result.emitted_events == 51  # 1 playlist + 50 tracks

    # Track stream
    track_msgs = await redis.xrange("queue:track.discovered")
    assert len(track_msgs) == 50

    # Each event has the right shape
    payloads = [json.loads(fields["payload"]) for _id, fields in track_msgs]
    titles = {p["title"] for p in payloads}
    assert titles == {f"Track {i}" for i in range(50)}
    # Lane and emitter from envelope
    assert all(p["lane"] == "hot" for p in payloads)
    assert all(p["emitter"] == "spotify-worker" for p in payloads)

    # Playlist stream
    pl_msgs = await redis.xrange("queue:playlist.imported")
    assert len(pl_msgs) == 1
    pl_payload = json.loads(pl_msgs[0][1]["payload"])
    assert pl_payload["spotify_id"] == "37i9dQZF1DXcBWIGoYBM5M"
    assert pl_payload["track_count"] == 50

    # DB state matches
    db_tracks = (
        await db_session.execute(
            select(Track).where(Track.playlist_id == result.playlist_id)
        )
    ).scalars().all()
    assert len(db_tracks) == 50


async def test_reimport_unchanged_emits_zero_events(
    db_session, redis, items_50, playlist_meta_50
):
    """Success criterion: re-importing the same playlist emits zero events."""
    spotify = FakeSpotifyClient(playlist_meta=playlist_meta_50, items=items_50)
    publisher = EventPublisher(redis)
    service = PlaylistIngestionService(spotify=spotify, publisher=publisher)

    # First import populates Redis + DB.
    await service.import_playlist("37i9dQZF1DXcBWIGoYBM5M", session=db_session)
    await db_session.commit()
    await redis.flushall()  # zero-out streams so we can detect any new emissions

    # Second import on the *same* snapshot.
    result = await service.import_playlist(
        "37i9dQZF1DXcBWIGoYBM5M", session=db_session
    )

    assert result.snapshot_changed is False
    assert result.new_track_count == 0
    assert result.emitted_events == 0
    assert await redis.xlen("queue:playlist.imported") == 0
    assert await redis.xlen("queue:track.discovered") == 0


async def test_snapshot_change_emits_only_new_tracks(
    db_session, redis, items_50, playlist_meta_50
):
    """Per-track delta: change snapshot, add 5 new tracks. Only the 5 new ones emit."""
    spotify_v1 = FakeSpotifyClient(playlist_meta=playlist_meta_50, items=items_50)
    publisher = EventPublisher(redis)
    service = PlaylistIngestionService(spotify=spotify_v1, publisher=publisher)

    # First import.
    await service.import_playlist("37i9dQZF1DXcBWIGoYBM5M", session=db_session)
    await db_session.commit()
    await redis.flushall()

    # Snapshot v2 with 5 new tracks appended.
    new_items = [
        make_track_item(
            uri=f"spotify:track:NEW{i:019d}",
            title=f"New Track {i}",
            artists=[f"New Artist {i}"],
        )
        for i in range(5)
    ]
    items_v2 = items_50 + new_items
    meta_v2 = make_playlist_meta(
        spotify_id="37i9dQZF1DXcBWIGoYBM5M",
        name="Today's Top Hits",
        snapshot_id="snap-v2",
        total=55,
    )
    spotify_v2 = FakeSpotifyClient(playlist_meta=meta_v2, items=items_v2)
    service_v2 = PlaylistIngestionService(spotify=spotify_v2, publisher=publisher)
    result = await service_v2.import_playlist(
        "37i9dQZF1DXcBWIGoYBM5M", session=db_session
    )
    await db_session.commit()

    assert result.snapshot_changed is True
    assert result.track_count == 55
    assert result.new_track_count == 5
    # 1 playlist.imported + 5 track.discovered
    assert await redis.xlen("queue:playlist.imported") == 1
    assert await redis.xlen("queue:track.discovered") == 5

    msgs = await redis.xrange("queue:track.discovered")
    payloads = [json.loads(fields["payload"]) for _id, fields in msgs]
    titles = {p["title"] for p in payloads}
    assert titles == {f"New Track {i}" for i in range(5)}


async def test_multi_artist_track_emits_comma_joined_artist(db_session, redis):
    """Success criterion: multi-artist tracks join all artists with ', '."""
    item = make_track_item(
        uri="spotify:track:00000000000000000000Mu",
        title="Get Lucky",
        artists=["Daft Punk", "Pharrell Williams", "Nile Rodgers"],
        isrc="FRXX12345678",
    )
    meta = make_playlist_meta(
        spotify_id="37i9dQZF1DXcBWIGoYBM5N",
        name="Multi-Artist Test",
        snapshot_id="snap",
        total=1,
    )
    spotify = FakeSpotifyClient(playlist_meta=meta, items=[item])
    publisher = EventPublisher(redis)
    service = PlaylistIngestionService(spotify=spotify, publisher=publisher)

    await service.import_playlist("37i9dQZF1DXcBWIGoYBM5N", session=db_session)
    await db_session.commit()

    msgs = await redis.xrange("queue:track.discovered")
    assert len(msgs) == 1
    payload = json.loads(msgs[0][1]["payload"])
    assert payload["artist"] == "Daft Punk, Pharrell Williams, Nile Rodgers"

    # And the DB row has the same value.
    track = (
        await db_session.execute(select(Track).where(Track.title == "Get Lucky"))
    ).scalar_one()
    assert track.artist == "Daft Punk, Pharrell Williams, Nile Rodgers"


async def test_skipped_items_do_not_create_tracks_or_events(db_session, redis):
    """Local files, podcasts, and removed tracks must be filtered before persistence."""
    items = [
        make_track_item(uri="spotify:track:keep", title="A", artists=["x"]),
        {"track": None},  # removed
        make_track_item(
            uri="spotify:local:skip", title="loc", artists=["y"], is_local=True
        ),
        make_track_item(
            uri="spotify:episode:skip", title="pod", artists=["z"], type_="episode"
        ),
    ]
    meta = make_playlist_meta(
        spotify_id="37i9dQZF1DXcBWIGoYBM5O",
        name="Mixed",
        snapshot_id="snap",
        total=4,
    )
    spotify = FakeSpotifyClient(playlist_meta=meta, items=items)
    publisher = EventPublisher(redis)
    service = PlaylistIngestionService(spotify=spotify, publisher=publisher)

    result = await service.import_playlist(
        "37i9dQZF1DXcBWIGoYBM5O", session=db_session
    )
    await db_session.commit()
    assert result.new_track_count == 1
    assert await redis.xlen("queue:track.discovered") == 1


async def test_size_cap_raises(db_session, redis):
    """2,501 items > MAX_PLAYLIST_TRACKS=2,500 -> PlaylistTooLarge."""
    too_many = [
        make_track_item(
            uri=f"spotify:track:{i:022d}", title=f"T{i}", artists=[f"A{i}"]
        )
        for i in range(2_501)
    ]
    meta = make_playlist_meta(
        spotify_id="37i9dQZF1DXcBWIGoYBM5P",
        name="Huge",
        snapshot_id="snap",
        total=2_501,
    )
    spotify = FakeSpotifyClient(playlist_meta=meta, items=too_many)
    publisher = EventPublisher(redis)
    service = PlaylistIngestionService(spotify=spotify, publisher=publisher)

    with pytest.raises(PlaylistTooLarge):
        await service.import_playlist(
            "37i9dQZF1DXcBWIGoYBM5P", session=db_session
        )


async def test_event_payload_matches_track_discovered_schema(
    db_session, redis, items_50, playlist_meta_50
):
    """The published payload must round-trip through TrackDiscovered (extra='forbid'
    on BaseEvent guards against drift between the model and the publish call)."""
    from shared.queue.events import parse_event

    spotify = FakeSpotifyClient(playlist_meta=playlist_meta_50, items=items_50)
    publisher = EventPublisher(redis)
    service = PlaylistIngestionService(spotify=spotify, publisher=publisher)
    await service.import_playlist("37i9dQZF1DXcBWIGoYBM5M", session=db_session)
    await db_session.commit()

    msgs = await redis.xrange("queue:track.discovered")
    for _id, fields in msgs:
        event = parse_event("track.discovered", fields["payload"])
        assert event.emitter == "spotify-worker"
        assert event.lane == "hot"
        assert isinstance(event.track_id, UUID)
        assert isinstance(event.playlist_id, UUID)

    pl_msgs = await redis.xrange("queue:playlist.imported")
    for _id, fields in pl_msgs:
        event = parse_event("playlist.imported", fields["payload"])
        assert event.spotify_id == "37i9dQZF1DXcBWIGoYBM5M"
        assert event.track_count == 50


async def test_playlist_row_persists_with_snapshot_as_checksum(
    db_session, redis, items_50, playlist_meta_50
):
    spotify = FakeSpotifyClient(playlist_meta=playlist_meta_50, items=items_50)
    publisher = EventPublisher(redis)
    service = PlaylistIngestionService(spotify=spotify, publisher=publisher)
    result = await service.import_playlist(
        "37i9dQZF1DXcBWIGoYBM5M", session=db_session
    )
    await db_session.commit()

    pl = (
        await db_session.execute(
            select(Playlist).where(Playlist.id == result.playlist_id)
        )
    ).scalar_one()
    assert pl.checksum == "snap-v1"
    assert pl.spotify_id == "37i9dQZF1DXcBWIGoYBM5M"

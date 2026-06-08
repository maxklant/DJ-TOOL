"""End-to-end tests for the search-worker.

Exercises every success criterion from the chain prompt:
  - A test track produces ≥1 candidate per query that returns results (mocked).
  - Cache hit on identical query within TTL.
  - Duplicate-collapse correctly merges candidates with same uploader+filename.
  - Timeout enforced (no test takes >30s for a hung mock).

Plus the BaseWorker wiring (PEL drain, ack on success) via a single
`run_once()` round-trip from `queue:track.normalized` → `queue:search.completed`.
"""
from __future__ import annotations

import asyncio
import json
import time
import uuid
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.cache import SearchCache, cache_key
from app.worker import (
    EARLY_STOP_RESULT_COUNT,
    SEARCH_NAMESPACE,
    SearchWorker,
    derive_search_event_id,
    infer_codec,
)
from db.enums import TrackStatus
from db.models import Candidate, Playlist, Track
from shared.queue.events import MixType, SearchCompleted, parse_event
from shared.queue.publisher import EventPublisher
from tests.conftest import (
    HangingSlskdClient,
    StubSlskdClient,
    make_slskd_file,
    make_track_normalized,
)


# ---------------------------------------------------------------- DB seeding helper

async def _seed_track(
    session: AsyncSession,
    *,
    artist: str = "Deadmau5",
    title: str = "Strobe (Extended Mix)",
    spotify_uri: str = "spotify:track:abcDEF1234567890123456",
    duration_ms: int = 634_000,
    status: TrackStatus = TrackStatus.NORMALIZED,
) -> Track:
    """Insert one playlist + one track in NORMALIZED status. Commits via the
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
        normalized_name="deadmau5 strobe extended mix",
        status=status,
    )
    session.add(track)
    await session.flush()
    await session.commit()  # release seed savepoint so handle() sees the row
    return track


# ---------------------------------------------------------------- determinism of event_id

def test_derive_event_id_is_deterministic() -> None:
    e1 = uuid4()
    a = derive_search_event_id(e1)
    b = derive_search_event_id(e1)
    assert a == b
    assert a != e1


def test_derive_event_id_uses_uuid5_namespace() -> None:
    input_id = UUID("11111111-2222-3333-4444-555555555555")
    expected = uuid.uuid5(SEARCH_NAMESPACE, f"search.completed:{input_id}")
    assert derive_search_event_id(input_id) == expected


def test_derive_event_id_different_inputs_produce_different_outputs() -> None:
    a = derive_search_event_id(uuid4())
    b = derive_search_event_id(uuid4())
    assert a != b


# ---------------------------------------------------------------- codec inference

def test_infer_codec_handles_known_extensions():
    assert infer_codec("track.flac") == "flac"
    assert infer_codec("Track.FLAC") == "flac"
    assert infer_codec("track.mp3") == "mp3"
    assert infer_codec("track.m4a") == "aac"
    assert infer_codec("track.wav") == "wav"
    assert infer_codec("track.opus") == "ogg"
    assert infer_codec("track.unknown") is None
    assert infer_codec("") is None


# ---------------------------------------------------------------- worker fixture

@pytest.fixture
def slskd_stub() -> StubSlskdClient:
    return StubSlskdClient()


@pytest.fixture
def worker(redis, clock, ms_clock, slskd_stub, db_sessionmaker):
    return SearchWorker(
        redis,
        slskd=slskd_stub,
        sessionmaker=db_sessionmaker,
        now=clock,
        clock_ms=ms_clock,
        per_query_timeout_s=0.05,  # tight timeout so hung-mock tests are fast
        gear_backoff_seconds=0,
    )


# ---------------------------------------------------------------- core behavior

async def test_handle_emits_search_completed_with_correct_envelope(
    db_session, redis, worker, slskd_stub
):
    track = await _seed_track(db_session)
    event = make_track_normalized(track_id=track.id)
    # Seed query #1 with a single result so we know there are candidates.
    slskd_stub.set(
        "deadmau5 strobe",
        [make_slskd_file()],
    )

    await worker.handle(event)

    msgs = await redis.xrange("queue:search.completed")
    assert len(msgs) == 1
    payload = json.loads(msgs[0][1]["payload"])
    assert payload["track_id"] == str(track.id)
    assert payload["candidate_count"] >= 1
    assert payload["emitter"] == "search-worker"
    assert payload["lane"] == "hot"
    assert payload["event_id"] == str(derive_search_event_id(event.event_id))


async def test_handle_advances_track_status_to_searching(db_session, redis, worker, slskd_stub):
    track = await _seed_track(db_session)
    event = make_track_normalized(track_id=track.id)
    slskd_stub.set("deadmau5 strobe", [make_slskd_file()])

    await worker.handle(event)

    await db_session.refresh(track)
    assert track.status == TrackStatus.SEARCHING


async def test_handle_persists_candidates_with_uploader_filename_bitrate_codec(
    db_session, redis, worker, slskd_stub
):
    """A test track produces ≥1 candidate per query that returns results."""
    track = await _seed_track(db_session)
    event = make_track_normalized(track_id=track.id)
    slskd_stub.set(
        "deadmau5 strobe",
        [
            make_slskd_file(
                uploader="good_uploader",
                filename="Deadmau5 - Strobe (Extended Mix).flac",
            )
        ],
    )
    slskd_stub.set(
        "deadmau5 strobe FLAC",
        [
            make_slskd_file(
                uploader="other",
                filename="Deadmau5 - Strobe (Club Mix).mp3",
                bitrate=320,
            )
        ],
    )

    await worker.handle(event)

    rows = (await db_session.execute(select(Candidate).where(Candidate.track_id == track.id))).scalars().all()
    assert len(rows) == 2
    by_filename = {r.filename: r for r in rows}
    flac = by_filename["Deadmau5 - Strobe (Extended Mix).flac"]
    assert flac.uploader == "good_uploader"
    assert flac.codec == "flac"
    assert flac.bitrate is None
    assert flac.size == 50_000_000  # make_slskd_file default; slskd-reported
    assert flac.score == 0  # scoring-worker fills in later
    assert flac.confidence == pytest.approx(0.0)
    mp3 = by_filename["Deadmau5 - Strobe (Club Mix).mp3"]
    assert mp3.codec == "mp3"
    assert mp3.bitrate == 320
    assert mp3.size == 50_000_000


async def test_handle_runs_all_queries_when_below_early_stop(
    db_session, redis, worker, slskd_stub
):
    """No early-stop fires when each query returns at most one result and
    the cumulative pool stays below the threshold. Per the 2026-06-07
    multi-alias expansion the worker fires the primary's suffix set plus
    each alias bare. Order is no longer asserted — queries run in parallel
    via asyncio.as_completed."""
    track = await _seed_track(db_session)
    event = make_track_normalized(track_id=track.id)
    # Only seed one query with a result; the rest return empty.
    slskd_stub.set("deadmau5 strobe", [make_slskd_file()])

    await worker.handle(event)

    calls = set(slskd_stub.calls)
    # Primary "deadmau5 strobe" with bare/FLAC/Extended suffixes
    # + canonical alias "deadmau5 strobe extended mix"
    # + reverse "strobe deadmau5"
    # + title-only "strobe"
    expected = {
        "deadmau5 strobe",
        "deadmau5 strobe FLAC",
        "deadmau5 strobe Extended",
        "deadmau5 strobe extended mix",
        "strobe deadmau5",
        "strobe",
    }
    assert calls == expected
    assert len(slskd_stub.calls) == len(expected)


async def test_handle_caches_search_results_in_redis_with_ttl(
    db_session, redis, worker, slskd_stub
):
    """After handle(), every query's response should be cached. TTL must be
    set (so the 24h policy is enforced by Redis)."""
    track = await _seed_track(db_session)
    event = make_track_normalized(track_id=track.id)
    slskd_stub.set("deadmau5 strobe", [make_slskd_file()])

    await worker.handle(event)

    # The query we seeded must have a populated cache entry with TTL.
    key = cache_key("deadmau5 strobe")
    assert (await redis.type(key)) == "hash"
    ttl = await redis.ttl(key)
    assert ttl > 0


async def test_second_run_hits_cache_and_skips_slskd(
    db_session, redis, worker, slskd_stub
):
    """Cache hit on identical query within TTL — the second handle() call
    should not increment slskd's call count for queries cached from the
    first call."""
    track = await _seed_track(db_session)
    event = make_track_normalized(track_id=track.id)
    slskd_stub.set("deadmau5 strobe", [make_slskd_file()])

    await worker.handle(event)
    calls_after_first = len(slskd_stub.calls)
    assert calls_after_first == 6  # primary 3 + canonical + reverse + title

    # Run a different (but identical-aliases) event — same queries.
    event2 = make_track_normalized(track_id=track.id)
    await worker.handle(event2)

    # The second run should not hit slskd at all; every query was cached.
    assert len(slskd_stub.calls) == calls_after_first


async def test_duplicate_collapse_merges_same_uploader_filename_across_queries(
    db_session, redis, worker, slskd_stub
):
    """The same FLAC file surfaced by two different queries should produce
    one candidate row, not two."""
    track = await _seed_track(db_session)
    event = make_track_normalized(track_id=track.id)
    shared_file = make_slskd_file(
        uploader="dup_uploader",
        filename="Strobe.flac",
    )
    slskd_stub.set("deadmau5 strobe", [shared_file])
    slskd_stub.set("deadmau5 strobe FLAC", [shared_file])

    await worker.handle(event)

    rows = (await db_session.execute(select(Candidate).where(Candidate.track_id == track.id))).scalars().all()
    assert len(rows) == 1
    assert rows[0].uploader == "dup_uploader"
    assert rows[0].filename == "Strobe.flac"
    assert rows[0].codec == "flac"

    # And search.completed reports the post-dedup count.
    msgs = await redis.xrange("queue:search.completed")
    payload = json.loads(msgs[0][1]["payload"])
    assert payload["candidate_count"] == 1


async def test_handle_enforces_per_query_timeout(
    db_session, redis, clock, ms_clock, db_sessionmaker
):
    """A hung slskd client must not block the worker. The per-query timeout
    is enforced via asyncio.wait_for — the test uses a tiny timeout (0.05s
    in the fixture) so the whole assertion takes ≪1s, not 30s."""
    track = await _seed_track(db_session)
    event = make_track_normalized(track_id=track.id)

    hanging = HangingSlskdClient()
    worker = SearchWorker(
        redis,
        slskd=hanging,
        sessionmaker=db_sessionmaker,
        now=clock,
        clock_ms=ms_clock,
        per_query_timeout_s=0.05,
        gear_backoff_seconds=0,
    )

    t0 = time.monotonic()
    await worker.handle(event)
    elapsed = time.monotonic() - t0

    # 5 queries × 0.05s ≈ 0.25s plus overhead. Well below the 30s budget.
    # Note: the wait_for around the inner client uses 10× the inner timeout,
    # so the absolute ceiling is per_query_timeout_s × 10 = 0.5s per query
    # but the inner timeout fires first.
    assert elapsed < 5.0
    # No candidates persisted, but the event still emitted with count=0.
    msgs = await redis.xrange("queue:search.completed")
    payload = json.loads(msgs[0][1]["payload"])
    assert payload["candidate_count"] == 0


async def test_handle_event_payload_round_trips_through_search_completed_model(
    db_session, redis, worker, slskd_stub
):
    """`extra='forbid'` on BaseEvent guards against drift between model and
    emit. parse_event() must succeed against the live payload."""
    track = await _seed_track(db_session)
    event = make_track_normalized(track_id=track.id)
    slskd_stub.set("deadmau5 strobe", [make_slskd_file()])

    await worker.handle(event)

    msgs = await redis.xrange("queue:search.completed")
    parsed = parse_event("search.completed", msgs[0][1]["payload"])
    assert isinstance(parsed, SearchCompleted)
    assert parsed.track_id == track.id
    assert parsed.candidate_count >= 1


async def test_handle_idempotent_replay_keeps_same_event_id(
    db_session, redis, worker, slskd_stub
):
    """Replay the same input event. Both emissions share the same event_id
    (uuid5 of input), so downstream consumers can dedup."""
    track = await _seed_track(db_session)
    event = make_track_normalized(track_id=track.id)
    slskd_stub.set("deadmau5 strobe", [make_slskd_file()])

    await worker.handle(event)
    await worker.handle(event)  # replay

    msgs = await redis.xrange("queue:search.completed")
    payloads = [json.loads(fields["payload"]) for _id, fields in msgs]
    event_ids = {p["event_id"] for p in payloads}
    assert len(event_ids) == 1
    assert event_ids.pop() == str(derive_search_event_id(event.event_id))


async def test_handle_raises_when_track_missing_from_db(db_session, redis, worker):
    """No DB row → raise LookupError. BaseWorker's retry path handles the rest."""
    event = make_track_normalized()  # random track_id never in DB
    with pytest.raises(LookupError):
        await worker.handle(event)


async def test_handle_raises_slskd_not_connected_when_logged_out(
    db_session, redis, clock, ms_clock, db_sessionmaker,
):
    """When slskd reports `isLoggedIn=false`, the worker must raise
    SlskdNotConnected BEFORE touching the DB. Otherwise a slskd↔Soulseek
    disconnect window silently drops every in-flight track to failed_review."""
    from app.slskd_client import SlskdNotConnected

    track = await _seed_track(db_session)
    event = make_track_normalized(track_id=track.id)

    stub = StubSlskdClient(logged_in=False)
    offline_worker = SearchWorker(
        redis,
        slskd=stub,
        sessionmaker=db_sessionmaker,
        now=clock,
        clock_ms=ms_clock,
        per_query_timeout_s=0.05,
        gear_backoff_seconds=0,
    )

    with pytest.raises(SlskdNotConnected):
        await offline_worker.handle(event)

    # Critical: status MUST remain NORMALIZED so the retry can pick it up.
    await db_session.refresh(track)
    assert track.status == TrackStatus.NORMALIZED
    # And no queries were ever fired.
    assert stub.calls == []
    # And no search.completed was emitted.
    msgs = await redis.xrange("queue:search.completed")
    assert msgs == []


async def test_handle_records_search_time_ms(
    db_session, redis, worker, slskd_stub, ms_clock
):
    """`search_time_ms` is computed from the injected millis clock — we
    advance it via the stub during the call to assert the wiring."""
    track = await _seed_track(db_session)
    event = make_track_normalized(track_id=track.id)

    # Make each query advance the millis clock by 25ms when called.
    base_search = slskd_stub.search

    async def timed_search(query: str, *, timeout_s: float = 30.0):
        ms_clock.advance_ms(25)
        return await base_search(query, timeout_s=timeout_s)

    slskd_stub.search = timed_search  # type: ignore[assignment]
    slskd_stub.set("deadmau5 strobe", [make_slskd_file()])

    await worker.handle(event)

    msgs = await redis.xrange("queue:search.completed")
    payload = json.loads(msgs[0][1]["payload"])
    # 5 queries × 25ms = 125ms minimum.
    assert payload["search_time_ms"] >= 125


async def test_run_once_consumes_track_normalized_and_emits_search_completed(
    db_session, redis, worker, slskd_stub
):
    """Full BaseWorker round-trip: publish to queue:track.normalized,
    run_once, confirm queue:search.completed has one entry and the input
    message was acked."""
    track = await _seed_track(db_session)
    event = make_track_normalized(track_id=track.id)
    slskd_stub.set("deadmau5 strobe", [make_slskd_file()])

    publisher = EventPublisher(redis)
    await publisher.publish(event)

    n = await worker.run_once()
    assert n == 1

    out_msgs = await redis.xrange("queue:search.completed")
    assert len(out_msgs) == 1
    payload = json.loads(out_msgs[0][1]["payload"])
    assert payload["track_id"] == str(track.id)
    # Input message was acked (PEL empty).
    pending = await worker.consumer.read_pending(count=10)
    assert pending == []


async def test_early_stop_cancels_in_flight_queries(
    db_session, redis, db_sessionmaker
):
    """One query returns >EARLY_STOP_RESULT_COUNT fast; the other 8 hang.

    Under parallel `as_completed`, the fast one completes first, pool
    exceeds threshold, the loop breaks, and the 8 hangers are cancelled.
    If the cancel didn't work, this test would hang for 3600 s.
    """
    import asyncio as _asyncio
    from app.slskd_client import SlskdFile

    class _FastOneStub:
        """Returns canned files for ONE query, hangs forever for any other.

        Records every call. `awoke` counts how many of the hang paths actually
        executed past their sleep — should be 0 because the loop breaks
        before any hang resolves naturally.
        """

        def __init__(self, fast_query: str, fast_files: list[SlskdFile]) -> None:
            self._fast_query = fast_query
            self._fast_files = fast_files
            self.calls: list[str] = []
            self.awoke: int = 0

        async def is_server_logged_in(self) -> bool:
            return True

        async def search(self, query: str, *, timeout_s: float = 30.0) -> list[SlskdFile]:
            self.calls.append(query)
            if query == self._fast_query:
                return list(self._fast_files)
            # Hang until cancelled — never returns by itself.
            await _asyncio.sleep(3600)
            self.awoke += 1
            return []

    track = await _seed_track(db_session)
    event = make_track_normalized(track_id=track.id)
    fast_query = "deadmau5 strobe"
    many = [
        make_slskd_file(
            uploader=f"uploader_{i}",
            filename=f"Strobe_{i}.flac",
        )
        for i in range(EARLY_STOP_RESULT_COUNT + 2)
    ]

    stub = _FastOneStub(fast_query=fast_query, fast_files=many)
    worker = SearchWorker(
        redis,
        slskd=stub,
        sessionmaker=db_sessionmaker,
        per_query_timeout_s=5.0,
    )
    await worker.start()

    await _asyncio.wait_for(worker.handle(event), timeout=5.0)

    # All queries were initiated (6 under the 2026-06-07 multi-alias plan:
    # primary x 3 suffixes + canonical alias + reverse + title-only).
    assert len(stub.calls) == 6
    # None of the hang-path queries got past their sleep — early-stop cancelled
    # them before they could complete naturally.
    assert stub.awoke == 0

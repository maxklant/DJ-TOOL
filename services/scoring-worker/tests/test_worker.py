"""End-to-end tests for the scoring-worker.

Exercises every success criterion from the chain prompt:
  - Score every candidate row for a track and persist score+confidence.
  - Route to auto / review / reject correctly per DOMAIN_RULES thresholds.
  - Determinism: rerun on the same input → identical output (same event_id,
    same scores).
  - BaseWorker wiring (PEL drain, ack on success) via a single `run_once()`
    round-trip from `queue:search.completed` → `queue:candidate.scored` or
    `queue:review.requested`.
"""
from __future__ import annotations

import json
import uuid
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.worker import (
    SCORING_NAMESPACE,
    ScoringWorker,
    derive_event_id,
)
from db.enums import TrackStatus
from db.models import Candidate, Playlist, Track, UploaderReputation
from shared.queue.events import (
    CandidateScored,
    MixType,
    ReviewRequested,
    parse_event,
)
from shared.queue.publisher import EventPublisher
from tests.conftest import make_search_completed


# ---------------------------------------------------------------- DB seeding

async def _seed_track(
    session: AsyncSession,
    *,
    artist: str = "Deadmau5",
    title: str = "Strobe (Extended Mix)",
    spotify_uri: str = "spotify:track:abcDEF1234567890123456",
    duration_ms: int = 634_000,
    status: TrackStatus = TrackStatus.SEARCHING,
) -> Track:
    """Insert one playlist + one track in SEARCHING status (the state the
    search-worker leaves the track in before scoring takes over)."""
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
    await session.commit()
    return track


async def _seed_candidate(
    session: AsyncSession,
    *,
    track_id: UUID,
    uploader: str = "good_uploader",
    filename: str = "Deadmau5 - Strobe (Extended Mix).flac",
    bitrate: int | None = None,
    codec: str | None = "flac",
) -> Candidate:
    """Insert a candidate row in the post-search state (score=0, confidence=0.0).
    The scoring-worker will overwrite both."""
    c = Candidate(
        track_id=track_id,
        uploader=uploader,
        filename=filename,
        bitrate=bitrate,
        codec=codec,
        score=0,
        confidence=0.0,
        source="slskd",
    )
    session.add(c)
    await session.flush()
    await session.commit()
    return c


async def _seed_uploader_trust(
    session: AsyncSession, *, uploader_name: str, trust_score: float
) -> UploaderReputation:
    rep = UploaderReputation(
        uploader_name=uploader_name,
        trust_score=trust_score,
    )
    session.add(rep)
    await session.flush()
    await session.commit()
    return rep


# ---------------------------------------------------------------- event_id derivation

def test_derive_event_id_is_deterministic() -> None:
    input_id = uuid4()
    a = derive_event_id("candidate.scored", input_id)
    b = derive_event_id("candidate.scored", input_id)
    assert a == b
    assert a != input_id


def test_derive_event_id_uses_uuid5_namespace() -> None:
    input_id = UUID("11111111-2222-3333-4444-555555555555")
    expected = uuid.uuid5(SCORING_NAMESPACE, f"candidate.scored:{input_id}")
    assert derive_event_id("candidate.scored", input_id) == expected


def test_derive_event_id_distinguishes_output_event_type() -> None:
    """Same input event but different output event_types produce different
    event_ids (so `candidate.scored` and `review.requested` derived from the
    same `search.completed` are not confused)."""
    input_id = uuid4()
    cs = derive_event_id("candidate.scored", input_id)
    rr = derive_event_id("review.requested", input_id)
    assert cs != rr


def test_derive_event_id_different_inputs_produce_different_outputs() -> None:
    a = derive_event_id("candidate.scored", uuid4())
    b = derive_event_id("candidate.scored", uuid4())
    assert a != b


# ---------------------------------------------------------------- worker fixture

@pytest.fixture
def worker(redis, clock, db_sessionmaker):
    return ScoringWorker(
        redis,
        sessionmaker=db_sessionmaker,
        now=clock,
        gear_backoff_seconds=0,
    )


# ---------------------------------------------------------------- core behavior

async def test_handle_raises_when_track_missing_from_db(redis, worker):
    """No DB row → raise LookupError. BaseWorker's retry path handles the rest."""
    event = make_search_completed()  # random track_id never in DB
    with pytest.raises(LookupError):
        await worker.handle(event)


async def test_handle_persists_score_and_confidence_to_every_candidate(
    db_session, redis, worker
):
    """Every candidate row owned by the track gets score+confidence updated."""
    track = await _seed_track(db_session)
    c1 = await _seed_candidate(
        db_session,
        track_id=track.id,
        filename="Deadmau5 - Strobe (Extended Mix).flac",
        codec="flac",
    )
    c2 = await _seed_candidate(
        db_session,
        track_id=track.id,
        uploader="other",
        filename="Deadmau5 - Strobe (Club Mix).mp3",
        codec="mp3",
        bitrate=320,
    )
    event = make_search_completed(track_id=track.id)

    await worker.handle(event)

    rows = (
        await db_session.execute(
            select(Candidate)
            .where(Candidate.track_id == track.id)
            .order_by(Candidate.uploader)
            .execution_options(populate_existing=True)
        )
    ).scalars().all()
    assert len(rows) == 2
    for r in rows:
        assert r.score > 0  # both candidates score
        assert r.confidence >= 0.0


async def test_handle_advances_track_status_to_scored(db_session, redis, worker):
    track = await _seed_track(db_session)
    await _seed_candidate(db_session, track_id=track.id)
    event = make_search_completed(track_id=track.id)

    await worker.handle(event)

    await db_session.refresh(track)
    assert track.status == TrackStatus.SCORED


async def test_handle_emits_candidate_scored_for_auto_decision(
    db_session, redis, worker
):
    """Extended FLAC solo candidate → auto, candidate.scored emitted."""
    track = await _seed_track(db_session)
    cand = await _seed_candidate(
        db_session,
        track_id=track.id,
        filename="Deadmau5 - Strobe (Extended Mix).flac",
        codec="flac",
    )
    event = make_search_completed(track_id=track.id)

    await worker.handle(event)

    cs_msgs = await redis.xrange("queue:candidate.scored")
    rr_msgs = await redis.xrange("queue:review.requested")
    assert len(cs_msgs) == 1
    assert len(rr_msgs) == 0
    payload = json.loads(cs_msgs[0][1]["payload"])
    assert payload["track_id"] == str(track.id)
    assert payload["candidate_id"] == str(cand.id)
    assert payload["decision"] == "auto"
    assert payload["score"] == 150.0  # 100 (Extended) + 50 (FLAC)
    assert payload["emitter"] == "scoring-worker"
    assert payload["lane"] == "hot"


async def test_handle_emits_candidate_scored_with_reject_when_score_too_low(
    db_session, redis, worker
):
    """Only candidate is a Radio Edit 320 against an Extended track → score = 0,
    decision = reject."""
    track = await _seed_track(db_session, title="Strobe (Extended Mix)")
    cand = await _seed_candidate(
        db_session,
        track_id=track.id,
        filename="Some Artist - Strobe (Radio Edit).mp3",
        codec="mp3",
        bitrate=320,
    )
    event = make_search_completed(track_id=track.id)

    await worker.handle(event)

    cs_msgs = await redis.xrange("queue:candidate.scored")
    assert len(cs_msgs) == 1
    payload = json.loads(cs_msgs[0][1]["payload"])
    assert payload["decision"] == "reject"
    assert payload["candidate_id"] == str(cand.id)


async def test_handle_emits_review_requested_when_gap_below_g_auto(
    db_session, redis, worker
):
    """Two strong candidates with small score gap → review.requested with
    candidate_ids = ranked-order ids."""
    track = await _seed_track(db_session, title="Strobe (Extended Mix)")
    # Original FLAC = 130, Club FLAC = 120, gap = 10 < 25 → review.
    c1 = await _seed_candidate(
        db_session,
        track_id=track.id,
        uploader="u1",
        filename="Deadmau5 - Strobe (Original Mix).flac",
        codec="flac",
    )
    c2 = await _seed_candidate(
        db_session,
        track_id=track.id,
        uploader="u2",
        filename="Deadmau5 - Strobe (Club Mix).flac",
        codec="flac",
    )
    event = make_search_completed(track_id=track.id)

    await worker.handle(event)

    cs_msgs = await redis.xrange("queue:candidate.scored")
    rr_msgs = await redis.xrange("queue:review.requested")
    assert len(cs_msgs) == 0
    assert len(rr_msgs) == 1
    payload = json.loads(rr_msgs[0][1]["payload"])
    assert payload["track_id"] == str(track.id)
    assert payload["reason"] == "confidence_gap"
    assert set(payload["candidate_ids"]) == {str(c1.id), str(c2.id)}
    # Winner (Original) listed first.
    assert payload["candidate_ids"][0] == str(c1.id)


async def test_handle_emits_review_requested_failed_when_no_candidates(
    db_session, redis, worker
):
    """search.completed with candidate_count=0 / no rows → review.requested with
    reason=failed_review and track advances to FAILED_REVIEW."""
    track = await _seed_track(db_session)
    # No candidates seeded.
    event = make_search_completed(track_id=track.id, candidate_count=0)

    await worker.handle(event)

    rr_msgs = await redis.xrange("queue:review.requested")
    assert len(rr_msgs) == 1
    payload = json.loads(rr_msgs[0][1]["payload"])
    assert payload["reason"] == "failed_review"
    assert payload["candidate_ids"] == []
    await db_session.refresh(track)
    assert track.status == TrackStatus.FAILED_REVIEW


async def test_handle_uses_uploader_trust_lookup(db_session, redis, worker):
    """Trust score from uploader_reputation pushes one of two otherwise-equal
    candidates ahead in the ranking."""
    track = await _seed_track(db_session, title="Strobe (Extended Mix)")
    # Both Extended FLAC — identical without trust.
    trusted = await _seed_candidate(
        db_session,
        track_id=track.id,
        uploader="trusted_uploader",
        filename="Deadmau5 - Strobe (Extended Mix).flac",
    )
    untrusted = await _seed_candidate(
        db_session,
        track_id=track.id,
        uploader="random_uploader",
        filename="Deadmau5 - Strobe (Extended Mix).flac",
    )
    await _seed_uploader_trust(
        db_session, uploader_name="trusted_uploader", trust_score=30.0
    )
    event = make_search_completed(track_id=track.id)

    await worker.handle(event)

    cs_msgs = await redis.xrange("queue:candidate.scored")
    assert len(cs_msgs) == 1
    payload = json.loads(cs_msgs[0][1]["payload"])
    assert payload["candidate_id"] == str(trusted.id)
    # Trusted: 100+50+30 = 180; untrusted: 100+50 = 150; gap = 30 ≥ G_auto → auto
    assert payload["score"] == 180.0
    assert payload["decision"] == "auto"


async def test_handle_replay_keeps_same_event_id(db_session, redis, worker):
    """Replay the same input event. Both emissions share the same event_id
    (uuid5 of input), so downstream consumers can dedup."""
    track = await _seed_track(db_session)
    await _seed_candidate(db_session, track_id=track.id)
    event = make_search_completed(track_id=track.id)

    await worker.handle(event)
    await worker.handle(event)  # replay

    cs_msgs = await redis.xrange("queue:candidate.scored")
    event_ids = {json.loads(fields["payload"])["event_id"] for _id, fields in cs_msgs}
    assert len(event_ids) == 1
    assert event_ids.pop() == str(derive_event_id("candidate.scored", event.event_id))


async def test_handle_replay_idempotent_on_track_status(db_session, redis, worker):
    """A second handle() call on a track already advanced past SEARCHING must
    NOT regress or change the status."""
    track = await _seed_track(db_session)
    await _seed_candidate(db_session, track_id=track.id)
    event = make_search_completed(track_id=track.id)

    await worker.handle(event)
    await db_session.refresh(track)
    assert track.status == TrackStatus.SCORED

    # Manually advance to DOWNLOADING to simulate downstream worker action.
    track.status = TrackStatus.DOWNLOADING
    await db_session.commit()

    await worker.handle(event)
    await db_session.refresh(track)
    # Replay did not regress the status.
    assert track.status == TrackStatus.DOWNLOADING


async def test_handle_event_payload_round_trips_through_candidate_scored_model(
    db_session, redis, worker
):
    track = await _seed_track(db_session)
    await _seed_candidate(db_session, track_id=track.id)
    event = make_search_completed(track_id=track.id)

    await worker.handle(event)

    cs_msgs = await redis.xrange("queue:candidate.scored")
    parsed = parse_event("candidate.scored", cs_msgs[0][1]["payload"])
    assert isinstance(parsed, CandidateScored)
    assert parsed.track_id == track.id
    assert parsed.decision == "auto"


async def test_handle_event_payload_round_trips_through_review_requested_model(
    db_session, redis, worker
):
    track = await _seed_track(db_session, title="Strobe (Extended Mix)")
    await _seed_candidate(
        db_session,
        track_id=track.id,
        uploader="u1",
        filename="Strobe (Original Mix).flac",
    )
    await _seed_candidate(
        db_session,
        track_id=track.id,
        uploader="u2",
        filename="Strobe (Club Mix).flac",
    )
    event = make_search_completed(track_id=track.id)

    await worker.handle(event)

    rr_msgs = await redis.xrange("queue:review.requested")
    parsed = parse_event("review.requested", rr_msgs[0][1]["payload"])
    assert isinstance(parsed, ReviewRequested)
    assert parsed.reason == "confidence_gap"
    assert parsed.track_id == track.id


async def test_handle_persists_track_confidence_to_every_candidate(
    db_session, redis, worker
):
    """All candidate rows share the same track-level confidence (gap/G_auto)."""
    track = await _seed_track(db_session, title="Strobe (Extended Mix)")
    await _seed_candidate(
        db_session,
        track_id=track.id,
        uploader="u1",
        filename="Strobe (Original Mix).flac",
    )
    await _seed_candidate(
        db_session,
        track_id=track.id,
        uploader="u2",
        filename="Strobe (Club Mix).flac",
    )
    event = make_search_completed(track_id=track.id)

    await worker.handle(event)

    rows = (
        await db_session.execute(
            select(Candidate)
            .where(Candidate.track_id == track.id)
            .execution_options(populate_existing=True)
        )
    ).scalars().all()
    confidences = {r.confidence for r in rows}
    # Original (130) vs Club (120): gap=10, confidence=10/25=0.4
    assert len(confidences) == 1
    assert pytest.approx(confidences.pop(), abs=1e-4) == 0.4


async def test_handle_skips_pre_rejected_bitrate_from_winner_selection(
    db_session, redis, worker
):
    """A 128kbps MP3 candidate is pre-score-rejected and a stronger Extended
    FLAC wins. Decision: auto for the FLAC."""
    track = await _seed_track(db_session, title="Strobe (Extended Mix)")
    trash = await _seed_candidate(
        db_session,
        track_id=track.id,
        uploader="trash",
        filename="Strobe (Extended Mix).mp3",
        codec="mp3",
        bitrate=128,
    )
    good = await _seed_candidate(
        db_session,
        track_id=track.id,
        uploader="good",
        filename="Deadmau5 - Strobe (Extended Mix).flac",
        codec="flac",
    )
    event = make_search_completed(track_id=track.id)

    await worker.handle(event)

    cs_msgs = await redis.xrange("queue:candidate.scored")
    payload = json.loads(cs_msgs[0][1]["payload"])
    assert payload["candidate_id"] == str(good.id)
    assert payload["decision"] == "auto"

    # Both candidates are still persisted; the trash one has score=0.
    rows = {
        r.uploader: r
        for r in (
            await db_session.execute(
                select(Candidate)
                .where(Candidate.track_id == track.id)
                .execution_options(populate_existing=True)
            )
        ).scalars().all()
    }
    assert rows["trash"].score == 0
    assert rows["good"].score == 150


async def test_run_once_consumes_search_completed_and_emits_candidate_scored(
    db_session, redis, worker
):
    """Full BaseWorker round-trip: publish to queue:search.completed,
    run_once, confirm queue:candidate.scored has one entry and input was acked."""
    track = await _seed_track(db_session)
    await _seed_candidate(db_session, track_id=track.id)
    event = make_search_completed(track_id=track.id)

    publisher = EventPublisher(redis)
    await publisher.publish(event)

    n = await worker.run_once()
    assert n == 1

    out_msgs = await redis.xrange("queue:candidate.scored")
    assert len(out_msgs) == 1
    payload = json.loads(out_msgs[0][1]["payload"])
    assert payload["track_id"] == str(track.id)
    # Input message was acked (PEL empty).
    pending = await worker.consumer.read_pending(count=10)
    assert pending == []


async def test_run_once_routes_review_decisions_to_review_requested_stream(
    db_session, redis, worker
):
    """Round-trip test for the review-decision branch."""
    track = await _seed_track(db_session, title="Strobe (Extended Mix)")
    await _seed_candidate(
        db_session,
        track_id=track.id,
        uploader="u1",
        filename="Strobe (Original Mix).flac",
    )
    await _seed_candidate(
        db_session,
        track_id=track.id,
        uploader="u2",
        filename="Strobe (Club Mix).flac",
    )
    event = make_search_completed(track_id=track.id)

    publisher = EventPublisher(redis)
    await publisher.publish(event)

    n = await worker.run_once()
    assert n == 1

    cs_msgs = await redis.xrange("queue:candidate.scored")
    rr_msgs = await redis.xrange("queue:review.requested")
    assert len(cs_msgs) == 0
    assert len(rr_msgs) == 1
    pending = await worker.consumer.read_pending(count=10)
    assert pending == []


async def test_handle_propagates_gap_and_confidence_to_emitted_event(
    db_session, redis, worker
):
    """The emitted `gap_to_runner_up` and `confidence` reflect the scorer's
    calculation."""
    track = await _seed_track(db_session, title="Strobe (Extended Mix)")
    # Extended FLAC (150) vs Original FLAC (130): gap = 20
    # 20 < G_auto (25) → review
    await _seed_candidate(
        db_session,
        track_id=track.id,
        uploader="u1",
        filename="Strobe (Extended Mix).flac",
    )
    await _seed_candidate(
        db_session,
        track_id=track.id,
        uploader="u2",
        filename="Strobe (Original Mix).flac",
    )
    event = make_search_completed(track_id=track.id)

    await worker.handle(event)

    rr_msgs = await redis.xrange("queue:review.requested")
    assert len(rr_msgs) == 1
    parsed = parse_event("review.requested", rr_msgs[0][1]["payload"])
    # gap is not part of review.requested schema — but the persisted candidate
    # confidence should reflect it.
    rows = (
        await db_session.execute(
            select(Candidate).where(Candidate.track_id == track.id)
        )
    ).scalars().all()
    confidences = {round(r.confidence, 4) for r in rows}
    # 20/25 = 0.8
    assert confidences == {0.8}


async def test_handle_with_zero_trust_uploader_uses_zero_bonus(
    db_session, redis, worker
):
    """An uploader_reputation row with trust_score=0 produces a 0-bonus, same
    as no row at all — verifies the join doesn't accidentally inflate."""
    track = await _seed_track(db_session, title="Strobe (Extended Mix)")
    await _seed_candidate(
        db_session,
        track_id=track.id,
        uploader="known_zero",
        filename="Deadmau5 - Strobe (Extended Mix).flac",
    )
    await _seed_uploader_trust(
        db_session, uploader_name="known_zero", trust_score=0.0
    )
    event = make_search_completed(track_id=track.id)

    await worker.handle(event)

    cs_msgs = await redis.xrange("queue:candidate.scored")
    payload = json.loads(cs_msgs[0][1]["payload"])
    assert payload["score"] == 150.0  # 100 + 50 + 0


async def test_emitted_event_envelope_fields_are_correct(
    db_session, redis, worker, clock
):
    track = await _seed_track(db_session)
    await _seed_candidate(db_session, track_id=track.id)
    event = make_search_completed(track_id=track.id)

    await worker.handle(event)

    cs_msgs = await redis.xrange("queue:candidate.scored")
    payload = json.loads(cs_msgs[0][1]["payload"])
    assert payload["emitter"] == "scoring-worker"
    assert payload["lane"] == "hot"
    # emitted_at came from the injected clock.
    assert payload["emitted_at"].startswith("2026-05-11T12:00:00")

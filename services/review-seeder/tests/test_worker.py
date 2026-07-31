"""End-to-end tests for the review-seeder worker.

Verifies:
  - confidence_gap event → review_queue row created
  - failed_review event → no row created (terminal failure, no candidates)
  - stage_2_inconclusive event → row created
  - not_extended_mix event → row created (winner found but needs user confirm)
  - replay (same event again) → no duplicate row
  - end-to-end run via BaseWorker tick (ack + emit-nothing semantics)
"""
from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.worker import ReviewSeederWorker
from db.enums import TrackStatus
from db.models import Candidate, Playlist, ReviewQueueEntry, Track
from shared.queue.publisher import EventPublisher
from tests.conftest import make_review_requested


async def _seed_track_and_candidate(session: AsyncSession) -> tuple[Track, Candidate]:
    playlist = Playlist(
        spotify_id=f"pl_{uuid4().hex[:12]}",
        name="Test Playlist",
        checksum="seed-checksum",
    )
    session.add(playlist)
    await session.flush()
    track = Track(
        playlist_id=playlist.id,
        artist="Deadmau5",
        title="Strobe",
        duration_ms=634_000,
        spotify_uri=f"spotify:track:{uuid4().hex[:22]}",
        normalized_name="deadmau5 strobe",
        status=TrackStatus.SCORED,
    )
    session.add(track)
    await session.flush()
    candidate = Candidate(
        track_id=track.id,
        uploader="uploader",
        filename="strobe.flac",
        size=50_000_000,
        codec="flac",
        score=70,
        confidence=0.8,
        source="slskd",
    )
    session.add(candidate)
    await session.flush()
    await session.commit()
    return track, candidate


async def test_confidence_gap_creates_review_queue_row(
    db_session, redis, db_sessionmaker
):
    track, candidate = await _seed_track_and_candidate(db_session)
    event = make_review_requested(
        track_id=track.id,
        candidate_ids=[candidate.id, uuid4()],
        reason="confidence_gap",
    )

    worker = ReviewSeederWorker(redis, sessionmaker=db_sessionmaker)
    await worker.handle(event)

    rows = (
        await db_session.execute(
            select(ReviewQueueEntry).where(ReviewQueueEntry.track_id == track.id)
        )
    ).scalars().all()
    assert len(rows) == 1
    assert rows[0].candidate_id == candidate.id
    assert rows[0].reason == "confidence_gap"
    assert rows[0].status == "pending"


async def test_failed_review_skips_queue_insertion(
    db_session, redis, db_sessionmaker
):
    """`failed_review` events come from `winner is None` — there are no
    candidates to swipe, so a review_queue row would just clutter the deck.
    Track stays visible via tracks.status=FAILED_REVIEW."""
    track, _ = await _seed_track_and_candidate(db_session)
    event = make_review_requested(
        track_id=track.id,
        candidate_ids=[],
        reason="failed_review",
    )

    worker = ReviewSeederWorker(redis, sessionmaker=db_sessionmaker)
    await worker.handle(event)

    rows = (
        await db_session.execute(
            select(ReviewQueueEntry).where(ReviewQueueEntry.track_id == track.id)
        )
    ).scalars().all()
    assert rows == []


async def test_stage_2_inconclusive_creates_review_queue_row(
    db_session, redis, db_sessionmaker
):
    track, candidate = await _seed_track_and_candidate(db_session)
    event = make_review_requested(
        track_id=track.id,
        candidate_ids=[candidate.id],
        reason="stage_2_inconclusive",
    )

    worker = ReviewSeederWorker(redis, sessionmaker=db_sessionmaker)
    await worker.handle(event)

    rows = (
        await db_session.execute(
            select(ReviewQueueEntry).where(ReviewQueueEntry.track_id == track.id)
        )
    ).scalars().all()
    assert len(rows) == 1
    assert rows[0].reason == "stage_2_inconclusive"


async def test_not_extended_mix_creates_review_queue_row(
    db_session, redis, db_sessionmaker
):
    """A winner was found but isn't an Extended Mix — still must be queued for
    human confirmation. Previously `not_extended_mix` was not in
    `_QUEUEABLE_REASONS` and would be silently dropped."""
    track, candidate = await _seed_track_and_candidate(db_session)
    event = make_review_requested(
        track_id=track.id,
        candidate_ids=[candidate.id],
        reason="not_extended_mix",
    )

    worker = ReviewSeederWorker(redis, sessionmaker=db_sessionmaker)
    await worker.handle(event)

    rows = (
        await db_session.execute(
            select(ReviewQueueEntry).where(ReviewQueueEntry.track_id == track.id)
        )
    ).scalars().all()
    assert len(rows) == 1
    assert rows[0].reason == "not_extended_mix"
    assert rows[0].candidate_id == candidate.id


async def test_replay_is_idempotent(
    db_session, redis, db_sessionmaker
):
    """Same event handled twice → exactly one row in review_queue."""
    track, candidate = await _seed_track_and_candidate(db_session)
    event = make_review_requested(
        track_id=track.id,
        candidate_ids=[candidate.id],
        reason="confidence_gap",
    )

    worker = ReviewSeederWorker(redis, sessionmaker=db_sessionmaker)
    await worker.handle(event)
    await worker.handle(event)

    rows = (
        await db_session.execute(
            select(ReviewQueueEntry).where(ReviewQueueEntry.track_id == track.id)
        )
    ).scalars().all()
    assert len(rows) == 1


async def test_end_to_end_via_run_once(
    db_session, redis, db_sessionmaker
):
    """Publish a ReviewRequested to the stream, run one tick, confirm the
    review_queue row exists AND the message was acked."""
    track, candidate = await _seed_track_and_candidate(db_session)
    event = make_review_requested(
        track_id=track.id,
        candidate_ids=[candidate.id],
        reason="confidence_gap",
    )

    publisher = EventPublisher(redis)
    await publisher.publish(event)

    worker = ReviewSeederWorker(
        redis, sessionmaker=db_sessionmaker, gear_backoff_seconds=0
    )
    n = await worker.run_once()
    assert n == 1

    rows = (
        await db_session.execute(
            select(ReviewQueueEntry).where(ReviewQueueEntry.track_id == track.id)
        )
    ).scalars().all()
    assert len(rows) == 1

    # PEL drained after successful ack.
    pending = await worker.consumer.read_pending(count=10)
    assert pending == []

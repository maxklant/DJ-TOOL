"""Unit tests for approve/reject/archive review actions.

Uses an in-memory aiosqlite-backed Base.metadata.create_all setup with the
production ORM models. The `track_status` Postgres ENUM is replaced with a
plain string column via SQLAlchemy's `type_decorator` swap at fixture time —
we don't exercise the cast, only the row writes.

Approve: publishes one CandidateScored event with decision='auto' and the
chosen candidate_id. Idempotent: a second approve on the same already-decided
row is a no-op (no second publish).

Reject: marks decided, sets tracks.status='rejected', emits nothing.

Archive: marks current row decided='archived', INSERTs a new pending row for
the next-best candidate; when no more candidates remain, sets
tracks.status='failed_review' instead of inserting.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from db.models import Base, Candidate, ReviewQueueEntry, Track, Playlist
from db.enums import TrackStatus

from app.services.review_actions import (
    REVIEW_NAMESPACE,
    ReviewActionResult,
    approve_review,
    archive_review,
    derive_review_event_id,
    next_unreviewed_candidate,
    reject_review,
)


# Lightweight in-memory publisher stub.
class _Pub:
    def __init__(self):
        self.published: list = []

    async def publish(self, event):
        self.published.append(event)
        return "1-0"


def _patch_metadata_for_sqlite():
    """Swap Postgres-specific server_defaults for SQLite-compatible ones.

    SQLite doesn't understand `gen_random_uuid()` or `'foo'::typename` casts.
    For UUID PKs we add a Python-side `default=uuid.uuid4` so the ORM generates
    IDs client-side. For Track.status we remove the cast-only server_default
    (the ORM always supplies the value explicitly anyway when seeding).
    """
    import uuid as _uuid
    from sqlalchemy import ColumnDefault
    from db.models import Track, Playlist, Candidate, ReviewQueueEntry, Download, Validation, Fingerprint, UploaderReputation, RetryLogEntry

    _patches: list[tuple] = []  # (col, attr, original_value)

    def _swap_server_default_to_python(col):
        orig_sd = col.server_default
        orig_d = col.default
        _patches.append((col, "server_default", orig_sd))
        _patches.append((col, "default", orig_d))
        col.server_default = None
        col.default = ColumnDefault(_uuid.uuid4)

    def _strip_server_default(col):
        orig = col.server_default
        _patches.append((col, "server_default", orig))
        col.server_default = None

    # UUID PKs: gen_random_uuid() is Postgres-only — add Python-side default
    for model in (Track, Playlist, Candidate, ReviewQueueEntry, Download, Validation, Fingerprint, UploaderReputation, RetryLogEntry):
        id_col = model.__table__.c["id"]
        if id_col.server_default is not None:
            _swap_server_default_to_python(id_col)

    # Track.status: 'discovered'::track_status cast is Postgres-only — just strip
    status_col = Track.__table__.c["status"]
    if status_col.server_default is not None:
        _strip_server_default(status_col)

    return _patches


def _restore_metadata(patches):
    for col, attr, orig in patches:
        setattr(col, attr, orig)


@pytest.fixture
async def sm():
    patches = _patch_metadata_for_sqlite()
    try:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        sm = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
        yield sm
        await engine.dispose()
    finally:
        _restore_metadata(patches)


async def _seed_review(sm) -> tuple[uuid.UUID, uuid.UUID, list[uuid.UUID]]:
    """Insert one playlist, one track, three candidates, one pending review."""
    pl_id, tr_id = uuid.uuid4(), uuid.uuid4()
    cand_ids = [uuid.uuid4() for _ in range(3)]
    async with sm() as s:
        s.add(Playlist(id=pl_id, spotify_id="sp1", name="P", checksum="c"))
        s.add(Track(
            id=tr_id, playlist_id=pl_id, artist="A", title="T",
            duration_ms=200_000, spotify_uri="spotify:track:1",
            status=TrackStatus.SCORED,
        ))
        for i, cid in enumerate(cand_ids):
            s.add(Candidate(
                id=cid, track_id=tr_id, uploader=f"u{i}",
                filename=f"a-t-{i}.flac", bitrate=1000, codec="flac",
                score=100 - i * 5, confidence=0.5,
            ))
        s.add(ReviewQueueEntry(
            track_id=tr_id, candidate_id=cand_ids[0],
            reason="confidence_gap", status="pending",
        ))
        await s.commit()
    async with sm() as s:
        from sqlalchemy import select
        rq = (await s.execute(select(ReviewQueueEntry))).scalar_one()
        return rq.id, tr_id, cand_ids


def test_event_id_is_deterministic():
    rid = uuid.uuid4()
    a = derive_review_event_id("candidate.scored", rid)
    b = derive_review_event_id("candidate.scored", rid)
    assert a == b
    assert a != derive_review_event_id("candidate.scored", uuid.uuid4())


@pytest.mark.asyncio
async def test_approve_publishes_candidate_scored_auto(sm):
    rid, tr_id, cand_ids = await _seed_review(sm)
    pub = _Pub()

    async with sm() as s:
        result = await approve_review(s, pub, review_id=rid, now=lambda: datetime.now(timezone.utc))
        await s.commit()

    assert isinstance(result, ReviewActionResult)
    assert result.decision == "approved"
    assert len(pub.published) == 1
    event = pub.published[0]
    assert event.EVENT_TYPE == "candidate.scored"
    assert event.decision == "auto"
    assert event.candidate_id == cand_ids[0]


@pytest.mark.asyncio
async def test_approve_is_idempotent(sm):
    rid, _, _ = await _seed_review(sm)
    pub = _Pub()
    async with sm() as s:
        await approve_review(s, pub, review_id=rid, now=lambda: datetime.now(timezone.utc))
        await s.commit()
    async with sm() as s:
        result = await approve_review(s, pub, review_id=rid, now=lambda: datetime.now(timezone.utc))
        await s.commit()
    assert len(pub.published) == 1
    assert result.decision == "approved"


@pytest.mark.asyncio
async def test_reject_sets_track_rejected_no_publish(sm):
    from sqlalchemy import select
    rid, tr_id, _ = await _seed_review(sm)
    pub = _Pub()

    async with sm() as s:
        await reject_review(s, review_id=rid, now=lambda: datetime.now(timezone.utc))
        await s.commit()
    async with sm() as s:
        track = (await s.execute(select(Track).where(Track.id == tr_id))).scalar_one()
        rq = (await s.execute(select(ReviewQueueEntry).where(ReviewQueueEntry.id == rid))).scalar_one()
        assert track.status == TrackStatus.REJECTED
        assert rq.status == "reviewed"
        assert rq.decision == "rejected"
    assert pub.published == []


@pytest.mark.asyncio
async def test_archive_requeues_next_best(sm):
    from sqlalchemy import select
    rid, tr_id, cand_ids = await _seed_review(sm)

    async with sm() as s:
        await archive_review(s, review_id=rid, now=lambda: datetime.now(timezone.utc))
        await s.commit()

    async with sm() as s:
        rows = (await s.execute(select(ReviewQueueEntry).order_by(ReviewQueueEntry.queued_at))).scalars().all()
        assert len(rows) == 2
        assert rows[0].id == rid
        assert rows[0].status == "reviewed"
        assert rows[0].decision == "archived"
        assert rows[1].status == "pending"
        assert rows[1].candidate_id == cand_ids[1]
        assert rows[1].reason == "archived_alternate"


@pytest.mark.asyncio
async def test_archive_failed_review_when_exhausted(sm):
    from sqlalchemy import select
    rid, tr_id, cand_ids = await _seed_review(sm)

    cur = rid
    async with sm() as s:
        await archive_review(s, review_id=cur, now=lambda: datetime.now(timezone.utc))
        await s.commit()
    async with sm() as s:
        next_row = (await s.execute(
            select(ReviewQueueEntry).where(ReviewQueueEntry.status == "pending")
        )).scalar_one()
        cur = next_row.id
    async with sm() as s:
        await archive_review(s, review_id=cur, now=lambda: datetime.now(timezone.utc))
        await s.commit()
    async with sm() as s:
        next_row = (await s.execute(
            select(ReviewQueueEntry).where(ReviewQueueEntry.status == "pending")
        )).scalar_one()
        cur = next_row.id
    async with sm() as s:
        await archive_review(s, review_id=cur, now=lambda: datetime.now(timezone.utc))
        await s.commit()

    async with sm() as s:
        track = (await s.execute(select(Track).where(Track.id == tr_id))).scalar_one()
        pending = (await s.execute(
            select(ReviewQueueEntry).where(ReviewQueueEntry.status == "pending")
        )).scalars().all()
        assert track.status == TrackStatus.FAILED_REVIEW
        assert pending == []


@pytest.mark.asyncio
async def test_next_unreviewed_candidate_returns_highest_unused(sm):
    from sqlalchemy import select
    _, tr_id, cand_ids = await _seed_review(sm)
    async with sm() as s:
        nxt = await next_unreviewed_candidate(s, track_id=tr_id, excluding={cand_ids[0]})
        assert nxt is not None
        assert nxt.id == cand_ids[1]


@pytest.mark.asyncio
async def test_reject_is_idempotent(sm):
    from sqlalchemy import select
    rid, tr_id, _ = await _seed_review(sm)
    async with sm() as s:
        await reject_review(s, review_id=rid, now=lambda: datetime.now(timezone.utc))
        await s.commit()
    async with sm() as s:
        result = await reject_review(s, review_id=rid, now=lambda: datetime.now(timezone.utc))
        await s.commit()
    assert result.decision == "rejected"
    async with sm() as s:
        track = (await s.execute(select(Track).where(Track.id == tr_id))).scalar_one()
        assert track.status == TrackStatus.REJECTED


@pytest.mark.asyncio
async def test_archive_is_idempotent(sm):
    from sqlalchemy import select
    rid, _, _ = await _seed_review(sm)
    async with sm() as s:
        await archive_review(s, review_id=rid, now=lambda: datetime.now(timezone.utc))
        await s.commit()
    async with sm() as s:
        rows_before = (await s.execute(
            select(ReviewQueueEntry).order_by(ReviewQueueEntry.queued_at)
        )).scalars().all()
        count_before = len(rows_before)
    async with sm() as s:
        result = await archive_review(s, review_id=rid, now=lambda: datetime.now(timezone.utc))
        await s.commit()
    assert result.decision == "archived"
    async with sm() as s:
        rows_after = (await s.execute(
            select(ReviewQueueEntry).order_by(ReviewQueueEntry.queued_at)
        )).scalars().all()
    # Idempotent archive must NOT insert another re-queue row.
    assert len(rows_after) == count_before


@pytest.mark.asyncio
async def test_approve_after_reject_raises_conflict(sm):
    rid, _, _ = await _seed_review(sm)
    pub = _Pub()
    async with sm() as s:
        await reject_review(s, review_id=rid, now=lambda: datetime.now(timezone.utc))
        await s.commit()
    async with sm() as s:
        with pytest.raises(ValueError, match="already decided as 'rejected'"):
            await approve_review(s, pub, review_id=rid, now=lambda: datetime.now(timezone.utc))
    assert pub.published == []

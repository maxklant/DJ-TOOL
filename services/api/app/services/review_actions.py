"""Approve / reject / archive a review_queue row.

Approve:
  - Mark review_queue row reviewed/approved.
  - Emit `candidate.scored` with decision="auto" so download-worker pulls
    the chosen candidate. event_id is uuid5-derived from REVIEW_NAMESPACE
    so a replay produces an identical event_id (downstream dedup).
  - Idempotent: re-approving an already-decided row is a no-op publish.

Reject:
  - Mark review_queue row reviewed/rejected.
  - Set tracks.status = REJECTED.
  - Emit nothing — frontend invalidates queries after the mutation resolves.

Archive (= "archive as alternate"):
  - Mark current review_queue row reviewed/archived.
  - Find the next-highest-score candidate NOT yet attached to a decided row.
  - INSERT a new pending review_queue row with reason='archived_alternate'.
  - If no more candidates remain, set tracks.status = FAILED_REVIEW.
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Callable, Iterable, Optional

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from db.enums import TrackStatus
from db.models import Candidate, ReviewQueueEntry, Track
from shared.queue.events import CandidateScored
from shared.queue.publisher import EventPublisher

logger = logging.getLogger("app.services.review_actions")

# Wire-stable namespace for derived event_ids. Treat as a frozen identifier.
REVIEW_NAMESPACE = uuid.UUID("c4a4f1d7-9e8b-4d20-9c41-3b7f1a2d5e6c")


def derive_review_event_id(event_type: str, review_id: uuid.UUID) -> uuid.UUID:
    return uuid.uuid5(REVIEW_NAMESPACE, f"{event_type}:{review_id}")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ReviewActionResult(BaseModel):
    review_id: uuid.UUID
    decision: str
    next_review_id: Optional[uuid.UUID] = None
    track_status: str


async def _load_review(session: AsyncSession, review_id: uuid.UUID) -> ReviewQueueEntry:
    rq = await session.get(ReviewQueueEntry, review_id)
    if rq is None:
        raise LookupError(f"review_queue row {review_id} not found")
    return rq


async def approve_review(
    session: AsyncSession,
    publisher: EventPublisher,
    *,
    review_id: uuid.UUID,
    now: Callable[[], datetime] = _utcnow,
) -> ReviewActionResult:
    rq = await _load_review(session, review_id)
    if rq.status == "reviewed" and rq.decision == "approved":
        track = await session.get(Track, rq.track_id)
        return ReviewActionResult(
            review_id=review_id, decision="approved", track_status=track.status.value,
        )
    if rq.candidate_id is None:
        raise ValueError("approve_review: review row has no candidate_id")

    candidate = await session.get(Candidate, rq.candidate_id)
    if candidate is None:
        raise LookupError(f"candidate {rq.candidate_id} missing for approve")

    rq.status = "reviewed"
    rq.decision = "approved"
    rq.reviewed_at = now()
    await session.flush()

    event = CandidateScored(
        event_id=derive_review_event_id("candidate.scored", review_id),
        emitted_at=now(),
        emitter="api-service",
        lane="hot",
        track_id=rq.track_id,
        candidate_id=candidate.id,
        score=float(candidate.score),
        confidence=float(candidate.confidence),
        decision="auto",
        gap_to_runner_up=0.0,
    )
    await publisher.publish(event)
    logger.info(
        "review_approved",
        extra={"review_id": str(review_id), "candidate_id": str(candidate.id)},
    )

    track = await session.get(Track, rq.track_id)
    return ReviewActionResult(
        review_id=review_id, decision="approved", track_status=track.status.value,
    )


async def reject_review(
    session: AsyncSession,
    *,
    review_id: uuid.UUID,
    now: Callable[[], datetime] = _utcnow,
) -> ReviewActionResult:
    rq = await _load_review(session, review_id)
    if rq.status == "reviewed" and rq.decision == "rejected":
        track = await session.get(Track, rq.track_id)
        return ReviewActionResult(
            review_id=review_id, decision="rejected", track_status=track.status.value,
        )
    rq.status = "reviewed"
    rq.decision = "rejected"
    rq.reviewed_at = now()
    track = await session.get(Track, rq.track_id)
    track.status = TrackStatus.REJECTED
    await session.flush()
    logger.info("review_rejected", extra={"review_id": str(review_id)})
    return ReviewActionResult(
        review_id=review_id, decision="rejected", track_status=track.status.value,
    )


async def archive_review(
    session: AsyncSession,
    *,
    review_id: uuid.UUID,
    now: Callable[[], datetime] = _utcnow,
) -> ReviewActionResult:
    rq = await _load_review(session, review_id)
    if rq.status == "reviewed" and rq.decision == "archived":
        track = await session.get(Track, rq.track_id)
        return ReviewActionResult(
            review_id=review_id, decision="archived", track_status=track.status.value,
        )

    used = await _used_candidate_ids(session, track_id=rq.track_id)
    if rq.candidate_id is not None:
        used.add(rq.candidate_id)

    rq.status = "reviewed"
    rq.decision = "archived"
    rq.reviewed_at = now()
    await session.flush()

    next_candidate = await next_unreviewed_candidate(
        session, track_id=rq.track_id, excluding=used,
    )

    track = await session.get(Track, rq.track_id)
    next_id: Optional[uuid.UUID] = None
    if next_candidate is None:
        track.status = TrackStatus.FAILED_REVIEW
        logger.info(
            "review_archived_exhausted",
            extra={"review_id": str(review_id), "track_id": str(rq.track_id)},
        )
    else:
        new_row = ReviewQueueEntry(
            track_id=rq.track_id,
            candidate_id=next_candidate.id,
            reason="archived_alternate",
            status="pending",
        )
        session.add(new_row)
        await session.flush()
        next_id = new_row.id
        logger.info(
            "review_archived_requeued",
            extra={
                "review_id": str(review_id),
                "next_review_id": str(next_id),
                "next_candidate_id": str(next_candidate.id),
            },
        )

    return ReviewActionResult(
        review_id=review_id,
        decision="archived",
        next_review_id=next_id,
        track_status=track.status.value,
    )


async def _used_candidate_ids(
    session: AsyncSession, *, track_id: uuid.UUID
) -> set[uuid.UUID]:
    stmt = select(ReviewQueueEntry).where(ReviewQueueEntry.track_id == track_id)
    rows = (await session.execute(stmt)).scalars().all()
    return {r.candidate_id for r in rows if r.candidate_id is not None}


async def next_unreviewed_candidate(
    session: AsyncSession,
    *,
    track_id: uuid.UUID,
    excluding: Iterable[uuid.UUID] = (),
) -> Optional[Candidate]:
    excluded = set(excluding)
    stmt = (
        select(Candidate)
        .where(Candidate.track_id == track_id)
        .order_by(Candidate.score.desc())
    )
    rows = (await session.execute(stmt)).scalars().all()
    for c in rows:
        if c.id not in excluded:
            return c
    return None


__all__ = [
    "REVIEW_NAMESPACE",
    "ReviewActionResult",
    "approve_review",
    "archive_review",
    "derive_review_event_id",
    "next_unreviewed_candidate",
    "reject_review",
]

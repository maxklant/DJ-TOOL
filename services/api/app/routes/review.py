"""Review-queue endpoints.

- `GET /review`               — list pending review rows + chosen candidate
                                + derived mix_type, ordered newest-first.
- `GET /review/{id}`          — single review with alternates strip.
- `POST /review/{id}/approve` — approve the chosen candidate (publishes
                                candidate.scored auto AFTER commit).
- `POST /review/{id}/reject`  — reject the whole track.
- `POST /review/{id}/archive` — archive current candidate, re-queue next-best.

Action functions commit the session internally and (for approve) publish the
event AFTER commit. The route therefore does NOT call session.commit() again.

Error mapping:
  LookupError → 404 (review row or candidate missing)
  ValueError  → 409 if the message starts with "review X already decided"
                400 otherwise (e.g., approve_review on a row with no candidate_id)
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.deps import get_redis
from app.services.review_actions import (
    ReviewActionResult,
    approve_review,
    archive_review,
    reject_review,
)
from db.models import Candidate, ReviewQueueEntry, Track
from db.session import get_session
from shared.normalization.mix_types import detect_mix_type
from shared.queue.publisher import EventPublisher

logger = logging.getLogger("app.routes.review")

router = APIRouter(prefix="/review", tags=["review"])

MAX_LIMIT = 200


class ReviewCandidate(BaseModel):
    id: UUID
    uploader: str
    filename: str
    bitrate: Optional[int] = None
    codec: Optional[str] = None
    score: int
    confidence: float


class ReviewItem(BaseModel):
    review_id: UUID
    track_id: UUID
    artist: str
    title: str
    duration_ms: int
    mix_type: str
    reason: str
    status: str
    queued_at: datetime
    # Mirrors candidate.score for frontend convenience. Always identical to
    # candidate.score — set from the same source in `_build_item`.
    score: int
    candidate: ReviewCandidate


class ReviewList(BaseModel):
    total: int
    items: list[ReviewItem]


class ReviewDetail(ReviewItem):
    alternates: list[ReviewCandidate]


def _mix_type_for(candidate, track_title: str) -> str:
    """Prefer the candidate's filename for mix-type detection (matches the
    file we'd actually download). Fall back to the track title.
    """
    if candidate is not None and candidate.filename:
        return detect_mix_type(candidate.filename).value
    return detect_mix_type(track_title).value


def _build_item(entry, track, candidate) -> ReviewItem:
    return ReviewItem(
        review_id=entry.id,
        track_id=track.id,
        artist=track.artist,
        title=track.title,
        duration_ms=track.duration_ms,
        mix_type=_mix_type_for(candidate, track.title),
        reason=entry.reason,
        status=entry.status,
        queued_at=entry.queued_at,
        score=int(candidate.score) if candidate is not None else 0,
        candidate=ReviewCandidate(
            id=candidate.id if candidate is not None else UUID(int=0),
            uploader=candidate.uploader if candidate is not None else "",
            filename=candidate.filename if candidate is not None else "",
            bitrate=candidate.bitrate if candidate is not None else None,
            codec=candidate.codec if candidate is not None else None,
            score=int(candidate.score) if candidate is not None else 0,
            confidence=float(candidate.confidence) if candidate is not None else 0.0,
        ),
    )


@router.get("", response_model=ReviewList)
async def list_review(
    limit: int = Query(50, ge=1, le=MAX_LIMIT),
    session: AsyncSession = Depends(get_session),
) -> ReviewList:
    stmt = (
        select(ReviewQueueEntry, Track, Candidate)
        .join(Track, Track.id == ReviewQueueEntry.track_id)
        .outerjoin(Candidate, Candidate.id == ReviewQueueEntry.candidate_id)
        .where(ReviewQueueEntry.status == "pending")
        .order_by(ReviewQueueEntry.queued_at.desc())
        .limit(limit)
    )
    rows = (await session.execute(stmt)).all()
    items = [_build_item(e, t, c) for (e, t, c) in rows]
    return ReviewList(total=len(items), items=items)


@router.get("/{review_id}", response_model=ReviewDetail)
async def get_review(
    review_id: UUID,
    session: AsyncSession = Depends(get_session),
) -> ReviewDetail:
    head_stmt = (
        select(ReviewQueueEntry, Track, Candidate)
        .join(Track, Track.id == ReviewQueueEntry.track_id)
        .outerjoin(Candidate, Candidate.id == ReviewQueueEntry.candidate_id)
        .where(ReviewQueueEntry.id == review_id)
    )
    row = (await session.execute(head_stmt)).first()
    if row is None:
        raise HTTPException(status_code=404, detail="review not found")
    entry, track, candidate = row

    alts_stmt = (
        select(Candidate)
        .where(Candidate.track_id == track.id)
        .order_by(Candidate.score.desc())
    )
    alts = (await session.execute(alts_stmt)).scalars().all()

    head = _build_item(entry, track, candidate)
    return ReviewDetail(
        **head.model_dump(),
        alternates=[
            ReviewCandidate(
                id=c.id, uploader=c.uploader, filename=c.filename,
                bitrate=c.bitrate, codec=c.codec, score=int(c.score),
                confidence=float(c.confidence),
            )
            for c in alts
        ],
    )


def _publisher(redis=Depends(get_redis)) -> EventPublisher:
    return EventPublisher(redis)


def _map_action_error(exc: Exception) -> HTTPException:
    """Map review-action exceptions to HTTP responses.

    Substring match on `"already decided"` couples this to error-message
    formats in `app.services.review_actions` (`approve_review`, etc.).
    Keep both in sync.
    """
    if isinstance(exc, LookupError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, ValueError):
        if "already decided" in str(exc):
            return HTTPException(status_code=409, detail=str(exc))
        return HTTPException(status_code=400, detail=str(exc))
    raise exc  # unexpected — let FastAPI surface as 500


@router.post("/{review_id}/approve", response_model=ReviewActionResult)
async def post_approve(
    review_id: UUID,
    session: AsyncSession = Depends(get_session),
    publisher: EventPublisher = Depends(_publisher),
) -> ReviewActionResult:
    try:
        return await approve_review(session=session, publisher=publisher, review_id=review_id)
    except (LookupError, ValueError) as exc:
        raise _map_action_error(exc) from exc


@router.post("/{review_id}/reject", response_model=ReviewActionResult)
async def post_reject(
    review_id: UUID,
    session: AsyncSession = Depends(get_session),
) -> ReviewActionResult:
    try:
        return await reject_review(session=session, review_id=review_id)
    except (LookupError, ValueError) as exc:
        raise _map_action_error(exc) from exc


@router.post("/{review_id}/archive", response_model=ReviewActionResult)
async def post_archive(
    review_id: UUID,
    session: AsyncSession = Depends(get_session),
) -> ReviewActionResult:
    try:
        return await archive_review(session=session, review_id=review_id)
    except (LookupError, ValueError) as exc:
        raise _map_action_error(exc) from exc

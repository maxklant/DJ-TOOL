"""review-seeder — consumes `queue:review.requested` and writes `review_queue` rows.

The scoring-worker emits `review.requested` for two cases:
  - `decision="review"` (confidence gap too small) → reason="confidence_gap"
  - `winner is None` (no scoreable candidates) → reason="failed_review"
  - Stage 2 inconclusive (future use) → reason="stage_2_inconclusive"

Nothing else consumes this stream, which means the Tinder review UI never
surfaces these tracks. This worker turns each event into a `review_queue`
row so the UI can show + collect manual decisions.

Idempotency: a row already exists for `(track_id, candidate_id)` → skip the
insert. Replays produce no observable side effects.

Filter: `failed_review` reason has empty candidate_ids — those tracks have
nothing to swipe through, so we skip them (they remain visible via the
`Failed` bucket on tracks.status). Only `confidence_gap` and
`stage_2_inconclusive` are written to the queue.
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime
from typing import Callable, ClassVar, Optional

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from db.models import ReviewQueueEntry
from shared.queue.events import BaseEvent, ReviewRequested
from shared.worker.base import BaseWorker
from shared.worker.phase import set_track_phase

logger = logging.getLogger("review-seeder")


# Reasons that produce review-queue rows (have candidates worth swiping).
# failed_review skips queue insertion — those tracks have no candidates.
# not_extended_mix: a winner was found but it's not an Extended Mix, so
# the user must confirm the version before it lands in the library.
_QUEUEABLE_REASONS: frozenset[str] = frozenset({
    "confidence_gap",
    "stage_2_inconclusive",
    "not_extended_mix",
})


class ReviewSeederWorker(BaseWorker[ReviewRequested]):
    WORKER_NAME: ClassVar[str] = "review-seeder"
    INPUT_EVENT: ClassVar[type[BaseEvent]] = ReviewRequested
    LANE: ClassVar[str] = "hot"

    def __init__(
        self,
        redis: Redis,
        *,
        sessionmaker: Optional[async_sessionmaker[AsyncSession]] = None,
        now: Callable[[], datetime] | None = None,
        **kwargs,
    ) -> None:
        super().__init__(redis, now=now, **kwargs)
        self._sessionmaker = sessionmaker

    async def _phase(self, track_id: uuid.UUID, phase: str) -> None:
        await set_track_phase(self.redis, track_id, phase, worker=self.WORKER_NAME)

    async def handle(self, event: ReviewRequested) -> None:
        if event.reason not in _QUEUEABLE_REASONS:
            # failed_review: track stays in tracks.status=FAILED_REVIEW; no
            # review_queue row needed.
            logger.info(
                "review_seeder_skip_unqueueable",
                extra={
                    "track_id": str(event.track_id),
                    "reason": event.reason,
                    "phase": "review_seeder.skipped",
                },
            )
            return

        await self._phase(event.track_id, "review_seeder.received")

        sessionmaker = self._sessionmaker or _resolve_default_sessionmaker()
        # The candidate_ids list is ordered best-first per scoring-worker;
        # the top entry is what the user sees first in the Tinder deck.
        top_candidate_id = event.candidate_ids[0] if event.candidate_ids else None

        async with sessionmaker() as session:
            # Idempotency: replay-safe by (track_id, candidate_id) uniqueness.
            existing = (
                await session.execute(
                    select(ReviewQueueEntry).where(
                        ReviewQueueEntry.track_id == event.track_id,
                        ReviewQueueEntry.candidate_id == top_candidate_id,
                    )
                )
            ).scalar_one_or_none()
            if existing is not None:
                logger.info(
                    "review_seeder_replay",
                    extra={
                        "track_id": str(event.track_id),
                        "review_queue_id": str(existing.id),
                        "phase": "review_seeder.replay",
                    },
                )
                return

            entry = ReviewQueueEntry(
                track_id=event.track_id,
                candidate_id=top_candidate_id,
                reason=event.reason,
                status="pending",
            )
            session.add(entry)
            await session.commit()

        await self._phase(event.track_id, "review_seeder.queued")
        logger.info(
            "review_seeder_queued",
            extra={
                "track_id": str(event.track_id),
                "candidate_id": str(top_candidate_id) if top_candidate_id else None,
                "reason": event.reason,
                "input_event_id": str(event.event_id),
                "phase": "review_seeder.queued",
            },
        )


def _resolve_default_sessionmaker() -> async_sessionmaker[AsyncSession]:
    """Lazy import so unit tests injecting a sessionmaker don't pay the
    settings/engine bootstrap cost."""
    from db.session import get_sessionmaker

    return get_sessionmaker()


__all__ = ["ReviewSeederWorker"]

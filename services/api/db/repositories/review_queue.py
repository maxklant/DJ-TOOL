from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Optional, Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from db.models import ReviewQueueEntry


class ReviewQueueRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def create(
        self,
        *,
        track_id: uuid.UUID,
        reason: str,
        candidate_id: Optional[uuid.UUID] = None,
        status: str = "pending",
    ) -> ReviewQueueEntry:
        obj = ReviewQueueEntry(
            track_id=track_id,
            candidate_id=candidate_id,
            reason=reason,
            status=status,
        )
        self.session.add(obj)
        await self.session.flush()
        return obj

    async def get(self, id: uuid.UUID) -> Optional[ReviewQueueEntry]:
        return await self.session.get(ReviewQueueEntry, id)

    async def find_by_status(
        self, status: str, limit: int = 100
    ) -> Sequence[ReviewQueueEntry]:
        result = await self.session.execute(
            select(ReviewQueueEntry)
            .where(ReviewQueueEntry.status == status)
            .order_by(ReviewQueueEntry.queued_at.asc())
            .limit(limit)
        )
        return result.scalars().all()

    async def find_for_track(
        self, track_id: uuid.UUID
    ) -> Sequence[ReviewQueueEntry]:
        result = await self.session.execute(
            select(ReviewQueueEntry).where(
                ReviewQueueEntry.track_id == track_id
            )
        )
        return result.scalars().all()

    async def record_decision(
        self, id: uuid.UUID, *, decision: str, status: str = "decided"
    ) -> None:
        entry = await self.session.get(ReviewQueueEntry, id)
        if entry is None:
            raise LookupError(f"review_queue entry {id} not found")
        entry.decision = decision
        entry.status = status
        entry.reviewed_at = datetime.now(tz=timezone.utc)
        await self.session.flush()

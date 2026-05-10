from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional, Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from db.models import RetryLogEntry


class RetryLogRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def record_attempt(
        self,
        *,
        track_id: uuid.UUID,
        stage: str,
        attempt: int,
        reason: str,
        next_attempt_at: Optional[datetime] = None,
    ) -> RetryLogEntry:
        obj = RetryLogEntry(
            track_id=track_id,
            stage=stage,
            attempt=attempt,
            reason=reason,
            next_attempt_at=next_attempt_at,
        )
        self.session.add(obj)
        await self.session.flush()
        return obj

    async def find_for_track(
        self, track_id: uuid.UUID
    ) -> Sequence[RetryLogEntry]:
        result = await self.session.execute(
            select(RetryLogEntry)
            .where(RetryLogEntry.track_id == track_id)
            .order_by(RetryLogEntry.failed_at.asc())
        )
        return result.scalars().all()

    async def latest_for_track_stage(
        self, track_id: uuid.UUID, stage: str
    ) -> Optional[RetryLogEntry]:
        result = await self.session.execute(
            select(RetryLogEntry)
            .where(RetryLogEntry.track_id == track_id)
            .where(RetryLogEntry.stage == stage)
            .order_by(RetryLogEntry.failed_at.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

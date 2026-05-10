from __future__ import annotations

import uuid
from typing import Optional, Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from db.models import Validation


class ValidationRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def create(
        self,
        *,
        track_id: uuid.UUID,
        stage: int,
        validation_score: int,
        bitrate: Optional[int] = None,
        spectral_cutoff_hz: Optional[int] = None,
        fake_flac: bool = False,
        clipped: bool = False,
        suspicious: bool = False,
        reason: Optional[str] = None,
    ) -> Validation:
        if stage not in (1, 2):
            raise ValueError(f"stage must be 1 or 2, got {stage}")
        obj = Validation(
            track_id=track_id,
            stage=stage,
            validation_score=validation_score,
            bitrate=bitrate,
            spectral_cutoff_hz=spectral_cutoff_hz,
            fake_flac=fake_flac,
            clipped=clipped,
            suspicious=suspicious,
            reason=reason,
        )
        self.session.add(obj)
        await self.session.flush()
        return obj

    async def get(self, id: uuid.UUID) -> Optional[Validation]:
        return await self.session.get(Validation, id)

    async def latest_for_track(
        self, track_id: uuid.UUID, stage: int
    ) -> Optional[Validation]:
        result = await self.session.execute(
            select(Validation)
            .where(Validation.track_id == track_id)
            .where(Validation.stage == stage)
            .order_by(Validation.validated_at.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def list_for_track(self, track_id: uuid.UUID) -> Sequence[Validation]:
        result = await self.session.execute(
            select(Validation)
            .where(Validation.track_id == track_id)
            .order_by(Validation.stage.asc(), Validation.validated_at.desc())
        )
        return result.scalars().all()

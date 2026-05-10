from __future__ import annotations

import uuid
from typing import Optional, Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from db.models import Candidate


class CandidateRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def create(
        self,
        *,
        track_id: uuid.UUID,
        uploader: str,
        filename: str,
        score: int,
        confidence: float,
        bitrate: Optional[int] = None,
        codec: Optional[str] = None,
        source: str = "slskd",
        download_url: Optional[str] = None,
    ) -> Candidate:
        obj = Candidate(
            track_id=track_id,
            uploader=uploader,
            filename=filename,
            score=score,
            confidence=confidence,
            bitrate=bitrate,
            codec=codec,
            source=source,
            download_url=download_url,
        )
        self.session.add(obj)
        await self.session.flush()
        return obj

    async def get(self, id: uuid.UUID) -> Optional[Candidate]:
        return await self.session.get(Candidate, id)

    async def list_for_track(self, track_id: uuid.UUID) -> Sequence[Candidate]:
        result = await self.session.execute(
            select(Candidate)
            .where(Candidate.track_id == track_id)
            .order_by(Candidate.score.desc())
        )
        return result.scalars().all()

    async def top_score_for_track(
        self, track_id: uuid.UUID
    ) -> Optional[Candidate]:
        result = await self.session.execute(
            select(Candidate)
            .where(Candidate.track_id == track_id)
            .order_by(Candidate.score.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def top_n_for_track(
        self, track_id: uuid.UUID, n: int = 2
    ) -> Sequence[Candidate]:
        """Top-N by score. Used by scoring-worker for confidence-gap routing."""
        result = await self.session.execute(
            select(Candidate)
            .where(Candidate.track_id == track_id)
            .order_by(Candidate.score.desc())
            .limit(n)
        )
        return result.scalars().all()

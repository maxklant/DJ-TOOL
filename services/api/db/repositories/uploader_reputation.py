from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from db.models import UploaderReputation


class UploaderReputationRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_by_name(self, uploader_name: str) -> Optional[UploaderReputation]:
        result = await self.session.execute(
            select(UploaderReputation).where(
                UploaderReputation.uploader_name == uploader_name
            )
        )
        return result.scalar_one_or_none()

    async def upsert(
        self,
        *,
        uploader_name: str,
        trust_score: float = 0.0,
    ) -> UploaderReputation:
        """Insert if missing; otherwise leave the existing row alone."""
        stmt = (
            pg_insert(UploaderReputation)
            .values(uploader_name=uploader_name, trust_score=trust_score)
            .on_conflict_do_nothing(index_elements=["uploader_name"])
        )
        await self.session.execute(stmt)
        await self.session.flush()
        existing = await self.get_by_name(uploader_name)
        assert existing is not None  # upsert just inserted or row already existed
        return existing

    async def record_successful_download(self, uploader_name: str) -> None:
        rep = await self.upsert(uploader_name=uploader_name)
        rep.successful_downloads += 1
        rep.updated_at = datetime.now(tz=timezone.utc)
        await self.session.flush()

    async def record_fake_flac(self, uploader_name: str) -> None:
        rep = await self.upsert(uploader_name=uploader_name)
        rep.fake_flac_count += 1
        rep.updated_at = datetime.now(tz=timezone.utc)
        await self.session.flush()

    async def set_trust_score(
        self, uploader_name: str, trust_score: float
    ) -> None:
        rep = await self.upsert(uploader_name=uploader_name)
        rep.trust_score = trust_score
        rep.updated_at = datetime.now(tz=timezone.utc)
        await self.session.flush()

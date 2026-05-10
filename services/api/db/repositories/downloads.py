from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional, Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import func

from db.models import Download


class DownloadRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def create(
        self,
        *,
        track_id: uuid.UUID,
        candidate_id: uuid.UUID,
        file_path: str,
        hash_sha256: Optional[str] = None,
        filesize: Optional[int] = None,
        status: str = "completed",
    ) -> Download:
        obj = Download(
            track_id=track_id,
            candidate_id=candidate_id,
            file_path=file_path,
            hash_sha256=hash_sha256,
            filesize=filesize,
            status=status,
        )
        self.session.add(obj)
        await self.session.flush()
        return obj

    async def get(self, id: uuid.UUID) -> Optional[Download]:
        return await self.session.get(Download, id)

    async def list_for_track(self, track_id: uuid.UUID) -> Sequence[Download]:
        result = await self.session.execute(
            select(Download).where(Download.track_id == track_id)
        )
        return result.scalars().all()

    async def archive(
        self,
        id: uuid.UUID,
        *,
        archived_at: datetime,
        delete_after: datetime,
    ) -> None:
        download = await self.session.get(Download, id)
        if download is None:
            raise LookupError(f"download {id} not found")
        download.archived_at = archived_at
        download.delete_after = delete_after
        await self.session.flush()

    async def find_due_for_deletion(self, limit: int = 100) -> Sequence[Download]:
        """Storage policy: rows where delete_after < NOW() are reclaimable."""
        result = await self.session.execute(
            select(Download)
            .where(Download.delete_after.is_not(None))
            .where(Download.delete_after < func.now())
            .limit(limit)
        )
        return result.scalars().all()

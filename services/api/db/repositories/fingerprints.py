from __future__ import annotations

import uuid
from typing import Optional, Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from db.models import Fingerprint


class FingerprintRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def create(
        self,
        *,
        track_id: uuid.UUID,
        chromaprint_hash: str,
        duration_ms: int,
        duplicate_of_track_id: Optional[uuid.UUID] = None,
    ) -> Fingerprint:
        obj = Fingerprint(
            track_id=track_id,
            chromaprint_hash=chromaprint_hash,
            duration_ms=duration_ms,
            duplicate_of_track_id=duplicate_of_track_id,
        )
        self.session.add(obj)
        await self.session.flush()
        return obj

    async def get(self, id: uuid.UUID) -> Optional[Fingerprint]:
        return await self.session.get(Fingerprint, id)

    async def find_by_hash(
        self, chromaprint_hash: str
    ) -> Sequence[Fingerprint]:
        result = await self.session.execute(
            select(Fingerprint).where(
                Fingerprint.chromaprint_hash == chromaprint_hash
            )
        )
        return result.scalars().all()

    async def find_duplicates_of(
        self, canonical_track_id: uuid.UUID
    ) -> Sequence[Fingerprint]:
        result = await self.session.execute(
            select(Fingerprint).where(
                Fingerprint.duplicate_of_track_id == canonical_track_id
            )
        )
        return result.scalars().all()

    async def mark_duplicate_of(
        self, id: uuid.UUID, canonical_track_id: uuid.UUID
    ) -> None:
        fp = await self.session.get(Fingerprint, id)
        if fp is None:
            raise LookupError(f"fingerprint {id} not found")
        fp.duplicate_of_track_id = canonical_track_id
        await self.session.flush()

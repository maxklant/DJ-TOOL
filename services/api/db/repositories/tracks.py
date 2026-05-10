from __future__ import annotations

import uuid
from typing import Optional, Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from db.enums import TrackStatus
from db.models import Track


class TrackRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def create(
        self,
        *,
        playlist_id: uuid.UUID,
        artist: str,
        title: str,
        duration_ms: int,
        spotify_uri: str,
        isrc: Optional[str] = None,
        normalized_name: Optional[str] = None,
        status: TrackStatus = TrackStatus.DISCOVERED,
    ) -> Track:
        obj = Track(
            playlist_id=playlist_id,
            artist=artist,
            title=title,
            duration_ms=duration_ms,
            spotify_uri=spotify_uri,
            isrc=isrc,
            normalized_name=normalized_name,
            status=status,
        )
        self.session.add(obj)
        await self.session.flush()
        return obj

    async def get(self, id: uuid.UUID) -> Optional[Track]:
        return await self.session.get(Track, id)

    async def find_by_status(
        self,
        status: TrackStatus,
        limit: int = 100,
    ) -> Sequence[Track]:
        result = await self.session.execute(
            select(Track).where(Track.status == status).limit(limit)
        )
        return result.scalars().all()

    async def list_for_playlist(self, playlist_id: uuid.UUID) -> Sequence[Track]:
        result = await self.session.execute(
            select(Track).where(Track.playlist_id == playlist_id)
        )
        return result.scalars().all()

    async def set_status(self, id: uuid.UUID, status: TrackStatus) -> None:
        track = await self.session.get(Track, id)
        if track is None:
            raise LookupError(f"track {id} not found")
        track.status = status
        await self.session.flush()

    async def set_normalized_name(
        self, id: uuid.UUID, normalized_name: str
    ) -> None:
        track = await self.session.get(Track, id)
        if track is None:
            raise LookupError(f"track {id} not found")
        track.normalized_name = normalized_name
        await self.session.flush()

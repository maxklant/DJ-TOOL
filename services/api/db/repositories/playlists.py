from __future__ import annotations

import uuid
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from db.models import Playlist


class PlaylistRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def create(
        self,
        *,
        spotify_id: str,
        name: str,
        checksum: str,
    ) -> Playlist:
        obj = Playlist(spotify_id=spotify_id, name=name, checksum=checksum)
        self.session.add(obj)
        await self.session.flush()
        return obj

    async def get(self, id: uuid.UUID) -> Optional[Playlist]:
        return await self.session.get(Playlist, id)

    async def get_by_spotify_id(self, spotify_id: str) -> Optional[Playlist]:
        result = await self.session.execute(
            select(Playlist).where(Playlist.spotify_id == spotify_id)
        )
        return result.scalar_one_or_none()

    async def get_by_checksum(self, checksum: str) -> Optional[Playlist]:
        result = await self.session.execute(
            select(Playlist).where(Playlist.checksum == checksum)
        )
        return result.scalar_one_or_none()

    async def update_checksum(self, id: uuid.UUID, checksum: str) -> None:
        playlist = await self.session.get(Playlist, id)
        if playlist is None:
            raise LookupError(f"playlist {id} not found")
        playlist.checksum = checksum
        await self.session.flush()

    async def delete(self, id: uuid.UUID) -> None:
        playlist = await self.session.get(Playlist, id)
        if playlist is not None:
            await self.session.delete(playlist)
            await self.session.flush()

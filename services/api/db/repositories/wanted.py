"""Repository for `wanted_tracks` (Chain 16).

`match_library` is shared by the api (after adding entries, or on request)
and the library-scanner (after every scan that changed files).
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from db.models import LibraryTrack, WantedTrack
from shared.library.wanted import build_index, find_match


class WantedRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def match_library(self, now: datetime) -> int:
        """Mark every `wanted` entry that now has a matching NAS library
        track as `found`. Returns how many changed."""
        wanted = (await self.session.execute(
            select(WantedTrack).where(WantedTrack.status == "wanted").order_by(WantedTrack.created_at)
        )).scalars().all()
        if not wanted:
            return 0
        rows = await self.session.execute(
            select(LibraryTrack.id, LibraryTrack.artist, LibraryTrack.title)
            .where(LibraryTrack.missing_since.is_(None))
            .order_by(LibraryTrack.rel_path)
        )
        index = build_index(rows.all())
        found = 0
        for w in wanted:
            hit = find_match(w.artist, w.title, index)
            if hit is not None:
                w.status, w.library_track_id, w.found_at, w.updated_at = "found", hit, now, now
                found += 1
        await self.session.flush()
        return found


__all__ = ["WantedRepository"]

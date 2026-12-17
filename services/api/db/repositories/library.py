"""Repository for `library_tracks` (Chain 12).

Used by the library-scanner to keep the table in step with the NAS folder.
Upserts are keyed on `rel_path`; disappearing files are flagged with
`missing_since` rather than deleted.
"""
from __future__ import annotations

from dataclasses import asdict
from datetime import datetime
from typing import Iterable, Optional, Sequence

from sqlalchemy import case, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from db.models import LibraryTrack

_ENTRY_FIELDS = (
    "rel_path", "size_bytes", "mtime_ns", "artist", "title", "genre",
    "folder_genre", "bpm", "camelot_key", "duration_ms", "codec",
    "bitrate_kbps", "sample_rate",
)


class LibraryRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def index(self) -> dict[str, tuple[int, int, bool]]:
        """`{rel_path: (size_bytes, mtime_ns, is_missing)}` for every row."""
        rows = await self.session.execute(
            select(
                LibraryTrack.rel_path,
                LibraryTrack.size_bytes,
                LibraryTrack.mtime_ns,
                LibraryTrack.missing_since,
            )
        )
        return {r[0]: (int(r[1]), int(r[2]), r[3] is not None) for r in rows.all()}

    async def upsert_entries(self, entries: Sequence[object], now: datetime) -> int:
        """Insert or update scanned entries (any object with the LibraryEntry
        fields). Clears `missing_since` for files that came back."""
        if not entries:
            return 0
        values = []
        for e in entries:
            d = asdict(e) if hasattr(e, "__dataclass_fields__") else dict(e)  # type: ignore[arg-type]
            row = {k: d[k] for k in _ENTRY_FIELDS}
            row["last_seen_at"] = now
            row["missing_since"] = None
            row["key_source"] = "tag" if row["camelot_key"] else None
            values.append(row)
        stmt = insert(LibraryTrack).values(values)
        update_cols = {k: stmt.excluded[k] for k in _ENTRY_FIELDS if k not in ("rel_path", "camelot_key")}
        update_cols["last_seen_at"] = stmt.excluded.last_seen_at
        update_cols["missing_since"] = None
        # A key tag in the file always wins; without one, keep what the
        # library-analyzer measured earlier (re-tagging a file, e.g. by the
        # homelab sorter, must not throw that work away).
        update_cols["camelot_key"] = func.coalesce(stmt.excluded.camelot_key, LibraryTrack.camelot_key)
        update_cols["key_source"] = case(
            (stmt.excluded.camelot_key.is_not(None), "tag"),
            else_=LibraryTrack.key_source,
        )
        stmt = stmt.on_conflict_do_update(index_elements=["rel_path"], set_=update_cols)
        await self.session.execute(stmt)
        return len(values)

    async def mark_missing(self, rel_paths: Iterable[str], now: datetime) -> int:
        paths = list(rel_paths)
        if not paths:
            return 0
        result = await self.session.execute(
            update(LibraryTrack)
            .where(LibraryTrack.rel_path.in_(paths), LibraryTrack.missing_since.is_(None))
            .values(missing_since=now)
        )
        return int(result.rowcount or 0)

    # --- Chain 13: key analysis ------------------------------------------

    async def next_without_key(self, limit: int) -> Sequence[LibraryTrack]:
        """Present tracks without a key that were never analysed, oldest first."""
        rows = await self.session.execute(
            select(LibraryTrack)
            .where(
                LibraryTrack.camelot_key.is_(None),
                LibraryTrack.key_analyzed_at.is_(None),
                LibraryTrack.missing_since.is_(None),
            )
            .order_by(LibraryTrack.first_seen_at, LibraryTrack.rel_path)
            .limit(limit)
        )
        return rows.scalars().all()

    async def save_key_analysis(
        self, track_id, camelot_key: Optional[str], now: datetime, error: Optional[str] = None
    ) -> None:
        values = {"key_analyzed_at": now, "key_error": error}
        if camelot_key:
            values.update(camelot_key=camelot_key, key_source="analysis")
        await self.session.execute(
            update(LibraryTrack)
            .where(LibraryTrack.id == track_id, LibraryTrack.camelot_key.is_(None))
            .values(**values)
        )

    async def key_counts(self) -> dict[str, int]:
        """present / with_key (by source) / todo / failed, for progress display."""
        present = LibraryTrack.missing_since.is_(None)
        row = (await self.session.execute(
            select(
                func.count().filter(present),
                func.count().filter(present, LibraryTrack.key_source == "tag"),
                func.count().filter(present, LibraryTrack.key_source == "analysis"),
                func.count().filter(present, LibraryTrack.camelot_key.is_(None), LibraryTrack.key_analyzed_at.is_(None)),
                func.count().filter(present, LibraryTrack.camelot_key.is_(None), LibraryTrack.key_analyzed_at.is_not(None)),
            ).select_from(LibraryTrack)
        )).one()
        return {"present": row[0], "key_from_tag": row[1], "key_from_analysis": row[2],
                "key_todo": row[3], "key_failed": row[4]}

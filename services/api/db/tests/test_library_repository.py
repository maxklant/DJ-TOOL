"""Chain 12: library_tracks round-trip + upsert/missing behaviour."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from db.models import LibraryTrack
from db.repositories.library import LibraryRepository
from shared.library.nas_scan import LibraryEntry


def _entry(rel: str, **kw) -> LibraryEntry:
    base = dict(
        rel_path=rel, size_bytes=1000, mtime_ns=1, artist="A", title="T",
        genre="Techno", folder_genre="Techno", bpm=128.0, camelot_key="8A",
        duration_ms=300000, codec="flac", bitrate_kbps=900, sample_rate=44100,
    )
    base.update(kw)
    return LibraryEntry(**base)


async def test_upsert_insert_then_update(session):
    repo = LibraryRepository(session)
    t0 = datetime(2026, 12, 17, tzinfo=timezone.utc)
    assert await repo.upsert_entries([_entry("Techno/a.flac"), _entry("House/b.mp3", codec="mp3")], t0) == 2
    idx = await repo.index()
    assert idx == {"Techno/a.flac": (1000, 1, False), "House/b.mp3": (1000, 1, False)}

    await repo.upsert_entries([replace(_entry("Techno/a.flac"), size_bytes=2000, bpm=130.0)], t0 + timedelta(hours=1))
    row = (await session.execute(select(LibraryTrack).where(LibraryTrack.rel_path == "Techno/a.flac"))).scalar_one()
    assert row.size_bytes == 2000 and row.bpm == 130.0
    assert row.last_seen_at == t0 + timedelta(hours=1)
    assert row.first_seen_at is not None


async def test_mark_missing_and_comeback(session):
    repo = LibraryRepository(session)
    t0 = datetime(2026, 12, 17, tzinfo=timezone.utc)
    await repo.upsert_entries([_entry("x.flac"), _entry("y.flac")], t0)
    assert await repo.mark_missing(["x.flac"], t0) == 1
    assert await repo.mark_missing(["x.flac"], t0) == 0  # already missing
    assert (await repo.index())["x.flac"][2] is True

    await repo.upsert_entries([_entry("x.flac")], t0 + timedelta(minutes=5))
    assert (await repo.index())["x.flac"][2] is False


async def test_empty_inputs_are_noops(session):
    repo = LibraryRepository(session)
    now = datetime.now(timezone.utc)
    assert await repo.upsert_entries([], now) == 0
    assert await repo.mark_missing([], now) == 0

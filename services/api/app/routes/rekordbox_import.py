"""Rekordbox playlist import (Chain 17).

`POST /sets/import/rekordbox` takes the XML Rekordbox writes with
"File → Export Collection in xml format" as the request body. Every
playlist becomes a set of NAS library tracks; a playlist imported before
replaces the track list of its earlier set. Tracks that are not on the
NAS are reported, and on request put on the wanted list.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.routes.sets import MAX_SET_TRACKS, _xml_root
from db.models import DjSet, DjSetTrack, LibraryTrack, WantedTrack
from db.session import get_session
from shared.library.rekordbox_import import LibraryMatcher, RekordboxXmlError, parse_rekordbox_xml
from shared.library.wanted import match_key

router = APIRouter(prefix="/sets", tags=["sets"])

MAX_XML_BYTES = 100 * 1024 * 1024
MAX_MISSING_LISTED = 300


class ImportedPlaylist(BaseModel):
    name: str
    set_id: Optional[UUID] = None
    created: bool = False
    tracks: int
    matched: int
    truncated: bool = False


class MissingTrack(BaseModel):
    artist: str
    title: str
    location: str
    playlists: list[str]


class RekordboxImportResult(BaseModel):
    playlists: list[ImportedPlaylist]
    tracks_total: int
    tracks_matched: int
    missing_total: int
    missing: list[MissingTrack]
    wanted_added: int


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _unique_paths(paths: list[str]) -> list[str]:
    seen: dict[str, int] = {}
    out = []
    for p in paths:
        n = seen.get(p.lower(), 0) + 1
        seen[p.lower()] = n
        out.append(p if n == 1 else f"{p} ({n})")
    return out


@router.post("/import/rekordbox", response_model=RekordboxImportResult)
async def import_rekordbox(
    request: Request,
    add_missing_to_wanted: bool = Query(False),
    root: Optional[str] = Query(None, description="NAS library folder as Rekordbox sees it, e.g. M:/bibliotheek"),
    session: AsyncSession = Depends(get_session),
) -> RekordboxImportResult:
    data = await request.body()
    if len(data) > MAX_XML_BYTES:
        raise HTTPException(status_code=413, detail="file larger than 100 MB")
    if not data.strip():
        raise HTTPException(status_code=422, detail="empty body; send the Rekordbox XML file")
    try:
        playlists = parse_rekordbox_xml(data)
    except RekordboxXmlError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    rows = (await session.execute(
        select(LibraryTrack.id, LibraryTrack.rel_path, LibraryTrack.artist, LibraryTrack.title)
        .where(LibraryTrack.missing_since.is_(None))
        .order_by(LibraryTrack.rel_path)
    )).all()
    matcher = LibraryMatcher(rows, root=_xml_root(root))

    all_sets = (await session.execute(select(DjSet))).scalars().all()
    imported = {s.source_key: s for s in all_sets if s.source == "rekordbox" and s.source_key}
    manual_names = {s.name.lower() for s in all_sets if s.source != "rekordbox"}

    now = _now()
    hits: dict[str, Optional[UUID]] = {}
    missing: dict[str, tuple] = {}          # rb key -> (track, [playlist names])
    results: list[ImportedPlaylist] = []

    for pl, key in zip(playlists, _unique_paths([p.path for p in playlists])):
        ids: list[UUID] = []
        for t in pl.tracks:
            if t.key not in hits:
                hits[t.key] = matcher.match(t)
            hit = hits[t.key]
            if hit is not None:
                ids.append(hit)
            else:
                entry = missing.setdefault(t.key, (t, []))
                if key not in entry[1]:
                    entry[1].append(key)
        truncated = len(ids) > MAX_SET_TRACKS
        ids = ids[:MAX_SET_TRACKS]

        s = imported.get(key)
        if s is None and not ids:
            results.append(ImportedPlaylist(name=key, tracks=len(pl.tracks), matched=0))
            continue
        created = s is None
        if created:
            name = key if key.lower() not in manual_names else f"{key} (Rekordbox)"
            s = DjSet(name=name, source="rekordbox", source_key=key, created_at=now, updated_at=now)
            session.add(s)
            await session.flush()
            imported[key] = s
        else:
            await session.execute(delete(DjSetTrack).where(DjSetTrack.set_id == s.id))
            s.updated_at = now
        for pos, tid in enumerate(ids):
            session.add(DjSetTrack(set_id=s.id, position=pos, library_track_id=tid))
        results.append(ImportedPlaylist(name=s.name, set_id=s.id, created=created, tracks=len(pl.tracks),
                                        matched=len(ids), truncated=truncated))

    wanted_added = 0
    if add_missing_to_wanted and missing:
        taken = set((await session.execute(select(WantedTrack.match_key))).scalars())
        for t, names in missing.values():
            if not t.artist or not t.title:
                continue
            k = match_key(t.artist, t.title)
            if k in taken:
                continue
            taken.add(k)
            session.add(WantedTrack(artist=t.artist, title=t.title, match_key=k, origin="rekordbox",
                                    notes=f"Rekordbox: {names[0]}", created_at=now, updated_at=now))
            wanted_added += 1

    await session.commit()
    return RekordboxImportResult(
        playlists=results,
        tracks_total=len(hits),
        tracks_matched=sum(1 for v in hits.values() if v is not None),
        missing_total=len(missing),
        missing=[MissingTrack(artist=t.artist, title=t.title, location=t.location, playlists=names)
                 for t, names in list(missing.values())[:MAX_MISSING_LISTED]],
        wanted_added=wanted_added,
    )


__all__ = ["router"]

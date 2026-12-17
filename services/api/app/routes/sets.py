"""Set builder endpoints (Chain 14).

Sets are ordered lists of NAS library tracks. Suggestions for the next track
come from fixed mixing rules (`shared/library/harmonic.py`): a neighbouring
Camelot key and a tempo within ±6 % (half/double time allowed).

- `GET    /sets`                      all sets with track count + length
- `POST   /sets`                      create `{name}`
- `GET    /sets/{id}`                 set + ordered tracks + transition per step
- `PATCH  /sets/{id}`                 rename / notes
- `PUT    /sets/{id}/tracks`          replace the ordered track list
- `DELETE /sets/{id}`
- `GET    /sets/{id}/suggestions`     next-track candidates for the last (or `after`) track
"""
from __future__ import annotations

import os
import re
from datetime import datetime, timezone
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.routes.library import LibraryTrackOut, _to_out
from db.models import DjSet, DjSetTrack, LibraryTrack
from db.session import get_session
from shared.library.harmonic import (
    DEFAULT_BPM_TOLERANCE,
    bpm_ranges,
    key_neighbours,
    score,
    transition,
)
from shared.library.rekordbox_xml import DEFAULT_ROOT, XmlTrack, build_xml

router = APIRouter(prefix="/sets", tags=["sets"])

MAX_SET_TRACKS = 1000
CANDIDATE_POOL = 2000


class SetSummary(BaseModel):
    id: UUID
    name: str
    track_count: int
    duration_ms: int
    updated_at: datetime
    source: str = "manual"          # 'manual' | 'rekordbox' (Chain 17)


class SetCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class SetPatch(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    notes: Optional[str] = Field(default=None, max_length=5000)


class SetTracksIn(BaseModel):
    track_ids: list[UUID] = Field(max_length=MAX_SET_TRACKS)


class TransitionOut(BaseModel):
    key_relation: Optional[str] = None
    bpm_delta_pct: Optional[float] = None
    halftime: bool = False
    key_unknown: bool = False


class SetTrackOut(BaseModel):
    position: int
    track: LibraryTrackOut
    transition: Optional[TransitionOut] = None   # from the previous track


class SetDetail(BaseModel):
    id: UUID
    name: str
    notes: Optional[str] = None
    source: str = "manual"
    duration_ms: int
    tracks: list[SetTrackOut]


class Suggestion(BaseModel):
    track: LibraryTrackOut
    transition: TransitionOut
    score: float


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _transition_out(prev: LibraryTrack, nxt: LibraryTrack) -> TransitionOut:
    t = transition(prev.camelot_key, prev.bpm, nxt.camelot_key, nxt.bpm)
    return TransitionOut(key_relation=t.key_relation, bpm_delta_pct=t.bpm_delta_pct,
                         halftime=t.halftime, key_unknown=t.key_unknown)


async def _get_set(session: AsyncSession, set_id: UUID) -> DjSet:
    row = await session.get(DjSet, set_id)
    if row is None:
        raise HTTPException(status_code=404, detail="set not found")
    return row


async def _set_tracks(session: AsyncSession, set_id: UUID) -> list[LibraryTrack]:
    rows = await session.execute(
        select(LibraryTrack)
        .join(DjSetTrack, DjSetTrack.library_track_id == LibraryTrack.id)
        .where(DjSetTrack.set_id == set_id)
        .order_by(DjSetTrack.position)
    )
    return list(rows.scalars().all())


async def _detail(session: AsyncSession, s: DjSet) -> SetDetail:
    tracks = await _set_tracks(session, s.id)
    items = []
    for i, t in enumerate(tracks):
        items.append(SetTrackOut(
            position=i,
            track=_to_out(t),
            transition=_transition_out(tracks[i - 1], t) if i else None,
        ))
    return SetDetail(
        id=s.id, name=s.name, notes=s.notes, source=s.source,
        duration_ms=sum(t.duration_ms or 0 for t in tracks),
        tracks=items,
    )


@router.get("", response_model=list[SetSummary])
async def list_sets(session: AsyncSession = Depends(get_session)) -> list[SetSummary]:
    count = func.count(DjSetTrack.library_track_id)
    dur = func.coalesce(func.sum(LibraryTrack.duration_ms), 0)
    rows = await session.execute(
        select(DjSet, count, dur)
        .outerjoin(DjSetTrack, DjSetTrack.set_id == DjSet.id)
        .outerjoin(LibraryTrack, LibraryTrack.id == DjSetTrack.library_track_id)
        .group_by(DjSet.id)
        .order_by(DjSet.updated_at.desc(), DjSet.name)
    )
    return [
        SetSummary(id=s.id, name=s.name, track_count=int(c), duration_ms=int(d), updated_at=s.updated_at,
                   source=s.source)
        for s, c, d in rows.all()
    ]


@router.post("", response_model=SetDetail, status_code=status.HTTP_201_CREATED)
async def create_set(body: SetCreate, session: AsyncSession = Depends(get_session)) -> SetDetail:
    now = _now()
    s = DjSet(name=body.name.strip(), created_at=now, updated_at=now)
    session.add(s)
    await session.flush()
    await session.commit()
    return await _detail(session, s)


@router.get("/{set_id}", response_model=SetDetail)
async def get_set(set_id: UUID, session: AsyncSession = Depends(get_session)) -> SetDetail:
    return await _detail(session, await _get_set(session, set_id))


@router.patch("/{set_id}", response_model=SetDetail)
async def patch_set(set_id: UUID, body: SetPatch, session: AsyncSession = Depends(get_session)) -> SetDetail:
    s = await _get_set(session, set_id)
    if body.name is not None:
        s.name = body.name.strip()
    if body.notes is not None:
        s.notes = body.notes
    s.updated_at = _now()
    await session.commit()
    return await _detail(session, s)


@router.put("/{set_id}/tracks", response_model=SetDetail)
async def put_set_tracks(set_id: UUID, body: SetTracksIn,
                         session: AsyncSession = Depends(get_session)) -> SetDetail:
    s = await _get_set(session, set_id)
    ids = list(body.track_ids)
    if ids:
        found = set((await session.execute(
            select(LibraryTrack.id).where(LibraryTrack.id.in_(set(ids)))
        )).scalars().all())
        unknown = [str(i) for i in ids if i not in found]
        if unknown:
            raise HTTPException(status_code=422, detail={"unknown_track_ids": unknown[:10]})
    await session.execute(delete(DjSetTrack).where(DjSetTrack.set_id == set_id))
    for pos, tid in enumerate(ids):
        session.add(DjSetTrack(set_id=set_id, position=pos, library_track_id=tid))
    s.updated_at = _now()
    await session.commit()
    return await _detail(session, s)


@router.delete("/{set_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_set(set_id: UUID, session: AsyncSession = Depends(get_session)) -> Response:
    s = await _get_set(session, set_id)
    await session.delete(s)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{set_id}/suggestions", response_model=list[Suggestion])
async def suggestions(
    set_id: UUID,
    after: Optional[UUID] = Query(default=None, description="base track; default = last track of the set"),
    genre: Optional[str] = Query(default=None, max_length=200),
    tolerance_pct: float = Query(default=DEFAULT_BPM_TOLERANCE * 100, ge=1, le=15),
    limit: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
) -> list[Suggestion]:
    await _get_set(session, set_id)
    in_set = await _set_tracks(session, set_id)
    if after is not None:
        base = await session.get(LibraryTrack, after)
        if base is None:
            raise HTTPException(status_code=404, detail="base track not found")
    elif in_set:
        base = in_set[-1]
    else:
        return []

    tol = tolerance_pct / 100.0
    where = [
        LibraryTrack.missing_since.is_(None),
        LibraryTrack.id.not_in([t.id for t in in_set] + [base.id]),
    ]
    neighbours = key_neighbours(base.camelot_key)
    if neighbours:
        where.append(or_(LibraryTrack.camelot_key.in_(list(neighbours)), LibraryTrack.camelot_key.is_(None)))
    if base.bpm:
        where.append(or_(
            LibraryTrack.bpm.is_(None),
            *[LibraryTrack.bpm.between(lo, hi) for lo, hi in bpm_ranges(base.bpm, tol)],
        ))
    if genre:
        where.append(LibraryTrack.folder_genre == genre)

    pool = (await session.execute(
        select(LibraryTrack).where(*where).order_by(LibraryTrack.artist, LibraryTrack.title).limit(CANDIDATE_POOL)
    )).scalars().all()

    ranked = []
    for c in pool:
        t = transition(base.camelot_key, base.bpm, c.camelot_key, c.bpm)
        sc = score(t, same_genre=bool(base.folder_genre and c.folder_genre == base.folder_genre), tolerance=tol)
        if sc > 0:
            ranked.append((sc, c, t))
    ranked.sort(key=lambda x: (-x[0], x[1].artist.lower(), x[1].title.lower()))
    return [
        Suggestion(
            track=_to_out(c),
            transition=TransitionOut(key_relation=t.key_relation, bpm_delta_pct=t.bpm_delta_pct,
                                     halftime=t.halftime, key_unknown=t.key_unknown),
            score=sc,
        )
        for sc, c, t in ranked[:limit]
    ]


# ---------------------------------------------------------------- Chain 15
# Rekordbox XML export. Rekordbox reads the file through its "rekordbox xml"
# view; locations point at the NAS share as the laptop sees it.

def _xml_root(root: Optional[str]) -> str:
    return (root or os.environ.get("REKORDBOX_LIBRARY_ROOT") or DEFAULT_ROOT).strip()


def _xml_track(t: LibraryTrack) -> XmlTrack:
    return XmlTrack(rel_path=t.rel_path, artist=t.artist, title=t.title, genre=t.genre or t.folder_genre,
                    bpm=t.bpm, camelot_key=t.camelot_key, duration_ms=t.duration_ms,
                    size_bytes=t.size_bytes, codec=t.codec, bitrate_kbps=t.bitrate_kbps,
                    sample_rate=t.sample_rate)


def _slug(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-").lower() or "set"


async def _xml_response(session: AsyncSession, sets: list[DjSet], filename: str, root: Optional[str]) -> Response:
    playlists, skipped = [], 0
    for s in sets:
        tracks = await _set_tracks(session, s.id)
        present = [t for t in tracks if t.missing_since is None]
        skipped += len(tracks) - len(present)
        playlists.append((s.name, [_xml_track(t) for t in present]))
    body = build_xml(playlists, root=_xml_root(root))
    return Response(
        content=body,
        media_type="application/xml",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Skipped-Missing": str(skipped),
        },
    )


@router.get("/export/rekordbox.xml")
async def export_all_sets(
    root: Optional[str] = Query(None, description="Library folder as Rekordbox sees it, e.g. M:/bibliotheek"),
    session: AsyncSession = Depends(get_session),
) -> Response:
    sets = list((await session.execute(select(DjSet).order_by(DjSet.name, DjSet.created_at))).scalars().all())
    return await _xml_response(session, sets, "dj-tool-sets.xml", root)


@router.get("/{set_id}/rekordbox.xml")
async def export_set(
    set_id: UUID,
    root: Optional[str] = Query(None, description="Library folder as Rekordbox sees it, e.g. M:/bibliotheek"),
    session: AsyncSession = Depends(get_session),
) -> Response:
    s = await _get_set(session, set_id)
    return await _xml_response(session, [s], f"{_slug(s.name)}.xml", root)


__all__ = ["router"]

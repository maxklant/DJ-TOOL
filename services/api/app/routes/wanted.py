"""Wanted tracks — manual download queue (Chain 16).

A list of tracks Max gets himself. The api only stores the list, builds
store search links and marks entries `found` once a matching file appears
in the NAS library. It never downloads anything and never opens the links.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import case, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.routes.library import LibraryTrackOut, _to_out
from db.enums import TrackStatus
from db.models import LibraryTrack, Track, WantedTrack
from db.repositories.wanted import WantedRepository
from db.session import get_session
from shared.library.wanted import match_key, search_links

router = APIRouter(prefix="/wanted", tags=["wanted"])

WantedStatus = Literal["wanted", "found", "dropped"]
FAILED_PIPELINE_STATUSES = (TrackStatus.REJECTED, TrackStatus.FAILED_REVIEW)


def _check_url(v: Optional[str]) -> Optional[str]:
    if v is None or not v.strip():
        return None
    v = v.strip()
    if not v.lower().startswith(("http://", "https://")):
        raise ValueError("url must start with http:// or https://")
    return v


class SearchLink(BaseModel):
    label: str
    url: str


class WantedIn(BaseModel):
    artist: str = Field(min_length=1, max_length=300)
    title: str = Field(min_length=1, max_length=300)
    notes: Optional[str] = Field(default=None, max_length=2000)
    url: Optional[str] = Field(default=None, max_length=2000)

    _url = field_validator("url")(_check_url)


class WantedPatch(BaseModel):
    artist: Optional[str] = Field(default=None, min_length=1, max_length=300)
    title: Optional[str] = Field(default=None, min_length=1, max_length=300)
    notes: Optional[str] = Field(default=None, max_length=2000)
    url: Optional[str] = Field(default=None, max_length=2000)
    status: Optional[WantedStatus] = None

    _url = field_validator("url")(_check_url)


class WantedOut(BaseModel):
    id: UUID
    artist: str
    title: str
    notes: Optional[str] = None
    url: Optional[str] = None
    origin: str
    status: str
    created_at: datetime
    found_at: Optional[datetime] = None
    links: list[SearchLink]
    library_track: Optional[LibraryTrackOut] = None


class ImportResult(BaseModel):
    added: int
    found: int


class MatchResult(BaseModel):
    found: int


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _out(w: WantedTrack, lib: Optional[LibraryTrack]) -> WantedOut:
    return WantedOut(
        id=w.id, artist=w.artist, title=w.title, notes=w.notes, url=w.url, origin=w.origin,
        status=w.status, created_at=w.created_at, found_at=w.found_at,
        links=[SearchLink(**l) for l in search_links(w.artist, w.title)],
        library_track=_to_out(lib) if lib is not None else None,
    )


async def _one(session: AsyncSession, wanted_id: UUID) -> WantedOut:
    w = await session.get(WantedTrack, wanted_id)
    if w is None:
        raise HTTPException(status_code=404, detail="wanted track not found")
    await session.refresh(w)
    lib = await session.get(LibraryTrack, w.library_track_id) if w.library_track_id else None
    return _out(w, lib)


async def _key_taken(session: AsyncSession, key: str, except_id: Optional[UUID] = None) -> Optional[UUID]:
    q = select(WantedTrack.id).where(WantedTrack.match_key == key)
    if except_id is not None:
        q = q.where(WantedTrack.id != except_id)
    return (await session.execute(q)).scalar_one_or_none()


@router.get("", response_model=list[WantedOut])
async def list_wanted(
    status_: Optional[WantedStatus] = Query(None, alias="status"),
    session: AsyncSession = Depends(get_session),
) -> list[WantedOut]:
    order = case({"wanted": 0, "found": 1, "dropped": 2}, value=WantedTrack.status)
    q = select(WantedTrack).order_by(order, WantedTrack.created_at.desc(), WantedTrack.artist)
    if status_:
        q = q.where(WantedTrack.status == status_)
    rows = (await session.execute(q)).scalars().all()
    lib_ids = [w.library_track_id for w in rows if w.library_track_id]
    libs = {}
    if lib_ids:
        libs = {t.id: t for t in (await session.execute(
            select(LibraryTrack).where(LibraryTrack.id.in_(lib_ids)))).scalars()}
    return [_out(w, libs.get(w.library_track_id)) for w in rows]


@router.post("", response_model=WantedOut, status_code=status.HTTP_201_CREATED)
async def add_wanted(body: WantedIn, session: AsyncSession = Depends(get_session)) -> WantedOut:
    key = match_key(body.artist, body.title)
    if await _key_taken(session, key):
        raise HTTPException(status_code=409, detail="already on the wanted list")
    now = _now()
    w = WantedTrack(artist=body.artist.strip(), title=body.title.strip(), match_key=key,
                    notes=body.notes, url=body.url, origin="manual", created_at=now, updated_at=now)
    session.add(w)
    await session.flush()
    await WantedRepository(session).match_library(now)
    await session.commit()
    return await _one(session, w.id)


@router.patch("/{wanted_id}", response_model=WantedOut)
async def patch_wanted(wanted_id: UUID, body: WantedPatch,
                       session: AsyncSession = Depends(get_session)) -> WantedOut:
    w = await session.get(WantedTrack, wanted_id)
    if w is None:
        raise HTTPException(status_code=404, detail="wanted track not found")
    fields = body.model_fields_set
    now = _now()
    if "artist" in fields and body.artist:
        w.artist = body.artist.strip()
    if "title" in fields and body.title:
        w.title = body.title.strip()
    if fields & {"artist", "title"}:
        key = match_key(w.artist, w.title)
        if await _key_taken(session, key, except_id=w.id):
            raise HTTPException(status_code=409, detail="already on the wanted list")
        w.match_key = key
    if "notes" in fields:
        w.notes = body.notes
    if "url" in fields:
        w.url = body.url
    if body.status:
        w.status = body.status
        if body.status == "found":
            w.found_at = w.found_at or now
        else:
            w.library_track_id, w.found_at = None, None
    w.updated_at = now
    await session.flush()
    if w.status == "wanted":
        await WantedRepository(session).match_library(now)
    await session.commit()
    return await _one(session, w.id)


@router.delete("/{wanted_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_wanted(wanted_id: UUID, session: AsyncSession = Depends(get_session)) -> Response:
    w = await session.get(WantedTrack, wanted_id)
    if w is None:
        raise HTTPException(status_code=404, detail="wanted track not found")
    await session.delete(w)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/import-failed", response_model=ImportResult)
async def import_failed(session: AsyncSession = Depends(get_session)) -> ImportResult:
    """Put every playlist track the pipeline gave up on (rejected or failed
    review) on the list, once."""
    taken = set((await session.execute(select(WantedTrack.match_key))).scalars())
    failed = (await session.execute(
        select(Track).where(Track.status.in_(FAILED_PIPELINE_STATUSES)).order_by(Track.created_at)
    )).scalars().all()
    now, added = _now(), 0
    for t in failed:
        key = match_key(t.artist, t.title)
        if key in taken:
            continue
        taken.add(key)
        session.add(WantedTrack(artist=t.artist, title=t.title, match_key=key, origin="pipeline",
                                track_id=t.id, created_at=now, updated_at=now))
        added += 1
    await session.flush()
    found = await WantedRepository(session).match_library(now)
    await session.commit()
    return ImportResult(added=added, found=found)


@router.post("/match", response_model=MatchResult)
async def match_now(session: AsyncSession = Depends(get_session)) -> MatchResult:
    found = await WantedRepository(session).match_library(_now())
    await session.commit()
    return MatchResult(found=found)


__all__ = ["router"]

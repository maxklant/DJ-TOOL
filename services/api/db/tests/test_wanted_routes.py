"""Chain 16: wanted list routes against the real test database."""
from __future__ import annotations

import os
from datetime import datetime, timezone

import httpx
import pytest
from sqlalchemy import select

os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")

from app.main import app  # noqa: E402
from db.enums import TrackStatus  # noqa: E402
from db.models import LibraryTrack, Playlist, Track, WantedTrack  # noqa: E402
from db.repositories.library import LibraryRepository  # noqa: E402
from db.repositories.wanted import WantedRepository  # noqa: E402
from db.session import get_session  # noqa: E402
from shared.library.nas_scan import LibraryEntry  # noqa: E402

NOW = datetime(2026, 12, 17, tzinfo=timezone.utc)


def _e(rel, artist, title):
    return LibraryEntry(rel_path=rel, size_bytes=1, mtime_ns=1, artist=artist, title=title,
                        genre="House", folder_genre="House", bpm=124.0, camelot_key="8A",
                        duration_ms=300000, codec="mp3", bitrate_kbps=320, sample_rate=44100)


@pytest.fixture
async def client(session):
    async def _override():
        yield session

    app.dependency_overrides[get_session] = _override
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()


async def test_add_list_patch_delete(client, session):
    r = await client.post("/wanted", json={"artist": "Fred again..", "title": "Places to Be (Extended Mix)",
                                           "url": "https://hypeddit.com/x/y", "notes": "free dl"})
    assert r.status_code == 201
    w = r.json()
    assert w["status"] == "wanted" and w["origin"] == "manual" and w["library_track"] is None
    assert [l["label"] for l in w["links"]][0] == "Beatport"

    # same track again, other spelling → refused
    r = await client.post("/wanted", json={"artist": "FRED AGAIN..", "title": "Places To Be - Extended Mix"})
    assert r.status_code == 409
    # a plain http link is fine, anything else is not
    r = await client.post("/wanted", json={"artist": "X", "title": "Y", "url": "javascript:alert(1)"})
    assert r.status_code == 422

    r = await client.patch(f"/wanted/{w['id']}", json={"status": "dropped"})
    assert r.json()["status"] == "dropped"
    assert (await client.get("/wanted", params={"status": "wanted"})).json() == []
    assert len((await client.get("/wanted")).json()) == 1

    assert (await client.delete(f"/wanted/{w['id']}")).status_code == 204
    assert (await client.get("/wanted")).json() == []


async def test_found_when_file_reaches_the_library(client, session):
    r = await client.post("/wanted", json={"artist": "Fred again..", "title": "Places to Be (Extended Mix)"})
    wid = r.json()["id"]
    # the radio edit arriving does not count, the extended mix does
    await LibraryRepository(session).upsert_entries([
        _e("House/a.mp3", "Fred again.., Anderson .Paak", "Places to Be (Radio Edit)"),
    ], NOW)
    assert await WantedRepository(session).match_library(NOW) == 0
    await LibraryRepository(session).upsert_entries([
        _e("House/b.mp3", "Fred again.., Anderson .Paak, CHIKA", "Places To Be (Extended Mix)"),
    ], NOW)
    assert (await client.post("/wanted/match")).json() == {"found": 1}
    item = (await client.get("/wanted")).json()[0]
    assert item["id"] == wid and item["status"] == "found"
    assert item["library_track"]["rel_path"] == "House/b.mp3"

    # adding something that is already in the library is found at once
    r = await client.post("/wanted", json={"artist": "Fred again..", "title": "Places to Be"})
    assert r.json()["status"] == "found"


async def test_import_failed_pipeline_tracks(client, session):
    pl = Playlist(spotify_id="p1", name="Wishlist", checksum="c")
    session.add(pl)
    await session.flush()
    for i, (artist, title, st) in enumerate([
        ("Artist A", "Song A - Extended Mix", TrackStatus.REJECTED),
        ("Artist B", "Song B", TrackStatus.FAILED_REVIEW),
        ("Artist C", "Song C", TrackStatus.EXPORTED),
    ]):
        session.add(Track(playlist_id=pl.id, artist=artist, title=title, duration_ms=1,
                          spotify_uri=f"spotify:track:{i}", status=st))
    await session.flush()

    assert (await client.post("/wanted/import-failed")).json() == {"added": 2, "found": 0}
    assert (await client.post("/wanted/import-failed")).json() == {"added": 0, "found": 0}
    rows = (await session.execute(select(WantedTrack).order_by(WantedTrack.artist))).scalars().all()
    assert [(w.artist, w.origin) for w in rows] == [("Artist A", "pipeline"), ("Artist B", "pipeline")]
    assert all(w.track_id is not None for w in rows)

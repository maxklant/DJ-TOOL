"""Chain 17: Rekordbox playlist import against the real test database."""
from __future__ import annotations

import os
from datetime import datetime, timezone

import httpx
import pytest
from sqlalchemy import select

os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")

from app.main import app  # noqa: E402
from db.models import DjSet, LibraryTrack, WantedTrack  # noqa: E402
from db.repositories.library import LibraryRepository  # noqa: E402
from db.session import get_session  # noqa: E402
from shared.library.nas_scan import LibraryEntry  # noqa: E402

NOW = datetime(2026, 12, 17, tzinfo=timezone.utc)


def _e(rel, artist, title):
    return LibraryEntry(rel_path=rel, size_bytes=1, mtime_ns=1, artist=artist, title=title,
                        genre="Tech House", folder_genre="Tech House", bpm=125.0, camelot_key="8A",
                        duration_ms=300000, codec="mp3", bitrate_kbps=320, sample_rate=44100)


def _xml(playlists: dict[str, list[str]]) -> bytes:
    coll = {
        "1": ('FISHER', 'Losing It', 'file://localhost/M:/bibliotheek/Tech%20House/FISHER%20-%20Losing%20It.mp3'),
        "2": ('FISHER (OZ), AR/CO', 'Ocean (Extended Mix)', 'file://localhost/C:/Users/maxkl/Music/ocean.mp3'),
        "3": ('Nobody', 'Not On The NAS', 'file://localhost/C:/Users/maxkl/Music/nope.mp3'),
    }
    tracks = "".join(f'<TRACK TrackID="{k}" Artist="{a}" Name="{n}" Location="{l}"/>' for k, (a, n, l) in coll.items())
    nodes = "".join(
        f'<NODE Type="1" Name="{name}" KeyType="0" Entries="{len(keys)}">'
        + "".join(f'<TRACK Key="{k}"/>' for k in keys) + "</NODE>"
        for name, keys in playlists.items())
    return (f'<?xml version="1.0" encoding="UTF-8"?><DJ_PLAYLISTS Version="1.0.0">'
            f'<COLLECTION Entries="3">{tracks}</COLLECTION><PLAYLISTS><NODE Type="0" Name="ROOT">'
            f'<NODE Type="0" Name="Gigs">{nodes}</NODE></NODE></PLAYLISTS></DJ_PLAYLISTS>').encode()


@pytest.fixture
async def client(session):
    await LibraryRepository(session).upsert_entries([
        _e("Tech House/FISHER - Losing It.mp3", "FISHER", "Losing It"),
        _e("Tech House/x.mp3", "", "FISHER (OZ), AR_CO - Ocean (Extended Mix)"),
    ], NOW)
    await session.flush()

    async def _override():
        yield session

    app.dependency_overrides[get_session] = _override
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()


async def test_import_creates_sets_and_reports_missing(client, session):
    r = await client.post("/sets/import/rekordbox", content=_xml({"Zaterdag": ["2", "1", "3"], "Leeg": ["3"]}),
                          headers={"Content-Type": "application/xml"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["tracks_total"], body["tracks_matched"], body["missing_total"]) == (3, 2, 1)
    zat, leeg = body["playlists"]
    assert (zat["name"], zat["created"], zat["tracks"], zat["matched"]) == ("Gigs / Zaterdag", True, 3, 2)
    assert leeg["set_id"] is None and leeg["matched"] == 0
    assert body["missing"][0]["location"] == "C:/Users/maxkl/Music/nope.mp3"
    assert body["missing"][0]["playlists"] == ["Gigs / Zaterdag", "Gigs / Leeg"]
    assert body["wanted_added"] == 0

    detail = (await client.get(f"/sets/{zat['set_id']}")).json()
    assert detail["source"] == "rekordbox"
    assert [t["track"]["rel_path"] for t in detail["tracks"]] == ["Tech House/x.mp3", "Tech House/FISHER - Losing It.mp3"]
    assert detail["tracks"][1]["transition"]["key_relation"] == "same"


async def test_reimport_replaces_tracks_and_keeps_manual_sets(client, session):
    manual = (await client.post("/sets", json={"name": "Gigs / Zaterdag"})).json()
    first = (await client.post("/sets/import/rekordbox", content=_xml({"Zaterdag": ["1", "2"]}))).json()
    pl = first["playlists"][0]
    assert pl["name"] == "Gigs / Zaterdag (Rekordbox)" and pl["set_id"] != manual["id"]

    again = (await client.post("/sets/import/rekordbox", content=_xml({"Zaterdag": ["2"]}),
                               params={"add_missing_to_wanted": "true"})).json()
    assert again["playlists"][0]["set_id"] == pl["set_id"] and again["playlists"][0]["created"] is False
    detail = (await client.get(f"/sets/{pl['set_id']}")).json()
    assert len(detail["tracks"]) == 1
    sets = (await session.execute(select(DjSet))).scalars().all()
    assert len(sets) == 2

    third = (await client.post("/sets/import/rekordbox", content=_xml({"Zaterdag": ["3", "1"]}),
                               params={"add_missing_to_wanted": "true"})).json()
    assert third["wanted_added"] == 1
    w = (await session.execute(select(WantedTrack))).scalars().one()
    assert (w.artist, w.origin, w.notes) == ("Nobody", "rekordbox", "Rekordbox: Gigs / Zaterdag")
    # a second time adds nothing new
    assert (await client.post("/sets/import/rekordbox", content=_xml({"Zaterdag": ["3"]}),
                              params={"add_missing_to_wanted": "true"})).json()["wanted_added"] == 0


async def test_bad_files_are_refused(client):
    assert (await client.post("/sets/import/rekordbox", content=b"")).status_code == 422
    r = await client.post("/sets/import/rekordbox", content=b"<html><body>nope</body></html>")
    assert r.status_code == 422 and "DJ_PLAYLISTS" in r.json()["detail"]

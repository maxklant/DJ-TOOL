"""Chain 12: /library routes against the real test database."""
from __future__ import annotations

import os
from datetime import datetime, timezone

import fakeredis.aioredis
import httpx
import pytest

os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")

from app.deps import get_redis  # noqa: E402
from app.main import app  # noqa: E402
from app.routes.library import resolve_library_file  # noqa: E402
from db.repositories.library import LibraryRepository  # noqa: E402
from db.session import get_session  # noqa: E402
from shared.library.nas_scan import LibraryEntry  # noqa: E402


def _e(rel, artist, title, genre, bpm, key, dur=300000):
    return LibraryEntry(rel_path=rel, size_bytes=1, mtime_ns=1, artist=artist, title=title,
                        genre=genre, folder_genre=genre, bpm=bpm, camelot_key=key,
                        duration_ms=dur, codec="flac", bitrate_kbps=900, sample_rate=44100)


@pytest.fixture
async def client(session):
    now = datetime(2026, 12, 17, tzinfo=timezone.utc)
    repo = LibraryRepository(session)
    await repo.upsert_entries([
        _e("Techno/Charlotte - Doppler.flac", "Charlotte de Witte", "Doppler", "Techno", 133.0, "8A"),
        _e("Techno/Amelie - Feel It.flac", "Amelie Lens", "Feel It", "Techno", 130.0, "9A"),
        _e("House/Fred - Delilah.flac", "Fred again..", "Delilah", "House", 124.0, "8A"),
        _e("Onbekend genre/125-129 BPM/x.wav", "", "x", "Onbekend genre", None, None),
        _e("House/weg.flac", "Weg", "Weg", "House", 120.0, "1A"),
    ], now)
    await repo.mark_missing(["House/weg.flac"], now)
    await session.flush()

    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)

    async def _session_override():
        yield session

    app.dependency_overrides[get_session] = _session_override
    app.dependency_overrides[get_redis] = lambda: redis
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        c.redis = redis  # type: ignore[attr-defined]
        yield c
    app.dependency_overrides.clear()


async def test_list_hides_missing_and_sorts_by_artist(client):
    r = await client.get("/library")
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 4
    assert [t["title"] for t in body["items"]] == ["x", "Feel It", "Doppler", "Delilah"]


async def test_filters(client):
    r = (await client.get("/library", params={"genre": "Techno", "bpm_min": 131})).json()
    assert [t["title"] for t in r["items"]] == ["Doppler"]
    r = (await client.get("/library", params={"camelot_key": "8a", "sort_by": "bpm", "sort_dir": "desc"})).json()
    assert [t["title"] for t in r["items"]] == ["Doppler", "Delilah"]
    r = (await client.get("/library", params={"q": "lens"})).json()
    assert r["total"] == 1
    r = (await client.get("/library", params={"include_missing": True})).json()
    assert r["total"] == 5 and any(t["missing"] for t in r["items"])


async def test_bpm_is_rounded_and_key_source_is_exposed(client):
    r = (await client.get("/library", params={"q": "doppler"})).json()
    assert r["items"][0]["bpm"] == 133.0 and r["items"][0]["key_source"] == "tag"


async def test_bad_key_is_rejected(client):
    assert (await client.get("/library", params={"camelot_key": "13A"})).status_code == 422


async def test_genres(client):
    r = (await client.get("/library/genres")).json()
    assert r[0] == {"genre": "Techno", "count": 2}
    assert {g["genre"] for g in r} == {"Techno", "House", "Onbekend genre"}


async def test_scan_request_and_status(client):
    assert (await client.post("/library/scan")).status_code == 202
    assert await client.redis.get("library:scan:requested") == "1"
    await client.redis.hset("library:scan:status", mapping={"state": "klaar", "files": "4"})
    s = (await client.get("/library/status")).json()
    assert s["state"] == "klaar" and s["files"] == 4 and s["total_tracks"] == 4
    # 3 of the 4 present tracks have a key tag, the "Onbekend genre" one has none.
    assert (s["key_from_tag"], s["key_from_analysis"], s["key_todo"], s["key_failed"]) == (3, 0, 1, 0)


async def test_audio_unknown_id_is_404(client):
    r = await client.get("/library/00000000-0000-0000-0000-000000000000/audio")
    assert r.status_code == 404


def test_resolve_library_file_blocks_escape(tmp_path):
    from fastapi import HTTPException

    (tmp_path / "Techno").mkdir()
    assert resolve_library_file(str(tmp_path), "Techno/a.flac") == (tmp_path / "Techno" / "a.flac").resolve()
    with pytest.raises(HTTPException):
        resolve_library_file(str(tmp_path), "../../etc/passwd")
    with pytest.raises(HTTPException):
        resolve_library_file("", "a.flac")

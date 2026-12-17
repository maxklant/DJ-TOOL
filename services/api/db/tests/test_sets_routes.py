"""Chain 14: set builder routes against the real test database."""
from __future__ import annotations

import os
from datetime import datetime, timezone

import httpx
import pytest
from sqlalchemy import select

os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")

from app.main import app  # noqa: E402
from db.models import LibraryTrack  # noqa: E402
from db.repositories.library import LibraryRepository  # noqa: E402
from db.session import get_session  # noqa: E402
from shared.library.nas_scan import LibraryEntry  # noqa: E402


def _e(rel, title, genre, bpm, key, dur=300000):
    return LibraryEntry(rel_path=rel, size_bytes=1, mtime_ns=1, artist="A", title=title,
                        genre=genre, folder_genre=genre, bpm=bpm, camelot_key=key,
                        duration_ms=dur, codec="flac", bitrate_kbps=900, sample_rate=44100)


@pytest.fixture
async def ctx(session):
    now = datetime(2026, 12, 17, tzinfo=timezone.utc)
    await LibraryRepository(session).upsert_entries([
        _e("T/start.flac", "Start", "Techno", 128.0, "8A"),
        _e("T/same.flac", "Same", "Techno", 128.0, "8A"),
        _e("T/adj.flac", "Adj", "Techno", 129.0, "9A"),
        _e("H/rel.flac", "Rel", "House", 127.0, "8B"),
        _e("T/clash.flac", "Clash", "Techno", 128.0, "3B"),
        _e("T/fast.flac", "Fast", "Techno", 140.0, "8A"),
        _e("D/half.flac", "Half", "DnB", 64.0, "8A"),
        _e("T/nokey.flac", "NoKey", "Techno", 128.0, None),
    ], now)
    await session.flush()
    ids = {t.title: t.id for t in (await session.execute(select(LibraryTrack))).scalars()}

    async def _override():
        yield session

    app.dependency_overrides[get_session] = _override
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c, ids
    app.dependency_overrides.clear()


async def test_create_fill_reorder_and_list(ctx):
    c, ids = ctx
    r = await c.post("/sets", json={"name": "Zaterdag"})
    assert r.status_code == 201
    sid = r.json()["id"]

    r = await c.put(f"/sets/{sid}/tracks", json={"track_ids": [str(ids["Start"]), str(ids["Adj"]), str(ids["Rel"])]})
    body = r.json()
    assert [t["track"]["title"] for t in body["tracks"]] == ["Start", "Adj", "Rel"]
    assert body["tracks"][0]["transition"] is None
    assert body["tracks"][1]["transition"]["key_relation"] == "adjacent"
    assert body["tracks"][1]["transition"]["bpm_delta_pct"] == pytest.approx(0.8)
    assert body["duration_ms"] == 900000

    r = await c.put(f"/sets/{sid}/tracks", json={"track_ids": [str(ids["Rel"]), str(ids["Start"])]})
    assert [t["track"]["title"] for t in r.json()["tracks"]] == ["Rel", "Start"]

    sets = (await c.get("/sets")).json()
    assert sets[0]["name"] == "Zaterdag" and sets[0]["track_count"] == 2 and sets[0]["duration_ms"] == 600000


async def test_suggestions_rank_by_rules_and_skip_set_tracks(ctx):
    c, ids = ctx
    sid = (await c.post("/sets", json={"name": "S"})).json()["id"]
    assert (await c.get(f"/sets/{sid}/suggestions")).json() == []      # empty set
    await c.put(f"/sets/{sid}/tracks", json={"track_ids": [str(ids["Start"])]})
    sug = (await c.get(f"/sets/{sid}/suggestions")).json()
    titles = [s["track"]["title"] for s in sug]
    assert titles[0] == "Same"                      # same key, same tempo, same genre
    assert "Adj" in titles and "Rel" in titles and "Half" in titles and "NoKey" in titles
    assert "Clash" not in titles and "Fast" not in titles and "Start" not in titles
    assert titles.index("Adj") < titles.index("NoKey")
    half = next(s for s in sug if s["track"]["title"] == "Half")
    assert half["transition"]["halftime"] is True

    only_house = (await c.get(f"/sets/{sid}/suggestions", params={"genre": "House"})).json()
    assert [s["track"]["title"] for s in only_house] == ["Rel"]


async def test_patch_delete_and_errors(ctx):
    c, ids = ctx
    sid = (await c.post("/sets", json={"name": "Oud"})).json()["id"]
    r = await c.patch(f"/sets/{sid}", json={"name": "Nieuw", "notes": "warm-up"})
    assert r.json()["name"] == "Nieuw" and r.json()["notes"] == "warm-up"
    bad = await c.put(f"/sets/{sid}/tracks", json={"track_ids": ["00000000-0000-0000-0000-000000000001"]})
    assert bad.status_code == 422
    assert (await c.post("/sets", json={"name": ""})).status_code == 422
    assert (await c.delete(f"/sets/{sid}")).status_code == 204
    assert (await c.get(f"/sets/{sid}")).status_code == 404

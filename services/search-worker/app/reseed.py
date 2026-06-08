"""One-shot helper: re-emit `track.normalized` events for every track
currently in `normalized` status for a given pair of playlists.

Used after a search-strategy change to force re-search of previously-failed
tracks without going through the whole spotify-worker re-import path.
"""
from __future__ import annotations

import asyncio
import sys
import traceback
import uuid
from datetime import datetime, timezone

from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from shared.normalization import generate_aliases, normalize_query
from shared.queue.events import MixType, TrackNormalized
from shared.queue.publisher import EventPublisher


SPOTIFY_IDS = ("3fOqpCWelycwqujrmZBxc6", "6aWHZIrDq7uKTYlgHivtws")


async def main() -> int:
    try:
        r = Redis.from_url("redis://redis:6379/0", decode_responses=True)
        pub = EventPublisher(r)
        eng = create_async_engine(
            "postgresql+asyncpg://dj:dj_dev_password@postgres:5432/dj_tool"
        )
        async with eng.connect() as conn:
            res = await conn.execute(
                text(
                    "SELECT t.id, t.artist, t.title "
                    "FROM tracks t JOIN playlists p ON p.id = t.playlist_id "
                    "WHERE p.spotify_id = ANY(:ids) AND t.status = 'normalized'"
                ),
                {"ids": list(SPOTIFY_IDS)},
            )
            rows = list(res.fetchall())
        await eng.dispose()
        print(f"found {len(rows)} normalized tracks", flush=True)

        count = 0
        for tid, artist, title in rows:
            # Use the chain-5 alias generator so the emitted event carries
            # the full rev-3 alias list (including lead-artist/remixer
            # variants) — otherwise reseed would skip those slots.
            mix_type = MixType.UNKNOWN
            ev = TrackNormalized(
                event_id=uuid.uuid4(),
                emitted_at=datetime.now(timezone.utc),
                emitter="manual-reseed",
                lane="hot",
                track_id=tid,
                normalized_query=normalize_query(artist, title),
                mix_type=mix_type,
                aliases=generate_aliases(artist, title, mix_type),
            )
            await pub.publish(ev)
            count += 1
        print(f"emitted {count} track.normalized events", flush=True)
        await r.aclose()
        return 0
    except Exception:
        print("ERROR:", flush=True)
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

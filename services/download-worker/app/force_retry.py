"""One-shot: skip the 1h/6h/24h retry backoff for tracks stuck in
`downloading` status by resetting them to `scored` and re-emitting
candidate.scored events. The download-worker then attempts them fresh
with the full candidate-fallback chain.

Use case: when slskd had a flaky window and many transfers failed-out
through fallback exhaustion, you don't want to wait an hour to see if
the network recovered.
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

from shared.queue.events import CandidateScored
from shared.queue.publisher import EventPublisher

SPOTIFY_IDS = ("3fOqpCWelycwqujrmZBxc6", "6aWHZIrDq7uKTYlgHivtws")


async def main() -> int:
    try:
        r = Redis.from_url("redis://redis:6379/0", decode_responses=True)
        pub = EventPublisher(r)
        eng = create_async_engine(
            "postgresql+asyncpg://dj:dj_dev_password@postgres:5432/dj_tool"
        )

        async with eng.begin() as conn:
            # Find downloading tracks and their top-scored candidate.
            rows = (await conn.execute(
                text(
                    "SELECT DISTINCT ON (t.id) t.id, c.id, c.score, c.confidence "
                    "FROM tracks t "
                    "JOIN candidates c ON c.track_id = t.id "
                    "JOIN playlists p ON p.id = t.playlist_id "
                    "WHERE p.spotify_id = ANY(:ids) AND t.status = 'downloading' "
                    "ORDER BY t.id, c.score DESC, c.id"
                ),
                {"ids": list(SPOTIFY_IDS)},
            )).fetchall()

            if not rows:
                print("nothing to do — no tracks in downloading state", flush=True)
                await eng.dispose()
                await r.aclose()
                return 0

            track_ids = [r[0] for r in rows]
            # Reset status downloading → scored so the worker's atomic
            # SCORED→DOWNLOADING transition will succeed on the next handle.
            await conn.execute(
                text("UPDATE tracks SET status='scored' WHERE id = ANY(:ids)"),
                {"ids": track_ids},
            )

        await eng.dispose()

        # Also clear the worker's per-event retry hash so the BaseWorker
        # doesn't think these are mid-retry. The hash key is
        # `retry:<event_type>:<event_id>` but we don't have the original
        # event_id; safer to scan and clear anything matching candidate.scored.
        cursor: int = 0
        cleared_retries = 0
        while True:
            cursor, keys = await r.scan(
                cursor=cursor, match="retry:candidate.scored:*", count=200
            )
            if keys:
                await r.delete(*keys)
                cleared_retries += len(keys)
            if cursor == 0:
                break
        if cleared_retries:
            print(f"cleared {cleared_retries} retry hash entries", flush=True)

        for tid, cid, score, conf in rows:
            ev = CandidateScored(
                event_id=uuid.uuid4(),
                emitted_at=datetime.now(timezone.utc),
                emitter="manual-force-retry",
                lane="hot",
                track_id=tid,
                candidate_id=cid,
                score=int(score),
                confidence=float(conf),
                decision="auto",
                gap_to_runner_up=0,
            )
            await pub.publish(ev)
        print(f"re-emitted {len(rows)} candidate.scored events", flush=True)
        await r.aclose()
        return 0
    except Exception:
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

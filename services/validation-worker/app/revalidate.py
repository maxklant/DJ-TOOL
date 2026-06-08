"""One-shot: revalidate all REJECTED tracks under the rev-3 asymmetric
duration rule. Resets status DOWNLOADED, re-emits `download.completed` so
the validation-worker re-processes them with the new tolerance."""
from __future__ import annotations

import asyncio
import sys
import traceback
import uuid
from datetime import datetime, timezone

from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from shared.queue.events import DownloadCompleted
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
            rows = (await conn.execute(
                text(
                    "SELECT t.id, d.candidate_id, d.file_path, d.filesize, "
                    "d.hash_sha256 "
                    "FROM tracks t JOIN downloads d ON d.track_id = t.id "
                    "JOIN playlists p ON p.id = t.playlist_id "
                    "WHERE p.spotify_id = ANY(:ids) AND t.status = 'rejected' "
                    "  AND d.archived_at IS NULL"
                ),
                {"ids": list(SPOTIFY_IDS)},
            )).fetchall()

            # Flip status back to DOWNLOADED so validation-worker will accept
            # the re-emitted event.
            track_ids = [r[0] for r in rows]
            if track_ids:
                await conn.execute(
                    text(
                        "UPDATE tracks SET status='downloaded' "
                        "WHERE id = ANY(:ids)"
                    ),
                    {"ids": track_ids},
                )
                # Also drop their existing validations rows so the
                # validation-worker writes a fresh stage 1 row.
                await conn.execute(
                    text(
                        "DELETE FROM validations WHERE stage = 1 "
                        "AND track_id = ANY(:ids)"
                    ),
                    {"ids": track_ids},
                )
        await eng.dispose()

        for tid, cid, path, size, sha in rows:
            ev = DownloadCompleted(
                event_id=uuid.uuid4(),
                emitted_at=datetime.now(timezone.utc),
                emitter="manual-revalidate",
                lane="hot",
                track_id=tid,
                candidate_id=cid,
                path=path,
                filesize=size or 0,
                hash_sha256=sha or "",
            )
            await pub.publish(ev)
        print(f"revalidated {len(rows)} rejected tracks", flush=True)
        await r.aclose()
        return 0
    except Exception:
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

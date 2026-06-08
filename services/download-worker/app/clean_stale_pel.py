"""One-shot: ack + delete events in the download-worker PEL whose track_id
no longer exists in the DB. These accumulate when tracks get purged or the
DB resets between pipeline runs and the queue still references them.

Usage:
    docker exec dj-download-worker python -m app.clean_stale_pel       # dry-run
    docker exec dj-download-worker python -m app.clean_stale_pel --apply
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
from uuid import UUID

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from db.models import Track
from db.session import get_sessionmaker

STREAM = "queue:candidate.scored"
GROUP = "download-worker"


async def main() -> int:
    apply = "--apply" in sys.argv

    redis = Redis.from_url(
        os.environ.get("REDIS_URL", "redis://redis:6379/0"),
        decode_responses=True,
    )
    sessionmaker: async_sessionmaker = get_sessionmaker()

    # Read PEL summary first.
    pending = await redis.xpending_range(
        STREAM, GROUP, min="-", max="+", count=500
    )
    if not pending:
        print("PEL empty.")
        return 0
    print(f"PEL size: {len(pending)}")

    # Pull full payloads for the pending IDs.
    ids = [entry["message_id"] for entry in pending]
    entries = await redis.xrange(STREAM, min=ids[0], max=ids[-1])
    by_id = {e[0]: e[1] for e in entries}

    stale: list[tuple[str, str]] = []   # (stream_id, track_id)
    healthy: list[str] = []             # stream_ids
    parse_errors: list[str] = []

    async with sessionmaker() as session:
        for sid in ids:
            payload_str = by_id.get(sid, {}).get("payload")
            if not payload_str:
                parse_errors.append(sid)
                continue
            try:
                payload = json.loads(payload_str)
                tid = UUID(payload["track_id"])
            except Exception as exc:
                parse_errors.append(f"{sid} ({exc})")
                continue
            exists = await session.scalar(
                select(Track.id).where(Track.id == tid)
            )
            if exists is None:
                stale.append((sid, str(tid)))
            else:
                healthy.append(sid)

    print(f"  stale (track gone from DB):  {len(stale)}")
    print(f"  healthy (real work to do):   {len(healthy)}")
    print(f"  parse errors:                {len(parse_errors)}")
    for sid, tid in stale[:10]:
        print(f"    stale: {sid}  track={tid}")
    if len(stale) > 10:
        print(f"    ...and {len(stale) - 10} more")

    if not apply:
        print("\nDry-run only. Re-run with --apply to ack + delete stale entries.")
        await redis.aclose()
        return 0

    if stale:
        stream_ids = [sid for sid, _ in stale]
        await redis.xack(STREAM, GROUP, *stream_ids)
        await redis.xdel(STREAM, *stream_ids)
        print(f"\nXACK + XDEL: {len(stream_ids)} stale events removed.")

    await redis.aclose()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

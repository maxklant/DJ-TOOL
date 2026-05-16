"""One-off: backfill candidates.size from the slskd search cache.

Candidate rows created before DB migration 0002 (add candidates.size) carry
size=NULL, so the download-worker cannot initiate the slskd transfer — slskd
aborts a transfer whose declared size does not match the remote file. The
slskd search results are still cached in Redis under cache:search:* with the
file sizes intact; this script reads them back and fills the missing sizes,
matched on (uploader, filename).

Idempotent: only updates rows where size IS NULL. Safe to re-run. Run inside
the api container, which has Redis + Postgres reachable via compose DNS:

    docker compose exec -T api python - < scripts/backfill_candidate_size.py
"""
from __future__ import annotations

import asyncio
import json

import redis.asyncio as aioredis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from shared.config import get_settings


def _to_async_url(url: str) -> str:
    if url.startswith("postgresql+asyncpg://"):
        return url
    if url.startswith("postgresql://"):
        return "postgresql+asyncpg://" + url[len("postgresql://") :]
    return url


async def main() -> None:
    settings = get_settings()

    r = aioredis.from_url(settings.redis_url, decode_responses=True)
    sizes: dict[tuple[str, str], int] = {}
    cache_keys = 0
    async for key in r.scan_iter(match="cache:search:*"):
        cache_keys += 1
        raw = await r.hget(key, "results")
        if not raw:
            continue
        try:
            files = json.loads(raw)
        except json.JSONDecodeError:
            continue
        for f in files:
            up, fn, sz = f.get("uploader"), f.get("filename"), f.get("size")
            if up and fn and sz:
                sizes[(up, fn)] = int(sz)
    await r.aclose()
    print(f"scanned {cache_keys} cache keys, {len(sizes)} unique (uploader, filename) sizes")

    engine = create_async_engine(_to_async_url(settings.postgres_url))
    updated = 0
    async with engine.begin() as conn:
        for (up, fn), sz in sizes.items():
            res = await conn.execute(
                text(
                    "UPDATE candidates SET size = :sz "
                    "WHERE uploader = :up AND filename = :fn AND size IS NULL"
                ),
                {"sz": sz, "up": up, "fn": fn},
            )
            updated += res.rowcount or 0
        row = (
            await conn.execute(
                text("SELECT count(*) AS total, count(size) AS with_size FROM candidates")
            )
        ).one()
    await engine.dispose()

    print(f"backfilled size on {updated} candidate rows")
    print(f"candidates: {row.with_size}/{row.total} now have size")


if __name__ == "__main__":
    asyncio.run(main())

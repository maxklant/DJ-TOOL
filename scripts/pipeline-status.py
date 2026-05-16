"""One-shot snapshot of the whole pipeline — the CLI "progress bar".

Prints, in one pass:
  - track status counts (where every track currently sits)
  - download rows + slskd transfer states with live progress %
  - queue stream depths (Redis streams)
  - gear setting + per-lane active-slot counters
  - consumer-group pending (PEL) depth per worker — orphaned PEL shows here

Run inside the api container, which can reach Redis + Postgres over compose
DNS and slskd over the compose network:

    docker compose exec -T api python - < scripts/pipeline-status.py

Read-only: issues no writes. Safe to run anytime, as often as you like.
"""
from __future__ import annotations

import asyncio
import json

import httpx
import redis.asyncio as aioredis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from shared.config import get_settings

# Streams the pipeline moves events through, in lane order.
_STREAMS = [
    "playlist.imported",
    "track.discovered",
    "track.normalized",
    "search.completed",
    "candidate.scored",
    "download.completed",
    "validation.completed",
    "track.validated",
    "track.enriched",
    "track.fingerprinted",
    "track.exported",
]

# group -> stream it consumes (for PEL depth).
_GROUPS = {
    "normalization-worker": "track.discovered",
    "search-worker": "track.normalized",
    "scoring-worker": "search.completed",
    "download-worker": "candidate.scored",
    "validation-worker": "download.completed",
}


def _to_async_url(url: str) -> str:
    if url.startswith("postgresql+asyncpg://"):
        return url
    if url.startswith("postgresql://"):
        return "postgresql+asyncpg://" + url[len("postgresql://") :]
    return url


def _human(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if abs(n) < 1024:
            return f"{n:.0f}{unit}"
        n /= 1024
    return f"{n:.0f}TB"


async def _tracks(engine) -> None:
    async with engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT status, count(*) FROM tracks "
                    "GROUP BY status ORDER BY count(*) DESC"
                )
            )
        ).all()
        total = sum(r[1] for r in rows)
        dl_rows = (
            await conn.execute(
                text("SELECT status, count(*) FROM downloads GROUP BY status")
            )
        ).all()
    print(f"TRACKS ({total} total)")
    for status, count in rows:
        print(f"  {status:18} {count:>6}")
    print("DOWNLOADS")
    if dl_rows:
        for status, count in dl_rows:
            print(f"  {status:18} {count:>6}")
    else:
        print("  (none yet)")


async def _redis(r: aioredis.Redis) -> None:
    print("QUEUE STREAMS")
    for s in _STREAMS:
        try:
            depth = await r.xlen(f"queue:{s}")
        except Exception:
            depth = 0
        if depth:
            print(f"  queue:{s:24} {depth:>6}")

    gear = await r.get("system:gear") or "(unset)"
    hot = await r.get("system:lane:hot:active") or "0"
    cold = await r.get("system:lane:cold:active") or "0"
    print(f"GEAR: {gear}   hot:active={hot}   cold:active={cold}")

    print("CONSUMER PEL (unacked / in-flight per worker)")
    for group, stream in _GROUPS.items():
        try:
            consumers = await r.xinfo_consumers(f"queue:{stream}", group)
        except Exception:
            continue
        for c in consumers:
            pending = c.get("pending", 0)
            if pending:
                idle_s = int(c.get("idle", 0)) / 1000
                print(
                    f"  {group:22} {c['name']:26} pending={pending} "
                    f"idle={idle_s:.0f}s"
                )

    retry = [k async for k in r.scan_iter(match="retry:*")]
    dlq = [k async for k in r.scan_iter(match="dlq:*")]
    print(f"RETRY keys: {len(retry)}   DLQ keys: {len(dlq)}")


async def _slskd(settings) -> None:
    base = getattr(settings, "slskd_host", None) or "http://slskd:5030"
    api_key = getattr(settings, "slskd_api_key", "") or ""
    print("SLSKD TRANSFERS")
    try:
        async with httpx.AsyncClient(
            base_url=base.rstrip("/"), headers={"X-API-Key": api_key}, timeout=10.0
        ) as client:
            resp = await client.get("/api/v0/transfers/downloads")
            resp.raise_for_status()
            body = resp.json()
    except Exception as exc:
        print(f"  (unreachable: {exc})")
        return

    files = [
        f
        for u in body
        for d in u.get("directories", [])
        for f in d.get("files", [])
    ]
    if not files:
        print("  (no transfers)")
        return
    for f in files:
        size = int(f.get("size", 0))
        done = int(f.get("bytesTransferred", 0))
        pct = (done / size * 100) if size else 0.0
        name = (f.get("filename", "") or "").replace("\\", "/").rsplit("/", 1)[-1]
        line = (
            f"  {f.get('state', '?'):22} {pct:5.1f}%  "
            f"{_human(done):>8}/{_human(size):<8} {f.get('username', ''):16} "
            f"{name[:48]}"
        )
        print(line)
        if f.get("exception"):
            print(f"      ! {f['exception'][:100]}")


async def main() -> None:
    settings = get_settings()
    engine = create_async_engine(_to_async_url(settings.postgres_url))
    r = aioredis.from_url(settings.redis_url, decode_responses=True)

    print("=" * 64)
    await _tracks(engine)
    print("-" * 64)
    await _redis(r)
    print("-" * 64)
    await _slskd(settings)
    print("=" * 64)

    await engine.dispose()
    await r.aclose()


if __name__ == "__main__":
    asyncio.run(main())

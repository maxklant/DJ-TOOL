"""Docker healthcheck for BaseWorker subclasses.

Usage in docker-compose.yml:

    healthcheck:
      test: ["CMD", "python", "-m", "shared.worker.healthcheck", "<worker-name>"]
      interval: 30s
      timeout: 5s
      retries: 2
      start_period: 30s

The check exits 0 if the heartbeat key exists for `<worker-name>`, else 1.
A missing key means the worker hasn't ticked in HEARTBEAT_TTL_S seconds —
Docker's `restart: unless-stopped` policy then restarts the container.

The 2026-06 silent-worker incident (search-worker stopped producing logs
after a rebuild and processed 0 events for 30+ min until manual restart)
was the trigger for this — without auto-recovery, a silent worker stays
silent until a human notices.
"""
from __future__ import annotations

import asyncio
import os
import sys

from redis.asyncio import Redis

from shared.worker.base import HEARTBEAT_KEY_FMT


async def _check(worker_name: str) -> int:
    url = os.environ.get("REDIS_URL", "redis://redis:6379/0")
    r = Redis.from_url(url, decode_responses=True)
    try:
        val = await r.get(HEARTBEAT_KEY_FMT.format(worker=worker_name))
        return 0 if val is not None else 1
    except Exception:
        # Redis itself unreachable → return unhealthy so Docker restarts us;
        # a worker that can't reach Redis isn't doing useful work anyway.
        return 1
    finally:
        try:
            await r.aclose()
        except Exception:
            pass


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: python -m shared.worker.healthcheck <worker-name>", file=sys.stderr)
        return 2
    return asyncio.run(_check(sys.argv[1]))


if __name__ == "__main__":
    sys.exit(main())

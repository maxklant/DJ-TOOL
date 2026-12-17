"""Entrypoint: `python -m app` runs the library-scanner loop until SIGTERM."""
from __future__ import annotations

import asyncio
import logging
import signal
from pathlib import Path

from redis.asyncio import Redis

from app.scanner import LibraryScanner
from db.repositories.wanted import WantedRepository
from db.session import get_sessionmaker
from shared.config import get_settings

logger = logging.getLogger("library-scanner.main")


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    settings = get_settings()
    if not settings.nas_library_path:
        logger.error("NAS_LIBRARY_PATH is not set; nothing to scan")
    redis = Redis.from_url(settings.redis_url, decode_responses=True)
    scanner = LibraryScanner(
        root=Path(settings.nas_library_path or "/nas"),
        sessionmaker=get_sessionmaker(),
        redis=redis,
        interval_s=settings.library_scan_interval_s,
        # Chain 16: new files can fulfil entries on the wanted list.
        after_scan=lambda session, now: WantedRepository(session).match_library(now),
    )
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, scanner.stop)
        except NotImplementedError:
            pass
    try:
        await scanner.run()
    finally:
        await redis.aclose()


if __name__ == "__main__":
    asyncio.run(main())

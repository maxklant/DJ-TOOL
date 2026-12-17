"""Entrypoint: `python -m app` runs the library-analyzer until SIGTERM."""
from __future__ import annotations

import asyncio
import logging
import signal
from pathlib import Path

from redis.asyncio import Redis

from app.analyzer import EXCERPT_OFFSET, EXCERPT_SECONDS, LibraryKeyAnalyzer
from db.session import get_sessionmaker
from shared.audio_io.key import LibrosaKeyDetector
from shared.config import get_settings

logger = logging.getLogger("library-analyzer.main")


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    settings = get_settings()
    redis = Redis.from_url(settings.redis_url, decode_responses=True)
    analyzer = LibraryKeyAnalyzer(
        root=Path(settings.nas_library_path or "/nas"),
        sessionmaker=get_sessionmaker(),
        redis=redis,
        detector=LibrosaKeyDetector(offset_fraction=EXCERPT_OFFSET, max_seconds=EXCERPT_SECONDS),
    )
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, analyzer.stop)
        except NotImplementedError:
            pass
    try:
        await analyzer.run()
    finally:
        await redis.aclose()


if __name__ == "__main__":
    asyncio.run(main())

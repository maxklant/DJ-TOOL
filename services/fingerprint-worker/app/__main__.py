"""Long-running entrypoint for the fingerprint-worker container."""
from __future__ import annotations

import asyncio
import logging
import signal
from pathlib import Path

from redis.asyncio import Redis

from app.matcher import AcoustidMatcher
from app.worker import FingerprintWorker
from db.session import get_sessionmaker
from shared.audio_io import FpcalcFingerprinter
from shared.config import get_settings

logger = logging.getLogger("fingerprint-worker.main")


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    settings = get_settings()
    redis = Redis.from_url(settings.redis_url, decode_responses=True)
    sessionmaker = get_sessionmaker()

    archive_dir: Path | None = None
    if settings.archive_path:
        archive_dir = Path(settings.archive_path)

    worker = FingerprintWorker(
        redis,
        fingerprinter=FpcalcFingerprinter(),
        matcher=AcoustidMatcher(),
        archive_dir=archive_dir,
        sessionmaker=sessionmaker,
    )

    loop = asyncio.get_running_loop()
    stop_event = asyncio.Event()

    def _stop() -> None:
        logger.info("shutdown_signal_received")
        stop_event.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _stop)
        except NotImplementedError:
            pass

    runner = asyncio.create_task(worker.run())
    await stop_event.wait()
    await worker.stop()
    await runner
    await redis.aclose()


if __name__ == "__main__":
    asyncio.run(main())

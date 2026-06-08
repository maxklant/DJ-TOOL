"""Long-running entrypoint for the export-worker container."""
from __future__ import annotations

import asyncio
import logging
import signal
from pathlib import Path

from redis.asyncio import Redis

from app.config import MANIFEST_REFRESH_INTERVAL_S
from app.worker import ExportPathNotConfigured, ExportWorker
from db.session import get_sessionmaker
from shared.config import get_settings

logger = logging.getLogger("export-worker.main")


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    settings = get_settings()
    if not settings.export_path:
        raise ExportPathNotConfigured(
            "EXPORT_PATH is required for the export-worker — set it in .env"
        )
    redis = Redis.from_url(settings.redis_url, decode_responses=True)
    sessionmaker = get_sessionmaker()

    worker = ExportWorker(
        redis,
        export_root=Path(settings.export_path),
        sessionmaker=sessionmaker,
        manifest_refresh_interval_s=MANIFEST_REFRESH_INTERVAL_S,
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
    refresher = asyncio.create_task(worker.run_periodic_refresh())
    await stop_event.wait()
    await worker.stop()
    await asyncio.gather(runner, refresher)
    await redis.aclose()


if __name__ == "__main__":
    asyncio.run(main())

"""Long-running entrypoint for the download-worker container.

`python -m app` boots a Redis client + sessionmaker + slskd HTTP transfer
client from the shared settings module, instantiates `DownloadWorker`, and
runs the BaseWorker tick loop forever. SIGINT/SIGTERM call `worker.stop()`
so the in-flight tick finishes cleanly before the process exits.
"""
from __future__ import annotations

import asyncio
import logging
import signal

from redis.asyncio import Redis

from app.slskd_transfer import SlskdHttpTransferClient
from app.worker import DownloadWorker
from db.session import get_sessionmaker
from shared.config import get_settings

logger = logging.getLogger("download-worker.main")


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    settings = get_settings()
    redis = Redis.from_url(settings.redis_url, decode_responses=True)
    slskd = SlskdHttpTransferClient(
        base_url=settings.slskd_host,
        api_key=settings.slskd_api_key,
        downloads_dir=settings.slskd_downloads,
    )
    worker = DownloadWorker(
        redis,
        slskd=slskd,
        sessionmaker=get_sessionmaker(),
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
            # Windows + asyncio: signal handlers aren't supported. The
            # container runtime sends SIGTERM which interrupts run() anyway.
            pass

    runner = asyncio.create_task(worker.run())
    await stop_event.wait()
    await worker.stop()
    await runner
    await slskd.aclose()
    await redis.aclose()


if __name__ == "__main__":
    asyncio.run(main())

"""Long-running entrypoint for the validation-worker container.

`python -m app` boots a Redis client, sessionmaker, and the production
`MutagenSoundfileReader` + `FpcalcFingerprinter`, then dispatches to either
`Stage1Worker` or `Stage2Worker` based on `VALIDATION_STAGE` env var
(default = 1). Deploy two separate instances of this image — one with
`VALIDATION_STAGE=1` for the hot lane, one with `VALIDATION_STAGE=2` for
the cold lane.

SIGINT/SIGTERM call `worker.stop()` so the in-flight tick finishes cleanly
before the process exits.
"""
from __future__ import annotations

import asyncio
import logging
import os
import signal

from redis.asyncio import Redis

from app.worker import Stage1Worker, Stage2Worker
from db.session import get_sessionmaker
from shared.audio_io import FpcalcFingerprinter, MutagenSoundfileReader
from shared.config import get_settings

logger = logging.getLogger("validation-worker.main")


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    settings = get_settings()
    stage = int(os.environ.get("VALIDATION_STAGE", "1"))
    redis = Redis.from_url(settings.redis_url, decode_responses=True)
    audio_reader = MutagenSoundfileReader()
    sessionmaker = get_sessionmaker()

    if stage == 1:
        worker = Stage1Worker(
            redis,
            audio_reader=audio_reader,
            sessionmaker=sessionmaker,
        )
    elif stage == 2:
        worker = Stage2Worker(
            redis,
            audio_reader=audio_reader,
            fingerprinter=FpcalcFingerprinter(),
            sessionmaker=sessionmaker,
        )
    else:
        raise ValueError(
            f"unknown VALIDATION_STAGE={stage}; expected 1 or 2"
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

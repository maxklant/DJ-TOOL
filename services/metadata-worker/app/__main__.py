"""Long-running entrypoint for the metadata-worker container.

`python -m app` boots a Redis client, sessionmaker, production BPM/key
detectors and audio reader, then runs the BaseWorker tick loop forever.
SIGINT/SIGTERM gracefully shut the in-flight tick down.

The waveform output directory comes from the `MUSIC_LIBRARY_PATH/.waveforms/`
convention; if MUSIC_LIBRARY_PATH is unset the worker falls back to writing
the peaks file next to the audio file (see MetadataWorker._resolve_waveform_path).
"""
from __future__ import annotations

import asyncio
import logging
import signal
from pathlib import Path

from redis.asyncio import Redis

from app.bpm import LibrosaBpmDetector
from app.key import LibrosaKeyDetector
from app.worker import MetadataWorker
from db.session import get_sessionmaker
from shared.audio_io import MutagenSoundfileReader
from shared.config import get_settings

logger = logging.getLogger("metadata-worker.main")


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    settings = get_settings()
    redis = Redis.from_url(settings.redis_url, decode_responses=True)
    sessionmaker = get_sessionmaker()

    waveform_dir = _resolve_waveform_dir(settings)

    worker = MetadataWorker(
        redis,
        bpm_detector=LibrosaBpmDetector(),
        key_detector=LibrosaKeyDetector(),
        audio_reader=MutagenSoundfileReader(),
        waveform_dir=waveform_dir,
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


def _resolve_waveform_dir(settings) -> Path | None:
    """`MUSIC_LIBRARY_PATH/.waveforms/` if MUSIC_LIBRARY_PATH is set, else None
    (the worker falls back to per-file `.waveforms/` subdirectories)."""
    music_lib = getattr(settings, "music_library_path", None)
    if music_lib:
        return Path(music_lib) / ".waveforms"
    return None


if __name__ == "__main__":
    asyncio.run(main())

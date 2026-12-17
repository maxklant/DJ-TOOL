"""Library-analyzer (Chain 13): Camelot key for NAS tracks without a key tag.

Cold-lane and gear-controlled like the pipeline workers: every track takes a
`cold` slot from the GearLever, so `quiet` pauses it and `normal` runs one
track at a time. Only an excerpt of each file is analysed (see
`EXCERPT_SECONDS`) to keep the old server's CPU free.

The result is stored in `library_tracks` only; the file itself is never
touched (the NAS library is read-only for the DJ tool).
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

from db.repositories.library import LibraryRepository
from shared.audio_io.key import KeyDetector, to_camelot
from shared.queue.gear import GearLever
from shared.worker.base import HEARTBEAT_KEY_FMT, HEARTBEAT_TTL_S

logger = logging.getLogger("library-analyzer")

WORKER_NAME = "library-analyzer"
STATUS_KEY = "library:keys:status"
MAX_PARALLEL = 2          # hard ceiling, also in turbo
EXCERPT_SECONDS = 120     # analyse 2 minutes ...
EXCERPT_OFFSET = 0.25     # ... starting a quarter into the track
IDLE_S = 30


def _now() -> datetime:
    return datetime.now(timezone.utc)


class LibraryKeyAnalyzer:
    def __init__(
        self,
        *,
        root: Path,
        sessionmaker,
        redis,
        detector: KeyDetector,
        repo_factory: Callable = LibraryRepository,
        gear: Optional[GearLever] = None,
        clock: Callable[[], datetime] = _now,
        idle_s: int = IDLE_S,
    ) -> None:
        self.root = root
        self.sessionmaker = sessionmaker
        self.redis = redis
        self.detector = detector
        self.repo_factory = repo_factory
        self.gear = gear or GearLever(redis)
        self.clock = clock
        self.idle_s = idle_s
        self._stop = asyncio.Event()

    async def heartbeat(self) -> None:
        try:
            await self.redis.set(
                HEARTBEAT_KEY_FMT.format(worker=WORKER_NAME),
                self.clock().isoformat(),
                ex=HEARTBEAT_TTL_S,
            )
        except Exception as exc:
            logger.debug("heartbeat_write_failed", extra={"error": str(exc)})

    def _analyse(self, rel_path: str) -> tuple[Optional[str], Optional[str]]:
        """(camelot, error) for one file. Runs in a worker thread."""
        path = self.root / rel_path
        if not path.is_file():
            return None, "bestand niet gevonden"
        found = self.detector.detect(path)
        if found is None:
            return None, "analyse mislukt"
        camelot = to_camelot(*found)
        if camelot == "unknown":
            return None, f"onbekende toonsoort {found}"
        return camelot, None

    async def _one(self, track) -> bool:
        if not await self.gear.try_acquire("cold"):
            return False
        try:
            camelot, error = await asyncio.to_thread(self._analyse, track.rel_path)
            async with self.sessionmaker() as session:
                async with session.begin():
                    await self.repo_factory(session).save_key_analysis(
                        track.id, camelot, self.clock(), error=error
                    )
            return True
        finally:
            await self.gear.release("cold")

    async def run_once(self) -> int:
        """Analyse up to the allowed number of tracks. Returns how many were done."""
        await self.heartbeat()
        cap = min(MAX_PARALLEL, await self.gear.get_cap("cold"))
        if cap <= 0:
            return 0
        async with self.sessionmaker() as session:
            todo = list(await self.repo_factory(session).next_without_key(cap))
        if not todo:
            return 0
        done = await asyncio.gather(*(self._one(t) for t in todo))
        await self._status()
        return sum(1 for d in done if d)

    async def _status(self) -> None:
        try:
            async with self.sessionmaker() as session:
                counts = await self.repo_factory(session).key_counts()
            await self.redis.hset(
                STATUS_KEY,
                mapping={**{k: str(v) for k, v in counts.items()}, "updated_at": self.clock().isoformat()},
            )
        except Exception as exc:
            logger.debug("status_write_failed", extra={"error": str(exc)})

    async def run(self) -> None:
        while not self._stop.is_set():
            try:
                done = await self.run_once()
            except Exception:
                logger.exception("library_key_analysis_failed")
                done = 0
            if done == 0:
                try:
                    await asyncio.wait_for(self._stop.wait(), timeout=self.idle_s)
                except asyncio.TimeoutError:
                    pass

    def stop(self) -> None:
        self._stop.set()


__all__ = ["LibraryKeyAnalyzer", "STATUS_KEY", "WORKER_NAME", "EXCERPT_SECONDS", "EXCERPT_OFFSET"]

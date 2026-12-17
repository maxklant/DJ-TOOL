"""Library-scanner loop (Chain 12).

Keeps `library_tracks` in step with the read-only NAS library folder:
walk the folder, read tags of new/changed files, upsert them, flag the
files that disappeared. Runs every LIBRARY_SCAN_INTERVAL_S seconds, or
sooner when the api sets the `library:scan:requested` key.

Safety: if the folder is missing or suddenly empty while the table still
has rows, nothing is flagged missing (an unmounted NAS must not look like
an emptied library).
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Awaitable, Callable, Optional

from db.repositories.library import LibraryRepository
from shared.library.nas_scan import plan_sync, read_entry, walk_library
from shared.worker.base import HEARTBEAT_KEY_FMT, HEARTBEAT_TTL_S

logger = logging.getLogger("library-scanner")

WORKER_NAME = "library-scanner"
SCAN_REQUEST_KEY = "library:scan:requested"
STATUS_KEY = "library:scan:status"
BATCH_SIZE = 200
POLL_S = 5
RETRY_S = 60


def _now() -> datetime:
    return datetime.now(timezone.utc)


class LibraryScanner:
    def __init__(
        self,
        *,
        root: Path,
        sessionmaker,
        redis,
        interval_s: int = 900,
        repo_factory: Callable = LibraryRepository,
        clock: Callable[[], datetime] = _now,
        after_scan: Optional[Callable[[object, datetime], Awaitable[int]]] = None,
    ) -> None:
        self.root = root
        self.sessionmaker = sessionmaker
        self.redis = redis
        self.interval_s = max(60, int(interval_s))
        self.repo_factory = repo_factory
        self.clock = clock
        # Chain 16: called with (session, now) after a scan that changed
        # something; returns how many wanted tracks it marked found.
        self.after_scan = after_scan
        self._stop = asyncio.Event()

    async def heartbeat(self) -> None:
        try:
            await self.redis.set(
                HEARTBEAT_KEY_FMT.format(worker=WORKER_NAME),
                self.clock().isoformat(),
                ex=HEARTBEAT_TTL_S,
            )
        except Exception as exc:  # best effort, like BaseWorker
            logger.debug("heartbeat_write_failed", extra={"error": str(exc)})

    async def _status(self, **fields) -> None:
        try:
            await self.redis.hset(STATUS_KEY, mapping={k: str(v) for k, v in fields.items()})
        except Exception as exc:
            logger.debug("status_write_failed", extra={"error": str(exc)})

    async def scan_once(self) -> dict:
        started = self.clock()
        await self._status(state="bezig", started_at=started.isoformat(), message="")
        await self.heartbeat()

        if not self.root.is_dir():
            msg = f"map {self.root} niet gevonden"
            await self._status(state="fout", finished_at=self.clock().isoformat(), message=msg)
            logger.warning("library_root_missing", extra={"root": str(self.root)})
            return {"state": "fout", "message": msg}

        files = await asyncio.to_thread(lambda: list(walk_library(self.root)))
        async with self.sessionmaker() as session:
            index = await self.repo_factory(session).index()

        present_rows = sum(1 for (_s, _m, gone) in index.values() if not gone)
        if not files and present_rows:
            msg = "map is leeg terwijl er nummers bekend zijn; staat de NAS gekoppeld?"
            await self._status(state="fout", finished_at=self.clock().isoformat(), message=msg)
            logger.warning("library_root_empty", extra={"known": present_rows})
            return {"state": "fout", "message": msg}

        plan = plan_sync(index, files)
        now = self.clock()
        done = 0
        for i in range(0, len(plan.to_read), BATCH_SIZE):
            batch = plan.to_read[i:i + BATCH_SIZE]
            entries = await asyncio.to_thread(lambda b=batch: [read_entry(self.root, f) for f in b])
            async with self.sessionmaker() as session:
                async with session.begin():
                    await self.repo_factory(session).upsert_entries(entries, now)
            done += len(batch)
            await self._status(message=f"{done}/{len(plan.to_read)} gelezen")
            await self.heartbeat()
            if self._stop.is_set():
                break

        missing = 0
        if plan.to_mark_missing and not self._stop.is_set():
            async with self.sessionmaker() as session:
                async with session.begin():
                    missing = await self.repo_factory(session).mark_missing(plan.to_mark_missing, now)

        wanted_found = 0
        if self.after_scan is not None and (done or missing) and not self._stop.is_set():
            try:
                async with self.sessionmaker() as session:
                    async with session.begin():
                        wanted_found = await self.after_scan(session, now)
            except Exception:  # the scan itself succeeded; a failing hook must not hide that
                logger.exception("after_scan_failed")

        result = {
            "state": "klaar",
            "files": len(files),
            "changed": done,
            "missing": missing,
            "unchanged": plan.unchanged,
            "wanted_found": wanted_found,
        }
        await self._status(finished_at=self.clock().isoformat(), message="", **result)
        logger.info("library_scan_done", extra=result)
        return result

    async def _wait_for_next(self, seconds: Optional[int] = None) -> None:
        limit = self.interval_s if seconds is None else seconds
        waited = 0
        while waited < limit and not self._stop.is_set():
            await self.heartbeat()
            try:
                if await self.redis.getdel(SCAN_REQUEST_KEY):
                    return
            except Exception:
                pass
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=POLL_S)
            except asyncio.TimeoutError:
                pass
            waited += POLL_S

    async def run(self) -> None:
        while not self._stop.is_set():
            retry_soon = False
            try:
                result = await self.scan_once()
                retry_soon = result.get("state") == "fout"
            except Exception as exc:  # e.g. table not migrated yet, DB restarting
                logger.exception("library_scan_failed")
                await self._status(state="fout", finished_at=self.clock().isoformat(), message=str(exc)[:200])
                retry_soon = True
            await self._wait_for_next(RETRY_S if retry_soon else None)

    def stop(self) -> None:
        self._stop.set()


__all__ = ["LibraryScanner", "SCAN_REQUEST_KEY", "STATUS_KEY", "WORKER_NAME"]

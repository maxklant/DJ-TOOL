"""download-worker — consumes `candidate.scored` (decision=auto), invokes
slskd for the actual file transfer, hashes-on-receive, persists a `downloads`
row, and emits `download.completed`.

Flow per event:

  1. Filter on `event.decision == "auto"`. `reject` and `review` decisions
     are ack-and-skipped — the upstream emission is informational only.
  2. Open a short DB session: confirm the track + candidate rows exist
     (LookupError raises into BaseWorker's retry path).
  3. Replay short-circuit: if a `downloads` row already exists for
     `(track_id, candidate_id)`, the transfer was done on a prior run.
     Skip the slskd call entirely; re-emit the same deterministic event_id
     so downstream consumers can dedup harmlessly.
  4. Advance `tracks.status` SCORED → DOWNLOADING (idempotent: only fires
     from SCORED).
  5. Acquire the per-gear transfer semaphore (`MAX_CONCURRENT_DOWNLOADS_PER_GEAR`).
     The semaphore is read fresh each tick from Redis — gear changes take
     effect immediately for new transfers without restarting the worker.
  6. Initiate the slskd transfer; wait for completion.
  7. Hash the file (streaming SHA-256) and stat its size.
  8. Open a second DB session: insert the `Download` row, advance
     `tracks.status` DOWNLOADING → DOWNLOADED. Commit.
  9. Emit `download.completed` with track_id, candidate_id, path, filesize,
     hash_sha256. Event_id = `uuid5(NAMESPACE, "download.completed:<input>")`
     so replays carry the same wire-level identifier.

Idempotency: replays detect the existing `Download` row and skip the
transfer. Downstream consumers dedup on event_id. Status transitions never
regress (we only ADVANCE in the documented direction).
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import uuid
from datetime import datetime
from pathlib import Path
from typing import Callable, ClassVar, Optional

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import cap_for_gear
from app.slskd_transfer import SlskdTransferClient
from db.enums import TrackStatus
from db.models import Candidate, Download, Track
from shared.queue.events import (
    BaseEvent,
    CandidateScored,
    DownloadCompleted,
)
from shared.worker.base import BaseWorker
from shared.worker.phase import set_track_phase
from shared.worker.status import advance_track_status

logger = logging.getLogger("download-worker")


# Wire-stable namespace for `uuid5(NS, "download.completed:<input_event_id>")`.
# Generated once and frozen. Treat as a wire identifier — changing it breaks
# downstream `event_id` dedup.
DOWNLOAD_NAMESPACE = uuid.UUID("e9b4d2a1-7c3f-4e8d-92b6-5f1a8c7d3b6e")


# slskd transfer timeout. Generous — large FLACs over a slow Soulseek peer
# can take minutes. The BaseWorker retry policy (3 attempts at [1h, 6h, 24h])
# is the long-term safety net for upstream failures.
DEFAULT_TRANSFER_TIMEOUT_S = 600.0


# Streaming hash chunk size. 1 MiB balances syscall overhead against memory
# residency for the GIL-bound asyncio loop.
_HASH_CHUNK_BYTES = 1 << 20


def derive_event_id(input_event_id: uuid.UUID) -> uuid.UUID:
    """Deterministically derive `download.completed.event_id` from the input
    `candidate.scored.event_id`. Same input → same output, every time."""
    return uuid.uuid5(
        DOWNLOAD_NAMESPACE, f"download.completed:{input_event_id}"
    )


def compute_sha256(path: Path, *, chunk_bytes: int = _HASH_CHUNK_BYTES) -> str:
    """Stream-hash a file. Returns the lowercase hex digest."""
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(chunk_bytes)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


class _ReplaceableSemaphore:
    """Async semaphore whose cap is re-resolved per-acquire from a getter.

    Each `async with sem.slot()` reads the current cap and acquires from an
    internal pool sized to that cap. Cap changes apply to subsequent
    acquires; already-acquired slots keep their hold. This matches the
    chain-prompt requirement that the per-gear transfer cap is "refreshed
    at each tick" without restarting the worker.

    Implementation: maintain a counter of in-flight slots and a wait queue.
    When acquire is called, if `in_flight < cap`, increment and proceed;
    otherwise wait on an event that release sets.
    """

    def __init__(self) -> None:
        self._in_flight = 0
        self._slot_freed = asyncio.Event()
        self._slot_freed.set()  # initially: a slot is available

    @property
    def in_flight(self) -> int:
        return self._in_flight

    async def acquire(self, cap: int) -> None:
        cap = max(1, cap)
        while True:
            if self._in_flight < cap:
                self._in_flight += 1
                if self._in_flight >= cap:
                    self._slot_freed.clear()
                return
            await self._slot_freed.wait()

    def release(self) -> None:
        if self._in_flight > 0:
            self._in_flight -= 1
        self._slot_freed.set()

    def slot(self, cap: int) -> "_SemaphoreContextManager":
        return _SemaphoreContextManager(self, cap)


class _SemaphoreContextManager:
    def __init__(self, sem: _ReplaceableSemaphore, cap: int) -> None:
        self._sem = sem
        self._cap = cap

    async def __aenter__(self) -> "_SemaphoreContextManager":
        await self._sem.acquire(self._cap)
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        self._sem.release()


class DownloadWorker(BaseWorker[CandidateScored]):
    WORKER_NAME: ClassVar[str] = "download-worker"
    INPUT_EVENT: ClassVar[type[BaseEvent]] = CandidateScored
    LANE: ClassVar[str] = "hot"

    def __init__(
        self,
        redis: Redis,
        *,
        slskd: SlskdTransferClient,
        sessionmaker: Optional[async_sessionmaker[AsyncSession]] = None,
        now: Callable[[], datetime] | None = None,
        transfer_timeout_s: float = DEFAULT_TRANSFER_TIMEOUT_S,
        **kwargs,
    ) -> None:
        super().__init__(redis, now=now, **kwargs)
        self._slskd = slskd
        self._sessionmaker = sessionmaker
        self._transfer_timeout_s = transfer_timeout_s
        self._transfer_semaphore = _ReplaceableSemaphore()

    async def _phase(self, track_id: uuid.UUID, phase: str) -> None:
        """Best-effort write of the current phase to Redis so the api can
        answer `GET /tracks/{id}/phase` without grepping logs."""
        await set_track_phase(self.redis, track_id, phase, worker=self.WORKER_NAME)

    async def handle(self, event: CandidateScored) -> None:
        # --- decision filter --------------------------------------------------
        if event.decision != "auto":
            # `reject` / `review` decisions are surfaced for the dashboard
            # by their respective workers; the download-worker doesn't act
            # on them. Acking is handled by BaseWorker on successful return.
            logger.info(
                "download_skipped_non_auto",
                extra={
                    "track_id": str(event.track_id),
                    "candidate_id": str(event.candidate_id),
                    "decision": event.decision,
                    "input_event_id": str(event.event_id),
                    "phase": "worker.skipped_non_auto",
                },
            )
            return

        logger.info(
            "download_received",
            extra={
                "track_id": str(event.track_id),
                "candidate_id": str(event.candidate_id),
                "input_event_id": str(event.event_id),
                "phase": "worker.received",
            },
        )
        await self._phase(event.track_id, "worker.received")

        sessionmaker = self._sessionmaker or _resolve_default_sessionmaker()

        # --- pre-flight: track + candidate must exist; check for replay -----
        async with sessionmaker() as session:
            track = await session.get(Track, event.track_id)
            if track is None:
                raise LookupError(
                    f"track {event.track_id} not found in DB for download"
                )
            candidate = await session.get(Candidate, event.candidate_id)
            if candidate is None:
                raise LookupError(
                    f"candidate {event.candidate_id} not found in DB for download"
                )

            existing = (
                await session.execute(
                    select(Download).where(
                        Download.candidate_id == event.candidate_id
                    )
                )
            ).scalar_one_or_none()

            if existing is not None:
                # Replay path: transfer already happened. Reuse the persisted
                # data and re-emit the deterministic event_id.
                file_path: Optional[str] = existing.file_path
                filesize = existing.filesize or 0
                hash_sha256 = existing.hash_sha256 or ""
                uploader = ""
                filename = ""
                size = 0
            else:
                # First-run / retry path. Snapshot the candidate fields the
                # transfer needs BEFORE the commit/rollback below: rollback
                # expires every ORM object in the session (regardless of
                # expire_on_commit), and a lazy reload of an expired attribute
                # is implicit sync IO that the async engine rejects with
                # MissingGreenlet.
                uploader = candidate.uploader
                filename = candidate.filename
                size = candidate.size or 0
                # Atomic SCORED → DOWNLOADING (no-op if another worker raced
                # ahead). Don't commit here — the calling block's `async with`
                # boundary handles it.
                await advance_track_status(
                    session,
                    event.track_id,
                    allowed_from={TrackStatus.SCORED},
                    to=TrackStatus.DOWNLOADING,
                )
                await session.commit()
                file_path = None
                filesize = 0
                hash_sha256 = ""

        # --- slskd transfer (no DB session held) ----------------------------
        if existing is None:
            cap = await self._current_concurrency_cap()
            in_flight = self._transfer_semaphore.in_flight
            if in_flight >= cap:
                logger.info(
                    "download_awaiting_slot",
                    extra={
                        "track_id": str(event.track_id),
                        "candidate_id": str(event.candidate_id),
                        "in_flight": in_flight,
                        "cap": cap,
                        "phase": "worker.awaiting_slot",
                    },
                )
                await self._phase(event.track_id, "worker.awaiting_slot")

            async with self._transfer_semaphore.slot(cap):
                await self._phase(event.track_id, "worker.transfer_start")
                logger.info(
                    "download_starting",
                    extra={
                        "track_id": str(event.track_id),
                        "candidate_id": str(event.candidate_id),
                        "uploader": uploader,
                        "file_name": filename,
                        "size": size,
                        "in_flight": self._transfer_semaphore.in_flight,
                        "cap": cap,
                        "phase": "worker.transfer_start",
                    },
                )
                local_path = await self._slskd.download(
                    uploader=uploader,
                    filename=filename,
                    size=size,  # slskd aborts the transfer on a size mismatch
                    timeout_s=self._transfer_timeout_s,
                )
                logger.info(
                    "download_transfer_returned",
                    extra={
                        "track_id": str(event.track_id),
                        "candidate_id": str(event.candidate_id),
                        "local_path": str(local_path),
                        "phase": "worker.transfer_returned",
                    },
                )
                await self._phase(event.track_id, "worker.transfer_returned")

            # Streaming SHA-256 + stat() are sync filesystem work — for a
            # 50 MB FLAC they block the event loop for seconds, starving the
            # worker tick and other in-flight transfers. Push to a thread so
            # the loop keeps logging progress for siblings.
            logger.info(
                "download_hashing",
                extra={
                    "track_id": str(event.track_id),
                    "candidate_id": str(event.candidate_id),
                    "local_path": str(local_path),
                    "phase": "worker.hashing",
                },
            )
            await self._phase(event.track_id, "worker.hashing")
            hash_sha256 = await asyncio.to_thread(compute_sha256, local_path)
            filesize = await asyncio.to_thread(lambda p: p.stat().st_size, local_path)
            file_path = str(local_path)
            logger.info(
                "download_hashed",
                extra={
                    "track_id": str(event.track_id),
                    "candidate_id": str(event.candidate_id),
                    "hash_sha256_prefix": hash_sha256[:12],
                    "filesize": filesize,
                    "phase": "worker.hashed",
                },
            )
            await self._phase(event.track_id, "worker.hashed")

            # --- persist download + advance status --------------------------
            logger.info(
                "download_persisting",
                extra={
                    "track_id": str(event.track_id),
                    "candidate_id": str(event.candidate_id),
                    "phase": "worker.persisting",
                },
            )
            await self._phase(event.track_id, "worker.persisting")
            async with sessionmaker() as session:
                session.add(
                    Download(
                        track_id=event.track_id,
                        candidate_id=event.candidate_id,
                        file_path=file_path,
                        hash_sha256=hash_sha256,
                        filesize=filesize,
                        status="completed",
                    )
                )
                await advance_track_status(
                    session,
                    event.track_id,
                    allowed_from={TrackStatus.DOWNLOADING},
                    to=TrackStatus.DOWNLOADED,
                )
                await session.commit()

        # --- emit -----------------------------------------------------------
        out = DownloadCompleted(
            event_id=derive_event_id(event.event_id),
            emitted_at=self._now(),
            emitter=self.WORKER_NAME,
            lane="hot",
            track_id=event.track_id,
            candidate_id=event.candidate_id,
            path=file_path or "",
            filesize=filesize,
            hash_sha256=hash_sha256,
        )
        await self.publisher.publish(out)
        await self._phase(event.track_id, "worker.completed")
        logger.info(
            "download_completed",
            extra={
                "track_id": str(event.track_id),
                "candidate_id": str(event.candidate_id),
                "input_event_id": str(event.event_id),
                "output_event_id": str(out.event_id),
                "path": file_path,
                "filesize": filesize,
                "replay": existing is not None,
                "phase": "worker.completed",
            },
        )

    # ------------------------------------------------------------------ helpers

    async def _current_concurrency_cap(self) -> int:
        """Read the live gear value from Redis; return the per-gear cap.

        Fresh-reads every event so gear changes propagate immediately. The
        gear-lever in the BaseWorker's tick loop already pre-filters whether
        we can claim an event at all; this is the *transfer-level* cap.
        """
        gear = await self.gear.get_gear()
        return cap_for_gear(gear)


def _resolve_default_sessionmaker() -> async_sessionmaker[AsyncSession]:
    """Lazy import so unit tests that inject a sessionmaker don't pay the
    settings/engine bootstrap cost (and don't fail when DATABASE_URL is unset)."""
    from db.session import get_sessionmaker

    return get_sessionmaker()


__all__ = [
    "DEFAULT_TRANSFER_TIMEOUT_S",
    "DOWNLOAD_NAMESPACE",
    "DownloadWorker",
    "compute_sha256",
    "derive_event_id",
]

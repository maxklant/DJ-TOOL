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
from app.slskd_transfer import (
    SlskdNotConnected,
    SlskdTransferClient,
    SlskdTransferError,
)
from app.stuck_sweeper import (
    DEFAULT_STUCK_THRESHOLD_MINUTES,
    sweep_stuck_downloads,
)
from shared.config import runtime as runtime_config
from db.enums import TrackStatus
from db.models import Candidate, Download, Track
from shared.queue.events import (
    BaseEvent,
    CandidateScored,
    DownloadCompleted,
)
from shared.queue.publisher import EventPublisher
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


# How often the periodic transfer-cleanup loop sweeps slskd's transfer
# table. slskd retains every finished transfer in memory until explicitly
# deleted; without periodic cleanup the `/transfers/downloads` payload
# grows hundreds of entries deep, slowing every state poll. 300s = 5 min
# is frequent enough to keep the table small without thrashing slskd.
DEFAULT_TRANSFER_CLEANUP_INTERVAL_S = 300.0


# How often the PEL-stale-event sweep runs. Stale events accumulate when
# tracks are manually deleted from the DB (force-retry, schema migration,
# operator cleanup) but their candidate.scored events remain in the worker's
# PEL — without this sweep, the worker loops indefinitely on LookupError,
# wasting retry budget for events that can never succeed. 600s = 10 min is
# slow enough to not thrash Redis on healthy workloads but fast enough to
# unstick a stuck worker within an SLA most users will tolerate.
DEFAULT_PEL_CLEANUP_INTERVAL_S = 600.0


# How often the stuck-download sweeper runs. 300s = 5 min — frequent enough
# to recover a wedged transfer within the same Soulseek session, slow
# enough to not thrash the DB. Threshold (how old a phase must be before
# we declare it stuck) is separate; default 30 min.
DEFAULT_STUCK_SWEEP_INTERVAL_S = 300.0


# Maximum number of candidates to try per event before giving up and letting
# BaseWorker retry the whole event on its standard backoff. The scoring
# winner is always #1; if its peer is dead/slow, the next 2 highest-scored
# candidates get an inline shot. Cap of 3 is calibrated for typical tracks
# (5-100+ candidates after the rev-2 search expansion): enough fallbacks to
# rescue 80%+ of dead-peer cases without burning the worker's slot on a
# track whose top-3 are all bad.
MAX_CANDIDATES_PER_EVENT = 3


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
        transfer_cleanup_interval_s: Optional[float] = None,
        pel_cleanup_interval_s: Optional[float] = None,
        stuck_sweep_interval_s: Optional[float] = None,
        stuck_threshold_minutes: int = DEFAULT_STUCK_THRESHOLD_MINUTES,
        **kwargs,
    ) -> None:
        super().__init__(redis, now=now, **kwargs)
        self._slskd = slskd
        self._sessionmaker = sessionmaker
        self._transfer_timeout_s = transfer_timeout_s
        self._transfer_semaphore = _ReplaceableSemaphore()
        # `None` disables the periodic transfer-cleanup loop — tests don't
        # need to mock the slskd cleanup endpoints. Production uses ~300s.
        self._transfer_cleanup_interval_s = transfer_cleanup_interval_s
        # PEL stale-event cleanup. None disables; production uses ~600s.
        # Scans this worker's PEL for events whose track_id no longer exists
        # in DB (e.g. after a manual cleanup or migration) and acks them so
        # the worker doesn't loop forever on them.
        self._pel_cleanup_interval_s = pel_cleanup_interval_s
        # Stuck-download sweeper. None disables; production uses ~300s.
        # Scans the DB for tracks wedged in DOWNLOADING with no progress
        # and rolls them back to DISCOVERED + re-emits track.discovered
        # so the pipeline re-runs from scratch.
        self._stuck_sweep_interval_s = stuck_sweep_interval_s
        self._stuck_threshold_minutes = stuck_threshold_minutes

    async def run_periodic_stuck_sweep(self) -> None:
        """Sleep-loop that periodically resets tracks wedged in DOWNLOADING.

        Reads the DB for tracks in DOWNLOADING, checks the Redis phase
        timestamp, and resets to DISCOVERED + re-emits track.discovered for
        any track whose phase is older than the threshold.
        """
        interval = self._stuck_sweep_interval_s
        if interval is None or interval <= 0:
            return
        sessionmaker = self._sessionmaker or _resolve_default_sessionmaker()
        publisher = EventPublisher(self.redis)
        logger.info(
            "stuck_sweep_started",
            extra={
                "interval_s": interval,
                "threshold_minutes": self._stuck_threshold_minutes,
            },
        )
        try:
            while not self._stopping.is_set():
                try:
                    # Read live override on each tick; fall back to the
                    # compile-time default if Redis can't be reached.
                    try:
                        threshold = int(
                            await runtime_config.get(
                                self.redis, "STUCK_THRESHOLD_MINUTES"
                            )
                        )
                    except Exception:
                        threshold = self._stuck_threshold_minutes
                    reset = await sweep_stuck_downloads(
                        sessionmaker=sessionmaker,
                        redis=self.redis,
                        publisher=publisher,
                        threshold_minutes=threshold,
                    )
                    if reset:
                        logger.info(
                            "stuck_sweep_tick",
                            extra={"reset": reset, "threshold": threshold},
                        )
                except Exception:
                    logger.exception("stuck_sweep_tick_failed")
                try:
                    await asyncio.wait_for(
                        self._stopping.wait(), timeout=interval
                    )
                except asyncio.TimeoutError:
                    pass
        finally:
            logger.info("stuck_sweep_stopped")

    async def run_periodic_pel_cleanup(self) -> None:
        """Sleep-loop that periodically acks PEL events whose track_id no
        longer exists in the DB. Prevents the worker from looping forever on
        ghost events left by manual DB cleanups or migration races."""
        interval = self._pel_cleanup_interval_s
        if interval is None or interval <= 0:
            return
        logger.info("pel_cleanup_started", extra={"interval_s": interval})
        try:
            while not self._stopping.is_set():
                try:
                    removed = await self._sweep_stale_pel()
                    if removed:
                        logger.info(
                            "pel_cleanup_tick",
                            extra={"removed": removed},
                        )
                except Exception:
                    logger.exception("pel_cleanup_tick_failed")
                try:
                    await asyncio.wait_for(
                        self._stopping.wait(), timeout=interval
                    )
                except asyncio.TimeoutError:
                    pass
        finally:
            logger.info("pel_cleanup_stopped")

    async def _sweep_stale_pel(self) -> int:
        """One-shot PEL sweep. Returns count of stale events ack'd + DEL'd."""
        import json as _json
        from sqlalchemy import select as _select

        sessionmaker = self._sessionmaker or _resolve_default_sessionmaker()
        stream = f"queue:{self.INPUT_EVENT.EVENT_TYPE}"
        group = self.WORKER_NAME

        pending = await self.redis.xpending_range(
            stream, group, min="-", max="+", count=500
        )
        if not pending:
            return 0

        ids = [entry["message_id"] for entry in pending]
        entries = await self.redis.xrange(stream, min=ids[0], max=ids[-1])
        by_id = {e[0]: e[1] for e in entries}

        stale_ids: list[str] = []
        async with sessionmaker() as session:
            for sid in ids:
                payload_str = by_id.get(sid, {}).get("payload")
                if not payload_str:
                    continue
                try:
                    payload = _json.loads(payload_str)
                    tid = uuid.UUID(payload["track_id"])
                except Exception:
                    continue
                exists = await session.scalar(
                    _select(Track.id).where(Track.id == tid)
                )
                if exists is None:
                    stale_ids.append(sid)

        if stale_ids:
            await self.redis.xack(stream, group, *stale_ids)
            await self.redis.xdel(stream, *stale_ids)
        return len(stale_ids)

    async def run_periodic_transfer_cleanup(self) -> None:
        """Sleep-loop that periodically asks slskd to drop terminal-non-success
        transfers. Exits as soon as `self._stopping` is set so the entrypoint
        can shut both loops down with a single `worker.stop()`."""
        interval = self._transfer_cleanup_interval_s
        if interval is None or interval <= 0:
            return
        logger.info("transfer_cleanup_started", extra={"interval_s": interval})
        try:
            while not self._stopping.is_set():
                try:
                    removed = await self._slskd.cleanup_terminal_transfers()
                    if removed:
                        logger.info(
                            "transfer_cleanup_tick", extra={"removed": removed}
                        )
                except Exception:
                    logger.exception("transfer_cleanup_tick_failed")
                try:
                    await asyncio.wait_for(
                        self._stopping.wait(), timeout=interval
                    )
                except asyncio.TimeoutError:
                    pass
        finally:
            logger.info("transfer_cleanup_stopped")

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

        # --- guard: refuse to process if slskd is disconnected --------------
        #
        # Mirrors the search-worker guard. Without this, a slskd↔Soulseek
        # disconnect window turns every in-flight track into a ghost
        # `downloading` row that BaseWorker retries 3× on the standard
        # [1h, 6h, 24h] backoff. Raising defers the event so the next retry
        # can find slskd healthy again. NO DB writes happen first → status
        # stays SCORED, file system is untouched.
        if not await self._slskd.is_server_logged_in():
            await self._phase(event.track_id, "worker.slskd_offline")
            raise SlskdNotConnected(
                "slskd is not logged in to Soulseek; deferring download"
            )

        sessionmaker = self._sessionmaker or _resolve_default_sessionmaker()

        # --- pre-flight: track + primary candidate must exist; check replay -
        # We also pre-load the fallback candidates here in one session so the
        # transfer loop below can run without holding any DB connection.
        chosen_candidate_id = event.candidate_id
        async with sessionmaker() as session:
            track = await session.get(Track, event.track_id)
            if track is None:
                raise LookupError(
                    f"track {event.track_id} not found in DB for download"
                )
            primary = await session.get(Candidate, event.candidate_id)
            if primary is None:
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
                candidates_to_try: list[tuple[uuid.UUID, str, str, int]] = []
            else:
                # First-run / retry path. Build the fallback list: scoring's
                # winner first, then up to MAX_CANDIDATES_PER_EVENT - 1 more
                # by score DESC. Snapshot the fields the transfer needs
                # BEFORE the commit/rollback below: rollback expires every
                # ORM object regardless of expire_on_commit, and a lazy
                # reload from the async session raises MissingGreenlet.
                fallbacks = (
                    await session.execute(
                        select(Candidate)
                        .where(
                            Candidate.track_id == event.track_id,
                            Candidate.id != event.candidate_id,
                        )
                        .order_by(Candidate.score.desc(), Candidate.id)
                        .limit(MAX_CANDIDATES_PER_EVENT - 1)
                    )
                ).scalars().all()
                candidates_to_try = [
                    (primary.id, primary.uploader, primary.filename, primary.size or 0)
                ]
                for fb in fallbacks:
                    candidates_to_try.append(
                        (fb.id, fb.uploader, fb.filename, fb.size or 0)
                    )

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

        # --- slskd transfer with candidate-fallback (no DB session held) ----
        if existing is None:
            chosen_candidate_id, local_path = await self._try_candidates(
                event.track_id, candidates_to_try
            )
            logger.info(
                "download_transfer_returned",
                extra={
                    "track_id": str(event.track_id),
                    "candidate_id": str(chosen_candidate_id),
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
            #
            # `chosen_candidate_id` may differ from `event.candidate_id` if
            # the scoring winner's peer was unreachable and a fallback won
            # the race. The Download row records what we ACTUALLY downloaded.
            logger.info(
                "download_persisting",
                extra={
                    "track_id": str(event.track_id),
                    "candidate_id": str(chosen_candidate_id),
                    "phase": "worker.persisting",
                },
            )
            await self._phase(event.track_id, "worker.persisting")
            async with sessionmaker() as session:
                session.add(
                    Download(
                        track_id=event.track_id,
                        candidate_id=chosen_candidate_id,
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
            candidate_id=chosen_candidate_id,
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

    async def _try_candidates(
        self,
        track_id: uuid.UUID,
        candidates: list[tuple[uuid.UUID, str, str, int]],
    ) -> tuple[uuid.UUID, Path]:
        """Attempt slskd transfer for each candidate in order; return
        `(chosen_candidate_id, local_path)` on the first success.

        On `SlskdTransferError` for one candidate, log and try the next.
        If every candidate fails, re-raise the last `SlskdTransferError`
        so BaseWorker schedules the standard retry (1h/6h/24h) for a
        fresh search-result pool.

        The semaphore is acquired once per attempt — a slow first candidate
        doesn't hold the slot while we try the rest. That matches the
        existing per-transfer cost model: gear caps gate concurrent slskd
        connections, not concurrent tracks.
        """
        last_error: Optional[Exception] = None
        for idx, (cid, uploader, filename, size) in enumerate(candidates):
            cap = await self._current_concurrency_cap()
            in_flight = self._transfer_semaphore.in_flight
            if in_flight >= cap:
                logger.info(
                    "download_awaiting_slot",
                    extra={
                        "track_id": str(track_id),
                        "candidate_id": str(cid),
                        "attempt": idx + 1,
                        "of": len(candidates),
                        "in_flight": in_flight,
                        "cap": cap,
                        "phase": "worker.awaiting_slot",
                    },
                )
                await self._phase(track_id, "worker.awaiting_slot")

            async with self._transfer_semaphore.slot(cap):
                await self._phase(track_id, "worker.transfer_start")
                logger.info(
                    "download_starting",
                    extra={
                        "track_id": str(track_id),
                        "candidate_id": str(cid),
                        "attempt": idx + 1,
                        "of": len(candidates),
                        "uploader": uploader,
                        "file_name": filename,
                        "size": size,
                        "in_flight": self._transfer_semaphore.in_flight,
                        "cap": cap,
                        "phase": "worker.transfer_start",
                    },
                )
                try:
                    local_path = await self._slskd.download(
                        uploader=uploader,
                        filename=filename,
                        size=size,
                        timeout_s=self._transfer_timeout_s,
                    )
                except SlskdTransferError as exc:
                    last_error = exc
                    logger.warning(
                        "download_candidate_failed",
                        extra={
                            "track_id": str(track_id),
                            "candidate_id": str(cid),
                            "attempt": idx + 1,
                            "of": len(candidates),
                            "uploader": uploader,
                            "error": str(exc),
                            "phase": "worker.candidate_failed",
                        },
                    )
                    continue
                return cid, local_path
        # Exhausted all candidates. Re-raise the last error so BaseWorker
        # retries the whole event later (after backoff).
        assert last_error is not None
        raise last_error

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

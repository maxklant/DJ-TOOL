"""validation-worker — Stage 1 (hot lane) + Stage 2 (cold lane).

The two stages share this module: `Stage1Worker` reads `download.completed`
and runs cheap checks; `Stage2Worker` reads `validation.completed`,
filters to `stage=1 AND suspicious=true`, and runs the deep analysis.

Per WORKER_CONTRACTS.md and EVENT_SCHEMAS.md, both stages emit on the same
stream (`queue:validation.completed`) with different `stage` field values.
Stage 2 ack-and-skips its own emissions (`stage=2`) and any non-suspicious
Stage 1 emissions; the load is acceptable for the 500 tracks/day V1 target
and avoids adding a new `validation.requested` event type to the frozen
EVENT_SCHEMAS.md.

Track status transitions owned by this module:

  - Stage 1 valid + not suspicious  → PENDING_ENRICHMENT  (hot-lane terminal)
  - Stage 1 valid + suspicious      → VALIDATING          (cold-lane will pick up)
  - Stage 1 invalid                 → REJECTED            (hard reject; hot lane)
  - Stage 2 valid                   → PENDING_ENRICHMENT  (cold-lane completion)
  - Stage 2 invalid                 → FAILED_REVIEW       (surfaces in dashboard)

Idempotency: both stages check for an existing `validations` row at the
target stage before re-running. Replays read the existing row, skip the
expensive audio analysis, and re-emit the same deterministic event_id.
Status transitions never regress.
"""
from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime
from pathlib import Path
from typing import Callable, ClassVar, Optional

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import stage2_cap_for_gear
from db.enums import TrackStatus
from db.models import Download, Track, Validation
from shared.queue.events import (
    BaseEvent,
    DownloadCompleted,
    ValidationCompleted,
)
from shared.validation import (
    AudioReader,
    Fingerprinter,
    Stage1Result,
    Stage2Result,
    run_stage1,
    run_stage2,
)
from shared.config import runtime as runtime_config
from shared.worker.base import BaseWorker
from shared.worker.phase import set_track_phase
from shared.worker.status import advance_track_status

logger = logging.getLogger("validation-worker")


# Wire-stable namespace for `uuid5(NS, "validation.completed.s{1,2}:<input>")`.
# Per the chain prompt's design note: single namespace, suffix-disambiguated
# event_id derivation so Stage 1 and Stage 2 emissions derived from the same
# input chain are distinct on the wire.
VALIDATION_NAMESPACE = uuid.UUID("f3a7c8b2-1d4e-4a9f-83c5-6b2e9d8a7f1c")


def derive_event_id(stage: int, input_event_id: uuid.UUID) -> uuid.UUID:
    """Deterministically derive `validation.completed.event_id` from the
    input event_id and the stage. Stage 1 derives from a `download.completed`
    event_id; Stage 2 derives from the upstream Stage-1 `validation.completed`
    event_id (so a Stage-1 replay re-emits the same Stage-2 trigger key)."""
    return uuid.uuid5(
        VALIDATION_NAMESPACE,
        f"validation.completed.s{stage}:{input_event_id}",
    )


# ============================================================================ #
# Stage 1                                                                       #
# ============================================================================ #

class Stage1Worker(BaseWorker[DownloadCompleted]):
    """Hot-lane Stage 1 validation. One process per worker container."""

    WORKER_NAME: ClassVar[str] = "validation-worker-stage1"
    INPUT_EVENT: ClassVar[type[BaseEvent]] = DownloadCompleted
    LANE: ClassVar[str] = "hot"

    def __init__(
        self,
        redis: Redis,
        *,
        audio_reader: AudioReader,
        sessionmaker: Optional[async_sessionmaker[AsyncSession]] = None,
        now: Callable[[], datetime] | None = None,
        **kwargs,
    ) -> None:
        super().__init__(redis, now=now, **kwargs)
        self._audio_reader = audio_reader
        self._sessionmaker = sessionmaker

    async def _phase(self, track_id: uuid.UUID, phase: str) -> None:
        await set_track_phase(self.redis, track_id, phase, worker=self.WORKER_NAME)

    async def handle(self, event: DownloadCompleted) -> None:
        await self._phase(event.track_id, "validation.stage1.received")
        sessionmaker = self._sessionmaker or _resolve_default_sessionmaker()

        async with sessionmaker() as session:
            track = await session.get(Track, event.track_id)
            if track is None:
                raise LookupError(
                    f"track {event.track_id} not found in DB for Stage 1 validation"
                )

            # Snapshot the existing row's fields into a Stage1Result while
            # the session is still open — the ORM instance is detached after
            # the `async with` exits, so lazy-loading any attribute later
            # raises DetachedInstanceError.
            existing_row = await _load_existing_validation(session, track.id, stage=1)
            existing_result = (
                _stage1_result_from_row(existing_row)
                if existing_row is not None
                else None
            )
            expected_duration_ms = track.duration_ms
            file_path = Path(event.path)

            # Atomic DOWNLOADED → VALIDATING. Race-safe under parallel ticks.
            await advance_track_status(
                session,
                event.track_id,
                allowed_from={TrackStatus.DOWNLOADED},
                to=TrackStatus.VALIDATING,
            )
            await session.commit()

        # --- audio analysis (no DB session held) -----------------------------
        if existing_result is None:
            await self._phase(event.track_id, "validation.stage1.analyzing")
            # Pull the live MP3 bitrate floor from runtime config so an
            # operator edit via the Settings UI applies to the very next
            # validation without restarting the worker.
            try:
                min_bitrate = int(
                    await runtime_config.get(self.redis, "MIN_MP3_BITRATE_KBPS")
                )
            except Exception:
                min_bitrate = None
            stage1_kwargs = dict(
                file_path=file_path,
                expected_duration_ms=expected_duration_ms,
                audio_reader=self._audio_reader,
            )
            if min_bitrate is not None:
                stage1_kwargs["min_mp3_bitrate_kbps"] = min_bitrate
            result = await asyncio.to_thread(run_stage1, **stage1_kwargs)
        else:
            result = existing_result

        # --- persist verdict + advance status --------------------------------
        async with sessionmaker() as session:
            if existing_result is None:
                session.add(
                    Validation(
                        track_id=event.track_id,
                        stage=1,
                        bitrate=result.bitrate,
                        spectral_cutoff_hz=result.spectral_cutoff_hz,
                        fake_flac=result.fake_flac,
                        clipped=False,  # Stage 2 owns this; default False at S1
                        validation_score=result.validation_score,
                        suspicious=result.suspicious,
                        reason=result.reason,
                    )
                )
            await _apply_stage1_status_transition(session, event.track_id, result)
            await session.commit()

        await self._emit_stage1(event=event, result=result)

    async def _emit_stage1(
        self, *, event: DownloadCompleted, result: Stage1Result
    ) -> None:
        out = ValidationCompleted(
            event_id=derive_event_id(1, event.event_id),
            emitted_at=self._now(),
            emitter=self.WORKER_NAME,
            lane="hot",
            track_id=event.track_id,
            stage=1,
            valid=result.valid,
            fake_flac=result.fake_flac,
            spectral_cutoff_hz=result.spectral_cutoff_hz,
            bitrate=result.bitrate or 0,
            suspicious=result.suspicious,
            reason=result.reason,
        )
        await self.publisher.publish(out)
        await self._phase(event.track_id, "validation.stage1.completed")
        logger.info(
            "stage1_completed",
            extra={
                "track_id": str(event.track_id),
                "input_event_id": str(event.event_id),
                "output_event_id": str(out.event_id),
                "valid": result.valid,
                "suspicious": result.suspicious,
                "cutoff_hz": result.spectral_cutoff_hz,
                "validation_score": result.validation_score,
            },
        )


# ============================================================================ #
# Stage 2                                                                       #
# ============================================================================ #

class Stage2Worker(BaseWorker[ValidationCompleted]):
    """Cold-lane Stage 2 validation. Consumes the same stream Stage 1 emits
    to, filters on `stage=1 AND suspicious=True`. Caps internal CPU-bound
    parallelism via a per-gear semaphore (Stage 1 has no such inner cap)."""

    WORKER_NAME: ClassVar[str] = "validation-worker-stage2"
    INPUT_EVENT: ClassVar[type[BaseEvent]] = ValidationCompleted
    LANE: ClassVar[str] = "cold"

    def __init__(
        self,
        redis: Redis,
        *,
        audio_reader: AudioReader,
        fingerprinter: Optional[Fingerprinter] = None,
        sessionmaker: Optional[async_sessionmaker[AsyncSession]] = None,
        now: Callable[[], datetime] | None = None,
        **kwargs,
    ) -> None:
        super().__init__(redis, now=now, **kwargs)
        self._audio_reader = audio_reader
        self._fingerprinter = fingerprinter
        self._sessionmaker = sessionmaker
        self._analysis_semaphore = _ReplaceableSemaphore()

    async def _phase(self, track_id: uuid.UUID, phase: str) -> None:
        await set_track_phase(self.redis, track_id, phase, worker=self.WORKER_NAME)

    async def handle(self, event: ValidationCompleted) -> None:
        # --- filter ----------------------------------------------------------
        if event.stage != 1 or not event.suspicious:
            # Self-loop avoidance: Stage 2 sees its own stage=2 emissions and
            # every non-suspicious Stage 1 emission. Ack-and-skip; BaseWorker
            # handles the ack on successful return.
            return

        await self._phase(event.track_id, "validation.stage2.received")
        sessionmaker = self._sessionmaker or _resolve_default_sessionmaker()

        async with sessionmaker() as session:
            track = await session.get(Track, event.track_id)
            if track is None:
                raise LookupError(
                    f"track {event.track_id} not found in DB for Stage 2 validation"
                )

            existing_row = await _load_existing_validation(session, track.id, stage=2)
            existing_result = (
                _stage2_result_from_row(existing_row)
                if existing_row is not None
                else None
            )
            download = (
                await session.execute(
                    select(Download).where(Download.track_id == track.id)
                )
            ).scalar_one_or_none()
            if download is None:
                raise LookupError(
                    f"no download row for track {track.id} — Stage 2 needs a file"
                )
            file_path = Path(download.file_path)

        # --- audio analysis (CPU-bound, gated by per-gear semaphore) --------
        if existing_result is None:
            cap = await self._current_concurrency_cap()
            if self._analysis_semaphore._in_flight >= cap:
                await self._phase(event.track_id, "validation.stage2.awaiting_slot")
            async with self._analysis_semaphore.slot(cap):
                await self._phase(event.track_id, "validation.stage2.analyzing")
                result = await asyncio.to_thread(
                    run_stage2,
                    file_path=file_path,
                    audio_reader=self._audio_reader,
                    fingerprinter=self._fingerprinter,
                )
        else:
            result = existing_result

        # --- persist verdict + advance status --------------------------------
        async with sessionmaker() as session:
            if existing_result is None:
                session.add(
                    Validation(
                        track_id=event.track_id,
                        stage=2,
                        bitrate=result.bitrate,
                        spectral_cutoff_hz=result.spectral_cutoff_hz,
                        fake_flac=result.fake_flac,
                        clipped=result.clipped,
                        validation_score=result.validation_score,
                        suspicious=False,  # Stage 2 is the final verdict
                        reason=result.reason,
                    )
                )
            await _apply_stage2_status_transition(session, event.track_id, result)
            await session.commit()

        await self._emit_stage2(event=event, result=result)

    async def _emit_stage2(
        self, *, event: ValidationCompleted, result: Stage2Result
    ) -> None:
        out = ValidationCompleted(
            event_id=derive_event_id(2, event.event_id),
            emitted_at=self._now(),
            emitter=self.WORKER_NAME,
            lane="cold",
            track_id=event.track_id,
            stage=2,
            valid=result.valid,
            fake_flac=result.fake_flac,
            spectral_cutoff_hz=result.spectral_cutoff_hz,
            bitrate=result.bitrate or 0,
            suspicious=False,
            reason=result.reason,
        )
        await self.publisher.publish(out)
        await self._phase(event.track_id, "validation.stage2.completed")
        logger.info(
            "stage2_completed",
            extra={
                "track_id": str(event.track_id),
                "input_event_id": str(event.event_id),
                "output_event_id": str(out.event_id),
                "valid": result.valid,
                "fake_flac": result.fake_flac,
                "clipped": result.clipped,
                "validation_score": result.validation_score,
            },
        )

    async def _current_concurrency_cap(self) -> int:
        gear = await self.gear.get_gear()
        return stage2_cap_for_gear(gear)


# ============================================================================ #
# Replay helpers                                                                #
# ============================================================================ #

async def _load_existing_validation(
    session: AsyncSession, track_id: uuid.UUID, *, stage: int
) -> Optional[Validation]:
    """Return the most recent `validations` row for this track + stage, or
    None. Used for the replay short-circuit at both stages."""
    return (
        await session.execute(
            select(Validation)
            .where(Validation.track_id == track_id, Validation.stage == stage)
            .order_by(Validation.validated_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


def _stage1_result_from_row(row: Validation) -> Stage1Result:
    return Stage1Result(
        valid=row.validation_score > 0 and not row.fake_flac,
        suspicious=bool(row.suspicious),
        fake_flac=bool(row.fake_flac),
        spectral_cutoff_hz=int(row.spectral_cutoff_hz or 0),
        bitrate=row.bitrate,
        validation_score=int(row.validation_score),
        reason=row.reason,
    )


def _stage2_result_from_row(row: Validation) -> Stage2Result:
    return Stage2Result(
        valid=row.validation_score > 0 and not row.fake_flac,
        fake_flac=bool(row.fake_flac),
        clipped=bool(row.clipped),
        spectral_cutoff_hz=int(row.spectral_cutoff_hz or 0),
        bitrate=row.bitrate,
        validation_score=int(row.validation_score),
        reason=row.reason,
        chromaprint_hash=None,  # not persisted on the validations row; Chain 9 owns
    )


# ============================================================================ #
# Status transition helpers                                                     #
# ============================================================================ #

# Stage 1 outcome → next status. The atomic UPDATE (`advance_track_status`)
# enforces the "only from VALIDATING" precondition at the DB layer, so
# replays and parallel ticks are safe.
async def _apply_stage1_status_transition(
    session: AsyncSession, track_id: uuid.UUID, result: Stage1Result
) -> None:
    if not result.valid:
        await advance_track_status(
            session,
            track_id,
            allowed_from={TrackStatus.VALIDATING},
            to=TrackStatus.REJECTED,
        )
        return
    if result.suspicious:
        # Stay in VALIDATING; Stage 2 picks up next.
        return
    await advance_track_status(
        session,
        track_id,
        allowed_from={TrackStatus.VALIDATING},
        to=TrackStatus.PENDING_ENRICHMENT,
    )


async def _apply_stage2_status_transition(
    session: AsyncSession, track_id: uuid.UUID, result: Stage2Result
) -> None:
    if result.valid:
        await advance_track_status(
            session,
            track_id,
            allowed_from={TrackStatus.VALIDATING},
            to=TrackStatus.PENDING_ENRICHMENT,
        )
    else:
        await advance_track_status(
            session,
            track_id,
            allowed_from={TrackStatus.VALIDATING},
            to=TrackStatus.FAILED_REVIEW,
        )


# ============================================================================ #
# Replaceable semaphore (same shape as download-worker's)                       #
# ============================================================================ #

class _ReplaceableSemaphore:
    """Async semaphore whose cap is re-resolved on each acquire."""

    def __init__(self) -> None:
        self._in_flight = 0
        self._slot_freed = asyncio.Event()
        self._slot_freed.set()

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


def _resolve_default_sessionmaker() -> async_sessionmaker[AsyncSession]:
    """Lazy import — see scoring/search/download worker comments."""
    from db.session import get_sessionmaker

    return get_sessionmaker()


__all__ = [
    "Stage1Worker",
    "Stage2Worker",
    "VALIDATION_NAMESPACE",
    "derive_event_id",
]

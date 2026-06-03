"""fingerprint-worker — cold-lane Chromaprint generation + duplicate detection.

Consumes `validation.completed` and filters to the cold-lane-valid set
(stage=1 valid+not-suspicious OR stage=2 valid). Computes the Chromaprint
hash via the injected `Fingerprinter` (fpcalc in production), compares
against existing fingerprints with similar duration, applies the
`shared.dedup` keep-priority rules, archives losers, and emits
`fingerprint.completed`.

Status transition: `{PENDING_ENRICHMENT, ENRICHING} → FINGERPRINTED` —
fires regardless of duplicate outcome. Losers stay at FINGERPRINTED but
never reach EXPORTED because the export-worker filters on
`duplicate_of_track_id IS NULL`.

Replay short-circuit: existing `fingerprints` row for this track_id → re-emit
the stored verdict with the same deterministic event_id.

Per-event flow:

  1. Filter cold-lane-valid (else ack-and-skip).
  2. Lookup Track + Download + Candidate (LookupError if missing → retry).
  3. Check for existing Fingerprint row by track_id. If present → replay.
  4. Otherwise: compute Chromaprint hash, build CandidateMeta, query
     existing fingerprints within ±2s duration window, decide_duplicate
     against each (stops at first true duplicate).
  5. Insert Fingerprint row. If duplicate, also mutate the loser row
     (mark the loser side's `duplicate_of_track_id` and archive its
     download file via `shared.library.archive`).
  6. Advance track status.
  7. Emit `fingerprint.completed` with kept=true/false.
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

from app.config import fingerprint_cap_for_gear
from db.enums import TrackStatus
from db.models import Candidate, Download, Fingerprint, Track, UploaderReputation
from shared.dedup import (
    CandidateMeta,
    DuplicateDecision,
    FingerprintMatcher,
    decide_duplicate,
)
from shared.dedup.constants import DUPLICATE_DURATION_TOLERANCE_S
from shared.library.archive import move_to_archive, schedule_archive
from shared.normalization import detect_mix_type
from shared.queue.events import (
    BaseEvent,
    FingerprintCompleted,
    ValidationCompleted,
)
from shared.validation.models import Fingerprinter
from shared.worker.base import BaseWorker
from shared.worker.phase import set_track_phase
from shared.worker.status import advance_track_status

logger = logging.getLogger("fingerprint-worker")


# Wire-stable namespace for `uuid5(NS, "fingerprint.completed:<input>")`.
# Fresh UUID, frozen for the life of the project.
FINGERPRINT_NAMESPACE = uuid.UUID("b8d3e2a9-5c4f-4b7d-9e1a-3c8b6f2d4a7e")


def derive_event_id(input_event_id: uuid.UUID) -> uuid.UUID:
    """Deterministically derive `fingerprint.completed.event_id` from the
    upstream `validation.completed.event_id`."""
    return uuid.uuid5(
        FINGERPRINT_NAMESPACE, f"fingerprint.completed:{input_event_id}"
    )


def _passes_filter(event: ValidationCompleted) -> bool:
    """Cold-lane consumption filter — same shape as metadata-worker."""
    if not event.valid:
        return False
    if event.stage == 1 and not event.suspicious:
        return True
    if event.stage == 2:
        return True
    return False


class _ReplaceableSemaphore:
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


class FingerprintWorker(BaseWorker[ValidationCompleted]):
    WORKER_NAME: ClassVar[str] = "fingerprint-worker"
    INPUT_EVENT: ClassVar[type[BaseEvent]] = ValidationCompleted
    LANE: ClassVar[str] = "cold"

    def __init__(
        self,
        redis: Redis,
        *,
        fingerprinter: Fingerprinter,
        matcher: FingerprintMatcher,
        archive_dir: Optional[Path] = None,
        sessionmaker: Optional[async_sessionmaker[AsyncSession]] = None,
        now: Callable[[], datetime] | None = None,
        **kwargs,
    ) -> None:
        super().__init__(redis, now=now, **kwargs)
        self._fingerprinter = fingerprinter
        self._matcher = matcher
        self._archive_dir = archive_dir
        self._sessionmaker = sessionmaker
        self._analysis_semaphore = _ReplaceableSemaphore()

    async def _phase(self, track_id: uuid.UUID, phase: str) -> None:
        await set_track_phase(self.redis, track_id, phase, worker=self.WORKER_NAME)

    async def handle(self, event: ValidationCompleted) -> None:
        if not _passes_filter(event):
            return

        await self._phase(event.track_id, "fingerprint.received")
        sessionmaker = self._sessionmaker or _resolve_default_sessionmaker()

        # --- pre-flight: lookup our track + download + candidate ---------
        async with sessionmaker() as session:
            track = await session.get(Track, event.track_id)
            if track is None:
                raise LookupError(
                    f"track {event.track_id} not found for fingerprinting"
                )
            download = (
                await session.execute(
                    select(Download).where(
                        Download.track_id == track.id,
                        Download.archived_at.is_(None),
                    )
                )
            ).scalar_one_or_none()
            if download is None:
                raise LookupError(
                    f"no non-archived download for track {track.id}"
                )
            candidate = await session.get(Candidate, download.candidate_id)
            if candidate is None:
                raise LookupError(
                    f"candidate {download.candidate_id} missing"
                )

            existing_fp = await _load_fingerprint(session, track.id)
            if existing_fp is not None:
                # Replay path — snapshot the stored verdict inside the session.
                replay_state = _ReplayState(
                    chromaprint_hash=existing_fp.chromaprint_hash,
                    duplicate_of_track_id=existing_fp.duplicate_of_track_id,
                )
            else:
                replay_state = None

            # Snapshot the ORM fields we'll need outside the session.
            our_meta_seed = _MetaSeed(
                track_id=str(track.id),
                duration_ms=track.duration_ms,
                artist=track.artist,
                title=track.title,
                codec=(candidate.codec or "").lower(),
                bitrate_kbps=candidate.bitrate,
                filename=candidate.filename,
                uploader=candidate.uploader,
                file_path=Path(download.file_path),
            )

        # --- replay short-circuit ---------------------------------------------
        if replay_state is not None:
            await self._phase(event.track_id, "fingerprint.replay")
            await self._emit_fingerprint(
                event=event,
                track_id=event.track_id,
                chromaprint_hash=replay_state.chromaprint_hash,
                duplicate_of_track_id=replay_state.duplicate_of_track_id,
                replay=True,
            )
            return

        # --- compute fingerprint (CPU-gated) ---------------------------------
        cap = await self._current_concurrency_cap()
        async with self._analysis_semaphore.slot(cap):
            await self._phase(event.track_id, "fingerprint.computing")
            chromaprint_hash = await asyncio.to_thread(
                self._fingerprinter.fingerprint, our_meta_seed.file_path
            )

        # --- load my uploader trust + candidates in the dup window ----------
        async with sessionmaker() as session:
            our_trust = await _load_uploader_trust(
                session, our_meta_seed.uploader
            )
            candidate_rows = await _load_dup_candidates(
                session,
                duration_ms=our_meta_seed.duration_ms,
                exclude_track_id=event.track_id,
            )

        our_meta = _build_meta(
            our_meta_seed,
            chromaprint_hash=chromaprint_hash,
            uploader_trust=our_trust,
        )

        # --- evaluate against each plausible duplicate -----------------------
        await self._phase(event.track_id, "fingerprint.deduping")
        dup_decision: Optional[DuplicateDecision] = None
        dup_existing_track_id: Optional[uuid.UUID] = None
        dup_existing_file_path: Optional[Path] = None
        for row in candidate_rows:
            existing_meta, existing_track_id, existing_file_path = _row_to_meta(row)
            decision = decide_duplicate(
                our_meta, existing=existing_meta, matcher=self._matcher
            )
            if decision.is_duplicate:
                dup_decision = decision
                dup_existing_track_id = existing_track_id
                dup_existing_file_path = existing_file_path
                break

        # --- persist + archive ------------------------------------------------
        await self._phase(event.track_id, "fingerprint.persisting")
        async with sessionmaker() as session:
            duplicate_of: Optional[uuid.UUID] = None
            archived_path: Optional[Path] = None
            kept = True
            if dup_decision is not None:
                if dup_decision.keeper is our_meta:
                    # We're the keeper; the EXISTING row becomes the loser.
                    duplicate_of = None
                    await _mark_existing_as_duplicate(
                        session,
                        loser_track_id=dup_existing_track_id,
                        winner_track_id=event.track_id,
                    )
                    # Archive the EXISTING (now-loser) file.
                    if (
                        self._archive_dir is not None
                        and dup_existing_file_path is not None
                    ):
                        archived_path = await asyncio.to_thread(
                            move_to_archive,
                            src_path=dup_existing_file_path,
                            archive_dir=self._archive_dir,
                        )
                    kept = True
                else:
                    # The existing row keeps; we're the loser.
                    duplicate_of = dup_existing_track_id
                    if (
                        self._archive_dir is not None
                        and our_meta_seed.file_path.exists()
                    ):
                        # Archive our own file.
                        archived_path = await asyncio.to_thread(
                            move_to_archive,
                            src_path=our_meta_seed.file_path,
                            archive_dir=self._archive_dir,
                        )
                    # Archive our own download row too.
                    own_download = (
                        await session.execute(
                            select(Download).where(
                                Download.track_id == event.track_id
                            )
                        )
                    ).scalar_one_or_none()
                    if own_download is not None:
                        schedule_archive(own_download)
                    kept = False

            session.add(
                Fingerprint(
                    track_id=event.track_id,
                    chromaprint_hash=chromaprint_hash,
                    duration_ms=our_meta_seed.duration_ms,
                    duplicate_of_track_id=duplicate_of,
                )
            )

            # Atomic transition from PENDING_ENRICHMENT or ENRICHING to
            # FINGERPRINTED. Skips silently if another worker raced.
            await advance_track_status(
                session,
                event.track_id,
                allowed_from={
                    TrackStatus.PENDING_ENRICHMENT,
                    TrackStatus.ENRICHING,
                },
                to=TrackStatus.FINGERPRINTED,
            )

            await session.commit()

        await self._emit_fingerprint(
            event=event,
            track_id=event.track_id,
            chromaprint_hash=chromaprint_hash,
            duplicate_of_track_id=duplicate_of,
            replay=False,
            archived_path=archived_path,
        )
        await self._phase(event.track_id, "fingerprint.completed")

    # --------------------------------------------------------------- helpers

    async def _emit_fingerprint(
        self,
        *,
        event: ValidationCompleted,
        track_id: uuid.UUID,
        chromaprint_hash: str,
        duplicate_of_track_id: Optional[uuid.UUID],
        replay: bool,
        archived_path: Optional[Path] = None,
    ) -> None:
        out = FingerprintCompleted(
            event_id=derive_event_id(event.event_id),
            emitted_at=self._now(),
            emitter=self.WORKER_NAME,
            lane="cold",
            track_id=track_id,
            chromaprint_hash=chromaprint_hash,
            duplicate_of_track_id=duplicate_of_track_id,
            kept=duplicate_of_track_id is None,
        )
        await self.publisher.publish(out)
        logger.info(
            "fingerprint_completed",
            extra={
                "track_id": str(track_id),
                "input_event_id": str(event.event_id),
                "output_event_id": str(out.event_id),
                "duplicate_of_track_id": (
                    str(duplicate_of_track_id) if duplicate_of_track_id else None
                ),
                "kept": out.kept,
                "replay": replay,
                "archived_path": str(archived_path) if archived_path else None,
            },
        )

    async def _current_concurrency_cap(self) -> int:
        gear = await self.gear.get_gear()
        return fingerprint_cap_for_gear(gear)


# ============================================================================ #
# Replay / row snapshots                                                        #
# ============================================================================ #

class _ReplayState:
    __slots__ = ("chromaprint_hash", "duplicate_of_track_id")

    def __init__(
        self,
        *,
        chromaprint_hash: str,
        duplicate_of_track_id: Optional[uuid.UUID],
    ) -> None:
        self.chromaprint_hash = chromaprint_hash
        self.duplicate_of_track_id = duplicate_of_track_id


class _MetaSeed:
    """Frozen-shape snapshot of the new track's fields. Lives outside the
    session so we can run the (slow) fingerprint compute without holding the
    DB connection."""

    __slots__ = (
        "track_id", "duration_ms", "artist", "title",
        "codec", "bitrate_kbps", "filename", "uploader",
        "file_path",
    )

    def __init__(
        self,
        *,
        track_id: str,
        duration_ms: int,
        artist: str,
        title: str,
        codec: str,
        bitrate_kbps: Optional[int],
        filename: str,
        uploader: str,
        file_path: Path,
    ) -> None:
        self.track_id = track_id
        self.duration_ms = duration_ms
        self.artist = artist
        self.title = title
        self.codec = codec
        self.bitrate_kbps = bitrate_kbps
        self.filename = filename
        self.uploader = uploader
        self.file_path = file_path


# ============================================================================ #
# DB helpers                                                                    #
# ============================================================================ #

async def _load_fingerprint(
    session: AsyncSession, track_id: uuid.UUID
) -> Optional[Fingerprint]:
    return (
        await session.execute(
            select(Fingerprint).where(Fingerprint.track_id == track_id)
        )
    ).scalar_one_or_none()


async def _load_uploader_trust(session: AsyncSession, uploader: str) -> float:
    row = (
        await session.execute(
            select(UploaderReputation.trust_score).where(
                UploaderReputation.uploader_name == uploader
            )
        )
    ).scalar_one_or_none()
    return float(row) if row is not None else 0.0


async def _load_dup_candidates(
    session: AsyncSession,
    *,
    duration_ms: int,
    exclude_track_id: uuid.UUID,
    tolerance_s: float = DUPLICATE_DURATION_TOLERANCE_S,
) -> list[tuple]:
    """Return rows of (Fingerprint, Track, Download, Candidate, trust) for
    non-archived non-loser fingerprints within the duration window."""
    delta_ms = int(tolerance_s * 1000)
    stmt = (
        select(
            Fingerprint,
            Track,
            Download,
            Candidate,
            UploaderReputation.trust_score,
        )
        .join(Track, Track.id == Fingerprint.track_id)
        .join(Download, Download.track_id == Fingerprint.track_id)
        .join(Candidate, Candidate.id == Download.candidate_id)
        .outerjoin(
            UploaderReputation,
            UploaderReputation.uploader_name == Candidate.uploader,
        )
        .where(
            Fingerprint.duplicate_of_track_id.is_(None),
            Fingerprint.track_id != exclude_track_id,
            Fingerprint.duration_ms.between(
                duration_ms - delta_ms, duration_ms + delta_ms
            ),
            Download.archived_at.is_(None),
        )
    )
    return (await session.execute(stmt)).all()


async def _mark_existing_as_duplicate(
    session: AsyncSession,
    *,
    loser_track_id: uuid.UUID,
    winner_track_id: uuid.UUID,
) -> None:
    """Mutate the loser's existing Fingerprint row to point at the winner.

    Also stamp archived_at on the loser's download row so the alternates-
    cleanup policy reaps it after 30 days.
    """
    loser_fp = (
        await session.execute(
            select(Fingerprint).where(Fingerprint.track_id == loser_track_id)
        )
    ).scalar_one_or_none()
    if loser_fp is not None:
        loser_fp.duplicate_of_track_id = winner_track_id

    loser_download = (
        await session.execute(
            select(Download).where(
                Download.track_id == loser_track_id,
                Download.archived_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if loser_download is not None:
        schedule_archive(loser_download)


# ============================================================================ #
# Meta builders                                                                 #
# ============================================================================ #

def _build_meta(
    seed: _MetaSeed,
    *,
    chromaprint_hash: str,
    uploader_trust: float,
) -> CandidateMeta:
    return CandidateMeta(
        track_id=seed.track_id,
        chromaprint_hash=chromaprint_hash,
        duration_ms=seed.duration_ms,
        artist=seed.artist,
        title=seed.title,
        mix_type=detect_mix_type(seed.title).value,
        codec=seed.codec,
        bitrate_kbps=seed.bitrate_kbps,
        filename=seed.filename,
        uploader=seed.uploader,
        uploader_trust=uploader_trust,
    )


def _row_to_meta(row) -> tuple[CandidateMeta, uuid.UUID, Path]:
    """Unpack a `_load_dup_candidates` row into (meta, track_id, file_path)."""
    fp_row: Fingerprint = row[0]
    track_row: Track = row[1]
    download_row: Download = row[2]
    candidate_row: Candidate = row[3]
    trust = float(row[4]) if row[4] is not None else 0.0

    meta = CandidateMeta(
        track_id=str(track_row.id),
        chromaprint_hash=fp_row.chromaprint_hash,
        duration_ms=fp_row.duration_ms,
        artist=track_row.artist,
        title=track_row.title,
        mix_type=detect_mix_type(track_row.title).value,
        codec=(candidate_row.codec or "").lower(),
        bitrate_kbps=candidate_row.bitrate,
        filename=candidate_row.filename,
        uploader=candidate_row.uploader,
        uploader_trust=trust,
    )
    return meta, track_row.id, Path(download_row.file_path)


def _resolve_default_sessionmaker() -> async_sessionmaker[AsyncSession]:
    from db.session import get_sessionmaker

    return get_sessionmaker()


__all__ = [
    "FINGERPRINT_NAMESPACE",
    "FingerprintWorker",
    "derive_event_id",
]

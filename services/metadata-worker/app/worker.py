"""metadata-worker — cold-lane BPM/key/waveform enrichment.

Consumes `validation.completed` and filters to the cold-lane-valid set
(stage=1 valid+not-suspicious OR stage=2 valid). Runs librosa BPM + key
detection, generates a Wavesurfer.js peaks file, embeds the tags into the
audio file via mutagen, and emits `metadata.enriched`.

Status transition: `PENDING_ENRICHMENT → ENRICHING` (only from
PENDING_ENRICHMENT; if another cold-lane worker has already advanced the
status, this is a no-op). metadata-worker does NOT advance to FINGERPRINTED —
that's fingerprint-worker's transition.

Replay short-circuit: read the file's existing tags via mutagen. If BPM and
key are already embedded AND a peaks file exists, skip the librosa work and
re-emit with the persisted values. Same deterministic event_id every time.

Per-event flow:

  1. Filter cold-lane-valid (else ack-and-skip).
  2. Lookup Track + Download in one short session (fail fast on missing).
  3. Check existing tags via mutagen — if present, replay path.
  4. Otherwise: BPM via injected BpmDetector, key via KeyDetector, waveform
     via shared.audio_io reader + waveform.write_peaks_file.
  5. Embed tags into the audio file.
  6. Open a session: advance PENDING_ENRICHMENT → ENRICHING. Commit.
  7. Emit `metadata.enriched` with event_id = uuid5(METADATA_NAMESPACE,
     f"metadata.enriched:{input_event_id}").
"""
from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime
from pathlib import Path
from typing import Callable, ClassVar, Optional

from redis.asyncio import Redis
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.bpm import BpmDetector
from app.config import (
    WAVEFORM_SAMPLES_PER_PIXEL,
    WAVEFORM_SUBDIR,
    metadata_cap_for_gear,
)
from app.key import KeyDetector, to_camelot
from app.tag_writer import embed_metadata, read_existing_tags
from app.waveform import write_peaks_file
from db.enums import TrackStatus
from db.models import Download, Track
from shared.queue.events import (
    BaseEvent,
    MetadataEnriched,
    ValidationCompleted,
)
from shared.validation.models import AudioReader
from shared.worker.base import BaseWorker
from shared.worker.phase import set_track_phase
from shared.worker.status import advance_track_status

logger = logging.getLogger("metadata-worker")


# Wire-stable namespace for `uuid5(NS, "metadata.enriched:<input_event_id>")`.
# Fresh UUID literal, frozen for the lifetime of the project.
METADATA_NAMESPACE = uuid.UUID("a2c7d8e3-4f1b-4d6a-89c5-7e3b9a2d8f4c")


def derive_event_id(input_event_id: uuid.UUID) -> uuid.UUID:
    """Deterministically derive `metadata.enriched.event_id` from the
    upstream `validation.completed.event_id`."""
    return uuid.uuid5(
        METADATA_NAMESPACE, f"metadata.enriched:{input_event_id}"
    )


def _passes_filter(event: ValidationCompleted) -> bool:
    """Cold-lane consumption filter.

    Stage 1 valid + NOT suspicious → cold lane work proceeds (Stage 2 will
    not run; this is the final verdict).
    Stage 2 valid → cold lane proceeds (Stage 2 supersedes Stage 1).
    Everything else (Stage 1 suspicious; Stage 2 invalid; invalid Stage 1) →
    ack-skip.
    """
    if not event.valid:
        return False
    if event.stage == 1 and not event.suspicious:
        return True
    if event.stage == 2:
        return True
    return False


class _ReplaceableSemaphore:
    """Same shape as the validation-worker / download-worker semaphore. Cap
    is re-resolved per acquire so gear changes apply to the next event."""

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


class MetadataWorker(BaseWorker[ValidationCompleted]):
    WORKER_NAME: ClassVar[str] = "metadata-worker"
    INPUT_EVENT: ClassVar[type[BaseEvent]] = ValidationCompleted
    LANE: ClassVar[str] = "cold"

    def __init__(
        self,
        redis: Redis,
        *,
        bpm_detector: BpmDetector,
        key_detector: KeyDetector,
        audio_reader: AudioReader,
        waveform_dir: Optional[Path] = None,
        samples_per_pixel: int = WAVEFORM_SAMPLES_PER_PIXEL,
        sessionmaker: Optional[async_sessionmaker[AsyncSession]] = None,
        now: Callable[[], datetime] | None = None,
        **kwargs,
    ) -> None:
        super().__init__(redis, now=now, **kwargs)
        self._bpm_detector = bpm_detector
        self._key_detector = key_detector
        self._audio_reader = audio_reader
        self._waveform_dir = waveform_dir
        self._samples_per_pixel = samples_per_pixel
        self._sessionmaker = sessionmaker
        self._analysis_semaphore = _ReplaceableSemaphore()

    async def _phase(self, track_id: uuid.UUID, phase: str) -> None:
        await set_track_phase(self.redis, track_id, phase, worker=self.WORKER_NAME)

    async def handle(self, event: ValidationCompleted) -> None:
        # --- filter ---------------------------------------------------------
        if not _passes_filter(event):
            return

        await self._phase(event.track_id, "metadata.received")
        sessionmaker = self._sessionmaker or _resolve_default_sessionmaker()

        # --- lookup -- snapshot inside session, do IO outside ---------------
        async with sessionmaker() as session:
            track = await session.get(Track, event.track_id)
            if track is None:
                raise LookupError(
                    f"track {event.track_id} not found for metadata enrichment"
                )
            download = (
                await session.execute(
                    select(Download).where(Download.track_id == track.id)
                )
            ).scalar_one_or_none()
            if download is None:
                raise LookupError(
                    f"no download row for track {track.id} — metadata needs a file"
                )
            file_path = Path(download.file_path)

        # --- replay check ---------------------------------------------------
        existing = read_existing_tags(file_path)
        waveform_path = self._resolve_waveform_path(
            file_path=file_path, track_id=event.track_id
        )

        if (
            existing.bpm is not None
            and existing.camelot_key is not None
            and waveform_path.exists()
        ):
            await self._phase(event.track_id, "metadata.replay")
            bpm = existing.bpm
            camelot_key = existing.camelot_key
            replay = True
        else:
            # --- DSP work (gear-capped) -------------------------------------
            cap = await self._current_concurrency_cap()
            async with self._analysis_semaphore.slot(cap):
                await self._phase(event.track_id, "metadata.analyzing")
                bpm = await asyncio.to_thread(
                    self._bpm_detector.detect, file_path
                )
                key_pair = await asyncio.to_thread(
                    self._key_detector.detect, file_path
                )
                samples, sample_rate = await asyncio.to_thread(
                    self._audio_reader.load_samples, file_path
                )

            camelot_key = (
                to_camelot(key_pair[0], key_pair[1]) if key_pair else "unknown"
            )
            await asyncio.to_thread(
                write_peaks_file,
                samples,
                sample_rate,
                dest_path=waveform_path,
                samples_per_pixel=self._samples_per_pixel,
            )
            await self._phase(event.track_id, "metadata.embedding")
            await asyncio.to_thread(
                embed_metadata,
                file_path,
                bpm=bpm,
                camelot_key=camelot_key,
            )
            replay = False

        # --- status transition + DB persist of bpm/key ---------------------
        # rev 3 (2026-06-07): also persist bpm + camelot_key onto the tracks
        # row so the UI / Rekordbox-export layer can read them without
        # re-reading ID3 tags from disk. Librosa values overwrite whatever
        # Spotify wrote at ingest (librosa is more accurate, esp. for EDM
        # half-time / double-time mistakes).
        async with sessionmaker() as session:
            await advance_track_status(
                session,
                event.track_id,
                allowed_from={TrackStatus.PENDING_ENRICHMENT},
                to=TrackStatus.ENRICHING,
            )
            db_camelot = (
                camelot_key
                if camelot_key and camelot_key != "unknown"
                else None
            )
            await session.execute(
                update(Track)
                .where(Track.id == event.track_id)
                .values(bpm=bpm, camelot_key=db_camelot)
            )
            await session.commit()

        # --- emit -----------------------------------------------------------
        out = MetadataEnriched(
            event_id=derive_event_id(event.event_id),
            emitted_at=self._now(),
            emitter=self.WORKER_NAME,
            lane="cold",
            track_id=event.track_id,
            bpm=bpm,
            camelot_key=camelot_key,
            waveform_path=str(waveform_path),
            waveform_generated=True,
        )
        await self.publisher.publish(out)
        await self._phase(event.track_id, "metadata.completed")
        logger.info(
            "metadata_enriched",
            extra={
                "track_id": str(event.track_id),
                "input_event_id": str(event.event_id),
                "output_event_id": str(out.event_id),
                "bpm": bpm,
                "camelot_key": camelot_key,
                "replay": replay,
            },
        )

    # ------------------------------------------------------------------ helpers

    def _resolve_waveform_path(self, *, file_path: Path, track_id: uuid.UUID) -> Path:
        """Where to write the peaks JSON for `track_id`.

        Default: `<MUSIC_LIBRARY_PATH>/.waveforms/<track_id>.json` (config-driven
        when MUSIC_LIBRARY_PATH is set), else next to the audio file under
        `<file_path.parent>/.waveforms/<track_id>.json`.
        """
        if self._waveform_dir is not None:
            return self._waveform_dir / f"{track_id}.json"
        return file_path.parent / WAVEFORM_SUBDIR / f"{track_id}.json"

    async def _current_concurrency_cap(self) -> int:
        gear = await self.gear.get_gear()
        return metadata_cap_for_gear(gear)


def _resolve_default_sessionmaker() -> async_sessionmaker[AsyncSession]:
    from db.session import get_sessionmaker

    return get_sessionmaker()


__all__ = [
    "METADATA_NAMESPACE",
    "MetadataWorker",
    "derive_event_id",
]

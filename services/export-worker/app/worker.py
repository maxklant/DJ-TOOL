"""export-worker — terminal cold-lane stage.

Consumes `metadata.enriched`. For each event, polls the `fingerprints` table
to learn the dedup verdict (the metadata + fingerprint workers race in
parallel on `validation.completed`; either may finish first). If the
fingerprint row marks this track as a duplicate, the export-worker acks the
event and skips export. Otherwise it builds the Rekordbox-friendly path,
embeds the final artist/title tags via mutagen, copies the file into
`EXPORT_PATH`, advances `tracks.status` to `EXPORTED`, and emits
`library.exported`.

Replay short-circuit: if the destination path already exists AND the track
status is already EXPORTED, re-emit the deterministic event_id without
re-copying.

Per-event flow:

  1. Lookup Track + Download (LookupError if missing).
  2. Poll for the Fingerprint row (up to FINGERPRINT_POLL_TIMEOUT_S).
  3. If `duplicate_of_track_id IS NOT NULL` → ack-skip (loser).
  4. Build the export path (EXPORT_PATH/<artist>/<artist - title>.<ext>).
  5. Embed final tags (artist, title, album) into the source file.
  6. Copy the source file to the export path.
  7. Advance tracks.status FINGERPRINTED → EXPORTED (only from FINGERPRINTED).
  8. Emit library.exported.
"""
from __future__ import annotations

import asyncio
import logging
import shutil
import uuid
from datetime import datetime
from pathlib import Path
from typing import Callable, ClassVar, Optional

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import (
    EXPORT_BY_COPY,
    FINGERPRINT_POLL_INTERVAL_S,
    FINGERPRINT_POLL_TIMEOUT_S,
)
from app.layout import build_export_path
from app.tag_writer import embed_export_tags
from db.enums import TrackStatus
from db.models import Download, Fingerprint, Track
from shared.queue.events import (
    BaseEvent,
    LibraryExported,
    MetadataEnriched,
)
from shared.worker.base import BaseWorker
from shared.worker.phase import set_track_phase
from shared.worker.status import advance_track_status

logger = logging.getLogger("export-worker")


# Wire-stable namespace for `uuid5(NS, "library.exported:<input>")`.
EXPORT_NAMESPACE = uuid.UUID("c5e4f2d1-7a8b-4c3e-95f6-2d4b8a1c6e7d")


def derive_event_id(input_event_id: uuid.UUID) -> uuid.UUID:
    """Deterministically derive `library.exported.event_id` from the
    upstream `metadata.enriched.event_id`."""
    return uuid.uuid5(
        EXPORT_NAMESPACE, f"library.exported:{input_event_id}"
    )


class FingerprintTimeoutError(Exception):
    """Raised when the fingerprints row doesn't appear within the poll
    window. Surfaces to BaseWorker which routes to the retry path."""


class ExportPathNotConfigured(RuntimeError):
    """Raised at startup if EXPORT_PATH is empty. Surfaced clearly so the
    operator knows to set the env var before running this worker."""


class ExportWorker(BaseWorker[MetadataEnriched]):
    WORKER_NAME: ClassVar[str] = "export-worker"
    INPUT_EVENT: ClassVar[type[BaseEvent]] = MetadataEnriched
    LANE: ClassVar[str] = "cold"

    def __init__(
        self,
        redis: Redis,
        *,
        export_root: Path,
        sessionmaker: Optional[async_sessionmaker[AsyncSession]] = None,
        now: Callable[[], datetime] | None = None,
        copy_files: bool = EXPORT_BY_COPY,
        poll_timeout_s: float = FINGERPRINT_POLL_TIMEOUT_S,
        poll_interval_s: float = FINGERPRINT_POLL_INTERVAL_S,
        **kwargs,
    ) -> None:
        super().__init__(redis, now=now, **kwargs)
        self._export_root = export_root
        self._sessionmaker = sessionmaker
        self._copy_files = copy_files
        self._poll_timeout_s = poll_timeout_s
        self._poll_interval_s = poll_interval_s

    async def _phase(self, track_id: uuid.UUID, phase: str) -> None:
        await set_track_phase(self.redis, track_id, phase, worker=self.WORKER_NAME)

    async def handle(self, event: MetadataEnriched) -> None:
        await self._phase(event.track_id, "export.received")
        sessionmaker = self._sessionmaker or _resolve_default_sessionmaker()

        # --- lookup: track + download ---------------------------------------
        async with sessionmaker() as session:
            track = await session.get(Track, event.track_id)
            if track is None:
                raise LookupError(
                    f"track {event.track_id} not found for export"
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

            artist = track.artist
            title = track.title
            source_path = Path(download.file_path)
            current_status = track.status

        # --- wait for fingerprint verdict ------------------------------------
        await self._phase(event.track_id, "export.awaiting_fingerprint")
        fingerprint = await self._await_fingerprint(
            sessionmaker, track_id=event.track_id
        )
        if fingerprint is None:
            raise FingerprintTimeoutError(
                f"fingerprints row for {event.track_id} did not appear "
                f"within {self._poll_timeout_s}s"
            )
        if fingerprint.duplicate_of_track_id is not None:
            # We're a loser; ack-and-skip.
            await self._phase(event.track_id, "export.skipped_duplicate")
            logger.info(
                "export_skipped_duplicate",
                extra={
                    "track_id": str(event.track_id),
                    "duplicate_of_track_id": str(fingerprint.duplicate_of_track_id),
                    "input_event_id": str(event.event_id),
                },
            )
            return

        export_path = build_export_path(
            export_root=self._export_root,
            artist=artist,
            title=title,
            source_ext=source_path.suffix,
        )

        # --- replay short-circuit -------------------------------------------
        replay = (
            current_status == TrackStatus.EXPORTED
            and export_path.exists()
        )

        if not replay:
            # --- embed tags + copy/move file --------------------------------
            await self._phase(event.track_id, "export.tagging")
            await asyncio.to_thread(
                embed_export_tags,
                source_path,
                artist=artist,
                title=title,
            )
            await self._phase(event.track_id, "export.copying")
            export_path.parent.mkdir(parents=True, exist_ok=True)
            await asyncio.to_thread(
                _place_file,
                source_path,
                export_path,
                copy=self._copy_files,
            )

            # --- status transition --------------------------------------
            # Lenient: once the file has been copied to EXPORT_PATH and the
            # fingerprint verdict is non-duplicate, the track is "done"
            # regardless of which intermediate status it's currently sitting
            # at. Pre-refactor this was strictly FINGERPRINTED → EXPORTED
            # and races elsewhere (parallel ticks under refactor B) left
            # tracks "exported on disk" but stuck at REJECTED/DOWNLOADING in
            # the DB. EXPORTED is terminal; we only refuse to overwrite it.
            async with sessionmaker() as session:
                await advance_track_status(
                    session,
                    event.track_id,
                    allowed_from={
                        TrackStatus.DOWNLOADING,
                        TrackStatus.DOWNLOADED,
                        TrackStatus.VALIDATING,
                        TrackStatus.PENDING_ENRICHMENT,
                        TrackStatus.ENRICHING,
                        TrackStatus.FINGERPRINTED,
                        TrackStatus.REJECTED,
                    },
                    to=TrackStatus.EXPORTED,
                )
                await session.commit()

        # --- emit -----------------------------------------------------------
        out = LibraryExported(
            event_id=derive_event_id(event.event_id),
            emitted_at=self._now(),
            emitter=self.WORKER_NAME,
            lane="cold",
            track_id=event.track_id,
            export_path=str(export_path),
            exported_at=self._now(),
        )
        await self.publisher.publish(out)
        await self._phase(event.track_id, "export.completed")
        logger.info(
            "library_exported",
            extra={
                "track_id": str(event.track_id),
                "input_event_id": str(event.event_id),
                "output_event_id": str(out.event_id),
                "export_path": str(export_path),
                "replay": replay,
            },
        )

    # ------------------------------------------------------------------ helpers

    async def _await_fingerprint(
        self,
        sessionmaker,
        *,
        track_id: uuid.UUID,
    ) -> Optional[Fingerprint]:
        """Poll the `fingerprints` table until a row appears for `track_id`
        or the timeout elapses. Returns the row (with all fields snapshot
        outside the session) or None on timeout."""
        deadline = asyncio.get_event_loop().time() + self._poll_timeout_s
        while True:
            async with sessionmaker() as session:
                fp = (
                    await session.execute(
                        select(Fingerprint).where(
                            Fingerprint.track_id == track_id
                        )
                    )
                ).scalar_one_or_none()
                if fp is not None:
                    # Snapshot inside the session so attribute access stays
                    # safe after detach.
                    return _FingerprintSnapshot(
                        track_id=fp.track_id,
                        chromaprint_hash=fp.chromaprint_hash,
                        duplicate_of_track_id=fp.duplicate_of_track_id,
                    )
            if asyncio.get_event_loop().time() >= deadline:
                return None
            await asyncio.sleep(self._poll_interval_s)


class _FingerprintSnapshot:
    """Frozen view of a `fingerprints` row, safe to read outside its session."""

    __slots__ = ("track_id", "chromaprint_hash", "duplicate_of_track_id")

    def __init__(
        self,
        *,
        track_id: uuid.UUID,
        chromaprint_hash: str,
        duplicate_of_track_id: Optional[uuid.UUID],
    ) -> None:
        self.track_id = track_id
        self.chromaprint_hash = chromaprint_hash
        self.duplicate_of_track_id = duplicate_of_track_id


def _place_file(src: Path, dest: Path, *, copy: bool) -> None:
    """Place `src` at `dest`. Copy or move per V1 config (default copy)."""
    if dest.exists() and dest.samefile(src):
        return
    if copy:
        shutil.copyfile(src, dest)
    else:
        shutil.move(str(src), str(dest))


def _resolve_default_sessionmaker() -> async_sessionmaker[AsyncSession]:
    from db.session import get_sessionmaker

    return get_sessionmaker()


__all__ = [
    "EXPORT_NAMESPACE",
    "ExportPathNotConfigured",
    "ExportWorker",
    "FingerprintTimeoutError",
    "derive_event_id",
]

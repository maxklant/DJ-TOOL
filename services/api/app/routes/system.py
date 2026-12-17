"""System endpoints. GET/PUT /system/gear toggles the global concurrency lever.

The dashboard's gear selector calls PUT /system/gear with `{"gear": "..."}`.
Workers re-read `system:gear` on every tick via `shared.queue.GearLever`, so a
gear change takes effect within seconds without restarting anything.
"""
from __future__ import annotations

import logging
import shutil
from pathlib import Path
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.deps import get_redis
from db.enums import TrackStatus
from db.models import Download, Track
from db.session import get_session
from shared.config import get_settings
from shared.config import runtime as runtime_config
from shared.queue.gear import DEFAULT_GEAR, GEAR_CAPS, GearLever

logger = logging.getLogger("app.routes.system")

router = APIRouter(prefix="/system", tags=["system"])

Gear = Literal["quiet", "normal", "turbo"]


class GearState(BaseModel):
    gear: Gear
    caps: dict[str, dict[str, int]] = Field(
        default_factory=lambda: GEAR_CAPS,
        description="Per-gear lane caps, for the dashboard tooltip.",
    )


class GearUpdate(BaseModel):
    gear: Gear


@router.get("/gear", response_model=GearState)
async def read_gear(redis=Depends(get_redis)) -> GearState:
    lever = GearLever(redis)
    current = await lever.get_gear()
    return GearState(gear=current)


@router.put("/gear", response_model=GearState)
async def write_gear(
    update: GearUpdate, redis=Depends(get_redis)
) -> GearState:
    if update.gear not in GEAR_CAPS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"unknown gear: {update.gear}",
        )
    lever = GearLever(redis)
    await lever.set_gear(update.gear)
    logger.info("gear_updated", extra={"gear": update.gear})
    return GearState(gear=update.gear)


# ---------------------------------------------------------------------- audit


class DiskAuditDiscrepancy(BaseModel):
    track_id: UUID
    artist: str
    title: str
    status: str
    file_path: Optional[str] = None
    kind: str  # 'missing_on_disk' | 'no_download_for_exported' | 'orphan_db_row'


class DiskAuditResult(BaseModel):
    exported_tracks: int  # tracks with status='exported' in DB
    exported_with_download: int  # of those, how many have a Download row
    files_on_disk: int  # audio files found under EXPORT_HOST (recursive)
    discrepancies: list[DiskAuditDiscrepancy]
    library_disk_free_bytes: Optional[int] = None
    library_disk_total_bytes: Optional[int] = None


# Audio extensions the export-worker can produce. Used to count what's
# on disk vs. what the DB thinks is on disk.
_AUDIO_EXTENSIONS = (".mp3", ".flac", ".wav", ".ogg", ".opus")
# Cap the discrepancy list to keep the response small even when something
# has gone badly wrong (e.g. EXPORT_HOST unmounted).
_MAX_DISCREPANCIES_RETURNED = 200


_KNOWN_WORKERS: tuple[str, ...] = (
    "normalization-worker",
    "search-worker",
    "scoring-worker",
    "download-worker",
    "validation-worker-stage1",
    "validation-worker-stage2",
    "fingerprint-worker",
    "metadata-worker",
    "export-worker",
    "review-seeder",
    "library-scanner",
    "library-analyzer",
)


class WorkerHealth(BaseModel):
    name: str
    alive: bool
    last_seen_seconds_ago: Optional[int] = None


class StatusCount(BaseModel):
    status: str
    count: int


class ThroughputBucket(BaseModel):
    hour_ago: int  # 0 = last hour, 1 = the hour before, etc.
    exported: int


class StatsResult(BaseModel):
    workers: list[WorkerHealth]
    status_counts: list[StatusCount]
    exports_last_24h: int
    exports_per_hour: list[ThroughputBucket]
    hot_active: int = 0
    cold_active: int = 0


# --------------------------------------------------------------- config


class ConfigValue(BaseModel):
    key: str
    label: str
    description: str
    unit: str
    kind: str
    default: float
    min_value: float
    max_value: float
    value: float  # effective value (override if present else default)
    is_overridden: bool


class ConfigList(BaseModel):
    items: list[ConfigValue]


class ConfigUpdate(BaseModel):
    value: float


@router.get("/config", response_model=ConfigList)
async def get_config(redis=Depends(get_redis)) -> ConfigList:
    """Return every editable setting with its current effective value."""
    overrides = await runtime_config.load_overrides(redis)
    items: list[ConfigValue] = []
    for key, setting in runtime_config.SETTINGS.items():
        override = overrides.get(key)
        items.append(
            ConfigValue(
                key=key,
                label=setting.label,
                description=setting.description,
                unit=setting.unit,
                kind=setting.kind,
                default=setting.default,
                min_value=setting.min_value,
                max_value=setting.max_value,
                value=override if override is not None else setting.default,
                is_overridden=override is not None,
            )
        )
    return ConfigList(items=items)


@router.put("/config/{key}", response_model=ConfigValue)
async def put_config(
    key: str, update: ConfigUpdate, redis=Depends(get_redis)
) -> ConfigValue:
    setting = runtime_config.SETTINGS.get(key)
    if setting is None:
        raise HTTPException(status_code=404, detail=f"unknown setting: {key}")
    try:
        stored = await runtime_config.set_value(redis, key, update.value)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    logger.info(
        "config_updated", extra={"setting_key": key, "value": stored}
    )
    return ConfigValue(
        key=key,
        label=setting.label,
        description=setting.description,
        unit=setting.unit,
        kind=setting.kind,
        default=setting.default,
        min_value=setting.min_value,
        max_value=setting.max_value,
        value=stored,
        is_overridden=True,
    )


@router.delete("/config/{key}", response_model=ConfigValue)
async def delete_config(key: str, redis=Depends(get_redis)) -> ConfigValue:
    """Remove the override so the setting falls back to its default."""
    setting = runtime_config.SETTINGS.get(key)
    if setting is None:
        raise HTTPException(status_code=404, detail=f"unknown setting: {key}")
    try:
        await runtime_config.reset(redis, key)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    logger.info("config_reset", extra={"setting_key": key})
    return ConfigValue(
        key=key,
        label=setting.label,
        description=setting.description,
        unit=setting.unit,
        kind=setting.kind,
        default=setting.default,
        min_value=setting.min_value,
        max_value=setting.max_value,
        value=setting.default,
        is_overridden=False,
    )


@router.get("/stats", response_model=StatsResult)
async def system_stats(
    session: AsyncSession = Depends(get_session),
    redis=Depends(get_redis),
) -> StatsResult:
    """Pipeline health snapshot. Reads:
      - worker heartbeats from Redis (TTL'd keys)
      - track status histogram from Postgres
      - export throughput (downloads.downloaded_at) bucketed per hour

    Read-only, cheap (one PG query per piece). Refreshed every UI poll.
    """
    from sqlalchemy import func

    # --- worker heartbeats ---
    workers: list[WorkerHealth] = []
    for name in _KNOWN_WORKERS:
        key = f"worker:heartbeat:{name}"
        ttl = await redis.ttl(key)
        if ttl is None or ttl < 0:
            workers.append(WorkerHealth(name=name, alive=False))
        else:
            # heartbeat is set with ex=90, so age = 90 - ttl
            age = max(0, 90 - int(ttl))
            workers.append(
                WorkerHealth(
                    name=name, alive=True, last_seen_seconds_ago=age
                )
            )

    # --- status histogram ---
    rows = (
        await session.execute(
            select(Track.status, func.count(Track.id))
            .group_by(Track.status)
        )
    ).all()
    status_counts = [
        StatusCount(status=s.value, count=int(n)) for s, n in rows
    ]

    # --- throughput: exports per hour, last 24h ---
    # Use Postgres `date_trunc('hour', downloaded_at)` for the bucket so a
    # download finished at 12:42 falls into the 12:00 bucket cleanly.
    from sqlalchemy import text
    from datetime import datetime, timedelta, timezone

    hour_bucket = func.date_trunc("hour", Download.downloaded_at)
    twenty_four_h = (
        await session.execute(
            select(
                hour_bucket.label("bucket"),
                func.count(Download.id).label("n"),
            )
            .where(
                Download.downloaded_at.is_not(None),
                Download.downloaded_at > func.now() - text("interval '24 hours'"),
            )
            .group_by(hour_bucket)
        )
    ).all()
    # Build a 24-element array (last 24 hours, newest first). Postgres
    # returns sparse buckets; fill gaps with 0.
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    by_hour: dict[datetime, int] = {b: int(n) for b, n in twenty_four_h}
    per_hour: list[ThroughputBucket] = []
    for offset in range(24):
        bucket_start = now - timedelta(hours=offset)
        per_hour.append(
            ThroughputBucket(
                hour_ago=offset,
                exported=by_hour.get(bucket_start, 0),
            )
        )
    last_24h = sum(b.exported for b in per_hour)

    lever = GearLever(redis)
    hot_active = await lever.active_count("hot")
    cold_active = await lever.active_count("cold")

    return StatsResult(
        workers=workers,
        status_counts=status_counts,
        exports_last_24h=last_24h,
        exports_per_hour=per_hour,
        hot_active=hot_active,
        cold_active=cold_active,
    )


@router.get("/audit-disk", response_model=DiskAuditResult)
async def audit_disk(
    session: AsyncSession = Depends(get_session),
) -> DiskAuditResult:
    """Read-only reconciliation: compare exported-track rows in the DB
    against actual files in the export directory.

    Reports:
      - missing_on_disk: track is `exported`, has a Download row with a
        file_path, but the file is gone.
      - no_download_for_exported: track is `exported` but no Download row.
        Indicates a metadata-worker race or a manual cleanup.
      - orphan_db_row: Download row exists but its file_path is empty or
        clearly invalid (this is the rare case).

    Files-on-disk that aren't claimed by any DB row are NOT reported as
    discrepancies — the export layout writes per-playlist folders that
    legitimately contain files the API doesn't index (e.g. MISSING.txt).
    """
    settings = get_settings()

    # --- DB side -------------------------------------------------------
    exported_rows = (
        await session.execute(
            select(Track, Download)
            .outerjoin(Download, Download.track_id == Track.id)
            .where(Track.status == TrackStatus.EXPORTED)
        )
    ).all()

    seen_track_ids: set[UUID] = set()
    with_download = 0
    discrepancies: list[DiskAuditDiscrepancy] = []
    for track, download in exported_rows:
        if track.id in seen_track_ids:
            continue
        seen_track_ids.add(track.id)
        if download is None:
            discrepancies.append(
                DiskAuditDiscrepancy(
                    track_id=track.id,
                    artist=track.artist,
                    title=track.title,
                    status=track.status.value,
                    kind="no_download_for_exported",
                )
            )
            continue
        with_download += 1
        path = Path(download.file_path) if download.file_path else None
        if path is None:
            discrepancies.append(
                DiskAuditDiscrepancy(
                    track_id=track.id,
                    artist=track.artist,
                    title=track.title,
                    status=track.status.value,
                    file_path=None,
                    kind="orphan_db_row",
                )
            )
            continue
        if not path.exists():
            discrepancies.append(
                DiskAuditDiscrepancy(
                    track_id=track.id,
                    artist=track.artist,
                    title=track.title,
                    status=track.status.value,
                    file_path=str(path),
                    kind="missing_on_disk",
                )
            )

    # --- disk side -----------------------------------------------------
    # Walk the actual downloads directory (the canonical location every
    # `downloads.file_path` points into). `settings.music_library_path`
    # was the original chain-9 library root but it's currently unused
    # outside the waveforms cache, so /downloads is the more honest source.
    files_on_disk = 0
    free_bytes: Optional[int] = None
    total_bytes: Optional[int] = None
    scan_root_candidates: list[Path] = []
    if settings.slskd_downloads:
        scan_root_candidates.append(Path(settings.slskd_downloads))
    if settings.music_library_path:
        scan_root_candidates.append(Path(settings.music_library_path))
    scan_root: Optional[Path] = next(
        (p for p in scan_root_candidates if p.exists()), None
    )
    if scan_root is not None:
        try:
            usage = shutil.disk_usage(scan_root)
            free_bytes = usage.free
            total_bytes = usage.total
        except OSError as exc:
            logger.warning("disk_usage_failed", extra={"err": str(exc)})
        for f in scan_root.rglob("*"):
            if f.is_file() and f.suffix.lower() in _AUDIO_EXTENSIONS:
                files_on_disk += 1

    return DiskAuditResult(
        exported_tracks=len(seen_track_ids),
        exported_with_download=with_download,
        files_on_disk=files_on_disk,
        discrepancies=discrepancies[:_MAX_DISCREPANCIES_RETURNED],
        library_disk_free_bytes=free_bytes,
        library_disk_total_bytes=total_bytes,
    )

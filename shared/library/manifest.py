"""Playlist-level missing-tracks manifest.

When a Spotify playlist is ingested, every track row gets a `playlist_id`.
The export-worker drops each successful track into
`<EXPORT_PATH>/<playlist>/`. Tracks that didn't make it (rejected, failed,
duplicate-loser, or still stuck mid-pipeline at refresh time) are listed in
a sidecar `MISSING.txt` so the user can manually search for them.

Format:
    EDM Workout — missing tracks
    Generated 2026-06-02T14:33:21Z

    Avicii - Wake Me Up                 (rejected)
    Calvin Harris - Summer              (failed_review)
    Disclosure - Latch                  (archived_alternate)
    Madeon - Pop Culture                (in pipeline: searching)

The file is rewritten in full on every refresh — no append, no merge.

This module deliberately does NOT touch the filesystem helpers in
`services/export-worker/app/layout.py`; callers compose them:

    folder = build_playlist_folder(root, playlist.name)
    missing = await compute_playlist_missing(session, playlist.id)
    write_missing_manifest(folder, playlist.name, missing, now=clock())
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from db.enums import TrackStatus
from db.models import Download, Track

logger = logging.getLogger("shared.library.manifest")


# Track statuses that are clearly "the pipeline gave up". These get listed
# verbatim under their status name.
_TERMINAL_MISSING_STATUSES: frozenset[TrackStatus] = frozenset(
    {TrackStatus.REJECTED, TrackStatus.FAILED_REVIEW}
)

# Statuses that mean "in the library successfully" — never listed as missing.
_TERMINAL_SUCCESS_STATUSES: frozenset[TrackStatus] = frozenset(
    {TrackStatus.EXPORTED}
)

MANIFEST_FILENAME = "MISSING.txt"


@dataclass(frozen=True)
class MissingTrack:
    artist: str
    title: str
    # Human-readable reason rendered in parentheses, e.g. "rejected",
    # "failed_review", "archived_alternate", "in pipeline: searching".
    reason: str


async def compute_playlist_missing(
    session: AsyncSession, playlist_id: UUID
) -> list[MissingTrack]:
    """Return the missing-track list for a playlist, ordered by artist+title.

    Categories surfaced (per the user's choice):
    - `rejected`         — scoring decided no candidate was good enough.
    - `failed_review`    — retries exhausted; manual decision needed.
    - `archived_alternate` — has a download row but it's been archived
      (duplicate-loser per fingerprint dedup). The file is no longer at the
      canonical path.
    - `in pipeline: <status>` — track is still mid-pipeline at refresh time.
      Useful when the playlist has terminal exports already but a few
      stragglers haven't completed yet.
    Tracks in `_TERMINAL_SUCCESS_STATUSES` (EXPORTED) are never listed.
    """
    tracks = (
        await session.execute(
            select(Track).where(Track.playlist_id == playlist_id)
        )
    ).scalars().all()

    if not tracks:
        return []

    # Pull the downloads for every track in one query, then index by track_id.
    track_ids = [t.id for t in tracks]
    downloads = (
        await session.execute(
            select(Download).where(Download.track_id.in_(track_ids))
        )
    ).scalars().all()
    downloads_by_track: dict[UUID, list[Download]] = {}
    for d in downloads:
        downloads_by_track.setdefault(d.track_id, []).append(d)

    missing: list[MissingTrack] = []
    for t in tracks:
        if t.status in _TERMINAL_SUCCESS_STATUSES:
            # Even if the keeper is exported, surface any archived alternates
            # so the user knows the loser version is no longer available.
            for d in downloads_by_track.get(t.id, []):
                if d.archived_at is not None:
                    missing.append(
                        MissingTrack(
                            artist=t.artist,
                            title=t.title,
                            reason="archived_alternate",
                        )
                    )
                    break  # one entry per track is enough
            continue
        if t.status in _TERMINAL_MISSING_STATUSES:
            missing.append(
                MissingTrack(
                    artist=t.artist,
                    title=t.title,
                    reason=t.status.value,
                )
            )
            continue
        # Stuck mid-pipeline.
        missing.append(
            MissingTrack(
                artist=t.artist,
                title=t.title,
                reason=f"in pipeline: {t.status.value}",
            )
        )

    missing.sort(key=lambda m: (m.artist.lower(), m.title.lower()))
    return missing


def render_manifest(
    playlist_name: str,
    missing: Iterable[MissingTrack],
    *,
    now: datetime | None = None,
) -> str:
    """Render the manifest file body. Pure function, easy to test."""
    stamp = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    items = list(missing)
    lines = [
        f"{playlist_name} — missing tracks",
        f"Generated {stamp}",
        "",
    ]
    if not items:
        lines.append("(no missing tracks — playlist fully exported)")
        lines.append("")
        return "\n".join(lines)
    # Column-aligned "Artist - Title  (reason)". Cap the column width so a
    # single rogue 200-char title doesn't blow the file open.
    pairs = [(f"{m.artist} - {m.title}", f"({m.reason})") for m in items]
    width = min(max(len(left) for left, _ in pairs) + 2, 80)
    for left, right in pairs:
        lines.append(f"{left:<{width}}{right}")
    lines.append("")
    return "\n".join(lines)


def write_missing_manifest(
    playlist_folder: Path,
    playlist_name: str,
    missing: Iterable[MissingTrack],
    *,
    now: Callable[[], datetime] | None = None,
) -> Path:
    """Write `<playlist_folder>/MISSING.txt`. Creates the folder if needed.

    Returns the path written. Atomic: writes to `.tmp` and renames so a
    concurrent reader never sees a torn file.
    """
    items = list(missing)
    playlist_folder.mkdir(parents=True, exist_ok=True)
    dest = playlist_folder / MANIFEST_FILENAME
    body = render_manifest(
        playlist_name,
        items,
        now=(now() if now else None),
    )
    tmp = dest.with_suffix(dest.suffix + ".tmp")
    tmp.write_text(body, encoding="utf-8")
    tmp.replace(dest)
    logger.info(
        "manifest_written",
        extra={
            "path": str(dest),
            "playlist": playlist_name,
            "missing_count": len(items),
        },
    )
    return dest


__all__ = [
    "MANIFEST_FILENAME",
    "MissingTrack",
    "compute_playlist_missing",
    "render_manifest",
    "write_missing_manifest",
]

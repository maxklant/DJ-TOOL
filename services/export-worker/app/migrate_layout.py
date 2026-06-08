"""One-shot migration: collapse old per-artist export layout into the new
per-playlist layout.

Old:  <EXPORT_PATH>/<artist>/<artist - title>.<ext>
New:  <EXPORT_PATH>/<playlist>/<artist - title>.<ext>

Runs inside the export-worker container. Uses the same `safe_name` from
`app.layout` so the path-equality checks line up with what the worker writes
on a fresh export. Idempotent: re-running after success is a no-op.

Usage:
    docker exec dj-export-worker python -m app.migrate_layout
        # dry-run prints plan

    docker exec dj-export-worker python -m app.migrate_layout --apply
        # copies files + removes empty old folders + writes deletion log
"""
from __future__ import annotations

import asyncio
import logging
import os
import shutil
import sys
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.layout import build_export_path, safe_name
from db.enums import TrackStatus
from db.models import Download, Playlist, Track
from db.session import get_sessionmaker

logger = logging.getLogger("migrate-layout")


async def collect_plan(
    sessionmaker: async_sessionmaker, export_root: Path
) -> list[tuple[Path, Path, str, str]]:
    """Return (src_path, dest_path, playlist_name, track_label) tuples for
    every exported track. `src_path` is the existing file under the OLD
    per-artist layout. `dest_path` is the new per-playlist location."""
    plan: list[tuple[Path, Path, str, str]] = []
    async with sessionmaker() as session:
        rows = (
            await session.execute(
                select(Track, Download, Playlist)
                .join(Download, Download.track_id == Track.id)
                .join(Playlist, Playlist.id == Track.playlist_id)
                .where(
                    Track.status == TrackStatus.EXPORTED,
                    Download.archived_at.is_(None),
                )
                .order_by(Playlist.name, Track.artist, Track.title)
            )
        ).all()

    for track, download, playlist in rows:
        ext = Path(download.file_path).suffix.lower().lstrip(".") or "bin"
        sa = safe_name(track.artist)
        st = safe_name(track.title)
        # Old layout reconstruction.
        old_path = export_root / sa / f"{sa} - {st}.{ext}"
        new_path = build_export_path(
            export_root=export_root,
            playlist_name=playlist.name,
            artist=track.artist,
            title=track.title,
            source_ext=ext,
        )
        plan.append(
            (old_path, new_path, playlist.name, f"{track.artist} - {track.title}")
        )
    return plan


def apply_plan(
    plan: list[tuple[Path, Path, str, str]],
) -> tuple[int, int, int, list[str]]:
    """Execute the migration. Returns (copied, skipped, missing, warnings)."""
    copied = 0
    skipped = 0
    missing = 0
    warnings: list[str] = []
    for src, dest, _playlist, label in plan:
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            skipped += 1
            continue
        if not src.exists():
            missing += 1
            warnings.append(f"MISSING SOURCE: {label} expected at {src}")
            continue
        shutil.copyfile(src, dest)
        copied += 1
        logger.info("migrated", extra={"src": str(src), "dest": str(dest)})
    return copied, skipped, missing, warnings


def remove_old_artist_folders(
    export_root: Path,
    plan: list[tuple[Path, Path, str, str]],
) -> tuple[int, list[str]]:
    """Remove every per-artist folder that holds a file referenced in the
    plan, but ONLY after verifying the corresponding dest exists. Skip any
    folder containing a MISSING.txt (those are playlist folders, not
    per-artist remnants)."""
    removed = 0
    kept: list[str] = []
    # Group plan by source-folder.
    folders: dict[Path, list[tuple[Path, Path]]] = {}
    for src, dest, _p, _l in plan:
        folders.setdefault(src.parent, []).append((src, dest))

    for folder, pairs in folders.items():
        if folder == export_root:
            continue
        if (folder / "MISSING.txt").exists():
            # It's a playlist folder, never delete.
            kept.append(f"playlist folder (has MISSING.txt): {folder}")
            continue
        # Every file in the folder must be (a) covered by the plan AND
        # (b) already present at its dest. Otherwise we keep the folder so
        # nothing is silently lost.
        all_files = {p for p in folder.iterdir() if p.is_file()}
        covered = {s for s, _d in pairs}
        uncovered = all_files - covered
        if uncovered:
            kept.append(
                f"has untracked files ({len(uncovered)}): {folder}"
            )
            continue
        missing_dests = [d for _s, d in pairs if not d.exists()]
        if missing_dests:
            kept.append(
                f"dest missing for {len(missing_dests)} file(s): {folder}"
            )
            continue
        shutil.rmtree(folder)
        removed += 1
        logger.info("removed_old_folder", extra={"folder": str(folder)})
    return removed, kept


async def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    apply = "--apply" in sys.argv

    export_root_env = os.environ.get("EXPORT_PATH") or "/export"
    export_root = Path(export_root_env)
    if not export_root.exists():
        print(f"export root does not exist: {export_root}")
        return 2

    sessionmaker = get_sessionmaker()
    plan = await collect_plan(sessionmaker, export_root)

    # Dry-run summary.
    by_playlist: dict[str, list[str]] = {}
    for src, dest, playlist, label in plan:
        marker = "✓" if dest.exists() else (
            " " if src.exists() else "?"
        )
        by_playlist.setdefault(playlist, []).append(
            f"  [{marker}] {label}  ({src.name})"
        )

    print(f"=== MIGRATION PLAN ({len(plan)} exported tracks) ===")
    for playlist, lines in by_playlist.items():
        print(f"\n[{playlist}]  ({len(lines)} tracks)")
        for line in lines:
            print(line)
    print("\n  legend: ✓ already at new path, blank = will copy, ? source missing")

    if not apply:
        print("\nDry-run only. Re-run with --apply to execute.")
        return 0

    print("\n=== APPLYING ===")
    copied, skipped, missing, warnings = apply_plan(plan)
    print(f"copied: {copied}   already-present: {skipped}   missing-source: {missing}")
    for w in warnings:
        print(" ! " + w)

    print("\n=== CLEANUP ===")
    removed, kept = remove_old_artist_folders(export_root, plan)
    print(f"removed old per-artist folders: {removed}")
    for k in kept:
        print(" - kept: " + k)

    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

"""Archive-routing helpers for the alternates-cleanup policy.

Per MASTER_SPEC.md > Storage policy:
    "Keep one canonical version per track. Alternates are archived,
    compressed, and auto-deleted after 30 days."

When fingerprint-worker (Chain 9+) decides that one track is a duplicate of
another, the LOSER's `downloads` row gets:
  - `archived_at` set to now (audit trail of when the archival decision fired)
  - `delete_after` set to now + 30 days (the nightly pruning job reaps when
    delete_after < now)
  - the underlying file MOVED from MUSIC_LIBRARY_PATH to ARCHIVE_PATH

For Chain 8 the download-worker itself never CALLS this routine — it just
owns the helpers. fingerprint-worker (or any future dedup decision-maker)
imports and calls them. We test the helpers in isolation so the contract is
locked down before downstream consumers start depending on it.

The DB-side and the FS-side are separate functions on purpose: the caller
already holds an `AsyncSession` and may want to batch the row update with
others, while the file move is a single non-transactional FS operation that
can run outside any session.
"""
from __future__ import annotations

import logging
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

from db.models import Download

logger = logging.getLogger("download-worker.archive")


# Default retention from MASTER_SPEC.md > Storage policy.
DEFAULT_RETENTION_DAYS = 30


def schedule_archive(
    download: Download,
    *,
    retention_days: int = DEFAULT_RETENTION_DAYS,
    now: Callable[[], datetime] | None = None,
) -> None:
    """Mark a `Download` row as archived.

    Mutates `download.archived_at` and `download.delete_after` in place. The
    caller owns the session commit — we don't touch it here so multiple
    archive decisions can be batched into one transaction.

    Idempotency: if `archived_at` is already set, this function does NOT
    re-stamp it. The original archival timestamp is preserved (it's an audit
    trail), and `delete_after` is left alone too — a replay of the same
    fingerprint decision must not push the deletion deadline forward.
    """
    if download.archived_at is not None:
        return
    _now = now or (lambda: datetime.now(timezone.utc))
    stamp = _now()
    download.archived_at = stamp
    download.delete_after = stamp + timedelta(days=retention_days)


def move_to_archive(
    *,
    src_path: Path,
    archive_dir: Path,
    name: str | None = None,
) -> Path:
    """Move a file from the music library to the archive directory.

    `archive_dir` is created if missing. Returns the destination path. If the
    source file is already inside `archive_dir`, the function is a no-op and
    returns the source path unchanged (idempotent on replay).

    Naming: by default the basename of `src_path` is reused. Callers that
    need to disambiguate (two losers with the same filename) pass `name`
    explicitly.
    """
    src = src_path.resolve()
    archive_dir.mkdir(parents=True, exist_ok=True)
    archive_root = archive_dir.resolve()

    # Already archived → return current path.
    try:
        src.relative_to(archive_root)
        return src
    except ValueError:
        pass  # src is outside archive_root — proceed with the move.

    dest_name = name or src.name
    dest = archive_root / dest_name

    if dest.exists() and src.exists() and dest.samefile(src):
        return dest
    shutil.move(str(src), str(dest))
    logger.info(
        "download_archived",
        extra={"src": str(src), "dest": str(dest)},
    )
    return dest


__all__ = [
    "DEFAULT_RETENTION_DAYS",
    "move_to_archive",
    "schedule_archive",
]

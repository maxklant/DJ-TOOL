"""Archive routing helpers.

Tests the row-mutation + filesystem-move helpers in isolation. The worker
itself doesn't call them in Chain 8; fingerprint-worker (Chain 9+) will.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from db.models import Download
from shared.library.archive import (
    DEFAULT_RETENTION_DAYS,
    move_to_archive,
    schedule_archive,
)


# ---------------------------------------------------------------- helpers

def _make_download(*, archived_at: datetime | None = None) -> Download:
    """Build an in-memory Download row (no DB session needed)."""
    d = Download(
        track_id=__import__("uuid").uuid4(),
        candidate_id=__import__("uuid").uuid4(),
        file_path="/lib/song.flac",
        hash_sha256="abc",
        filesize=1024,
        status="completed",
    )
    d.archived_at = archived_at
    d.delete_after = None
    return d


# ---------------------------------------------------------------- schedule_archive

class TestScheduleArchive:

    def test_sets_archived_at_to_now(self) -> None:
        fixed_now = datetime(2026, 5, 11, 12, 0, 0, tzinfo=timezone.utc)
        d = _make_download()
        schedule_archive(d, now=lambda: fixed_now)
        assert d.archived_at == fixed_now

    def test_sets_delete_after_30_days_in_future(self) -> None:
        fixed_now = datetime(2026, 5, 11, 12, 0, 0, tzinfo=timezone.utc)
        d = _make_download()
        schedule_archive(d, now=lambda: fixed_now)
        assert d.delete_after == fixed_now + timedelta(days=DEFAULT_RETENTION_DAYS)

    def test_custom_retention_days_respected(self) -> None:
        fixed_now = datetime(2026, 5, 11, 12, 0, 0, tzinfo=timezone.utc)
        d = _make_download()
        schedule_archive(d, retention_days=7, now=lambda: fixed_now)
        assert d.delete_after == fixed_now + timedelta(days=7)

    def test_idempotent_on_already_archived(self) -> None:
        """If archived_at is already set, replay must NOT push delete_after
        forward or reset archived_at."""
        original_stamp = datetime(2026, 5, 1, 0, 0, 0, tzinfo=timezone.utc)
        original_delete = original_stamp + timedelta(days=30)
        d = _make_download(archived_at=original_stamp)
        d.delete_after = original_delete

        later_now = datetime(2026, 5, 11, 12, 0, 0, tzinfo=timezone.utc)
        schedule_archive(d, now=lambda: later_now)

        assert d.archived_at == original_stamp
        assert d.delete_after == original_delete

    def test_uses_default_now_when_unspecified(self) -> None:
        """Without an injected clock, the function uses datetime.now(UTC)."""
        d = _make_download()
        before = datetime.now(timezone.utc)
        schedule_archive(d)
        after = datetime.now(timezone.utc)
        assert d.archived_at is not None
        assert before <= d.archived_at <= after


# ---------------------------------------------------------------- move_to_archive

class TestMoveToArchive:

    def test_moves_file_to_archive_dir(self, tmp_path: Path) -> None:
        src = tmp_path / "lib" / "song.flac"
        src.parent.mkdir()
        src.write_bytes(b"audio bytes")
        archive_dir = tmp_path / "archive"

        dest = move_to_archive(src_path=src, archive_dir=archive_dir)

        assert dest == archive_dir / "song.flac"
        assert dest.exists()
        assert dest.read_bytes() == b"audio bytes"
        assert not src.exists()

    def test_creates_archive_dir_if_missing(self, tmp_path: Path) -> None:
        src = tmp_path / "song.flac"
        src.write_bytes(b"x")
        archive_dir = tmp_path / "new" / "nested" / "archive"

        dest = move_to_archive(src_path=src, archive_dir=archive_dir)

        assert archive_dir.exists()
        assert dest.exists()

    def test_custom_name_used_when_provided(self, tmp_path: Path) -> None:
        src = tmp_path / "song.flac"
        src.write_bytes(b"x")
        archive_dir = tmp_path / "archive"

        dest = move_to_archive(
            src_path=src, archive_dir=archive_dir, name="renamed.flac"
        )

        assert dest.name == "renamed.flac"
        assert dest.exists()

    def test_idempotent_when_src_already_inside_archive(self, tmp_path: Path) -> None:
        """Re-archiving a file that's already inside `archive_dir` is a no-op."""
        archive_dir = tmp_path / "archive"
        archive_dir.mkdir()
        src = archive_dir / "song.flac"
        src.write_bytes(b"x")

        dest = move_to_archive(src_path=src, archive_dir=archive_dir)

        assert dest == src.resolve()
        assert dest.exists()

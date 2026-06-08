"""Per-playlist MISSING.txt manifest + the worker's refresh hook."""
from __future__ import annotations

import shutil
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID, uuid4

from db.enums import TrackStatus
from db.models import Download, Track
from shared.library.manifest import (
    MANIFEST_FILENAME,
    MissingTrack,
    compute_playlist_missing,
    render_manifest,
    write_missing_manifest,
)

from app.worker import ExportWorker
from tests.conftest import make_metadata_enriched
from tests.test_worker import _seed_pipeline, _seed_playlist


# ------------------------------------------------------------------ render

class TestRenderManifest:

    def test_header_includes_playlist_and_timestamp(self) -> None:
        body = render_manifest(
            "EDM Workout",
            [],
            now=datetime(2026, 6, 2, 14, 33, 21, tzinfo=timezone.utc),
        )
        assert "EDM Workout — missing tracks" in body
        assert "Generated 2026-06-02T14:33:21Z" in body

    def test_empty_says_so(self) -> None:
        body = render_manifest("P", [])
        assert "no missing tracks" in body

    def test_lists_artist_title_and_reason(self) -> None:
        body = render_manifest(
            "P",
            [
                MissingTrack(artist="Avicii", title="Wake Me Up", reason="rejected"),
                MissingTrack(
                    artist="Calvin Harris",
                    title="Summer",
                    reason="failed_review",
                ),
            ],
        )
        assert "Avicii - Wake Me Up" in body
        assert "(rejected)" in body
        assert "Calvin Harris - Summer" in body
        assert "(failed_review)" in body

    def test_deterministic_for_same_inputs(self) -> None:
        items = [
            MissingTrack(artist="A", title="T", reason="rejected"),
        ]
        now = datetime(2026, 6, 2, tzinfo=timezone.utc)
        assert render_manifest("P", items, now=now) == render_manifest(
            "P", items, now=now
        )


# ------------------------------------------------------------------ write

class TestWriteManifest:

    def test_writes_missing_txt_in_playlist_folder(self, tmp_path: Path) -> None:
        folder = tmp_path / "playlist"
        dest = write_missing_manifest(
            folder,
            "P",
            [MissingTrack(artist="A", title="T", reason="rejected")],
        )
        assert dest == folder / MANIFEST_FILENAME
        assert dest.exists()
        body = dest.read_text(encoding="utf-8")
        assert "A - T" in body
        assert "(rejected)" in body

    def test_creates_parent_folder(self, tmp_path: Path) -> None:
        folder = tmp_path / "nested" / "playlist"
        write_missing_manifest(folder, "P", [])
        assert (folder / MANIFEST_FILENAME).exists()

    def test_overwrites_existing(self, tmp_path: Path) -> None:
        folder = tmp_path / "p"
        write_missing_manifest(
            folder, "P",
            [MissingTrack(artist="Old", title="X", reason="rejected")],
        )
        write_missing_manifest(
            folder, "P",
            [MissingTrack(artist="New", title="Y", reason="rejected")],
        )
        body = (folder / MANIFEST_FILENAME).read_text(encoding="utf-8")
        assert "Old" not in body
        assert "New - Y" in body


# ------------------------------------------------------------------ compute (DB)

async def _seed_status_track(
    sessionmaker,
    *,
    playlist_id: UUID,
    artist: str,
    title: str,
    status: TrackStatus,
) -> UUID:
    """Minimal track row with just a status — no download/candidate needed."""
    async with sessionmaker() as session:
        track = Track(
            playlist_id=playlist_id,
            artist=artist,
            title=title,
            duration_ms=200_000,
            spotify_uri=f"spotify:track:{uuid4().hex[:8]}",
            status=status,
        )
        session.add(track)
        await session.commit()
        return track.id


class TestComputePlaylistMissing:

    async def test_excludes_exported(self, db_sessionmaker) -> None:
        pid = await _seed_playlist(db_sessionmaker, name="P")
        await _seed_status_track(
            db_sessionmaker, playlist_id=pid,
            artist="Good", title="Track",
            status=TrackStatus.EXPORTED,
        )
        async with db_sessionmaker() as session:
            missing = await compute_playlist_missing(session, pid)
        assert missing == []

    async def test_includes_rejected_with_reason(self, db_sessionmaker) -> None:
        pid = await _seed_playlist(db_sessionmaker, name="P")
        await _seed_status_track(
            db_sessionmaker, playlist_id=pid,
            artist="Bad", title="Track",
            status=TrackStatus.REJECTED,
        )
        async with db_sessionmaker() as session:
            missing = await compute_playlist_missing(session, pid)
        assert len(missing) == 1
        assert missing[0].artist == "Bad"
        assert missing[0].reason == "rejected"

    async def test_includes_failed_review_with_reason(self, db_sessionmaker) -> None:
        pid = await _seed_playlist(db_sessionmaker, name="P")
        await _seed_status_track(
            db_sessionmaker, playlist_id=pid,
            artist="Failed", title="One",
            status=TrackStatus.FAILED_REVIEW,
        )
        async with db_sessionmaker() as session:
            missing = await compute_playlist_missing(session, pid)
        assert missing[0].reason == "failed_review"

    async def test_includes_mid_pipeline_with_status(self, db_sessionmaker) -> None:
        pid = await _seed_playlist(db_sessionmaker, name="P")
        await _seed_status_track(
            db_sessionmaker, playlist_id=pid,
            artist="Stuck", title="Track",
            status=TrackStatus.SEARCHING,
        )
        async with db_sessionmaker() as session:
            missing = await compute_playlist_missing(session, pid)
        assert missing[0].reason == "in pipeline: searching"

    async def test_only_tracks_in_this_playlist(self, db_sessionmaker) -> None:
        pid_a = await _seed_playlist(db_sessionmaker, name="A")
        pid_b = await _seed_playlist(db_sessionmaker, name="B")
        await _seed_status_track(
            db_sessionmaker, playlist_id=pid_a,
            artist="OnlyInA", title="T", status=TrackStatus.REJECTED,
        )
        await _seed_status_track(
            db_sessionmaker, playlist_id=pid_b,
            artist="OnlyInB", title="T", status=TrackStatus.REJECTED,
        )
        async with db_sessionmaker() as session:
            missing_a = await compute_playlist_missing(session, pid_a)
        assert [m.artist for m in missing_a] == ["OnlyInA"]

    async def test_archived_alternate_surfaced(
        self, db_sessionmaker, audio_fixtures, tmp_path,
    ) -> None:
        """A track that successfully exported but has an archived download
        (dedup loser) is surfaced as 'archived_alternate' so the user knows."""
        from sqlalchemy import select as sa_select

        pid = await _seed_playlist(db_sessionmaker, name="P")
        source = tmp_path / "src.flac"
        shutil.copyfile(audio_fixtures.clean_flac, source)
        track_id = await _seed_pipeline(
            db_sessionmaker, playlist_id=pid,
            artist="A", title="T",
            file_path=str(source), status=TrackStatus.EXPORTED,
        )
        # Stamp the download row as archived.
        async with db_sessionmaker() as session:
            row = (
                await session.execute(
                    sa_select(Download).where(Download.track_id == track_id)
                )
            ).scalar_one()
            row.archived_at = datetime(2026, 5, 1, tzinfo=timezone.utc)
            await session.commit()

        async with db_sessionmaker() as session:
            missing = await compute_playlist_missing(session, pid)
        assert any(m.reason == "archived_alternate" for m in missing)


# ------------------------------------------------------------------ worker integration

class TestWorkerWritesManifest:

    async def test_happy_path_writes_manifest(
        self, redis, db_sessionmaker, clock, audio_fixtures, tmp_path,
    ) -> None:
        pid = await _seed_playlist(db_sessionmaker, name="EDM Workout")
        source = tmp_path / "src.flac"
        shutil.copyfile(audio_fixtures.clean_flac, source)
        track_id = await _seed_pipeline(
            db_sessionmaker, playlist_id=pid,
            artist="A", title="T",
            file_path=str(source), status=TrackStatus.FINGERPRINTED,
        )

        # Seed a second rejected track so MISSING.txt has content.
        await _seed_status_track(
            db_sessionmaker, playlist_id=pid,
            artist="Z", title="Reject Me",
            status=TrackStatus.REJECTED,
        )

        export_root = tmp_path / "export"
        worker = ExportWorker(
            redis, export_root=export_root,
            sessionmaker=db_sessionmaker, now=clock,
            poll_timeout_s=2.0, poll_interval_s=0.05,
        )
        await worker.handle(make_metadata_enriched(track_id=track_id))

        manifest = export_root / "EDM Workout" / MANIFEST_FILENAME
        assert manifest.exists()
        body = manifest.read_text(encoding="utf-8")
        assert "Z - Reject Me" in body
        assert "(rejected)" in body
        # The exported track is NOT in the missing list.
        assert "A - T" not in body

    async def test_duplicate_skip_still_writes_manifest(
        self, redis, db_sessionmaker, clock, audio_fixtures, tmp_path,
    ) -> None:
        pid = await _seed_playlist(db_sessionmaker, name="EDM Workout")
        keeper_src = tmp_path / "keeper.flac"
        shutil.copyfile(audio_fixtures.clean_flac, keeper_src)
        keeper_id = await _seed_pipeline(
            db_sessionmaker, playlist_id=pid,
            artist="A", title="Keeper",
            file_path=str(keeper_src), status=TrackStatus.FINGERPRINTED,
            fingerprint_hash="FP_KEEPER",
        )
        loser_src = tmp_path / "loser.flac"
        shutil.copyfile(audio_fixtures.clean_flac, loser_src)
        loser_id = await _seed_pipeline(
            db_sessionmaker, playlist_id=pid,
            artist="A", title="Loser",
            file_path=str(loser_src), status=TrackStatus.FINGERPRINTED,
            fingerprint_hash="FP_LOSER",
            duplicate_of=keeper_id,
        )

        export_root = tmp_path / "export"
        worker = ExportWorker(
            redis, export_root=export_root,
            sessionmaker=db_sessionmaker, now=clock,
            poll_timeout_s=2.0, poll_interval_s=0.05,
        )
        await worker.handle(make_metadata_enriched(track_id=loser_id))

        # Manifest was still written even though no audio file was copied.
        manifest = export_root / "EDM Workout" / MANIFEST_FILENAME
        assert manifest.exists()


# ------------------------------------------------------------------ periodic

class TestPeriodicRefresh:

    async def test_refresh_all_writes_manifest_for_playlist_with_no_exports(
        self, redis, db_sessionmaker, clock, tmp_path,
    ) -> None:
        """The edge case the periodic refresher exists for: a playlist where
        every track was rejected, so no export-worker `handle()` ever fires
        for it. Calling `refresh_all_playlist_manifests` directly should
        still produce a MISSING.txt."""
        pid = await _seed_playlist(db_sessionmaker, name="All Rejected")
        await _seed_status_track(
            db_sessionmaker, playlist_id=pid,
            artist="X", title="Y", status=TrackStatus.REJECTED,
        )
        export_root = tmp_path / "export"
        worker = ExportWorker(
            redis, export_root=export_root,
            sessionmaker=db_sessionmaker, now=clock,
            poll_timeout_s=0.5, poll_interval_s=0.05,
        )
        count = await worker.refresh_all_playlist_manifests()
        assert count == 1
        manifest = export_root / "All Rejected" / MANIFEST_FILENAME
        assert manifest.exists()
        body = manifest.read_text(encoding="utf-8")
        assert "X - Y" in body
        assert "(rejected)" in body

    async def test_refresh_all_covers_every_playlist(
        self, redis, db_sessionmaker, clock, tmp_path,
    ) -> None:
        for name in ("A", "B", "C"):
            pid = await _seed_playlist(db_sessionmaker, name=name)
            await _seed_status_track(
                db_sessionmaker, playlist_id=pid,
                artist=name, title="t", status=TrackStatus.REJECTED,
            )
        export_root = tmp_path / "export"
        worker = ExportWorker(
            redis, export_root=export_root,
            sessionmaker=db_sessionmaker, now=clock,
            poll_timeout_s=0.5, poll_interval_s=0.05,
        )
        count = await worker.refresh_all_playlist_manifests()
        assert count == 3
        for name in ("A", "B", "C"):
            assert (export_root / name / MANIFEST_FILENAME).exists()


class TestPeriodicLoopLifecycle:

    async def test_loop_no_ops_when_interval_is_none(
        self, redis, tmp_path,
    ) -> None:
        # No sessionmaker needed — the loop short-circuits before touching it.
        worker = ExportWorker(
            redis, export_root=tmp_path / "export",
            manifest_refresh_interval_s=None,
        )
        # Should return immediately, not hang.
        await worker.run_periodic_refresh()

    async def test_loop_no_ops_when_interval_is_zero(
        self, redis, tmp_path,
    ) -> None:
        worker = ExportWorker(
            redis, export_root=tmp_path / "export",
            manifest_refresh_interval_s=0,
        )
        await worker.run_periodic_refresh()

    async def test_stop_interrupts_the_sleep(
        self, redis, db_sessionmaker, clock, tmp_path,
    ) -> None:
        """The sleep between ticks must be interruptible — otherwise a
        graceful shutdown would block until the next interval fires."""
        import asyncio

        worker = ExportWorker(
            redis, export_root=tmp_path / "export",
            sessionmaker=db_sessionmaker, now=clock,
            # Set a long interval — if stop() didn't short-circuit, this
            # test would hang for 10 s.
            manifest_refresh_interval_s=10.0,
        )
        task = asyncio.create_task(worker.run_periodic_refresh())
        # Yield so the loop runs one tick + enters the sleep.
        await asyncio.sleep(0.1)
        worker._stopping.set()
        # Should return well within the long interval.
        await asyncio.wait_for(task, timeout=2.0)

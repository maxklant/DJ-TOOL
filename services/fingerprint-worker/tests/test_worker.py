"""fingerprint-worker — handle() flow."""
from __future__ import annotations

from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.worker import (
    FINGERPRINT_NAMESPACE,
    FingerprintWorker,
    derive_event_id,
)
from db.enums import TrackStatus
from db.models import (
    Candidate,
    Download,
    Fingerprint,
    Playlist,
    Track,
    UploaderReputation,
)
from shared.queue.events import (
    FingerprintCompleted,
    parse_event,
)

from tests.conftest import make_validation_completed


# ---------------------------------------------------------------- helpers

async def _seed_playlist(sessionmaker) -> UUID:
    async with sessionmaker() as session:
        playlist = Playlist(
            spotify_id=f"sp_{uuid4().hex[:8]}", name="P", checksum="c"
        )
        session.add(playlist)
        await session.commit()
        return playlist.id


async def _seed_track(
    sessionmaker,
    *,
    playlist_id: UUID,
    artist: str = "ArtistA",
    title: str = "TitleA",
    duration_ms: int = 240_000,
    status: TrackStatus = TrackStatus.PENDING_ENRICHMENT,
    codec: str = "flac",
    bitrate: int | None = None,
    filename: str = "Artist - Title.flac",
    uploader: str = "uploader-1",
    file_path: str = "/lib/a.flac",
    trust: float = 10.0,
) -> tuple[UUID, UUID]:
    """Returns (track_id, candidate_id). Creates Track + Candidate + Download
    + UploaderReputation rows."""
    async with sessionmaker() as session:
        track = Track(
            playlist_id=playlist_id,
            artist=artist,
            title=title,
            duration_ms=duration_ms,
            spotify_uri=f"spotify:track:{uuid4().hex[:6]}",
            status=status,
        )
        session.add(track)
        await session.flush()
        candidate = Candidate(
            track_id=track.id,
            uploader=uploader,
            filename=filename,
            codec=codec,
            bitrate=bitrate,
            score=100,
            confidence=1.0,
        )
        session.add(candidate)
        await session.flush()
        download = Download(
            track_id=track.id,
            candidate_id=candidate.id,
            file_path=file_path,
            filesize=1024,
            hash_sha256=f"hash_{uuid4().hex[:8]}",
            status="completed",
        )
        session.add(download)

        # Upsert-style — UploaderReputation.uploader_name is unique.
        existing = (
            await session.execute(
                select(UploaderReputation).where(
                    UploaderReputation.uploader_name == uploader
                )
            )
        ).scalar_one_or_none()
        if existing is None:
            session.add(
                UploaderReputation(uploader_name=uploader, trust_score=trust)
            )
        else:
            existing.trust_score = trust

        await session.commit()
        return track.id, candidate.id


async def _seed_fingerprint(
    sessionmaker,
    *,
    track_id: UUID,
    chromaprint_hash: str,
    duration_ms: int,
) -> UUID:
    async with sessionmaker() as session:
        fp = Fingerprint(
            track_id=track_id,
            chromaprint_hash=chromaprint_hash,
            duration_ms=duration_ms,
        )
        session.add(fp)
        await session.commit()
        return fp.id


def _make_worker(
    redis,
    *,
    stub_fingerprinter,
    stub_matcher,
    sessionmaker,
    clock,
    archive_dir: Path | None = None,
) -> FingerprintWorker:
    return FingerprintWorker(
        redis,
        fingerprinter=stub_fingerprinter,
        matcher=stub_matcher,
        archive_dir=archive_dir,
        sessionmaker=sessionmaker,
        now=clock,
    )


# ---------------------------------------------------------------- event_id

class TestDeriveEventId:

    def test_deterministic(self) -> None:
        input_id = UUID("12345678-1234-5678-1234-567812345678")
        assert derive_event_id(input_id) == derive_event_id(input_id)

    def test_different_inputs_different_outputs(self) -> None:
        a = UUID("11111111-1111-1111-1111-111111111111")
        b = UUID("22222222-2222-2222-2222-222222222222")
        assert derive_event_id(a) != derive_event_id(b)

    def test_uses_fingerprint_namespace(self) -> None:
        import uuid as uuid_mod

        input_id = uuid4()
        expected = uuid_mod.uuid5(
            FINGERPRINT_NAMESPACE, f"fingerprint.completed:{input_id}"
        )
        assert derive_event_id(input_id) == expected


# ---------------------------------------------------------------- filter

class TestFilter:

    async def test_stage1_suspicious_skipped(
        self, redis, db_sessionmaker, stub_fingerprinter, stub_matcher, clock,
    ) -> None:
        playlist_id = await _seed_playlist(db_sessionmaker)
        track_id, _ = await _seed_track(db_sessionmaker, playlist_id=playlist_id)
        worker = _make_worker(
            redis,
            stub_fingerprinter=stub_fingerprinter,
            stub_matcher=stub_matcher,
            sessionmaker=db_sessionmaker,
            clock=clock,
        )
        await worker.handle(make_validation_completed(track_id=track_id, stage=1, suspicious=True))

        # Status unchanged.
        async with db_sessionmaker() as session:
            track = await session.get(Track, track_id)
            assert track.status == TrackStatus.PENDING_ENRICHMENT

    async def test_invalid_skipped(
        self, redis, db_sessionmaker, stub_fingerprinter, stub_matcher, clock,
    ) -> None:
        playlist_id = await _seed_playlist(db_sessionmaker)
        track_id, _ = await _seed_track(db_sessionmaker, playlist_id=playlist_id)
        worker = _make_worker(
            redis,
            stub_fingerprinter=stub_fingerprinter,
            stub_matcher=stub_matcher,
            sessionmaker=db_sessionmaker,
            clock=clock,
        )
        await worker.handle(make_validation_completed(track_id=track_id, valid=False))

        async with db_sessionmaker() as session:
            track = await session.get(Track, track_id)
            assert track.status == TrackStatus.PENDING_ENRICHMENT


# ---------------------------------------------------------------- no duplicates

class TestNoDuplicate:

    async def test_first_track_inserts_fingerprint_kept_true(
        self, redis, db_sessionmaker, stub_fingerprinter, stub_matcher, clock, tmp_path,
    ) -> None:
        playlist_id = await _seed_playlist(db_sessionmaker)
        track_id, _ = await _seed_track(
            db_sessionmaker, playlist_id=playlist_id,
            file_path=str(tmp_path / "a.flac"),
        )
        stub_fingerprinter.register(tmp_path / "a.flac", fingerprint="FP_A")

        worker = _make_worker(
            redis,
            stub_fingerprinter=stub_fingerprinter,
            stub_matcher=stub_matcher,
            sessionmaker=db_sessionmaker,
            clock=clock,
        )
        await worker.handle(make_validation_completed(track_id=track_id, stage=1))

        # Fingerprint row inserted, no duplicate, status FINGERPRINTED.
        async with db_sessionmaker() as session:
            fp = (
                await session.execute(
                    select(Fingerprint).where(Fingerprint.track_id == track_id)
                )
            ).scalar_one()
            assert fp.chromaprint_hash == "FP_A"
            assert fp.duplicate_of_track_id is None

            track = await session.get(Track, track_id)
            assert track.status == TrackStatus.FINGERPRINTED

        # Event emitted with kept=True.
        entries = await redis.xrange("queue:fingerprint.completed")
        assert len(entries) == 1
        parsed = parse_event("fingerprint.completed", entries[0][1]["payload"])
        assert isinstance(parsed, FingerprintCompleted)
        assert parsed.kept is True
        assert parsed.duplicate_of_track_id is None

    async def test_distant_durations_not_duplicates(
        self, redis, db_sessionmaker, stub_fingerprinter, stub_matcher, clock, tmp_path,
    ) -> None:
        """High Chromaprint similarity but +5s duration → not a duplicate."""
        playlist_id = await _seed_playlist(db_sessionmaker)
        existing_track_id, _ = await _seed_track(
            db_sessionmaker, playlist_id=playlist_id,
            artist="Same", title="Same Title (Extended Mix)",
            duration_ms=300_000,
            uploader="up1", file_path=str(tmp_path / "existing.flac"),
        )
        await _seed_fingerprint(
            db_sessionmaker, track_id=existing_track_id,
            chromaprint_hash="FP_EXISTING", duration_ms=300_000,
        )

        # New track 6 s longer.
        new_track_id, _ = await _seed_track(
            db_sessionmaker, playlist_id=playlist_id,
            artist="Same", title="Same Title (Extended Mix)",
            duration_ms=306_000,
            uploader="up2", file_path=str(tmp_path / "new.flac"),
        )
        stub_fingerprinter.register(tmp_path / "new.flac", fingerprint="FP_NEW")
        # Even with similarity 0.99, distance > 2s blocks duplicate decision.
        stub_matcher.register("FP_NEW", "FP_EXISTING", 0.99)

        worker = _make_worker(
            redis,
            stub_fingerprinter=stub_fingerprinter,
            stub_matcher=stub_matcher,
            sessionmaker=db_sessionmaker,
            clock=clock,
        )

        # The 6 s gap is OUTSIDE the ±2 s duration window the dup-candidate
        # query uses, so the existing row is filtered out of the SQL too.
        # Either way: new track gets a fresh fingerprint, kept=True.
        await worker.handle(make_validation_completed(track_id=new_track_id, stage=1))

        async with db_sessionmaker() as session:
            new_fp = (
                await session.execute(
                    select(Fingerprint).where(Fingerprint.track_id == new_track_id)
                )
            ).scalar_one()
            assert new_fp.duplicate_of_track_id is None


# ---------------------------------------------------------------- duplicate: existing keeper

class TestDuplicateExistingKeeper:

    async def test_new_is_loser_archives_new(
        self, redis, db_sessionmaker, stub_fingerprinter, stub_matcher, clock, tmp_path,
    ) -> None:
        """Existing FLAC + new MP3 320 with same artist/title/duration → MP3
        is the loser (codec). New row gets duplicate_of_track_id = existing."""
        playlist_id = await _seed_playlist(db_sessionmaker)
        existing_track_id, _ = await _seed_track(
            db_sessionmaker, playlist_id=playlist_id,
            artist="Artist", title="Title (Extended Mix)",
            duration_ms=300_000,
            codec="flac", bitrate=None,
            uploader="up1", filename="Artist - Title.flac",
            file_path=str(tmp_path / "existing.flac"),
        )
        await _seed_fingerprint(
            db_sessionmaker, track_id=existing_track_id,
            chromaprint_hash="FP_EXISTING", duration_ms=300_000,
        )

        new_file = tmp_path / "new.mp3"
        new_file.write_bytes(b"mp3 bytes")
        new_track_id, _ = await _seed_track(
            db_sessionmaker, playlist_id=playlist_id,
            artist="Artist", title="Title (Extended Mix)",
            duration_ms=300_500,
            codec="mp3", bitrate=320,
            uploader="up2", filename="Artist - Title.mp3",
            file_path=str(new_file),
        )
        stub_fingerprinter.register(new_file, fingerprint="FP_NEW")
        stub_matcher.register("FP_NEW", "FP_EXISTING", 0.95)

        archive_dir = tmp_path / "archive"
        worker = _make_worker(
            redis,
            stub_fingerprinter=stub_fingerprinter,
            stub_matcher=stub_matcher,
            sessionmaker=db_sessionmaker,
            clock=clock,
            archive_dir=archive_dir,
        )
        await worker.handle(make_validation_completed(track_id=new_track_id, stage=1))

        async with db_sessionmaker() as session:
            new_fp = (
                await session.execute(
                    select(Fingerprint).where(Fingerprint.track_id == new_track_id)
                )
            ).scalar_one()
            assert new_fp.duplicate_of_track_id == existing_track_id

            new_dl = (
                await session.execute(
                    select(Download).where(Download.track_id == new_track_id)
                )
            ).scalar_one()
            assert new_dl.archived_at is not None
            assert new_dl.delete_after is not None

        assert (archive_dir / "new.mp3").exists()
        assert not new_file.exists()  # moved

        entries = await redis.xrange("queue:fingerprint.completed")
        parsed = parse_event("fingerprint.completed", entries[0][1]["payload"])
        assert parsed.kept is False
        assert parsed.duplicate_of_track_id == existing_track_id


# ---------------------------------------------------------------- duplicate: new keeper

class TestDuplicateNewKeeper:

    async def test_existing_is_loser_demotes_existing(
        self, redis, db_sessionmaker, stub_fingerprinter, stub_matcher, clock, tmp_path,
    ) -> None:
        """Existing MP3 + new FLAC → FLAC wins. Existing fingerprint row
        gains duplicate_of_track_id = new; existing download is archived."""
        playlist_id = await _seed_playlist(db_sessionmaker)

        existing_file = tmp_path / "existing.mp3"
        existing_file.write_bytes(b"mp3")
        existing_track_id, _ = await _seed_track(
            db_sessionmaker, playlist_id=playlist_id,
            artist="Artist", title="Title (Extended Mix)",
            duration_ms=300_000,
            codec="mp3", bitrate=320,
            uploader="up1", filename="Artist - Title.mp3",
            file_path=str(existing_file),
        )
        await _seed_fingerprint(
            db_sessionmaker, track_id=existing_track_id,
            chromaprint_hash="FP_EXISTING", duration_ms=300_000,
        )

        new_file = tmp_path / "new.flac"
        new_file.write_bytes(b"flac")
        new_track_id, _ = await _seed_track(
            db_sessionmaker, playlist_id=playlist_id,
            artist="Artist", title="Title (Extended Mix)",
            duration_ms=300_500,
            codec="flac", bitrate=None,
            uploader="up2", filename="Artist - Title.flac",
            file_path=str(new_file),
        )
        stub_fingerprinter.register(new_file, fingerprint="FP_NEW")
        stub_matcher.register("FP_NEW", "FP_EXISTING", 0.95)

        archive_dir = tmp_path / "archive"
        worker = _make_worker(
            redis,
            stub_fingerprinter=stub_fingerprinter,
            stub_matcher=stub_matcher,
            sessionmaker=db_sessionmaker,
            clock=clock,
            archive_dir=archive_dir,
        )
        await worker.handle(make_validation_completed(track_id=new_track_id, stage=1))

        async with db_sessionmaker() as session:
            new_fp = (
                await session.execute(
                    select(Fingerprint).where(Fingerprint.track_id == new_track_id)
                )
            ).scalar_one()
            # new is the keeper — no duplicate_of pointer.
            assert new_fp.duplicate_of_track_id is None

            old_fp = (
                await session.execute(
                    select(Fingerprint).where(Fingerprint.track_id == existing_track_id)
                )
            ).scalar_one()
            # Existing demoted.
            assert old_fp.duplicate_of_track_id == new_track_id

            existing_dl = (
                await session.execute(
                    select(Download).where(Download.track_id == existing_track_id)
                )
            ).scalar_one()
            assert existing_dl.archived_at is not None

        # Existing file moved to archive.
        assert (archive_dir / "existing.mp3").exists()
        assert not existing_file.exists()

        # New track's event says kept=True.
        entries = await redis.xrange("queue:fingerprint.completed")
        parsed = parse_event("fingerprint.completed", entries[0][1]["payload"])
        assert parsed.kept is True
        assert parsed.duplicate_of_track_id is None


# ---------------------------------------------------------------- replay

class TestReplay:

    async def test_replay_does_not_re_run_fingerprint(
        self, redis, db_sessionmaker, stub_fingerprinter, stub_matcher, clock, tmp_path,
    ) -> None:
        playlist_id = await _seed_playlist(db_sessionmaker)
        track_id, _ = await _seed_track(
            db_sessionmaker, playlist_id=playlist_id,
            file_path=str(tmp_path / "x.flac"),
        )
        stub_fingerprinter.register(tmp_path / "x.flac", fingerprint="FP_ORIG")

        worker = _make_worker(
            redis,
            stub_fingerprinter=stub_fingerprinter,
            stub_matcher=stub_matcher,
            sessionmaker=db_sessionmaker,
            clock=clock,
        )
        event = make_validation_completed(track_id=track_id, stage=1)
        await worker.handle(event)

        # Now clear the stub fingerprinter — replay path shouldn't call it.
        stub_fingerprinter.by_path.clear()

        await worker.handle(event)

        # Still exactly one fingerprint row.
        async with db_sessionmaker() as session:
            fps = (
                await session.execute(
                    select(Fingerprint).where(Fingerprint.track_id == track_id)
                )
            ).scalars().all()
            assert len(fps) == 1

        # Both emissions carry the same event_id.
        entries = await redis.xrange("queue:fingerprint.completed")
        payloads = [parse_event("fingerprint.completed", e[1]["payload"]) for e in entries]
        assert all(p.event_id == derive_event_id(event.event_id) for p in payloads)

    async def test_replay_does_not_regress_status(
        self, redis, db_sessionmaker, stub_fingerprinter, stub_matcher, clock, tmp_path,
    ) -> None:
        playlist_id = await _seed_playlist(db_sessionmaker)
        track_id, _ = await _seed_track(
            db_sessionmaker, playlist_id=playlist_id,
            file_path=str(tmp_path / "x.flac"),
        )
        stub_fingerprinter.register(tmp_path / "x.flac", fingerprint="FP_ORIG")

        worker = _make_worker(
            redis,
            stub_fingerprinter=stub_fingerprinter,
            stub_matcher=stub_matcher,
            sessionmaker=db_sessionmaker,
            clock=clock,
        )
        event = make_validation_completed(track_id=track_id, stage=1)
        await worker.handle(event)

        # Manually advance.
        async with db_sessionmaker() as session:
            track = await session.get(Track, track_id)
            track.status = TrackStatus.EXPORTED
            await session.commit()

        await worker.handle(event)

        async with db_sessionmaker() as session:
            track = await session.get(Track, track_id)
            assert track.status == TrackStatus.EXPORTED


# ---------------------------------------------------------------- lookup errors

class TestLookupErrors:

    async def test_missing_track_raises_lookup_error(
        self, redis, db_sessionmaker, stub_fingerprinter, stub_matcher, clock,
    ) -> None:
        worker = _make_worker(
            redis,
            stub_fingerprinter=stub_fingerprinter,
            stub_matcher=stub_matcher,
            sessionmaker=db_sessionmaker,
            clock=clock,
        )
        with pytest.raises(LookupError):
            await worker.handle(make_validation_completed(track_id=uuid4()))

    async def test_missing_download_raises_lookup_error(
        self, redis, db_sessionmaker, stub_fingerprinter, stub_matcher, clock,
    ) -> None:
        playlist_id = await _seed_playlist(db_sessionmaker)
        async with db_sessionmaker() as session:
            track = Track(
                playlist_id=playlist_id, artist="A", title="T",
                duration_ms=240_000, spotify_uri="spotify:track:1",
                status=TrackStatus.PENDING_ENRICHMENT,
            )
            session.add(track)
            await session.commit()
            track_id = track.id

        worker = _make_worker(
            redis,
            stub_fingerprinter=stub_fingerprinter,
            stub_matcher=stub_matcher,
            sessionmaker=db_sessionmaker,
            clock=clock,
        )
        with pytest.raises(LookupError):
            await worker.handle(make_validation_completed(track_id=track_id))

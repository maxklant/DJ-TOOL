"""export-worker — handle() flow."""
from __future__ import annotations

import shutil
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.worker import (
    EXPORT_NAMESPACE,
    ExportWorker,
    FingerprintTimeoutError,
    derive_event_id,
)
from db.enums import TrackStatus
from db.models import (
    Candidate,
    Download,
    Fingerprint,
    Playlist,
    Track,
)
from shared.queue.events import (
    LibraryExported,
    parse_event,
)

from tests.conftest import make_metadata_enriched


# ---------------------------------------------------------------- helpers

async def _seed_playlist(sessionmaker, *, name: str = "P") -> UUID:
    async with sessionmaker() as session:
        playlist = Playlist(
            spotify_id=f"sp_{uuid4().hex[:8]}", name=name, checksum="c"
        )
        session.add(playlist)
        await session.commit()
        return playlist.id


async def _seed_pipeline(
    sessionmaker,
    *,
    playlist_id: UUID,
    artist: str = "ArtistA",
    title: str = "TitleA",
    file_path: str,
    status: TrackStatus = TrackStatus.FINGERPRINTED,
    fingerprint_hash: str = "FP_X",
    duplicate_of: UUID | None = None,
) -> UUID:
    """Seed track + download + candidate + fingerprint, return track_id."""
    async with sessionmaker() as session:
        track = Track(
            playlist_id=playlist_id,
            artist=artist,
            title=title,
            duration_ms=240_000,
            spotify_uri=f"spotify:track:{uuid4().hex[:6]}",
            status=status,
        )
        session.add(track)
        await session.flush()
        candidate = Candidate(
            track_id=track.id,
            uploader="u", filename="x.flac",
            score=100, confidence=1.0,
        )
        session.add(candidate)
        await session.flush()
        download = Download(
            track_id=track.id,
            candidate_id=candidate.id,
            file_path=file_path,
            filesize=1024,
            hash_sha256="abc",
            status="completed",
        )
        session.add(download)
        fp = Fingerprint(
            track_id=track.id,
            chromaprint_hash=fingerprint_hash,
            duration_ms=240_000,
            duplicate_of_track_id=duplicate_of,
        )
        session.add(fp)
        await session.commit()
        return track.id


def _make_worker(
    redis,
    *,
    export_root: Path,
    sessionmaker,
    clock,
    poll_timeout_s: float = 2.0,
    poll_interval_s: float = 0.05,
) -> ExportWorker:
    return ExportWorker(
        redis,
        export_root=export_root,
        sessionmaker=sessionmaker,
        now=clock,
        poll_timeout_s=poll_timeout_s,
        poll_interval_s=poll_interval_s,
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

    def test_uses_export_namespace(self) -> None:
        import uuid as uuid_mod

        input_id = uuid4()
        expected = uuid_mod.uuid5(
            EXPORT_NAMESPACE, f"library.exported:{input_id}"
        )
        assert derive_event_id(input_id) == expected


# ---------------------------------------------------------------- happy path

class TestHappyPath:

    async def test_copies_file_to_export_layout(
        self, redis, db_sessionmaker, clock, audio_fixtures, tmp_path,
    ) -> None:
        playlist_id = await _seed_playlist(db_sessionmaker, name="EDM Workout")

        source = tmp_path / "source.flac"
        shutil.copyfile(audio_fixtures.clean_flac, source)

        track_id = await _seed_pipeline(
            db_sessionmaker, playlist_id=playlist_id,
            artist="Artist", title="My Track",
            file_path=str(source),
            status=TrackStatus.FINGERPRINTED,
        )

        export_root = tmp_path / "export"
        worker = _make_worker(
            redis, export_root=export_root,
            sessionmaker=db_sessionmaker, clock=clock,
        )
        await worker.handle(make_metadata_enriched(track_id=track_id))

        dest = export_root / "EDM Workout" / "Artist - My Track.flac"
        assert dest.exists()
        # Copy by default: source still present.
        assert source.exists()

    async def test_advances_status_to_exported(
        self, redis, db_sessionmaker, clock, audio_fixtures, tmp_path,
    ) -> None:
        playlist_id = await _seed_playlist(db_sessionmaker)
        source = tmp_path / "source.flac"
        shutil.copyfile(audio_fixtures.clean_flac, source)
        track_id = await _seed_pipeline(
            db_sessionmaker, playlist_id=playlist_id,
            file_path=str(source), status=TrackStatus.FINGERPRINTED,
        )
        worker = _make_worker(
            redis, export_root=tmp_path / "export",
            sessionmaker=db_sessionmaker, clock=clock,
        )
        await worker.handle(make_metadata_enriched(track_id=track_id))

        async with db_sessionmaker() as session:
            track = await session.get(Track, track_id)
            assert track.status == TrackStatus.EXPORTED

    async def test_emits_library_exported(
        self, redis, db_sessionmaker, clock, audio_fixtures, tmp_path,
    ) -> None:
        playlist_id = await _seed_playlist(db_sessionmaker, name="EDM Workout")
        source = tmp_path / "source.flac"
        shutil.copyfile(audio_fixtures.clean_flac, source)
        track_id = await _seed_pipeline(
            db_sessionmaker, playlist_id=playlist_id,
            artist="Artist", title="MyTrack",
            file_path=str(source), status=TrackStatus.FINGERPRINTED,
        )

        export_root = tmp_path / "export"
        worker = _make_worker(
            redis, export_root=export_root,
            sessionmaker=db_sessionmaker, clock=clock,
        )
        event = make_metadata_enriched(track_id=track_id)
        await worker.handle(event)

        entries = await redis.xrange("queue:library.exported")
        assert len(entries) == 1
        parsed = parse_event("library.exported", entries[0][1]["payload"])
        assert isinstance(parsed, LibraryExported)
        assert parsed.track_id == track_id
        assert parsed.export_path.endswith("Artist - MyTrack.flac")
        # Path includes the playlist folder.
        assert "EDM Workout" in parsed.export_path
        assert parsed.event_id == derive_event_id(event.event_id)


# ---------------------------------------------------------------- tag embedding

class TestTagEmbedding:

    async def test_artist_and_title_embedded_in_exported_file(
        self, redis, db_sessionmaker, clock, audio_fixtures, tmp_path,
    ) -> None:
        playlist_id = await _seed_playlist(db_sessionmaker)
        source = tmp_path / "source.flac"
        shutil.copyfile(audio_fixtures.clean_flac, source)
        track_id = await _seed_pipeline(
            db_sessionmaker, playlist_id=playlist_id,
            artist="Daft Punk", title="One More Time",
            file_path=str(source), status=TrackStatus.FINGERPRINTED,
        )
        export_root = tmp_path / "export"
        worker = _make_worker(
            redis, export_root=export_root,
            sessionmaker=db_sessionmaker, clock=clock,
        )
        await worker.handle(make_metadata_enriched(track_id=track_id))

        from mutagen.flac import FLAC
        # Tags are embedded into the SOURCE file (then copied to dest).
        audio = FLAC(source)
        assert audio["ARTIST"][0] == "Daft Punk"
        assert audio["TITLE"][0] == "One More Time"


# ---------------------------------------------------------------- duplicates

class TestDuplicates:

    async def test_loser_is_skipped(
        self, redis, db_sessionmaker, clock, audio_fixtures, tmp_path,
    ) -> None:
        playlist_id = await _seed_playlist(db_sessionmaker)

        # Existing keeper (its own track row).
        keeper_source = tmp_path / "keeper.flac"
        shutil.copyfile(audio_fixtures.clean_flac, keeper_source)
        keeper_id = await _seed_pipeline(
            db_sessionmaker, playlist_id=playlist_id,
            artist="A", title="Keeper",
            file_path=str(keeper_source),
            status=TrackStatus.FINGERPRINTED,
            fingerprint_hash="FP_KEEPER",
        )

        # Loser track.
        loser_source = tmp_path / "loser.flac"
        shutil.copyfile(audio_fixtures.clean_flac, loser_source)
        loser_id = await _seed_pipeline(
            db_sessionmaker, playlist_id=playlist_id,
            artist="A", title="Loser",
            file_path=str(loser_source),
            status=TrackStatus.FINGERPRINTED,
            fingerprint_hash="FP_LOSER",
            duplicate_of=keeper_id,
        )

        export_root = tmp_path / "export"
        worker = _make_worker(
            redis, export_root=export_root,
            sessionmaker=db_sessionmaker, clock=clock,
        )
        await worker.handle(make_metadata_enriched(track_id=loser_id))

        # Audio file was NOT written, no emission, status unchanged. The
        # playlist folder DOES get created because the manifest refresh
        # writes MISSING.txt there even for skip-duplicate events.
        assert not (export_root / "P" / "A - Loser.flac").exists()
        entries = await redis.xrange("queue:library.exported")
        assert entries == []
        async with db_sessionmaker() as session:
            track = await session.get(Track, loser_id)
            assert track.status == TrackStatus.FINGERPRINTED


# ---------------------------------------------------------------- timeout

class TestFingerprintTimeout:

    async def test_raises_when_fingerprint_never_appears(
        self, redis, db_sessionmaker, clock, audio_fixtures, tmp_path,
    ) -> None:
        playlist_id = await _seed_playlist(db_sessionmaker)
        source = tmp_path / "source.flac"
        shutil.copyfile(audio_fixtures.clean_flac, source)

        # Seed pipeline but DELETE the Fingerprint row to simulate the race.
        async with db_sessionmaker() as session:
            track = Track(
                playlist_id=playlist_id,
                artist="A", title="T", duration_ms=240_000,
                spotify_uri="spotify:track:nofp",
                status=TrackStatus.FINGERPRINTED,
            )
            session.add(track)
            await session.flush()
            candidate = Candidate(
                track_id=track.id, uploader="u", filename="x.flac",
                score=100, confidence=1.0,
            )
            session.add(candidate)
            await session.flush()
            session.add(
                Download(
                    track_id=track.id, candidate_id=candidate.id,
                    file_path=str(source), filesize=1024,
                    hash_sha256="abc", status="completed",
                )
            )
            await session.commit()
            track_id = track.id

        worker = _make_worker(
            redis,
            export_root=tmp_path / "export",
            sessionmaker=db_sessionmaker,
            clock=clock,
            poll_timeout_s=0.2,  # tight timeout for the test
            poll_interval_s=0.05,
        )
        with pytest.raises(FingerprintTimeoutError):
            await worker.handle(make_metadata_enriched(track_id=track_id))


# ---------------------------------------------------------------- replay

class TestReplay:

    async def test_replay_does_not_re_copy(
        self, redis, db_sessionmaker, clock, audio_fixtures, tmp_path,
    ) -> None:
        playlist_id = await _seed_playlist(db_sessionmaker)
        source = tmp_path / "source.flac"
        shutil.copyfile(audio_fixtures.clean_flac, source)
        track_id = await _seed_pipeline(
            db_sessionmaker, playlist_id=playlist_id,
            artist="A", title="T",
            file_path=str(source),
            status=TrackStatus.FINGERPRINTED,
        )

        export_root = tmp_path / "export"
        worker = _make_worker(
            redis, export_root=export_root,
            sessionmaker=db_sessionmaker, clock=clock,
        )
        event = make_metadata_enriched(track_id=track_id)
        await worker.handle(event)

        # Delete the source file. Replay must NOT try to re-copy.
        dest = export_root / "P" / "A - T.flac"
        assert dest.exists()
        source.unlink()
        # Re-set status (the worker advanced it to EXPORTED on first run).
        async with db_sessionmaker() as session:
            track = await session.get(Track, track_id)
            assert track.status == TrackStatus.EXPORTED

        await worker.handle(event)  # should re-emit without crashing

        entries = await redis.xrange("queue:library.exported")
        # Two emissions, same event_id both times.
        payloads = [parse_event("library.exported", e[1]["payload"]) for e in entries]
        assert len(payloads) == 2
        assert all(p.event_id == derive_event_id(event.event_id) for p in payloads)


# ---------------------------------------------------------------- lookup errors

class TestLookupErrors:

    async def test_missing_track_raises(
        self, redis, db_sessionmaker, clock, tmp_path,
    ) -> None:
        worker = _make_worker(
            redis, export_root=tmp_path / "export",
            sessionmaker=db_sessionmaker, clock=clock,
        )
        with pytest.raises(LookupError):
            await worker.handle(make_metadata_enriched(track_id=uuid4()))

    async def test_missing_download_raises(
        self, redis, db_sessionmaker, clock, tmp_path,
    ) -> None:
        playlist_id = await _seed_playlist(db_sessionmaker)
        async with db_sessionmaker() as session:
            track = Track(
                playlist_id=playlist_id,
                artist="A", title="T", duration_ms=240_000,
                spotify_uri="spotify:track:nodl",
                status=TrackStatus.FINGERPRINTED,
            )
            session.add(track)
            await session.commit()
            track_id = track.id

        worker = _make_worker(
            redis, export_root=tmp_path / "export",
            sessionmaker=db_sessionmaker, clock=clock,
        )
        with pytest.raises(LookupError):
            await worker.handle(make_metadata_enriched(track_id=track_id))

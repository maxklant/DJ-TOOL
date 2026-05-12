"""metadata-worker — handle() flow with stub detectors and a real DB."""
from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID, uuid4

import numpy as np
import pytest
from sqlalchemy import select

from app.worker import (
    METADATA_NAMESPACE,
    MetadataWorker,
    derive_event_id,
)
from db.enums import TrackStatus
from db.models import Candidate, Download, Playlist, Track
from shared.queue.events import MetadataEnriched, ValidationCompleted, parse_event

from tests.conftest import make_validation_completed


# ---------------------------------------------------------------- helpers

async def _seed_track(
    sessionmaker,
    *,
    status: TrackStatus = TrackStatus.PENDING_ENRICHMENT,
    file_path: str,
) -> UUID:
    async with sessionmaker() as session:
        playlist = Playlist(spotify_id=f"sp_{uuid4().hex[:8]}", name="P", checksum="c")
        session.add(playlist)
        await session.flush()
        track = Track(
            playlist_id=playlist.id,
            artist="A", title="T",
            duration_ms=240_000,
            spotify_uri="spotify:track:1",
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
        await session.commit()
        return track.id


def _make_worker(
    redis,
    *,
    stub_bpm_detector,
    stub_key_detector,
    stub_audio_reader,
    sessionmaker,
    clock,
    waveform_dir: Path,
) -> MetadataWorker:
    return MetadataWorker(
        redis,
        bpm_detector=stub_bpm_detector,
        key_detector=stub_key_detector,
        audio_reader=stub_audio_reader,
        waveform_dir=waveform_dir,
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

    def test_uses_metadata_namespace(self) -> None:
        import uuid as uuid_mod

        input_id = uuid4()
        expected = uuid_mod.uuid5(
            METADATA_NAMESPACE, f"metadata.enriched:{input_id}"
        )
        assert derive_event_id(input_id) == expected


# ---------------------------------------------------------------- filter

class TestFilter:

    async def test_stage1_valid_not_suspicious_processed(
        self, redis, db_sessionmaker, stub_bpm_detector, stub_key_detector,
        stub_audio_reader, clock, audio_fixtures, tmp_path,
    ) -> None:
        flac = tmp_path / "x.flac"
        shutil.copyfile(audio_fixtures.clean_flac, flac)
        track_id = await _seed_track(db_sessionmaker, file_path=str(flac))
        stub_bpm_detector.register(flac, bpm=128.0)
        stub_key_detector.register(flac, pitch="C", mode="major")
        stub_audio_reader.register(
            flac, samples=np.array([0.0, 0.5, -0.5], dtype=np.float32), sample_rate=44_100
        )

        worker = _make_worker(
            redis,
            stub_bpm_detector=stub_bpm_detector,
            stub_key_detector=stub_key_detector,
            stub_audio_reader=stub_audio_reader,
            sessionmaker=db_sessionmaker,
            clock=clock,
            waveform_dir=tmp_path / "waveforms",
        )
        event = make_validation_completed(track_id=track_id, stage=1, valid=True, suspicious=False)
        await worker.handle(event)

        async with db_sessionmaker() as session:
            track = await session.get(Track, track_id)
            assert track.status == TrackStatus.ENRICHING

    async def test_stage1_suspicious_skipped(
        self, redis, db_sessionmaker, stub_bpm_detector, stub_key_detector,
        stub_audio_reader, clock, tmp_path,
    ) -> None:
        track_id = await _seed_track(db_sessionmaker, file_path=str(tmp_path / "x.flac"))
        worker = _make_worker(
            redis,
            stub_bpm_detector=stub_bpm_detector,
            stub_key_detector=stub_key_detector,
            stub_audio_reader=stub_audio_reader,
            sessionmaker=db_sessionmaker,
            clock=clock,
            waveform_dir=tmp_path / "waveforms",
        )
        event = make_validation_completed(track_id=track_id, stage=1, valid=True, suspicious=True)
        await worker.handle(event)

        async with db_sessionmaker() as session:
            track = await session.get(Track, track_id)
            # Status unchanged (still PENDING_ENRICHMENT).
            assert track.status == TrackStatus.PENDING_ENRICHMENT

    async def test_stage1_invalid_skipped(
        self, redis, db_sessionmaker, stub_bpm_detector, stub_key_detector,
        stub_audio_reader, clock, tmp_path,
    ) -> None:
        track_id = await _seed_track(db_sessionmaker, file_path=str(tmp_path / "x.flac"))
        worker = _make_worker(
            redis,
            stub_bpm_detector=stub_bpm_detector,
            stub_key_detector=stub_key_detector,
            stub_audio_reader=stub_audio_reader,
            sessionmaker=db_sessionmaker,
            clock=clock,
            waveform_dir=tmp_path / "waveforms",
        )
        event = make_validation_completed(track_id=track_id, stage=1, valid=False, suspicious=False)
        await worker.handle(event)

        async with db_sessionmaker() as session:
            track = await session.get(Track, track_id)
            assert track.status == TrackStatus.PENDING_ENRICHMENT

    async def test_stage2_valid_processed(
        self, redis, db_sessionmaker, stub_bpm_detector, stub_key_detector,
        stub_audio_reader, clock, audio_fixtures, tmp_path,
    ) -> None:
        flac = tmp_path / "x.flac"
        shutil.copyfile(audio_fixtures.clean_flac, flac)
        track_id = await _seed_track(db_sessionmaker, file_path=str(flac))
        stub_bpm_detector.register(flac, bpm=130.0)
        stub_key_detector.register(flac, pitch="A", mode="minor")
        stub_audio_reader.register(
            flac, samples=np.array([0.0, 0.5], dtype=np.float32), sample_rate=44_100
        )

        worker = _make_worker(
            redis,
            stub_bpm_detector=stub_bpm_detector,
            stub_key_detector=stub_key_detector,
            stub_audio_reader=stub_audio_reader,
            sessionmaker=db_sessionmaker,
            clock=clock,
            waveform_dir=tmp_path / "waveforms",
        )
        event = make_validation_completed(track_id=track_id, stage=2, valid=True, suspicious=False)
        await worker.handle(event)

        async with db_sessionmaker() as session:
            track = await session.get(Track, track_id)
            assert track.status == TrackStatus.ENRICHING


# ---------------------------------------------------------------- emission

class TestEmission:

    async def test_emits_metadata_enriched(
        self, redis, db_sessionmaker, stub_bpm_detector, stub_key_detector,
        stub_audio_reader, clock, audio_fixtures, tmp_path,
    ) -> None:
        flac = tmp_path / "x.flac"
        shutil.copyfile(audio_fixtures.clean_flac, flac)
        track_id = await _seed_track(db_sessionmaker, file_path=str(flac))
        stub_bpm_detector.register(flac, bpm=128.0)
        stub_key_detector.register(flac, pitch="C", mode="major")
        stub_audio_reader.register(
            flac, samples=np.array([0.0, 0.5, -0.5], dtype=np.float32), sample_rate=44_100
        )

        worker = _make_worker(
            redis,
            stub_bpm_detector=stub_bpm_detector,
            stub_key_detector=stub_key_detector,
            stub_audio_reader=stub_audio_reader,
            sessionmaker=db_sessionmaker,
            clock=clock,
            waveform_dir=tmp_path / "waveforms",
        )
        event = make_validation_completed(track_id=track_id, stage=1)
        await worker.handle(event)

        entries = await redis.xrange("queue:metadata.enriched")
        assert len(entries) == 1
        _, fields = entries[0]
        parsed = parse_event("metadata.enriched", fields["payload"])
        assert isinstance(parsed, MetadataEnriched)
        assert parsed.track_id == track_id
        assert parsed.bpm == pytest.approx(128.0)
        assert parsed.camelot_key == "8B"
        assert parsed.lane == "cold"
        assert parsed.emitter == "metadata-worker"
        assert parsed.waveform_generated is True
        # Event_id derived deterministically from the input.
        assert parsed.event_id == derive_event_id(event.event_id)

    async def test_writes_peaks_file(
        self, redis, db_sessionmaker, stub_bpm_detector, stub_key_detector,
        stub_audio_reader, clock, audio_fixtures, tmp_path,
    ) -> None:
        flac = tmp_path / "x.flac"
        shutil.copyfile(audio_fixtures.clean_flac, flac)
        track_id = await _seed_track(db_sessionmaker, file_path=str(flac))
        stub_bpm_detector.register(flac, bpm=128.0)
        stub_key_detector.register(flac, pitch="C", mode="major")
        samples = np.array([-0.5, 0.5, 0.1, -0.3, 0.0], dtype=np.float32)
        stub_audio_reader.register(flac, samples=samples, sample_rate=44_100)

        waveform_dir = tmp_path / "waveforms"
        worker = _make_worker(
            redis,
            stub_bpm_detector=stub_bpm_detector,
            stub_key_detector=stub_key_detector,
            stub_audio_reader=stub_audio_reader,
            sessionmaker=db_sessionmaker,
            clock=clock,
            waveform_dir=waveform_dir,
        )
        event = make_validation_completed(track_id=track_id, stage=1)
        await worker.handle(event)

        peaks_path = waveform_dir / f"{track_id}.json"
        assert peaks_path.exists()
        loaded = json.loads(peaks_path.read_text(encoding="utf-8"))
        assert loaded["version"] == 2
        assert loaded["sample_rate"] == 44_100


# ---------------------------------------------------------------- tag embedding

class TestTagEmbedding:

    async def test_embeds_bpm_and_key_into_file(
        self, redis, db_sessionmaker, stub_bpm_detector, stub_key_detector,
        stub_audio_reader, clock, audio_fixtures, tmp_path,
    ) -> None:
        flac = tmp_path / "x.flac"
        shutil.copyfile(audio_fixtures.clean_flac, flac)
        track_id = await _seed_track(db_sessionmaker, file_path=str(flac))
        stub_bpm_detector.register(flac, bpm=125.5)
        stub_key_detector.register(flac, pitch="D", mode="minor")
        stub_audio_reader.register(
            flac, samples=np.array([0.0], dtype=np.float32), sample_rate=44_100
        )

        worker = _make_worker(
            redis,
            stub_bpm_detector=stub_bpm_detector,
            stub_key_detector=stub_key_detector,
            stub_audio_reader=stub_audio_reader,
            sessionmaker=db_sessionmaker,
            clock=clock,
            waveform_dir=tmp_path / "waveforms",
        )
        await worker.handle(make_validation_completed(track_id=track_id))

        from app.tag_writer import read_existing_tags
        existing = read_existing_tags(flac)
        assert existing.bpm == pytest.approx(125.5)
        assert existing.camelot_key == "7A"  # D minor


# ---------------------------------------------------------------- replay

class TestReplay:

    async def test_replay_does_not_re_run_dsp(
        self, redis, db_sessionmaker, stub_bpm_detector, stub_key_detector,
        stub_audio_reader, clock, audio_fixtures, tmp_path,
    ) -> None:
        flac = tmp_path / "x.flac"
        shutil.copyfile(audio_fixtures.clean_flac, flac)
        track_id = await _seed_track(db_sessionmaker, file_path=str(flac))
        stub_bpm_detector.register(flac, bpm=128.0)
        stub_key_detector.register(flac, pitch="C", mode="major")
        stub_audio_reader.register(
            flac, samples=np.array([0.0], dtype=np.float32), sample_rate=44_100
        )

        worker = _make_worker(
            redis,
            stub_bpm_detector=stub_bpm_detector,
            stub_key_detector=stub_key_detector,
            stub_audio_reader=stub_audio_reader,
            sessionmaker=db_sessionmaker,
            clock=clock,
            waveform_dir=tmp_path / "waveforms",
        )
        event = make_validation_completed(track_id=track_id)
        await worker.handle(event)

        # Now make the DSP calls fail loudly on replay — they shouldn't run.
        from dataclasses import replace
        stub_bpm_detector.by_path.clear()
        stub_key_detector.by_path.clear()
        stub_audio_reader.by_path.clear()

        # Re-handle the same event. Replay path reads tags from disk.
        await worker.handle(event)

        # Two emissions (BaseWorker.publish is idempotent on event_id but
        # raw stream xrange shows both writes if the publisher doesn't
        # dedup). What matters: no exception, same event_id both times.
        entries = await redis.xrange("queue:metadata.enriched")
        assert len(entries) >= 1
        payloads = [parse_event("metadata.enriched", e[1]["payload"]) for e in entries]
        assert all(p.event_id == derive_event_id(event.event_id) for p in payloads)
        assert all(p.bpm == pytest.approx(128.0) for p in payloads)

    async def test_replay_does_not_regress_status(
        self, redis, db_sessionmaker, stub_bpm_detector, stub_key_detector,
        stub_audio_reader, clock, audio_fixtures, tmp_path,
    ) -> None:
        flac = tmp_path / "x.flac"
        shutil.copyfile(audio_fixtures.clean_flac, flac)
        track_id = await _seed_track(db_sessionmaker, file_path=str(flac))
        stub_bpm_detector.register(flac, bpm=128.0)
        stub_key_detector.register(flac, pitch="C", mode="major")
        stub_audio_reader.register(
            flac, samples=np.array([0.0], dtype=np.float32), sample_rate=44_100
        )

        worker = _make_worker(
            redis,
            stub_bpm_detector=stub_bpm_detector,
            stub_key_detector=stub_key_detector,
            stub_audio_reader=stub_audio_reader,
            sessionmaker=db_sessionmaker,
            clock=clock,
            waveform_dir=tmp_path / "waveforms",
        )
        event = make_validation_completed(track_id=track_id)
        await worker.handle(event)

        # Manually advance the track past ENRICHING (simulate fingerprint
        # advancing). Then replay — must not regress.
        async with db_sessionmaker() as session:
            track = await session.get(Track, track_id)
            track.status = TrackStatus.FINGERPRINTED
            await session.commit()

        await worker.handle(event)

        async with db_sessionmaker() as session:
            track = await session.get(Track, track_id)
            assert track.status == TrackStatus.FINGERPRINTED


# ---------------------------------------------------------------- lookup errors

class TestLookupErrors:

    async def test_missing_track_raises_lookup_error(
        self, redis, db_sessionmaker, stub_bpm_detector, stub_key_detector,
        stub_audio_reader, clock, tmp_path,
    ) -> None:
        worker = _make_worker(
            redis,
            stub_bpm_detector=stub_bpm_detector,
            stub_key_detector=stub_key_detector,
            stub_audio_reader=stub_audio_reader,
            sessionmaker=db_sessionmaker,
            clock=clock,
            waveform_dir=tmp_path / "waveforms",
        )
        event = make_validation_completed(track_id=uuid4(), stage=1)
        with pytest.raises(LookupError):
            await worker.handle(event)

    async def test_missing_download_raises_lookup_error(
        self, redis, db_sessionmaker, stub_bpm_detector, stub_key_detector,
        stub_audio_reader, clock, tmp_path,
    ) -> None:
        # Seed a track but no Download row.
        async with db_sessionmaker() as session:
            playlist = Playlist(spotify_id=f"sp_{uuid4().hex[:8]}", name="P", checksum="c")
            session.add(playlist)
            await session.flush()
            track = Track(
                playlist_id=playlist.id,
                artist="A", title="T",
                duration_ms=240_000, spotify_uri="spotify:track:1",
                status=TrackStatus.PENDING_ENRICHMENT,
            )
            session.add(track)
            await session.commit()
            track_id = track.id

        worker = _make_worker(
            redis,
            stub_bpm_detector=stub_bpm_detector,
            stub_key_detector=stub_key_detector,
            stub_audio_reader=stub_audio_reader,
            sessionmaker=db_sessionmaker,
            clock=clock,
            waveform_dir=tmp_path / "waveforms",
        )
        with pytest.raises(LookupError):
            await worker.handle(make_validation_completed(track_id=track_id))

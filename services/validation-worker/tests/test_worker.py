"""End-to-end tests for validation-worker Stage 1 + Stage 2.

Stage 1 tests use a StubAudioReader so the worker's DB+event plumbing is
the only thing exercised. Stage 2 tests do the same. Real audio is covered
in test_audio_io.py against the synthesized FLAC corpus.
"""
from __future__ import annotations

import json
import uuid
from pathlib import Path
from uuid import UUID, uuid4

import numpy as np
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.worker import (
    Stage1Worker,
    Stage2Worker,
    VALIDATION_NAMESPACE,
    derive_event_id,
)
from db.enums import TrackStatus
from db.models import Candidate, Download, Playlist, Track, Validation
from shared.queue.events import (
    ValidationCompleted,
    parse_event,
)
from shared.queue.publisher import EventPublisher
from shared.validation.models import AudioMetadata
from tests.conftest import (
    make_download_completed,
    make_validation_completed_stage1,
)


# ---------------------------------------------------------------- DB seeding

async def _seed_track(
    session: AsyncSession,
    *,
    duration_ms: int = 200_000,
    status: TrackStatus = TrackStatus.DOWNLOADED,
) -> Track:
    playlist = Playlist(
        spotify_id=f"pl_{uuid4().hex[:12]}",
        name="Test Playlist",
        checksum="seed",
    )
    session.add(playlist)
    await session.flush()
    track = Track(
        playlist_id=playlist.id,
        artist="Deadmau5",
        title="Strobe (Extended Mix)",
        duration_ms=duration_ms,
        spotify_uri=f"spotify:track:{uuid4().hex[:22]}",
        status=status,
    )
    session.add(track)
    await session.flush()
    await session.commit()
    return track


async def _seed_candidate(
    session: AsyncSession, *, track_id: UUID, filename: str = "song.flac"
) -> Candidate:
    c = Candidate(
        track_id=track_id,
        uploader="x",
        filename=filename,
        codec="flac",
        score=150,
        confidence=1.0,
        source="slskd",
    )
    session.add(c)
    await session.flush()
    await session.commit()
    return c


async def _seed_download(
    session: AsyncSession,
    *,
    track_id: UUID,
    candidate_id: UUID,
    file_path: str,
) -> Download:
    d = Download(
        track_id=track_id,
        candidate_id=candidate_id,
        file_path=file_path,
        hash_sha256="abc",
        filesize=1024,
        status="completed",
    )
    session.add(d)
    await session.flush()
    await session.commit()
    return d


# ---------------------------------------------------------------- audio helpers

def _wideband_signal(*, sr: int = 44_100, duration_s: float = 1.0) -> np.ndarray:
    rng = np.random.default_rng(1)
    return rng.standard_normal(int(sr * duration_s)).astype(np.float32) * 0.1


def _bandlimited_signal(
    *, cutoff_hz: int, sr: int = 44_100, duration_s: float = 1.0
) -> np.ndarray:
    rng = np.random.default_rng(1)
    n = int(sr * duration_s)
    raw = rng.standard_normal(n).astype(np.float64) * 0.1
    spectrum = np.fft.rfft(raw)
    bin_hz = sr / (2.0 * (spectrum.size - 1))
    cutoff_idx = int(round(cutoff_hz / bin_hz))
    spectrum[cutoff_idx:] *= 10.0 ** (-90.0 / 20.0)
    return np.fft.irfft(spectrum, n=n).astype(np.float32)


def _flac_metadata(*, duration_ms: int = 200_000) -> AudioMetadata:
    return AudioMetadata(
        codec="flac",
        bitrate_kbps=None,
        duration_ms=duration_ms,
        sample_rate=44_100,
        channels=2,
    )


# ============================================================================ #
# Event-id derivation                                                           #
# ============================================================================ #

class TestDeriveEventId:

    def test_deterministic(self) -> None:
        input_id = uuid4()
        a = derive_event_id(1, input_id)
        b = derive_event_id(1, input_id)
        assert a == b

    def test_stage_disambiguates(self) -> None:
        """Same input event_id, different stages → different output event_ids
        (Stage 1 and Stage 2 emissions are distinct on the wire)."""
        input_id = uuid4()
        s1 = derive_event_id(1, input_id)
        s2 = derive_event_id(2, input_id)
        assert s1 != s2

    def test_uses_uuid5_namespace(self) -> None:
        input_id = UUID("11111111-2222-3333-4444-555555555555")
        expected = uuid.uuid5(
            VALIDATION_NAMESPACE, f"validation.completed.s1:{input_id}"
        )
        assert derive_event_id(1, input_id) == expected


# ============================================================================ #
# Stage 1 worker                                                                #
# ============================================================================ #

@pytest.fixture
def stage1_worker(redis, clock, stub_audio_reader, db_sessionmaker):
    return Stage1Worker(
        redis,
        audio_reader=stub_audio_reader,
        sessionmaker=db_sessionmaker,
        now=clock,
        gear_backoff_seconds=0,
    )


class TestStage1Worker:

    async def test_clean_flac_advances_to_pending_enrichment(
        self, db_session, redis, stage1_worker, stub_audio_reader
    ):
        track = await _seed_track(db_session)
        cand = await _seed_candidate(db_session, track_id=track.id)
        path = Path("/lib/clean.flac")
        stub_audio_reader.register(
            path,
            metadata=_flac_metadata(),
            samples=_wideband_signal(duration_s=5.0),
            sample_rate=44_100,
        )
        event = make_download_completed(
            track_id=track.id, candidate_id=cand.id, path=str(path)
        )

        await stage1_worker.handle(event)

        await db_session.refresh(track)
        assert track.status == TrackStatus.PENDING_ENRICHMENT

        rows = (
            await db_session.execute(
                select(Validation).where(
                    Validation.track_id == track.id, Validation.stage == 1
                )
            )
        ).scalars().all()
        assert len(rows) == 1
        assert rows[0].suspicious is False
        assert rows[0].validation_score == 100

    async def test_suspicious_flac_stays_in_validating(
        self, db_session, redis, stage1_worker, stub_audio_reader
    ):
        track = await _seed_track(db_session)
        cand = await _seed_candidate(db_session, track_id=track.id)
        path = Path("/lib/fake.flac")
        stub_audio_reader.register(
            path,
            metadata=_flac_metadata(),
            samples=_bandlimited_signal(cutoff_hz=15_000, duration_s=5.0),
            sample_rate=44_100,
        )
        event = make_download_completed(
            track_id=track.id, candidate_id=cand.id, path=str(path)
        )

        await stage1_worker.handle(event)

        await db_session.refresh(track)
        # Stays in VALIDATING — Stage 2 will pick up.
        assert track.status == TrackStatus.VALIDATING

    async def test_invalid_file_advances_to_rejected(
        self, db_session, redis, stage1_worker, stub_audio_reader
    ):
        """Codec extension mismatch → invalid → REJECTED."""
        track = await _seed_track(db_session)
        cand = await _seed_candidate(db_session, track_id=track.id)
        path = Path("/lib/liar.mp3")
        stub_audio_reader.register(
            path,
            metadata=_flac_metadata(),  # codec=flac but ext=.mp3
            samples=_wideband_signal(duration_s=5.0),
            sample_rate=44_100,
        )
        event = make_download_completed(
            track_id=track.id, candidate_id=cand.id, path=str(path)
        )

        await stage1_worker.handle(event)

        await db_session.refresh(track)
        assert track.status == TrackStatus.REJECTED

    async def test_emits_validation_completed_stage1(
        self, db_session, redis, stage1_worker, stub_audio_reader
    ):
        track = await _seed_track(db_session)
        cand = await _seed_candidate(db_session, track_id=track.id)
        path = Path("/lib/clean.flac")
        stub_audio_reader.register(
            path,
            metadata=_flac_metadata(),
            samples=_wideband_signal(duration_s=5.0),
            sample_rate=44_100,
        )
        event = make_download_completed(
            track_id=track.id, candidate_id=cand.id, path=str(path)
        )

        await stage1_worker.handle(event)

        msgs = await redis.xrange("queue:validation.completed")
        assert len(msgs) == 1
        payload = json.loads(msgs[0][1]["payload"])
        assert payload["track_id"] == str(track.id)
        assert payload["stage"] == 1
        assert payload["valid"] is True
        assert payload["suspicious"] is False
        assert payload["emitter"] == "validation-worker-stage1"
        assert payload["lane"] == "hot"
        assert payload["event_id"] == str(derive_event_id(1, event.event_id))

    async def test_raises_when_track_missing(self, redis, stage1_worker):
        event = make_download_completed()  # track_id unseeded
        with pytest.raises(LookupError):
            await stage1_worker.handle(event)

    async def test_replay_skips_audio_analysis_and_reuses_validation_row(
        self, db_session, redis, stage1_worker, stub_audio_reader
    ):
        track = await _seed_track(db_session)
        cand = await _seed_candidate(db_session, track_id=track.id)
        path = Path("/lib/clean.flac")
        stub_audio_reader.register(
            path,
            metadata=_flac_metadata(),
            samples=_wideband_signal(duration_s=5.0),
            sample_rate=44_100,
        )
        event = make_download_completed(
            track_id=track.id, candidate_id=cand.id, path=str(path)
        )

        await stage1_worker.handle(event)
        await stage1_worker.handle(event)  # replay

        rows = (
            await db_session.execute(
                select(Validation).where(
                    Validation.track_id == track.id, Validation.stage == 1
                )
            )
        ).scalars().all()
        # Replay must NOT insert a second row.
        assert len(rows) == 1

        # Same deterministic event_id re-emitted twice.
        msgs = await redis.xrange("queue:validation.completed")
        event_ids = {json.loads(m[1]["payload"])["event_id"] for m in msgs}
        assert len(event_ids) == 1

    async def test_replay_does_not_regress_status(
        self, db_session, redis, stage1_worker, stub_audio_reader
    ):
        track = await _seed_track(db_session)
        cand = await _seed_candidate(db_session, track_id=track.id)
        path = Path("/lib/clean.flac")
        stub_audio_reader.register(
            path,
            metadata=_flac_metadata(),
            samples=_wideband_signal(duration_s=5.0),
            sample_rate=44_100,
        )
        event = make_download_completed(
            track_id=track.id, candidate_id=cand.id, path=str(path)
        )

        await stage1_worker.handle(event)
        # Simulate cold lane moving forward.
        track.status = TrackStatus.ENRICHING
        await db_session.commit()

        await stage1_worker.handle(event)

        await db_session.refresh(track)
        assert track.status == TrackStatus.ENRICHING


# ============================================================================ #
# Stage 2 worker                                                                #
# ============================================================================ #

@pytest.fixture
def stage2_worker(redis, clock, stub_audio_reader, stub_fingerprinter, db_sessionmaker):
    return Stage2Worker(
        redis,
        audio_reader=stub_audio_reader,
        fingerprinter=stub_fingerprinter,
        sessionmaker=db_sessionmaker,
        now=clock,
        gear_backoff_seconds=0,
    )


class TestStage2Worker:

    async def test_filters_non_stage1_events(
        self, db_session, redis, stage2_worker
    ):
        """A `stage=2` emission (its own output) is acked-and-skipped."""
        track = await _seed_track(db_session, status=TrackStatus.VALIDATING)
        event = ValidationCompleted(
            event_id=uuid4(),
            emitted_at=__import__("datetime").datetime(
                2026, 5, 11, 12, 0, 0, tzinfo=__import__("datetime").timezone.utc
            ),
            emitter="validation-worker-stage2",
            lane="cold",
            track_id=track.id,
            stage=2,
            valid=True,
            fake_flac=False,
            spectral_cutoff_hz=20_000,
            bitrate=0,
            suspicious=False,
            reason=None,
        )

        await stage2_worker.handle(event)

        # No new validation row, no emission.
        rows = (
            await db_session.execute(
                select(Validation).where(Validation.track_id == track.id)
            )
        ).scalars().all()
        assert rows == []
        msgs = await redis.xrange("queue:validation.completed")
        assert msgs == []

    async def test_filters_non_suspicious_stage1_events(
        self, db_session, redis, stage2_worker
    ):
        """Stage-1 events without `suspicious=true` are acked-and-skipped."""
        track = await _seed_track(db_session, status=TrackStatus.VALIDATING)
        event = make_validation_completed_stage1(
            track_id=track.id, suspicious=False
        )

        await stage2_worker.handle(event)

        msgs = await redis.xrange("queue:validation.completed")
        assert msgs == []

    async def test_processes_suspicious_stage1_event_and_validates(
        self, db_session, redis, stage2_worker, stub_audio_reader
    ):
        """Suspicious Stage 1 event + clean Stage 2 verdict → PENDING_ENRICHMENT."""
        track = await _seed_track(db_session, status=TrackStatus.VALIDATING)
        cand = await _seed_candidate(db_session, track_id=track.id)
        path = Path("/lib/borderline.flac")
        await _seed_download(
            db_session,
            track_id=track.id,
            candidate_id=cand.id,
            file_path=str(path),
        )
        # Borderline: Stage 1 flagged it, but Stage 2 finds it actually wideband.
        stub_audio_reader.register(
            path,
            metadata=_flac_metadata(),
            samples=_wideband_signal(duration_s=2.0),
            sample_rate=44_100,
        )
        event = make_validation_completed_stage1(
            track_id=track.id, suspicious=True
        )

        await stage2_worker.handle(event)

        await db_session.refresh(track)
        assert track.status == TrackStatus.PENDING_ENRICHMENT
        rows = (
            await db_session.execute(
                select(Validation).where(
                    Validation.track_id == track.id, Validation.stage == 2
                )
            )
        ).scalars().all()
        assert len(rows) == 1
        assert rows[0].fake_flac is False

    async def test_fake_flac_advances_to_failed_review(
        self, db_session, redis, stage2_worker, stub_audio_reader
    ):
        track = await _seed_track(db_session, status=TrackStatus.VALIDATING)
        cand = await _seed_candidate(db_session, track_id=track.id)
        path = Path("/lib/fake.flac")
        await _seed_download(
            db_session,
            track_id=track.id,
            candidate_id=cand.id,
            file_path=str(path),
        )
        stub_audio_reader.register(
            path,
            metadata=_flac_metadata(),
            samples=_bandlimited_signal(cutoff_hz=15_000, duration_s=2.0),
            sample_rate=44_100,
        )
        event = make_validation_completed_stage1(
            track_id=track.id, suspicious=True
        )

        await stage2_worker.handle(event)

        await db_session.refresh(track)
        assert track.status == TrackStatus.FAILED_REVIEW
        rows = (
            await db_session.execute(
                select(Validation).where(
                    Validation.track_id == track.id, Validation.stage == 2
                )
            )
        ).scalars().all()
        assert rows[0].fake_flac is True

    async def test_emits_validation_completed_stage2(
        self, db_session, redis, stage2_worker, stub_audio_reader
    ):
        track = await _seed_track(db_session, status=TrackStatus.VALIDATING)
        cand = await _seed_candidate(db_session, track_id=track.id)
        path = Path("/lib/x.flac")
        await _seed_download(
            db_session,
            track_id=track.id,
            candidate_id=cand.id,
            file_path=str(path),
        )
        stub_audio_reader.register(
            path,
            metadata=_flac_metadata(),
            samples=_wideband_signal(duration_s=2.0),
            sample_rate=44_100,
        )
        event = make_validation_completed_stage1(
            track_id=track.id, suspicious=True
        )

        await stage2_worker.handle(event)

        msgs = await redis.xrange("queue:validation.completed")
        assert len(msgs) == 1
        payload = json.loads(msgs[0][1]["payload"])
        assert payload["stage"] == 2
        assert payload["lane"] == "cold"
        assert payload["emitter"] == "validation-worker-stage2"
        # Stage 2 always emits suspicious=False (final verdict).
        assert payload["suspicious"] is False
        assert payload["event_id"] == str(derive_event_id(2, event.event_id))

    async def test_replay_skips_audio_analysis_and_reuses_row(
        self, db_session, redis, stage2_worker, stub_audio_reader
    ):
        track = await _seed_track(db_session, status=TrackStatus.VALIDATING)
        cand = await _seed_candidate(db_session, track_id=track.id)
        path = Path("/lib/x.flac")
        await _seed_download(
            db_session,
            track_id=track.id,
            candidate_id=cand.id,
            file_path=str(path),
        )
        stub_audio_reader.register(
            path,
            metadata=_flac_metadata(),
            samples=_wideband_signal(duration_s=2.0),
            sample_rate=44_100,
        )
        event = make_validation_completed_stage1(
            track_id=track.id, suspicious=True
        )

        await stage2_worker.handle(event)
        await stage2_worker.handle(event)

        rows = (
            await db_session.execute(
                select(Validation).where(
                    Validation.track_id == track.id, Validation.stage == 2
                )
            )
        ).scalars().all()
        assert len(rows) == 1

    async def test_raises_when_no_download_row(
        self, db_session, redis, stage2_worker
    ):
        """Stage 2 needs the download file path — no downloads row means
        we can't proceed; raise → BaseWorker retry."""
        track = await _seed_track(db_session, status=TrackStatus.VALIDATING)
        event = make_validation_completed_stage1(
            track_id=track.id, suspicious=True
        )
        with pytest.raises(LookupError):
            await stage2_worker.handle(event)


# ============================================================================ #
# Round-trip via run_once                                                       #
# ============================================================================ #

class TestRunOnceIntegration:

    async def test_stage1_run_once_consumes_download_completed(
        self, db_session, redis, stage1_worker, stub_audio_reader
    ):
        track = await _seed_track(db_session)
        cand = await _seed_candidate(db_session, track_id=track.id)
        path = Path("/lib/clean.flac")
        stub_audio_reader.register(
            path,
            metadata=_flac_metadata(),
            samples=_wideband_signal(duration_s=5.0),
            sample_rate=44_100,
        )
        event = make_download_completed(
            track_id=track.id, candidate_id=cand.id, path=str(path)
        )

        publisher = EventPublisher(redis)
        await publisher.publish(event)

        n = await stage1_worker.run_once()
        assert n == 1

        out_msgs = await redis.xrange("queue:validation.completed")
        assert len(out_msgs) == 1

        pending = await stage1_worker.consumer.read_pending(count=10)
        assert pending == []

    async def test_stage2_run_once_acks_non_suspicious_events(
        self, db_session, redis, stage2_worker, stub_audio_reader
    ):
        """Stage 2 receives a non-suspicious Stage 1 event; it should ack
        (not block the PEL) and emit nothing."""
        track = await _seed_track(db_session, status=TrackStatus.VALIDATING)
        event = make_validation_completed_stage1(
            track_id=track.id, suspicious=False
        )

        publisher = EventPublisher(redis)
        await publisher.publish(event)

        n = await stage2_worker.run_once()
        assert n == 1

        # Nothing emitted, input acked.
        out = await redis.xrange("queue:validation.completed")
        # The original Stage-1 emission was published by the test, so it's on
        # the stream — but Stage 2 didn't emit anything of its own. We can
        # distinguish by emitter name.
        emitters = {json.loads(m[1]["payload"])["emitter"] for m in out}
        assert "validation-worker-stage2" not in emitters

        pending = await stage2_worker.consumer.read_pending(count=10)
        assert pending == []


# ============================================================================ #
# Payload round-trip                                                            #
# ============================================================================ #

async def test_stage1_emission_round_trips_through_pydantic(
    db_session, redis, stage1_worker, stub_audio_reader
):
    track = await _seed_track(db_session)
    cand = await _seed_candidate(db_session, track_id=track.id)
    path = Path("/lib/clean.flac")
    stub_audio_reader.register(
        path,
        metadata=_flac_metadata(),
        samples=_wideband_signal(duration_s=5.0),
        sample_rate=44_100,
    )
    event = make_download_completed(
        track_id=track.id, candidate_id=cand.id, path=str(path)
    )

    await stage1_worker.handle(event)

    msgs = await redis.xrange("queue:validation.completed")
    parsed = parse_event("validation.completed", msgs[0][1]["payload"])
    assert isinstance(parsed, ValidationCompleted)
    assert parsed.stage == 1
    assert parsed.track_id == track.id

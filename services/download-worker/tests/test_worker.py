"""End-to-end tests for the download-worker.

Exercises every success criterion from the chain prompt:
  - Filter `candidate.scored` to decision=auto only.
  - Initiate slskd transfer with uploader+filename from the candidate row.
  - Hash-on-receive (sha256) + filesize.
  - Persist `downloads` row; advance track status SCORED→DOWNLOADING→DOWNLOADED.
  - Emit `download.completed` with the deterministic uuid5-derived event_id.
  - Replay idempotency (existing downloads row → skip transfer, re-emit).
  - Full BaseWorker round-trip via `run_once()`.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.worker import (
    DOWNLOAD_NAMESPACE,
    DownloadWorker,
    compute_sha256,
    derive_event_id,
)
from db.enums import TrackStatus
from db.models import Candidate, Download, Playlist, Track
from shared.queue.events import DownloadCompleted, parse_event
from shared.queue.publisher import EventPublisher
from tests.conftest import make_candidate_scored


# ---------------------------------------------------------------- DB seeding

async def _seed_track(
    session: AsyncSession,
    *,
    title: str = "Deadmau5 - Strobe (Extended Mix)",
    duration_ms: int = 634_000,
    status: TrackStatus = TrackStatus.SCORED,
) -> Track:
    playlist = Playlist(
        spotify_id=f"pl_{uuid4().hex[:12]}",
        name="Test Playlist",
        checksum="seed-checksum",
    )
    session.add(playlist)
    await session.flush()
    track = Track(
        playlist_id=playlist.id,
        artist="Deadmau5",
        title=title,
        duration_ms=duration_ms,
        spotify_uri=f"spotify:track:{uuid4().hex[:22]}",
        normalized_name="deadmau5 strobe extended mix",
        status=status,
    )
    session.add(track)
    await session.flush()
    await session.commit()
    return track


async def _seed_candidate(
    session: AsyncSession,
    *,
    track_id: UUID,
    uploader: str = "good_uploader",
    filename: str = "Deadmau5 - Strobe (Extended Mix).flac",
    codec: str | None = "flac",
    bitrate: int | None = None,
    size: int | None = 50_000_000,
    score: int = 150,
    confidence: float = 1.0,
) -> Candidate:
    c = Candidate(
        track_id=track_id,
        uploader=uploader,
        filename=filename,
        size=size,
        bitrate=bitrate,
        codec=codec,
        score=score,
        confidence=confidence,
        source="slskd",
    )
    session.add(c)
    await session.flush()
    await session.commit()
    return c


# ---------------------------------------------------------------- pure helpers

def test_derive_event_id_is_deterministic() -> None:
    input_id = uuid4()
    a = derive_event_id(input_id)
    b = derive_event_id(input_id)
    assert a == b
    assert a != input_id


def test_derive_event_id_uses_uuid5_namespace() -> None:
    input_id = UUID("11111111-2222-3333-4444-555555555555")
    expected = uuid.uuid5(DOWNLOAD_NAMESPACE, f"download.completed:{input_id}")
    assert derive_event_id(input_id) == expected


def test_derive_event_id_different_inputs_produce_different_outputs() -> None:
    assert derive_event_id(uuid4()) != derive_event_id(uuid4())


def test_compute_sha256_matches_stdlib(tmp_path: Path) -> None:
    """Our streaming hasher must agree with hashlib on the whole file."""
    path = tmp_path / "song.flac"
    payload = b"this is the song bytes" * 1000
    path.write_bytes(payload)
    expected = hashlib.sha256(payload).hexdigest()
    assert compute_sha256(path) == expected


def test_compute_sha256_on_empty_file(tmp_path: Path) -> None:
    path = tmp_path / "empty.flac"
    path.write_bytes(b"")
    assert compute_sha256(path) == hashlib.sha256(b"").hexdigest()


# ---------------------------------------------------------------- worker fixture

@pytest.fixture
def worker(redis, clock, stub_slskd, db_sessionmaker):
    return DownloadWorker(
        redis,
        slskd=stub_slskd,
        sessionmaker=db_sessionmaker,
        now=clock,
        gear_backoff_seconds=0,
    )


# ---------------------------------------------------------------- decision filter

async def test_handle_skips_when_decision_is_review(db_session, redis, worker, stub_slskd):
    """`decision=review` events are surfaced for the dashboard but the
    download-worker doesn't act on them."""
    track = await _seed_track(db_session)
    cand = await _seed_candidate(db_session, track_id=track.id)
    event = make_candidate_scored(
        track_id=track.id, candidate_id=cand.id, decision="review"
    )

    await worker.handle(event)

    # No transfer initiated, no event emitted.
    assert stub_slskd.calls == []
    out = await redis.xrange("queue:download.completed")
    assert out == []


async def test_handle_skips_when_decision_is_reject(db_session, redis, worker, stub_slskd):
    track = await _seed_track(db_session)
    cand = await _seed_candidate(db_session, track_id=track.id)
    event = make_candidate_scored(
        track_id=track.id, candidate_id=cand.id, decision="reject"
    )

    await worker.handle(event)

    assert stub_slskd.calls == []
    out = await redis.xrange("queue:download.completed")
    assert out == []


# ---------------------------------------------------------------- track/candidate lookup

async def test_handle_raises_when_track_missing(redis, worker):
    """No DB row for track_id → LookupError → BaseWorker retry."""
    event = make_candidate_scored()  # random track_id never in DB
    with pytest.raises(LookupError):
        await worker.handle(event)


async def test_handle_raises_when_candidate_missing(db_session, redis, worker):
    track = await _seed_track(db_session)
    event = make_candidate_scored(track_id=track.id)  # candidate_id unseeded
    with pytest.raises(LookupError):
        await worker.handle(event)


# ---------------------------------------------------------------- happy path

async def test_handle_initiates_transfer_with_candidate_fields(
    db_session, redis, worker, stub_slskd, caplog
):
    # Enable INFO so logger.info calls execute makeRecord — that's how reserved-
    # key collisions (e.g. extra={"filename": ...}) surface as KeyError instead
    # of silently slipping through tests where the logger is below threshold.
    caplog.set_level("INFO", logger="download-worker")
    caplog.set_level("INFO", logger="download-worker.slskd")
    track = await _seed_track(db_session)
    cand = await _seed_candidate(
        db_session,
        track_id=track.id,
        uploader="megaclub_records",
        filename="Deadmau5 - Strobe (Extended Mix) [Mau5trap].flac",
        size=61_184_000,
    )
    event = make_candidate_scored(track_id=track.id, candidate_id=cand.id)

    await worker.handle(event)

    assert len(stub_slskd.calls) == 1
    call = stub_slskd.calls[0]
    assert call["uploader"] == "megaclub_records"
    assert call["filename"] == "Deadmau5 - Strobe (Extended Mix) [Mau5trap].flac"
    # slskd aborts the transfer unless the declared size matches the remote
    # file — the candidate's persisted size must reach the slskd call.
    assert call["size"] == 61_184_000


async def test_handle_transfers_when_track_already_downloading(
    db_session, redis, worker, stub_slskd
):
    """Regression: a retry where a prior attempt already advanced the track
    to DOWNLOADING (no `downloads` row yet) must still snapshot the candidate
    fields and run the transfer. The pre-fix code read `candidate.uploader`
    *after* `session.rollback()`, which expires the ORM object — the lazy
    reload was implicit sync IO and the async engine raised MissingGreenlet."""
    track = await _seed_track(db_session, status=TrackStatus.DOWNLOADING)
    cand = await _seed_candidate(
        db_session,
        track_id=track.id,
        uploader="retry_uploader",
        filename="Deadmau5 - Strobe (Extended Mix).flac",
    )
    event = make_candidate_scored(track_id=track.id, candidate_id=cand.id)

    await worker.handle(event)

    assert len(stub_slskd.calls) == 1
    assert stub_slskd.calls[0]["uploader"] == "retry_uploader"
    assert stub_slskd.calls[0]["filename"] == "Deadmau5 - Strobe (Extended Mix).flac"


async def test_handle_inserts_downloads_row(db_session, redis, worker, stub_slskd):
    track = await _seed_track(db_session)
    cand = await _seed_candidate(db_session, track_id=track.id)
    event = make_candidate_scored(track_id=track.id, candidate_id=cand.id)

    await worker.handle(event)

    rows = (
        await db_session.execute(
            select(Download).where(Download.candidate_id == cand.id)
        )
    ).scalars().all()
    assert len(rows) == 1
    row = rows[0]
    assert row.track_id == track.id
    assert row.candidate_id == cand.id
    assert row.file_path.endswith(cand.filename)
    assert row.hash_sha256 == hashlib.sha256(stub_slskd.payload).hexdigest()
    assert row.filesize == len(stub_slskd.payload)
    assert row.status == "completed"


async def test_handle_advances_track_status_to_downloaded(
    db_session, redis, worker
):
    track = await _seed_track(db_session)
    cand = await _seed_candidate(db_session, track_id=track.id)
    event = make_candidate_scored(track_id=track.id, candidate_id=cand.id)

    await worker.handle(event)

    await db_session.refresh(track)
    assert track.status == TrackStatus.DOWNLOADED


async def test_handle_emits_download_completed_event(
    db_session, redis, worker, stub_slskd
):
    track = await _seed_track(db_session)
    cand = await _seed_candidate(db_session, track_id=track.id)
    event = make_candidate_scored(track_id=track.id, candidate_id=cand.id)

    await worker.handle(event)

    msgs = await redis.xrange("queue:download.completed")
    assert len(msgs) == 1
    payload = json.loads(msgs[0][1]["payload"])
    assert payload["track_id"] == str(track.id)
    assert payload["candidate_id"] == str(cand.id)
    assert payload["filesize"] == len(stub_slskd.payload)
    assert payload["hash_sha256"] == hashlib.sha256(stub_slskd.payload).hexdigest()
    assert payload["emitter"] == "download-worker"
    assert payload["lane"] == "hot"


async def test_emitted_event_id_matches_uuid5_derivation(
    db_session, redis, worker
):
    track = await _seed_track(db_session)
    cand = await _seed_candidate(db_session, track_id=track.id)
    event = make_candidate_scored(track_id=track.id, candidate_id=cand.id)

    await worker.handle(event)

    msgs = await redis.xrange("queue:download.completed")
    payload = json.loads(msgs[0][1]["payload"])
    assert payload["event_id"] == str(derive_event_id(event.event_id))


# ---------------------------------------------------------------- replay idempotency

async def test_replay_skips_transfer_and_reuses_existing_download_row(
    db_session, redis, worker, stub_slskd
):
    """Re-handle the same event after a successful first run. The slskd
    transfer should NOT be re-initiated; the same event_id should be
    re-emitted."""
    track = await _seed_track(db_session)
    cand = await _seed_candidate(db_session, track_id=track.id)
    event = make_candidate_scored(track_id=track.id, candidate_id=cand.id)

    # First run — transfer happens.
    await worker.handle(event)
    assert len(stub_slskd.calls) == 1

    # Replay — no new transfer, same emission.
    await worker.handle(event)
    assert len(stub_slskd.calls) == 1  # NOT 2

    msgs = await redis.xrange("queue:download.completed")
    event_ids = {json.loads(m[1]["payload"])["event_id"] for m in msgs}
    assert len(event_ids) == 1
    assert event_ids.pop() == str(derive_event_id(event.event_id))


async def test_replay_does_not_regress_track_status(db_session, redis, worker):
    """After Stage 1 has moved the track past DOWNLOADED, a replay must not
    drop it back to DOWNLOADING or DOWNLOADED."""
    track = await _seed_track(db_session)
    cand = await _seed_candidate(db_session, track_id=track.id)
    event = make_candidate_scored(track_id=track.id, candidate_id=cand.id)

    await worker.handle(event)
    # Simulate Stage 1 validation moving the track forward.
    track.status = TrackStatus.PENDING_ENRICHMENT
    await db_session.commit()

    await worker.handle(event)

    await db_session.refresh(track)
    assert track.status == TrackStatus.PENDING_ENRICHMENT


async def test_replay_inserts_no_duplicate_downloads_row(
    db_session, redis, worker
):
    track = await _seed_track(db_session)
    cand = await _seed_candidate(db_session, track_id=track.id)
    event = make_candidate_scored(track_id=track.id, candidate_id=cand.id)

    await worker.handle(event)
    await worker.handle(event)

    rows = (
        await db_session.execute(
            select(Download)
            .where(Download.candidate_id == cand.id)
            .execution_options(populate_existing=True)
        )
    ).scalars().all()
    assert len(rows) == 1


# ---------------------------------------------------------------- error paths

async def test_slskd_failure_raises_into_basework_retry(
    db_session, redis, worker, stub_slskd
):
    """slskd error bubbles up after every candidate has been tried;
    BaseWorker's retry path catches it."""
    from app.slskd_transfer import SlskdTransferError

    track = await _seed_track(db_session)
    cand = await _seed_candidate(db_session, track_id=track.id)
    stub_slskd.fail_with = SlskdTransferError("network error")
    event = make_candidate_scored(track_id=track.id, candidate_id=cand.id)

    with pytest.raises(SlskdTransferError):
        await worker.handle(event)

    # No downloads row created; status moved to DOWNLOADING but the failed
    # transfer left it there (BaseWorker retry will re-run).
    rows = (
        await db_session.execute(
            select(Download).where(Download.candidate_id == cand.id)
        )
    ).scalars().all()
    assert rows == []
    await db_session.refresh(track)
    assert track.status == TrackStatus.DOWNLOADING


async def test_fallback_to_next_candidate_when_primary_fails(
    db_session, redis, worker
):
    """When the scoring winner's peer fails, the worker tries the next
    highest-scored candidate inline — no 1h backoff for a dead peer when
    we already have other candidates in the DB."""
    from dataclasses import dataclass, field
    from pathlib import Path as _P
    from typing import Optional as _Opt

    from app.slskd_transfer import SlskdTransferError

    track = await _seed_track(db_session)
    primary = await _seed_candidate(
        db_session, track_id=track.id,
        uploader="dead_peer", filename="primary.flac", score=150,
    )
    backup = await _seed_candidate(
        db_session, track_id=track.id,
        uploader="alive_peer", filename="backup.flac", score=140,
    )

    @dataclass
    class _OnePerCandidateStub:
        """Fails on `primary.flac`, succeeds on anything else."""
        base_dir: _P
        payload: bytes = b"OK"
        calls: list = field(default_factory=list)
        logged_in: bool = True

        async def is_server_logged_in(self) -> bool:
            return self.logged_in

        async def cleanup_terminal_transfers(self) -> int:
            return 0

        async def download(
            self, *, uploader: str, filename: str, size: int,
            timeout_s: float = 600.0,
        ) -> _P:
            self.calls.append(filename)
            if filename == "primary.flac":
                raise SlskdTransferError("primary peer dead")
            target = self.base_dir / uploader / _P(filename).name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(self.payload)
            return target

    # Swap the worker's stub for this candidate-selective one.
    from app.worker import DownloadWorker
    import tempfile
    tmp = _P(tempfile.mkdtemp())
    stub = _OnePerCandidateStub(base_dir=tmp)
    worker._slskd = stub  # type: ignore[attr-defined]

    event = make_candidate_scored(track_id=track.id, candidate_id=primary.id)
    await worker.handle(event)

    # Both candidates were attempted in order.
    assert stub.calls == ["primary.flac", "backup.flac"]

    # Download row created and points at the BACKUP candidate (the actual
    # downloaded file), not the scoring winner.
    rows = (
        await db_session.execute(select(Download).where(Download.track_id == track.id))
    ).scalars().all()
    assert len(rows) == 1
    assert rows[0].candidate_id == backup.id

    # Track advanced all the way to DOWNLOADED.
    await db_session.refresh(track)
    assert track.status == TrackStatus.DOWNLOADED

    # download.completed event was emitted with the BACKUP candidate's id.
    msgs = await redis.xrange("queue:download.completed")
    assert len(msgs) == 1
    payload = json.loads(msgs[0][1]["payload"])
    assert payload["candidate_id"] == str(backup.id)


# ---------------------------------------------------------------- run_once integration

async def test_run_once_consumes_candidate_scored_and_emits_download_completed(
    db_session, redis, worker
):
    """Full BaseWorker round-trip: publish to queue:candidate.scored,
    run_once, confirm queue:download.completed has one entry and input
    was acked."""
    track = await _seed_track(db_session)
    cand = await _seed_candidate(db_session, track_id=track.id)
    event = make_candidate_scored(track_id=track.id, candidate_id=cand.id)

    publisher = EventPublisher(redis)
    await publisher.publish(event)

    n = await worker.run_once()
    assert n == 1

    out_msgs = await redis.xrange("queue:download.completed")
    assert len(out_msgs) == 1
    payload = json.loads(out_msgs[0][1]["payload"])
    assert payload["track_id"] == str(track.id)

    # Input was acked (PEL empty).
    pending = await worker.consumer.read_pending(count=10)
    assert pending == []


async def test_run_once_acks_review_events_without_emitting(
    db_session, redis, worker, stub_slskd
):
    """review/reject events should still be acked (BaseWorker contract) so
    they don't pile up in PEL forever."""
    track = await _seed_track(db_session)
    cand = await _seed_candidate(db_session, track_id=track.id)
    event = make_candidate_scored(
        track_id=track.id, candidate_id=cand.id, decision="review"
    )

    publisher = EventPublisher(redis)
    await publisher.publish(event)

    n = await worker.run_once()
    assert n == 1

    out = await redis.xrange("queue:download.completed")
    assert out == []
    assert stub_slskd.calls == []
    pending = await worker.consumer.read_pending(count=10)
    assert pending == []


# ---------------------------------------------------------------- envelope

async def test_emitted_event_envelope_fields_correct(
    db_session, redis, worker, clock
):
    track = await _seed_track(db_session)
    cand = await _seed_candidate(db_session, track_id=track.id)
    event = make_candidate_scored(track_id=track.id, candidate_id=cand.id)

    await worker.handle(event)

    msgs = await redis.xrange("queue:download.completed")
    payload = json.loads(msgs[0][1]["payload"])
    assert payload["emitter"] == "download-worker"
    assert payload["lane"] == "hot"
    assert payload["emitted_at"].startswith("2026-05-11T12:00:00")


# ---------------------------------------------------------------- payload round-trip

async def test_emitted_event_round_trips_through_pydantic_model(
    db_session, redis, worker
):
    track = await _seed_track(db_session)
    cand = await _seed_candidate(db_session, track_id=track.id)
    event = make_candidate_scored(track_id=track.id, candidate_id=cand.id)

    await worker.handle(event)

    msgs = await redis.xrange("queue:download.completed")
    parsed = parse_event("download.completed", msgs[0][1]["payload"])
    assert isinstance(parsed, DownloadCompleted)
    assert parsed.track_id == track.id
    assert parsed.candidate_id == cand.id

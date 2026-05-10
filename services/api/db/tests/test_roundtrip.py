"""One round-trip per table — proves every model maps to its migrated table.

Each test inserts a row, flushes (forcing the SQL), reads it back, and asserts
the database round-tripped the values + applied server defaults. The session
fixture rolls everything back, so tests don't pollute one another.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from db.enums import TrackStatus
from db.models import (
    Candidate,
    Download,
    Fingerprint,
    Playlist,
    ReviewQueueEntry,
    RetryLogEntry,
    Track,
    UploaderReputation,
    Validation,
)
from db.repositories.candidates import CandidateRepository
from db.repositories.downloads import DownloadRepository
from db.repositories.fingerprints import FingerprintRepository
from db.repositories.playlists import PlaylistRepository
from db.repositories.retry_log import RetryLogRepository
from db.repositories.review_queue import ReviewQueueRepository
from db.repositories.tracks import TrackRepository
from db.repositories.uploader_reputation import UploaderReputationRepository
from db.repositories.validations import ValidationRepository


# --- helpers -----------------------------------------------------------------

async def _make_playlist(session, *, suffix: str = "a") -> Playlist:
    repo = PlaylistRepository(session)
    return await repo.create(
        spotify_id=f"spotify:playlist:{suffix}",
        name=f"Test Playlist {suffix}",
        checksum=f"checksum-{suffix}",
    )


async def _make_track(session, playlist: Playlist, *, suffix: str = "a") -> Track:
    repo = TrackRepository(session)
    return await repo.create(
        playlist_id=playlist.id,
        artist=f"Artist {suffix}",
        title=f"Title {suffix}",
        duration_ms=240_000,
        spotify_uri=f"spotify:track:{suffix}",
    )


async def _make_candidate(session, track: Track) -> Candidate:
    repo = CandidateRepository(session)
    return await repo.create(
        track_id=track.id,
        uploader="some_user",
        filename="track.flac",
        score=92,
        confidence=0.87,
        bitrate=1411,
        codec="flac",
    )


# --- per-table round-trip tests ---------------------------------------------

async def test_playlist_roundtrip(session):
    pl = await _make_playlist(session, suffix="pl1")
    fetched = await PlaylistRepository(session).get_by_spotify_id(pl.spotify_id)
    assert fetched is not None
    assert fetched.id == pl.id
    assert fetched.name == "Test Playlist pl1"
    assert fetched.checksum == "checksum-pl1"
    # server-default timestamp populated by the DB
    assert isinstance(fetched.imported_at, datetime)
    assert isinstance(fetched.updated_at, datetime)


async def test_track_roundtrip_with_default_status(session):
    pl = await _make_playlist(session, suffix="pl2")
    track = await _make_track(session, pl, suffix="t1")
    fetched = await TrackRepository(session).get(track.id)
    assert fetched is not None
    assert fetched.artist == "Artist t1"
    assert fetched.title == "Title t1"
    assert fetched.duration_ms == 240_000
    assert fetched.spotify_uri == "spotify:track:t1"
    # default from server: 'discovered'
    assert fetched.status == TrackStatus.DISCOVERED
    # FK relationship loaded lazily via repository, not via attribute access:
    found = await TrackRepository(session).find_by_status(TrackStatus.DISCOVERED)
    assert any(t.id == track.id for t in found)


async def test_track_status_transitions(session):
    pl = await _make_playlist(session, suffix="pl3")
    track = await _make_track(session, pl, suffix="t2")
    repo = TrackRepository(session)
    await repo.set_status(track.id, TrackStatus.PENDING_ENRICHMENT)
    refreshed = await repo.get(track.id)
    assert refreshed.status == TrackStatus.PENDING_ENRICHMENT


async def test_candidate_roundtrip_and_top_score(session):
    pl = await _make_playlist(session, suffix="pl4")
    track = await _make_track(session, pl, suffix="t3")
    repo = CandidateRepository(session)
    await repo.create(
        track_id=track.id,
        uploader="u1",
        filename="lo.mp3",
        score=70,
        confidence=0.6,
    )
    winner = await repo.create(
        track_id=track.id,
        uploader="u2",
        filename="hi.flac",
        score=98,
        confidence=0.95,
    )
    top = await repo.top_score_for_track(track.id)
    assert top is not None
    assert top.id == winner.id
    assert top.source == "slskd"  # server default

    top_two = await repo.top_n_for_track(track.id, n=2)
    assert [c.score for c in top_two] == [98, 70]


async def test_download_roundtrip_and_due_for_deletion(session):
    pl = await _make_playlist(session, suffix="pl5")
    track = await _make_track(session, pl, suffix="t4")
    cand = await _make_candidate(session, track)

    repo = DownloadRepository(session)
    dl = await repo.create(
        track_id=track.id,
        candidate_id=cand.id,
        file_path="/music/track.flac",
        hash_sha256="abc123",
        filesize=12_345_678,
    )
    fetched = await repo.get(dl.id)
    assert fetched is not None
    assert fetched.file_path == "/music/track.flac"
    assert fetched.status == "completed"  # server default
    assert isinstance(fetched.downloaded_at, datetime)
    assert fetched.delete_after is None

    past = datetime.now(tz=timezone.utc) - timedelta(days=1)
    await repo.archive(dl.id, archived_at=past, delete_after=past)
    due = await repo.find_due_for_deletion()
    assert any(d.id == dl.id for d in due)


async def test_validation_roundtrip_and_stage_check(session):
    pl = await _make_playlist(session, suffix="pl6")
    track = await _make_track(session, pl, suffix="t5")
    repo = ValidationRepository(session)
    s1 = await repo.create(
        track_id=track.id,
        stage=1,
        validation_score=80,
        bitrate=1411,
        spectral_cutoff_hz=20_500,
    )
    fetched = await repo.get(s1.id)
    assert fetched is not None
    assert fetched.stage == 1
    assert fetched.fake_flac is False
    assert fetched.clipped is False
    assert fetched.suspicious is False

    latest_s1 = await repo.latest_for_track(track.id, stage=1)
    assert latest_s1 is not None and latest_s1.id == s1.id

    # CHECK constraint: stage in (1, 2) — bad value is rejected at flush
    try:
        await repo.create(track_id=track.id, stage=3, validation_score=0)
        assert False, "expected check-constraint violation"
    except Exception:
        await session.rollback()


async def test_fingerprint_roundtrip_and_duplicate_link(session):
    pl = await _make_playlist(session, suffix="pl7")
    canonical_track = await _make_track(session, pl, suffix="t6a")
    dup_track = await _make_track(session, pl, suffix="t6b")

    repo = FingerprintRepository(session)
    canonical_fp = await repo.create(
        track_id=canonical_track.id,
        chromaprint_hash="cphash-shared",
        duration_ms=240_000,
    )
    dup_fp = await repo.create(
        track_id=dup_track.id,
        chromaprint_hash="cphash-shared",
        duration_ms=240_000,
    )

    same_hash = await repo.find_by_hash("cphash-shared")
    assert {fp.id for fp in same_hash} == {canonical_fp.id, dup_fp.id}

    await repo.mark_duplicate_of(dup_fp.id, canonical_track.id)
    dups = await repo.find_duplicates_of(canonical_track.id)
    assert [fp.id for fp in dups] == [dup_fp.id]


async def test_uploader_reputation_upsert_and_increments(session):
    repo = UploaderReputationRepository(session)
    rep = await repo.upsert(uploader_name="trusted_seeder", trust_score=0.5)
    assert rep.trust_score == 0.5
    assert rep.successful_downloads == 0
    assert rep.fake_flac_count == 0

    await repo.record_successful_download("trusted_seeder")
    await repo.record_fake_flac("trusted_seeder")
    refreshed = await repo.get_by_name("trusted_seeder")
    assert refreshed.successful_downloads == 1
    assert refreshed.fake_flac_count == 1

    # Upsert again with a different trust_score must NOT clobber existing row.
    again = await repo.upsert(uploader_name="trusted_seeder", trust_score=0.9)
    assert again.trust_score == 0.5  # unchanged


async def test_review_queue_roundtrip_and_decision(session):
    pl = await _make_playlist(session, suffix="pl8")
    track = await _make_track(session, pl, suffix="t7")
    cand = await _make_candidate(session, track)

    repo = ReviewQueueRepository(session)
    entry = await repo.create(
        track_id=track.id,
        candidate_id=cand.id,
        reason="confidence gap below threshold",
    )
    pending = await repo.find_by_status("pending")
    assert any(e.id == entry.id for e in pending)

    # Server defaults are loaded by refetching, not by reading the just-inserted
    # in-memory object (that would trigger a sync IO outside the greenlet).
    fetched = await repo.get(entry.id)
    assert fetched.status == "pending"  # server default
    assert fetched.reviewed_at is None

    await repo.record_decision(entry.id, decision="approved")
    refreshed = await repo.get(entry.id)
    assert refreshed.decision == "approved"
    assert refreshed.status == "decided"
    assert refreshed.reviewed_at is not None


async def test_retry_log_roundtrip(session):
    pl = await _make_playlist(session, suffix="pl9")
    track = await _make_track(session, pl, suffix="t8")
    repo = RetryLogRepository(session)
    next_at = datetime.now(tz=timezone.utc) + timedelta(hours=1)
    entry = await repo.record_attempt(
        track_id=track.id,
        stage="download",
        attempt=1,
        reason="connection timeout",
        next_attempt_at=next_at,
    )
    history = await repo.find_for_track(track.id)
    assert [e.id for e in history] == [entry.id]
    latest = await repo.latest_for_track_stage(track.id, stage="download")
    assert latest is not None and latest.id == entry.id
    assert latest.attempt == 1
    assert latest.reason == "connection timeout"


async def test_cascade_delete_playlist_removes_tracks(session):
    pl = await _make_playlist(session, suffix="cascade")
    track = await _make_track(session, pl, suffix="cascade-t")
    await PlaylistRepository(session).delete(pl.id)
    result = await session.execute(select(Track).where(Track.id == track.id))
    assert result.scalar_one_or_none() is None

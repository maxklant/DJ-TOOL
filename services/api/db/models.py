"""SQLAlchemy 2.x declarative models for every table in DATABASE_SCHEMA.md.

Every column, default, index, constraint, and FK here is a literal mapping of
the frozen schema. If a discrepancy is suspected, the schema is the source of
truth — surface the conflict, don't silently diverge.
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    REAL,
    SmallInteger,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import TIMESTAMP, UUID
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    mapped_column,
    relationship,
)
from sqlalchemy.sql import func

from db.enums import TrackStatus, track_status_pg_enum


class Base(DeclarativeBase):
    pass


# --- shared column helpers ---------------------------------------------------

def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )


def _ts_now() -> Mapped[datetime]:
    return mapped_column(
        TIMESTAMP(timezone=True),
        server_default=func.now(),
    )


def _ts_nullable() -> Mapped[Optional[datetime]]:
    return mapped_column(TIMESTAMP(timezone=True))


# --- tables ------------------------------------------------------------------

class Playlist(Base):
    __tablename__ = "playlists"

    id: Mapped[uuid.UUID] = _uuid_pk()
    spotify_id: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    checksum: Mapped[str] = mapped_column(Text, nullable=False)
    imported_at: Mapped[datetime] = _ts_now()
    updated_at: Mapped[datetime] = _ts_now()

    tracks: Mapped[list["Track"]] = relationship(
        back_populates="playlist",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    __table_args__ = (
        Index("idx_playlists_checksum", "checksum"),
    )


class Track(Base):
    __tablename__ = "tracks"

    id: Mapped[uuid.UUID] = _uuid_pk()
    playlist_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("playlists.id", ondelete="CASCADE"),
        nullable=False,
    )
    artist: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_name: Mapped[Optional[str]] = mapped_column(Text)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    spotify_uri: Mapped[str] = mapped_column(Text, nullable=False)
    isrc: Mapped[Optional[str]] = mapped_column(Text)
    status: Mapped[TrackStatus] = mapped_column(
        track_status_pg_enum,
        nullable=False,
        server_default=text("'discovered'::track_status"),
    )
    bpm: Mapped[Optional[float]] = mapped_column(REAL)
    camelot_key: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = _ts_now()

    playlist: Mapped["Playlist"] = relationship(back_populates="tracks")
    candidates: Mapped[list["Candidate"]] = relationship(
        back_populates="track",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    __table_args__ = (
        Index("idx_tracks_playlist", "playlist_id"),
        Index("idx_tracks_status", "status"),
        Index("idx_tracks_normalized", "normalized_name"),
    )


class Candidate(Base):
    __tablename__ = "candidates"

    id: Mapped[uuid.UUID] = _uuid_pk()
    track_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tracks.id", ondelete="CASCADE"),
        nullable=False,
    )
    uploader: Mapped[str] = mapped_column(Text, nullable=False)
    filename: Mapped[str] = mapped_column(Text, nullable=False)
    size: Mapped[Optional[int]] = mapped_column(BigInteger)
    bitrate: Mapped[Optional[int]] = mapped_column(Integer)
    codec: Mapped[Optional[str]] = mapped_column(Text)
    score: Mapped[int] = mapped_column(Integer, nullable=False)
    confidence: Mapped[float] = mapped_column(REAL, nullable=False)
    source: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        server_default=text("'slskd'"),
    )
    download_url: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = _ts_now()

    track: Mapped["Track"] = relationship(back_populates="candidates")

    __table_args__ = (
        Index("idx_candidates_track", "track_id"),
        Index("idx_candidates_score", "track_id", text("score DESC")),
    )


class Download(Base):
    __tablename__ = "downloads"

    id: Mapped[uuid.UUID] = _uuid_pk()
    track_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tracks.id", ondelete="CASCADE"),
        nullable=False,
    )
    candidate_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("candidates.id"),
        nullable=False,
    )
    file_path: Mapped[str] = mapped_column(Text, nullable=False)
    hash_sha256: Mapped[Optional[str]] = mapped_column(Text)
    filesize: Mapped[Optional[int]] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        server_default=text("'completed'"),
    )
    downloaded_at: Mapped[datetime] = _ts_now()
    archived_at: Mapped[Optional[datetime]] = _ts_nullable()
    delete_after: Mapped[Optional[datetime]] = _ts_nullable()

    __table_args__ = (
        Index("idx_downloads_track", "track_id"),
        Index(
            "idx_downloads_delete_after",
            "delete_after",
            postgresql_where=text("delete_after IS NOT NULL"),
        ),
    )


class Validation(Base):
    __tablename__ = "validations"

    id: Mapped[uuid.UUID] = _uuid_pk()
    track_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tracks.id", ondelete="CASCADE"),
        nullable=False,
    )
    stage: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    bitrate: Mapped[Optional[int]] = mapped_column(Integer)
    spectral_cutoff_hz: Mapped[Optional[int]] = mapped_column(Integer)
    fake_flac: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default=text("FALSE"),
    )
    clipped: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default=text("FALSE"),
    )
    validation_score: Mapped[int] = mapped_column(Integer, nullable=False)
    suspicious: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default=text("FALSE"),
    )
    reason: Mapped[Optional[str]] = mapped_column(Text)
    validated_at: Mapped[datetime] = _ts_now()

    __table_args__ = (
        CheckConstraint("stage IN (1, 2)", name="validations_stage_check"),
        Index("idx_validations_track_stage", "track_id", "stage"),
    )


class Fingerprint(Base):
    __tablename__ = "fingerprints"

    id: Mapped[uuid.UUID] = _uuid_pk()
    track_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tracks.id", ondelete="CASCADE"),
        nullable=False,
    )
    chromaprint_hash: Mapped[str] = mapped_column(Text, nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    duplicate_of_track_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tracks.id"),
    )
    created_at: Mapped[datetime] = _ts_now()

    __table_args__ = (
        # No direct index on chromaprint_hash — real Chromaprint hashes
        # exceed btree's 2704-byte limit. Dedup compares by similarity, not
        # exact match, so no index is needed on the raw text. If exact
        # lookups are added later, use a functional MD5 index instead.
        Index(
            "idx_fingerprints_duplicate",
            "duplicate_of_track_id",
            postgresql_where=text("duplicate_of_track_id IS NOT NULL"),
        ),
    )


class UploaderReputation(Base):
    __tablename__ = "uploader_reputation"

    id: Mapped[uuid.UUID] = _uuid_pk()
    uploader_name: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    trust_score: Mapped[float] = mapped_column(
        REAL,
        nullable=False,
        server_default=text("0.0"),
    )
    fake_flac_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        server_default=text("0"),
    )
    successful_downloads: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        server_default=text("0"),
    )
    updated_at: Mapped[datetime] = _ts_now()


class ReviewQueueEntry(Base):
    __tablename__ = "review_queue"

    id: Mapped[uuid.UUID] = _uuid_pk()
    track_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tracks.id", ondelete="CASCADE"),
        nullable=False,
    )
    candidate_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("candidates.id"),
    )
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        server_default=text("'pending'"),
    )
    queued_at: Mapped[datetime] = _ts_now()
    reviewed_at: Mapped[Optional[datetime]] = _ts_nullable()
    decision: Mapped[Optional[str]] = mapped_column(Text)

    __table_args__ = (
        Index("idx_review_status", "status"),
        Index("idx_review_track", "track_id"),
    )


class RetryLogEntry(Base):
    __tablename__ = "retry_log"

    id: Mapped[uuid.UUID] = _uuid_pk()
    track_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tracks.id", ondelete="CASCADE"),
        nullable=False,
    )
    stage: Mapped[str] = mapped_column(Text, nullable=False)
    attempt: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    failed_at: Mapped[datetime] = _ts_now()
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    next_attempt_at: Mapped[Optional[datetime]] = _ts_nullable()

    __table_args__ = (
        Index("idx_retry_log_track", "track_id"),
    )


class LibraryTrack(Base):
    """One audio file in the NAS library (Chain 12). Filled by the
    library-scanner from the file's tags; the file itself is never changed."""

    __tablename__ = "library_tracks"

    id: Mapped[uuid.UUID] = _uuid_pk()
    rel_path: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    mtime_ns: Mapped[int] = mapped_column(BigInteger, nullable=False)
    artist: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    title: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    genre: Mapped[Optional[str]] = mapped_column(Text)
    folder_genre: Mapped[Optional[str]] = mapped_column(Text)
    bpm: Mapped[Optional[float]] = mapped_column(REAL)
    camelot_key: Mapped[Optional[str]] = mapped_column(Text)
    key_source: Mapped[Optional[str]] = mapped_column(Text)  # 'tag' | 'analysis' (Chain 13)
    key_analyzed_at: Mapped[Optional[datetime]] = _ts_nullable()
    key_error: Mapped[Optional[str]] = mapped_column(Text)
    duration_ms: Mapped[Optional[int]] = mapped_column(Integer)
    codec: Mapped[str] = mapped_column(Text, nullable=False)
    bitrate_kbps: Mapped[Optional[int]] = mapped_column(Integer)
    sample_rate: Mapped[Optional[int]] = mapped_column(Integer)
    first_seen_at: Mapped[datetime] = _ts_now()
    last_seen_at: Mapped[datetime] = _ts_now()
    missing_since: Mapped[Optional[datetime]] = _ts_nullable()

    __table_args__ = (
        Index("idx_library_tracks_bpm", "bpm"),
        Index("idx_library_tracks_key", "camelot_key"),
        Index("idx_library_tracks_folder_genre", "folder_genre"),
    )


class DjSet(Base):
    """A DJ set built from NAS library tracks (Chain 14)."""

    __tablename__ = "dj_sets"

    id: Mapped[uuid.UUID] = _uuid_pk()
    name: Mapped[str] = mapped_column(Text, nullable=False)
    notes: Mapped[Optional[str]] = mapped_column(Text)
    # Chain 17: 'rekordbox' sets come from a Rekordbox XML import and are
    # replaced on the next import of the same playlist (`source_key`).
    source: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'manual'"))
    source_key: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = _ts_now()
    updated_at: Mapped[datetime] = _ts_now()

    __table_args__ = (
        CheckConstraint("source IN ('manual', 'rekordbox')", name="ck_dj_sets_source"),
        Index("uq_dj_sets_rekordbox_key", "source_key", unique=True,
              postgresql_where=text("source = 'rekordbox'")),
    )


class DjSetTrack(Base):
    """Ordered membership of a library track in a set. The whole list is
    rewritten on every change, so `position` is always 0..n-1."""

    __tablename__ = "dj_set_tracks"

    set_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("dj_sets.id", ondelete="CASCADE"),
        primary_key=True,
    )
    position: Mapped[int] = mapped_column(Integer, primary_key=True)
    library_track_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("library_tracks.id", ondelete="CASCADE"),
        nullable=False,
    )

    __table_args__ = (Index("idx_dj_set_tracks_track", "library_track_id"),)


class WantedTrack(Base):
    """A track Max wants but has to get himself (Chain 16). Marked `found`
    when a matching file shows up in the NAS library."""

    __tablename__ = "wanted_tracks"

    id: Mapped[uuid.UUID] = _uuid_pk()
    artist: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    match_key: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    notes: Mapped[Optional[str]] = mapped_column(Text)
    url: Mapped[Optional[str]] = mapped_column(Text)
    origin: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'manual'"))
    track_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tracks.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'wanted'"))
    library_track_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("library_tracks.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = _ts_now()
    updated_at: Mapped[datetime] = _ts_now()
    found_at: Mapped[Optional[datetime]] = _ts_nullable()

    __table_args__ = (
        CheckConstraint("status IN ('wanted', 'found', 'dropped')", name="ck_wanted_status"),
        CheckConstraint("origin IN ('manual', 'pipeline', 'rekordbox')", name="ck_wanted_origin"),
        Index("idx_wanted_status", "status"),
    )


__all__ = [
    "Base",
    "Playlist",
    "Track",
    "Candidate",
    "Download",
    "Validation",
    "Fingerprint",
    "UploaderReputation",
    "ReviewQueueEntry",
    "RetryLogEntry",
    "LibraryTrack",
    "DjSet",
    "DjSetTrack",
    "WantedTrack",
]

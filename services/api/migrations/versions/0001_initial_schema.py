"""initial schema

Revision ID: 0001
Revises:
Create Date: 2026-05-10
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


TRACK_STATUS_VALUES = (
    "discovered",
    "normalized",
    "searching",
    "scored",
    "downloading",
    "downloaded",
    "validating",
    "pending_enrichment",
    "enriching",
    "fingerprinted",
    "exported",
    "rejected",
    "failed_review",
)


def upgrade() -> None:
    # Postgres 13+ ships gen_random_uuid() in core; no extension needed on PG 16.

    op.execute(
        "CREATE TYPE track_status AS ENUM ("
        + ", ".join(f"'{v}'" for v in TRACK_STATUS_VALUES)
        + ")"
    )

    track_status_pg = postgresql.ENUM(
        *TRACK_STATUS_VALUES,
        name="track_status",
        create_type=False,
    )

    op.create_table(
        "playlists",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("spotify_id", sa.Text(), nullable=False, unique=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("checksum", sa.Text(), nullable=False),
        sa.Column(
            "imported_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.text("NOW()"),
        ),
        sa.Column(
            "updated_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.text("NOW()"),
        ),
    )
    op.create_index("idx_playlists_checksum", "playlists", ["checksum"])

    op.create_table(
        "tracks",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "playlist_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("playlists.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("artist", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("normalized_name", sa.Text()),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("spotify_uri", sa.Text(), nullable=False),
        sa.Column("isrc", sa.Text()),
        sa.Column(
            "status",
            track_status_pg,
            nullable=False,
            server_default=sa.text("'discovered'::track_status"),
        ),
        sa.Column(
            "created_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.text("NOW()"),
        ),
    )
    op.create_index("idx_tracks_playlist", "tracks", ["playlist_id"])
    op.create_index("idx_tracks_status", "tracks", ["status"])
    op.create_index("idx_tracks_normalized", "tracks", ["normalized_name"])

    op.create_table(
        "candidates",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "track_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tracks.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("uploader", sa.Text(), nullable=False),
        sa.Column("filename", sa.Text(), nullable=False),
        sa.Column("bitrate", sa.Integer()),
        sa.Column("codec", sa.Text()),
        sa.Column("score", sa.Integer(), nullable=False),
        sa.Column("confidence", sa.REAL(), nullable=False),
        sa.Column(
            "source",
            sa.Text(),
            nullable=False,
            server_default=sa.text("'slskd'"),
        ),
        sa.Column("download_url", sa.Text()),
        sa.Column(
            "created_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.text("NOW()"),
        ),
    )
    op.create_index("idx_candidates_track", "candidates", ["track_id"])
    # Composite (track_id, score DESC). Use raw SQL — Alembic's create_index
    # does not express per-column DESC ordering portably.
    op.execute(
        "CREATE INDEX idx_candidates_score "
        "ON candidates (track_id, score DESC)"
    )

    op.create_table(
        "downloads",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "track_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tracks.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "candidate_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("candidates.id"),
            nullable=False,
        ),
        sa.Column("file_path", sa.Text(), nullable=False),
        sa.Column("hash_sha256", sa.Text()),
        sa.Column("filesize", sa.BigInteger()),
        sa.Column(
            "status",
            sa.Text(),
            nullable=False,
            server_default=sa.text("'completed'"),
        ),
        sa.Column(
            "downloaded_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.text("NOW()"),
        ),
        sa.Column("archived_at", postgresql.TIMESTAMP(timezone=True)),
        sa.Column("delete_after", postgresql.TIMESTAMP(timezone=True)),
    )
    op.create_index("idx_downloads_track", "downloads", ["track_id"])
    op.create_index(
        "idx_downloads_delete_after",
        "downloads",
        ["delete_after"],
        postgresql_where=sa.text("delete_after IS NOT NULL"),
    )

    op.create_table(
        "validations",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "track_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tracks.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("stage", sa.SmallInteger(), nullable=False),
        sa.Column("bitrate", sa.Integer()),
        sa.Column("spectral_cutoff_hz", sa.Integer()),
        sa.Column(
            "fake_flac",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("FALSE"),
        ),
        sa.Column(
            "clipped",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("FALSE"),
        ),
        sa.Column("validation_score", sa.Integer(), nullable=False),
        sa.Column(
            "suspicious",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("FALSE"),
        ),
        sa.Column("reason", sa.Text()),
        sa.Column(
            "validated_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.text("NOW()"),
        ),
        sa.CheckConstraint("stage IN (1, 2)", name="validations_stage_check"),
    )
    op.create_index(
        "idx_validations_track_stage", "validations", ["track_id", "stage"]
    )

    op.create_table(
        "fingerprints",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "track_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tracks.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("chromaprint_hash", sa.Text(), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column(
            "duplicate_of_track_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tracks.id"),
        ),
        sa.Column(
            "created_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.text("NOW()"),
        ),
    )
    op.create_index(
        "idx_fingerprints_chromaprint", "fingerprints", ["chromaprint_hash"]
    )
    op.create_index(
        "idx_fingerprints_duplicate",
        "fingerprints",
        ["duplicate_of_track_id"],
        postgresql_where=sa.text("duplicate_of_track_id IS NOT NULL"),
    )

    op.create_table(
        "uploader_reputation",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("uploader_name", sa.Text(), nullable=False, unique=True),
        sa.Column(
            "trust_score",
            sa.REAL(),
            nullable=False,
            server_default=sa.text("0.0"),
        ),
        sa.Column(
            "fake_flac_count",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "successful_downloads",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "updated_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.text("NOW()"),
        ),
    )

    op.create_table(
        "review_queue",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "track_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tracks.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "candidate_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("candidates.id"),
        ),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column(
            "status",
            sa.Text(),
            nullable=False,
            server_default=sa.text("'pending'"),
        ),
        sa.Column(
            "queued_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.text("NOW()"),
        ),
        sa.Column("reviewed_at", postgresql.TIMESTAMP(timezone=True)),
        sa.Column("decision", sa.Text()),
    )
    op.create_index("idx_review_status", "review_queue", ["status"])
    op.create_index("idx_review_track", "review_queue", ["track_id"])

    op.create_table(
        "retry_log",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "track_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tracks.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("stage", sa.Text(), nullable=False),
        sa.Column("attempt", sa.SmallInteger(), nullable=False),
        sa.Column(
            "failed_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.text("NOW()"),
        ),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("next_attempt_at", postgresql.TIMESTAMP(timezone=True)),
    )
    op.create_index("idx_retry_log_track", "retry_log", ["track_id"])


def downgrade() -> None:
    # Reverse dependency order: drop tables that hold FKs first.
    op.drop_index("idx_retry_log_track", table_name="retry_log")
    op.drop_table("retry_log")

    op.drop_index("idx_review_track", table_name="review_queue")
    op.drop_index("idx_review_status", table_name="review_queue")
    op.drop_table("review_queue")

    op.drop_table("uploader_reputation")

    op.drop_index("idx_fingerprints_duplicate", table_name="fingerprints")
    op.drop_index("idx_fingerprints_chromaprint", table_name="fingerprints")
    op.drop_table("fingerprints")

    op.drop_index("idx_validations_track_stage", table_name="validations")
    op.drop_table("validations")

    op.drop_index("idx_downloads_delete_after", table_name="downloads")
    op.drop_index("idx_downloads_track", table_name="downloads")
    op.drop_table("downloads")

    op.execute("DROP INDEX IF EXISTS idx_candidates_score")
    op.drop_index("idx_candidates_track", table_name="candidates")
    op.drop_table("candidates")

    op.drop_index("idx_tracks_normalized", table_name="tracks")
    op.drop_index("idx_tracks_status", table_name="tracks")
    op.drop_index("idx_tracks_playlist", table_name="tracks")
    op.drop_table("tracks")

    op.drop_index("idx_playlists_checksum", table_name="playlists")
    op.drop_table("playlists")

    op.execute("DROP TYPE IF EXISTS track_status")

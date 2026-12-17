"""add library_tracks (Chain 12: NAS library)

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-17

One row per audio file in the NAS library folder, filled by the
library-scanner from the file's own tags. Rows are never deleted when a file
disappears: `missing_since` is set instead, so a temporarily unmounted NAS
does not wipe the table.
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "0005"
down_revision: Union[str, None] = "0004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "library_tracks",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("rel_path", sa.Text(), nullable=False, unique=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("mtime_ns", sa.BigInteger(), nullable=False),
        sa.Column("artist", sa.Text(), nullable=False, server_default=sa.text("''")),
        sa.Column("title", sa.Text(), nullable=False, server_default=sa.text("''")),
        sa.Column("genre", sa.Text(), nullable=True),
        sa.Column("folder_genre", sa.Text(), nullable=True),
        sa.Column("bpm", sa.REAL(), nullable=True),
        sa.Column("camelot_key", sa.Text(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("codec", sa.Text(), nullable=False),
        sa.Column("bitrate_kbps", sa.Integer(), nullable=True),
        sa.Column("sample_rate", sa.Integer(), nullable=True),
        sa.Column(
            "first_seen_at",
            postgresql.TIMESTAMP(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "last_seen_at",
            postgresql.TIMESTAMP(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("missing_since", postgresql.TIMESTAMP(timezone=True), nullable=True),
    )
    op.create_index("idx_library_tracks_bpm", "library_tracks", ["bpm"])
    op.create_index("idx_library_tracks_key", "library_tracks", ["camelot_key"])
    op.create_index("idx_library_tracks_folder_genre", "library_tracks", ["folder_genre"])


def downgrade() -> None:
    op.drop_index("idx_library_tracks_folder_genre", table_name="library_tracks")
    op.drop_index("idx_library_tracks_key", table_name="library_tracks")
    op.drop_index("idx_library_tracks_bpm", table_name="library_tracks")
    op.drop_table("library_tracks")

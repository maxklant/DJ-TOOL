"""library_tracks key analysis columns (Chain 13)

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-17

`key_source` records where `camelot_key` came from ('tag' = the file's own
key tag, 'analysis' = library-analyzer). `key_analyzed_at` / `key_error`
make the analyzer idempotent: a track is analysed once, also when it fails.
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "0006"
down_revision: Union[str, None] = "0005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("library_tracks", sa.Column("key_source", sa.Text(), nullable=True))
    op.add_column(
        "library_tracks",
        sa.Column("key_analyzed_at", postgresql.TIMESTAMP(timezone=True), nullable=True),
    )
    op.add_column("library_tracks", sa.Column("key_error", sa.Text(), nullable=True))
    op.execute("UPDATE library_tracks SET key_source = 'tag' WHERE camelot_key IS NOT NULL")
    op.create_index(
        "idx_library_tracks_key_todo",
        "library_tracks",
        ["first_seen_at"],
        postgresql_where=sa.text(
            "camelot_key IS NULL AND key_analyzed_at IS NULL AND missing_since IS NULL"
        ),
    )


def downgrade() -> None:
    op.drop_index("idx_library_tracks_key_todo", table_name="library_tracks")
    op.drop_column("library_tracks", "key_error")
    op.drop_column("library_tracks", "key_analyzed_at")
    op.drop_column("library_tracks", "key_source")

"""wanted_tracks (Chain 16: manual download queue)

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-17
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "0008"
down_revision: Union[str, None] = "0007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "wanted_tracks",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("gen_random_uuid()")),
        sa.Column("artist", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("match_key", sa.Text(), nullable=False, unique=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column("origin", sa.Text(), nullable=False, server_default=sa.text("'manual'")),
        sa.Column("track_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("tracks.id", ondelete="SET NULL"), nullable=True),
        sa.Column("status", sa.Text(), nullable=False, server_default=sa.text("'wanted'")),
        sa.Column("library_track_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("library_tracks.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", postgresql.TIMESTAMP(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.Column("updated_at", postgresql.TIMESTAMP(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.Column("found_at", postgresql.TIMESTAMP(timezone=True), nullable=True),
        sa.CheckConstraint("status IN ('wanted', 'found', 'dropped')", name="ck_wanted_status"),
        sa.CheckConstraint("origin IN ('manual', 'pipeline')", name="ck_wanted_origin"),
    )
    op.create_index("idx_wanted_status", "wanted_tracks", ["status"])


def downgrade() -> None:
    op.drop_index("idx_wanted_status", table_name="wanted_tracks")
    op.drop_table("wanted_tracks")

"""dj_sets + dj_set_tracks (Chain 14: set builder)

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-17
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "0007"
down_revision: Union[str, None] = "0006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "dj_sets",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("gen_random_uuid()")),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", postgresql.TIMESTAMP(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.Column("updated_at", postgresql.TIMESTAMP(timezone=True), nullable=False,
                  server_default=sa.func.now()),
    )
    op.create_table(
        "dj_set_tracks",
        sa.Column("set_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("dj_sets.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("position", sa.Integer(), primary_key=True),
        sa.Column("library_track_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("library_tracks.id", ondelete="CASCADE"), nullable=False),
    )
    op.create_index("idx_dj_set_tracks_track", "dj_set_tracks", ["library_track_id"])


def downgrade() -> None:
    op.drop_index("idx_dj_set_tracks_track", table_name="dj_set_tracks")
    op.drop_table("dj_set_tracks")
    op.drop_table("dj_sets")

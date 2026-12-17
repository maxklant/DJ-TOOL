"""dj_sets.source/source_key + wanted origin 'rekordbox' (Chain 17: Rekordbox playlist import)

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-17
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0009"
down_revision: Union[str, None] = "0008"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("dj_sets", sa.Column("source", sa.Text(), nullable=False, server_default=sa.text("'manual'")))
    op.add_column("dj_sets", sa.Column("source_key", sa.Text(), nullable=True))
    op.create_check_constraint("ck_dj_sets_source", "dj_sets", "source IN ('manual', 'rekordbox')")
    op.create_index("uq_dj_sets_rekordbox_key", "dj_sets", ["source_key"], unique=True,
                    postgresql_where=sa.text("source = 'rekordbox'"))
    op.drop_constraint("ck_wanted_origin", "wanted_tracks", type_="check")
    op.create_check_constraint("ck_wanted_origin", "wanted_tracks",
                               "origin IN ('manual', 'pipeline', 'rekordbox')")


def downgrade() -> None:
    op.execute("UPDATE wanted_tracks SET origin = 'manual' WHERE origin = 'rekordbox'")
    op.drop_constraint("ck_wanted_origin", "wanted_tracks", type_="check")
    op.create_check_constraint("ck_wanted_origin", "wanted_tracks", "origin IN ('manual', 'pipeline')")
    op.drop_index("uq_dj_sets_rekordbox_key", table_name="dj_sets")
    op.drop_constraint("ck_dj_sets_source", "dj_sets", type_="check")
    op.drop_column("dj_sets", "source_key")
    op.drop_column("dj_sets", "source")

"""add tracks.bpm + tracks.camelot_key

Revision ID: 0004
Revises: 0003
Create Date: 2026-06-07

Adds the BPM (float) and Camelot key (text, e.g. "8A") columns to the
tracks table. Populated by:

- the Spotify ingest path (audio-features endpoint, fast + ~100% coverage)
- the metadata-worker after librosa analysis (overwrites Spotify values
  with more accurate librosa output, especially for EDM tracks where
  Spotify sometimes halves/doubles the tempo)

Both columns are nullable — pre-migration tracks carry no values until
either re-ingested or re-analysed.
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0004"
down_revision: Union[str, None] = "0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("tracks", sa.Column("bpm", sa.REAL(), nullable=True))
    op.add_column("tracks", sa.Column("camelot_key", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("tracks", "camelot_key")
    op.drop_column("tracks", "bpm")

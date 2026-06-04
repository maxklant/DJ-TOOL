"""drop idx_fingerprints_chromaprint

Revision ID: 0003
Revises: 0002
Create Date: 2026-06-03

The original schema created a btree index on `fingerprints.chromaprint_hash`,
but real Chromaprint hashes routinely exceed btree's per-row 2704-byte limit
(seen ~3.3 KB in production). Every fingerprint INSERT failed with
`asyncpg.exceptions.ProgramLimitExceededError`, blocking the entire back
half of the pipeline.

The dedup pipeline compares by Chromaprint *similarity*, not exact equality,
so an exact-match index isn't needed. Drop the index. If exact lookups are
ever wanted, add a functional MD5 index instead.
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0003"
down_revision: Union[str, None] = "0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # IF EXISTS — we already dropped this manually on the live box before
    # the migration was committed, so the alembic-side drop must be safe to
    # run against a database that doesn't have the index anymore.
    op.execute("DROP INDEX IF EXISTS idx_fingerprints_chromaprint")


def downgrade() -> None:
    op.create_index(
        "idx_fingerprints_chromaprint",
        "fingerprints",
        ["chromaprint_hash"],
    )

"""add candidates.size

Revision ID: 0002
Revises: 0001
Create Date: 2026-05-14

Adds the byte size slskd reports for a candidate file. The download-worker
must pass it back to slskd when initiating a transfer — slskd aborts the
transfer when the declared size does not match the remote file. Nullable:
candidate rows created before this migration carry no size.
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0002"
down_revision: Union[str, None] = "0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("candidates", sa.Column("size", sa.BigInteger(), nullable=True))


def downgrade() -> None:
    op.drop_column("candidates", "size")

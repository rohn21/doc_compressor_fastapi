"""Add owner_key_hash columns to jobs and batches for API-key scoping.

Revision ID: 002_owner_key_hash
Revises: 001_initial
Create Date: 2026-12-25 23:05:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "002_owner_key_hash"
down_revision: str | None = "001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "batch_compression_jobs",
        sa.Column("owner_key_hash", sa.String(length=64), nullable=True),
    )
    op.create_index(
        op.f("ix_batch_compression_jobs_owner_key_hash"),
        "batch_compression_jobs",
        ["owner_key_hash"],
        unique=False,
    )

    op.add_column(
        "compression_jobs",
        sa.Column("owner_key_hash", sa.String(length=64), nullable=True),
    )
    op.create_index(
        op.f("ix_compression_jobs_owner_key_hash"),
        "compression_jobs",
        ["owner_key_hash"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_compression_jobs_owner_key_hash"), table_name="compression_jobs")
    op.drop_column("compression_jobs", "owner_key_hash")
    op.drop_index(
        op.f("ix_batch_compression_jobs_owner_key_hash"),
        table_name="batch_compression_jobs",
    )
    op.drop_column("batch_compression_jobs", "owner_key_hash")

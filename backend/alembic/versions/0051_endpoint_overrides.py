"""ENH-011 DW-2 (Q2b, locked 2026-11-15): the operator's one-run overrides of the marked-data
refusal.

``dw_endpoint_overrides`` records each override the operator filed or approved (the run it names
by request digest, the facts the operator saw, the reason) and its single use (``status`` set to
``used`` by a conditional UPDATE, with the run that used it). A new table: no existing row
changes.

Revision ID: 0051
Revises: 0050
Create Date: 2026-11-26
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0051"
down_revision: str | None = "0050"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "dw_endpoint_overrides"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", sa.String(40), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("entry", sa.String(32), nullable=False),
        sa.Column("role", sa.String(32), nullable=False),
        sa.Column("host", sa.Text(), nullable=False),
        sa.Column("base_url", sa.Text(), nullable=False),
        sa.Column("locality_basis", sa.Text(), nullable=False),
        sa.Column("version_ids", postgresql.JSONB(), nullable=False),
        sa.Column("source_ids", postgresql.JSONB(), nullable=False),
        sa.Column("markings", postgresql.JSONB(), nullable=False),
        sa.Column("request", postgresql.JSONB(), nullable=False),
        sa.Column("request_digest", sa.String(80), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("requested_by", sa.Text(), nullable=False),
        sa.Column("approved_by", sa.Text(), nullable=False),
        sa.Column("approval_id", sa.String(40)),
        sa.Column("used_ref", sa.Text()),
        sa.Column("used_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{TABLE}")),
        sa.CheckConstraint("status IN ('granted', 'used')", name=op.f(f"ck_{TABLE}_status_valid")),
        sa.CheckConstraint("length(reason) > 0", name=op.f(f"ck_{TABLE}_reason_present")),
        sa.CheckConstraint("length(approved_by) > 0", name=op.f(f"ck_{TABLE}_approved_by_present")),
        sa.CheckConstraint(
            "(status = 'used') = (used_at IS NOT NULL)",
            name=op.f(f"ck_{TABLE}_used_at_matches_status"),
        ),
    )
    op.create_index("ix_dw_endpoint_overrides_digest_status", TABLE, ["request_digest", "status"])
    op.create_index("ix_dw_endpoint_overrides_used_ref", TABLE, ["used_ref"])


def downgrade() -> None:
    op.drop_index("ix_dw_endpoint_overrides_used_ref", table_name=TABLE)
    op.drop_index("ix_dw_endpoint_overrides_digest_status", table_name=TABLE)
    op.drop_table(TABLE)

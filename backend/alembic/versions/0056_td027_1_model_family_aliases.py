"""dw_model_family_aliases: the operator's model-family alias table (TD-027-1; 027 FPRD OQ-3).

Operator decision 2026-12-18: the alias table that ``model_families`` shipped empty becomes
operator-editable in the UI and the MCP server. Append-only history (set and clear rows); the
alias in force for a key is its latest row when that row is a ``set``. ``origin`` must be
``'operator'``: an agent's request is written only once approved, as the operator's change.

The downgrade drops the table and every alias with it: family decisions then use the stripped
keys alone, as before 0056.

Revision ID: 0056
Revises: 0055
Create Date: 2026-12-18
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0056"
down_revision: str | None = "0055"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "dw_model_family_aliases"
KEY_PATTERN = "^[a-z0-9][a-z0-9._-]{0,127}$"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("alias_key", sa.String(length=128), nullable=False),
        sa.Column("action", sa.String(length=16), nullable=False),
        sa.Column("family", sa.String(length=128), nullable=True),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("set_by", sa.Text(), nullable=False),
        sa.Column("origin", sa.String(length=16), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("action IN ('set', 'clear')", name=op.f(f"ck_{TABLE}_action_valid")),
        sa.CheckConstraint(f"alias_key ~ '{KEY_PATTERN}'", name=op.f(f"ck_{TABLE}_alias_key_form")),
        sa.CheckConstraint(
            f"(action = 'clear' AND family IS NULL) OR "
            f"(action = 'set' AND family ~ '{KEY_PATTERN}' AND family <> alias_key)",
            name=op.f(f"ck_{TABLE}_family_coherent"),
        ),
        sa.CheckConstraint("length(btrim(reason)) > 0", name=op.f(f"ck_{TABLE}_reason_present")),
        sa.CheckConstraint("length(btrim(set_by)) > 0", name=op.f(f"ck_{TABLE}_set_by_present")),
        sa.CheckConstraint("origin = 'operator'", name=op.f(f"ck_{TABLE}_origin_operator_only")),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{TABLE}")),
    )
    op.create_index("ix_dw_model_family_aliases_key", TABLE, ["alias_key", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_dw_model_family_aliases_key", table_name=TABLE)
    op.drop_table(TABLE)

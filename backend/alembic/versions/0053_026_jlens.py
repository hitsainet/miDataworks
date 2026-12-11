"""Feature 026 (J-Lens Sets; FTDD §4.5): independence warnings and the token-check report kind.

- ``dw_label_runs.independence_warnings`` and ``dw_generation_runs.independence_warnings``:
  ``JSONB NOT NULL DEFAULT '[]'`` (FR-026.33). Existing rows read the default; no backfill.
- ``ck_dw_version_reports_kind_valid`` is dropped and recreated with ``jlens_token_check``.

The downgrade narrows the constraint, so it refuses while any ``jlens_token_check`` report
exists and names the count (the house pattern for a narrowing, as 0049).

Revision ID: 0053
Revises: 0052
Create Date: 2026-12-10
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0053"
down_revision: str | None = "0052"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

REPORTS = "dw_version_reports"
KIND_CK = "ck_dw_version_reports_kind_valid"
KINDS_BEFORE = (
    "profile",
    "shortcut_audit",
    "leakage",
    "contamination",
    "clusters",
    "trl_validation",
)
KINDS_AFTER = (*KINDS_BEFORE, "jlens_token_check")
WARNED = ("dw_label_runs", "dw_generation_runs")


def _kinds(kinds: tuple[str, ...]) -> str:
    return "kind IN (" + ", ".join(f"'{k}'" for k in kinds) + ")"


def upgrade() -> None:
    for table in WARNED:
        op.add_column(
            table,
            sa.Column(
                "independence_warnings",
                postgresql.JSONB(astext_type=sa.Text()),
                server_default=sa.text("'[]'::jsonb"),
                nullable=False,
            ),
        )
    op.drop_constraint(op.f(KIND_CK), REPORTS, type_="check")
    op.create_check_constraint(op.f(KIND_CK), REPORTS, _kinds(KINDS_AFTER))


def downgrade() -> None:
    count = (
        op.get_bind()
        .execute(
            sa.text(f"SELECT count(*) FROM {REPORTS} WHERE kind = 'jlens_token_check'")  # noqa: S608
        )
        .scalar_one()
    )
    if count:
        raise RuntimeError(
            f"0053 downgrade refused: {count} jlens_token_check report(s) exist; "
            "delete them first (the narrowed kind constraint would reject them)"
        )
    op.drop_constraint(op.f(KIND_CK), REPORTS, type_="check")
    op.create_check_constraint(op.f(KIND_CK), REPORTS, _kinds(KINDS_BEFORE))
    for table in WARNED:
        op.drop_column(table, "independence_warnings")

"""Feature 027 (Agreement, Calibration and Leakage Corrections; ENH-018; FTDD section 2).

- ``dw_label_runs.aggregation`` (JSONB, NULL): an aggregate run's method, method version, share
  counts and alpha (FR-027.1 - .4). NULL on every run aggregated before 027-P2; a run aggregated
  under 027-P0/P1 keeps its block in ``endpoint_snapshot["aggregation"]`` (no row is updated).
- ``dw_text_separability.auroc_ci_low``, ``auroc_ci_high``, ``resamples`` and
  ``resample_aurocs`` (NULL): the wording figure's bootstrap interval and its kept resamples'
  AUROCs (D-9 compares a role with a reference through their difference, FTID section 8), written
  by ``dw.wording/v3`` rows only (FR-027.22).
- ``ck_dw_calibration_verdicts_rule_valid`` gains ``paired_rater`` (FR-027.11; ``rule`` stays
  ``String(16)``, the name has 12 characters, FTID T1).

No backfill. The downgrade drops the columns and narrows the rule constraint, so it refuses
while any verdict carries ``paired_rater`` and names the count.

**A downgrade loses data, and a later upgrade does not bring it back** (027-P2 review F4). Dropping
``dw_label_runs.aggregation`` deletes every 027-P2 aggregate run's method, method version, share
counts and alpha; dropping the four ``dw_text_separability`` columns deletes every ``dw.wording/v3``
row's interval and kept resamples. Re-running 0055 adds the columns back as NULL, and those runs
and rows then read as computed before 027 until they are run again. The refusal guards only the
verdict rule. Take a backup first (docs/RUNBOOK.md, Backups) before downgrading past 0055.

Revision ID: 0055
Revises: 0054
Create Date: 2026-12-18
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0055"
down_revision: str | None = "0054"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

VERDICTS = "dw_calibration_verdicts"
RULE_CK = "ck_dw_calibration_verdicts_rule_valid"
RULES_BEFORE = ("operator_target", "held_out_rater", "default_c3")
RULES_AFTER = (*RULES_BEFORE, "paired_rater")
WORDING = "dw_text_separability"
WORDING_COLUMNS = ("auroc_ci_low", "auroc_ci_high", "resamples", "resample_aurocs")


def _rules(rules: tuple[str, ...]) -> str:
    return "rule IS NULL OR rule IN (" + ", ".join(f"'{r}'" for r in rules) + ")"


def upgrade() -> None:
    op.add_column(
        "dw_label_runs",
        sa.Column("aggregation", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.add_column(WORDING, sa.Column("auroc_ci_low", sa.Float(), nullable=True))
    op.add_column(WORDING, sa.Column("auroc_ci_high", sa.Float(), nullable=True))
    op.add_column(WORDING, sa.Column("resamples", sa.Integer(), nullable=True))
    op.add_column(
        WORDING, sa.Column("resample_aurocs", postgresql.ARRAY(sa.Float()), nullable=True)
    )
    op.drop_constraint(op.f(RULE_CK), VERDICTS, type_="check")
    op.create_check_constraint(op.f(RULE_CK), VERDICTS, _rules(RULES_AFTER))


def downgrade() -> None:
    """Destructive: drops ``aggregation`` and the wording interval columns with their data (see the
    module docstring); refuses while a verdict carries ``paired_rater``."""
    count = (
        op.get_bind()
        .execute(
            sa.text(f"SELECT count(*) FROM {VERDICTS} WHERE rule = 'paired_rater'")  # noqa: S608
        )
        .scalar_one()
    )
    if count:
        raise RuntimeError(
            f"0055 downgrade refused: {count} calibration verdict(s) use rule paired_rater; "
            "the narrowed rule constraint would reject them"
        )
    op.drop_constraint(op.f(RULE_CK), VERDICTS, type_="check")
    op.create_check_constraint(op.f(RULE_CK), VERDICTS, _rules(RULES_BEFORE))
    for column in WORDING_COLUMNS:
        op.drop_column(WORDING, column)
    op.drop_column("dw_label_runs", "aggregation")

"""Feature 026 (J-Lens Sets; FR-026.42; FTDD §6.11, R10): the ``jlens`` steering-setting kind.

A generation side may name a J-Lens intervention profile active in miServer (048). Its snapshot
stores ``kind = 'jlens'`` with the profile's id and name and NO steering-set hash (a J-Lens
profile has no SAE feature set), so:

- ``ck_dw_steering_snapshots_kind_valid`` gains ``jlens``;
- ``ck_dw_steering_snapshots_set_hash_shape`` allows a null hash for ``jlens`` as for ``none``.

The downgrade narrows both, so it refuses while any ``jlens`` snapshot exists and names the count.

Revision ID: 0054
Revises: 0053
Create Date: 2026-12-12
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0054"
down_revision: str | None = "0053"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "dw_steering_snapshots"
KIND_CK = "ck_dw_steering_snapshots_kind_valid"
HASH_CK = "ck_dw_steering_snapshots_set_hash_shape"
KINDS_BEFORE = ("none", "profile", "inline")
KINDS_AFTER = (*KINDS_BEFORE, "jlens")
HASH_BEFORE = (
    "(kind = 'none' AND set_hash IS NULL) OR "
    "(kind <> 'none' AND set_hash ~ '^sha256:[0-9a-f]{64}$')"
)
HASH_AFTER = (
    "(kind IN ('none', 'jlens') AND set_hash IS NULL) OR "
    "(kind NOT IN ('none', 'jlens') AND set_hash ~ '^sha256:[0-9a-f]{64}$')"
)


def _kinds(kinds: tuple[str, ...]) -> str:
    return "kind IN (" + ", ".join(f"'{k}'" for k in kinds) + ")"


def upgrade() -> None:
    op.drop_constraint(op.f(KIND_CK), TABLE, type_="check")
    op.create_check_constraint(op.f(KIND_CK), TABLE, _kinds(KINDS_AFTER))
    op.drop_constraint(op.f(HASH_CK), TABLE, type_="check")
    op.create_check_constraint(op.f(HASH_CK), TABLE, HASH_AFTER)


def downgrade() -> None:
    count = (
        op.get_bind()
        .execute(sa.text(f"SELECT count(*) FROM {TABLE} WHERE kind = 'jlens'"))  # noqa: S608
        .scalar_one()
    )
    if count:
        raise RuntimeError(
            f"0054 downgrade refused: {count} jlens steering snapshot(s) exist; "
            "delete their runs first (the narrowed kind constraint would reject them)"
        )
    op.drop_constraint(op.f(HASH_CK), TABLE, type_="check")
    op.create_check_constraint(op.f(HASH_CK), TABLE, HASH_BEFORE)
    op.drop_constraint(op.f(KIND_CK), TABLE, type_="check")
    op.create_check_constraint(op.f(KIND_CK), TABLE, _kinds(KINDS_BEFORE))

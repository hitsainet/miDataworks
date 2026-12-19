"""``dw_model_family_aliases``: the operator's model-family alias table (TD-027-1, operator decision
2026-12-18; 027 FPRD OQ-3).

Append-only history. Each row sets (``family`` present) or clears (``family`` NULL) the alias of one
family key; the alias in force for a key is its latest row when that row is a ``set``. Clearing is
kept as history, never a delete. ``origin`` is checked to equal ``'operator'``: an agent's request
becomes a row only once the operator approves it, and is then recorded as the operator's with the
agent and approval named in the reason (the warning-level pattern, ENH-006 G30), so the check is the
second wall behind the route's approval gate.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, Identity, Index, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from ..core.database import Base

#: A family key as ``model_families`` writes one: lower case, digits, ``.``, ``-`` and ``_``.
KEY_PATTERN = "^[a-z0-9][a-z0-9._-]{0,127}$"


class ModelFamilyAlias(Base):
    __tablename__ = "dw_model_family_aliases"
    __table_args__ = (
        CheckConstraint("action IN ('set', 'clear')", name="action_valid"),
        CheckConstraint(f"alias_key ~ '{KEY_PATTERN}'", name="alias_key_form"),
        CheckConstraint(
            f"(action = 'clear' AND family IS NULL) OR "
            f"(action = 'set' AND family ~ '{KEY_PATTERN}' AND family <> alias_key)",
            name="family_coherent",
        ),
        CheckConstraint("length(btrim(reason)) > 0", name="reason_present"),
        CheckConstraint("length(btrim(set_by)) > 0", name="set_by_present"),
        CheckConstraint("origin = 'operator'", name="origin_operator_only"),
        Index("ix_dw_model_family_aliases_key", "alias_key", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=False), primary_key=True)
    alias_key: Mapped[str] = mapped_column(String(128), nullable=False)
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    family: Mapped[str | None] = mapped_column(String(128))
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    set_by: Mapped[str] = mapped_column(Text, nullable=False)
    origin: Mapped[str] = mapped_column(String(16), nullable=False, default="operator")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

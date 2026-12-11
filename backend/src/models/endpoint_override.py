"""``dw_endpoint_overrides``: the operator's one-run overrides of the marked-data refusal
(ENH-011 DW-2, Q2b, locked 2026-11-15).

A version marked ``private_only`` or effectively ``sensitive`` is never sent to an external endpoint
(``services/endpoint_data_guard.py``). The operator may let exactly ONE run through: a row here
is written when the operator files the override, or approves an agent's request for it
(``external_endpoint_override``; an agent can file it, never decide it). It names the run by
``request_digest`` (the entry point, the role, the endpoint's host, the versions and sources read
and the request, canonical), the facts the operator saw (``markings``, ``host``,
``locality_basis``) and the reason. The run that uses it sets ``status = 'used'`` with a
conditional UPDATE and its own reference in ``used_ref``, so a second identical run finds no
grant and is refused again; a run's later re-checks (its execution, a resume) pass by
``used_ref``. Nothing here holds row text.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, Index, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from ..core.database import Base

OVERRIDE_STATUSES: tuple[str, ...] = ("granted", "used")


class EndpointOverride(Base):
    __tablename__ = "dw_endpoint_overrides"
    __table_args__ = (
        CheckConstraint(
            "status IN (" + ", ".join(f"'{s}'" for s in OVERRIDE_STATUSES) + ")",
            name="status_valid",
        ),
        CheckConstraint("length(reason) > 0", name="reason_present"),
        CheckConstraint("length(approved_by) > 0", name="approved_by_present"),
        CheckConstraint("(status = 'used') = (used_at IS NOT NULL)", name="used_at_matches_status"),
        Index("ix_dw_endpoint_overrides_digest_status", "request_digest", "status"),
        Index("ix_dw_endpoint_overrides_used_ref", "used_ref"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="granted")
    #: The entry point the run comes through (``label_run``, ``label_sample``, ...).
    entry: Mapped[str] = mapped_column(String(32), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    host: Mapped[str] = mapped_column(Text, nullable=False)
    base_url: Mapped[str] = mapped_column(Text, nullable=False)
    locality_basis: Mapped[str] = mapped_column(Text, nullable=False)
    version_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    source_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    #: ``[{version_id | source_id | declared, marking, marking_basis}]`` as the operator saw them.
    markings: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    #: The run's request as the refusal stated it (no row text).
    request: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    request_digest: Mapped[str] = mapped_column(String(80), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    requested_by: Mapped[str] = mapped_column(Text, nullable=False)
    approved_by: Mapped[str] = mapped_column(Text, nullable=False)
    #: The approval an agent's request was decided through; NULL when the operator filed it.
    approval_id: Mapped[str | None] = mapped_column(String(40))
    used_ref: Mapped[str | None] = mapped_column(Text)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

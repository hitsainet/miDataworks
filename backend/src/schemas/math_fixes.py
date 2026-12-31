"""Answers of the re-run list and the threshold register (027 FR-027.24, .25; FTDD 027 section 5)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel


class RerunAction(BaseModel):
    """Where to compute the artifact again: the screen, and the MCP tool with its arguments."""

    ui_path: str
    mcp_tool: str
    mcp_args: dict[str, Any]


class RerunItemOut(BaseModel):
    """One artifact computed before an ENH-018 fix."""

    kind: str
    id: str
    title: str
    fix_ids: list[str]
    #: the method it was computed with (None when the artifact does not record it)
    computed_with: str | None
    #: the method a re-run uses now
    current: str
    #: "Computed before ENH-018 fix <ids>. <consequence> Re-run: <action>."
    label: str
    action: RerunAction
    created_at: str | None


class RerunsOut(BaseModel):
    items: list[RerunItemOut]
    counts_by_kind: dict[str, int]
    total: int
    page: int
    limit: int


class ThresholdSource(BaseModel):
    """``paper`` (arXiv id and page), ``operator`` (a decision), ``derived``, or
    ``to_be_measured`` with its ``experiment``; ``ref`` ``Q-OP-21`` marks a provisional value the
    operator approved."""

    kind: str
    ref: str | None
    experiment: str | None


class ThresholdOut(BaseModel):
    name: str
    module: str
    attribute: str | None
    location: str | None
    #: read from the code now
    value: float | int | str | None
    unit: str | None
    gates: str
    source: ThresholdSource
    finding_rows: list[int]


class ThresholdsOut(BaseModel):
    items: list[ThresholdOut]

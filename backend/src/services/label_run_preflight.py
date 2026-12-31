"""The label-run preflight registry (FR-005.54; FTDD 005 section 6.5b; Stage 3, requested by 007).

Other features register checks that run when a label run is PLANNED, after the plan is built and
before the approval gate, so a refused run creates no approval and no job. A check receives the
plan context and either returns or raises :class:`PreflightRefused` with a stable code; the API
answers ``422`` with that code.

Registration is by appending in the feature's own module, imported from
``label_run_preflight_registrations.py``. Feature 007 registers ``JUDGE_IS_GENERATOR`` there once
it lands; a live-registry reachability test asserts each expected check is present.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any


class PreflightRefused(Exception):
    """``status_code`` is what the plan answers: ``422`` unless the check says otherwise (ENH-011
    DW-2's marked-data refusal is a ``409``)."""

    def __init__(
        self,
        code: str,
        message: str,
        details: dict[str, Any] | None = None,
        *,
        status_code: int = 422,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}
        self.status_code = status_code


@dataclass(frozen=True)
class PreflightContext:
    """What a check sees: the input version, role, resolved endpoint and model, row filter."""

    input_version_id: str
    role: str
    protocol: str
    base_url: str
    model_id: str
    model_revision: str | None
    labeler_identity: dict[str, Any]
    labeler_identity_hash: str
    row_filter: dict[str, Any] | None
    rows_to_score: int
    template_id: str | None
    rubric_id: str | None
    #: The start body as JSON (ENH-011 DW-2: an operator override names the run by it).
    request: dict[str, Any] | None = None


PreflightCheck = Callable[[PreflightContext], None]

#: The live registry, in registration order.
PREFLIGHT_CHECKS: list[PreflightCheck] = []


def register(check: PreflightCheck) -> PreflightCheck:
    """Add a check once (a module imported twice must not double-register)."""
    if check not in PREFLIGHT_CHECKS:
        PREFLIGHT_CHECKS.append(check)
    return check


def run_checks(context: PreflightContext) -> None:
    """Run every registered check; the first refusal propagates."""
    from . import label_run_preflight_registrations  # noqa: F401 - registers by import

    for check in list(PREFLIGHT_CHECKS):
        check(context)


# --- warnings (026 FR-026.33; FTID I13): checks that WARN, never refuse ----------------------


@dataclass(frozen=True)
class WarningContext:
    """What a warning check sees when a run starts: the labeler's identity, the run's declared
    subject model, and the input rows' existing labelers (``labeler -> rows``)."""

    role: str
    model_id: str
    model_revision: str | None
    subject_model: str | None
    run_kind: str
    run_id: str
    existing_labelers: dict[str, int]
    #: The operator's model-family alias table (TD-027-1), loaded when the run starts.
    family_aliases: dict[str, str] = field(default_factory=dict)


WarningCheck = Callable[[WarningContext], list[dict[str, Any]]]

#: The live registry of warning checks, in registration order.
PREFLIGHT_WARNINGS: list[WarningCheck] = []


def register_warning(check: WarningCheck) -> WarningCheck:
    if check not in PREFLIGHT_WARNINGS:
        PREFLIGHT_WARNINGS.append(check)
    return check


def run_warnings(context: WarningContext) -> list[dict[str, Any]]:
    """Every registered warning check's warnings, in order. A warning never stops a run."""
    from . import label_run_preflight_registrations  # noqa: F401 - registers by import

    out: list[dict[str, Any]] = []
    for check in list(PREFLIGHT_WARNINGS):
        out.extend(check(context))
    return out

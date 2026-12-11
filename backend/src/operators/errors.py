"""Typed operator errors with stable codes (FTID 003 sections 11 and 12; FTDD 003 section 5.2).

``OperatorError`` is both an :class:`~src.core.errors.AppError` (so the API renders the one
envelope, ADR-013) and feature 002's :class:`~src.services.operator_port.OperatorRefusal` (so
002's recipe validation and build orchestrator catch registry refusals as they already do).
The HTTP status for each code lives in ONE table, :data:`STATUS_FOR_CODE`.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..core.errors import AppError
from ..services.operator_port import OperatorRefusal

#: Every code this feature raises, with its HTTP status. A code missing here is a 500, by design:
#: ``test_api_operators.py`` raises each one through the live app.
STATUS_FOR_CODE: dict[str, int] = {
    "operator_not_found": 404,
    "operator_not_allowed": 409,
    "operator_invalid_manifest": 409,
    "params_invalid": 422,
    "version_unavailable": 409,
    "manifest_mismatch": 409,
    "conservation_violated": 409,
    "kind_effect_violated": 409,
    "event_invalid": 409,
    "no_threshold": 409,
    "agent_forbidden": 403,
    "entry_point_not_installed": 404,
    "worker_unavailable": 503,
    "endpoint_role_missing": 409,
    "endpoint_unconfigured": 409,
    "preview_not_found": 404,
    "preview_timeout": 504,
    "preview_failed": 409,
    "input_not_found": 404,
    "relay_override_conflict": 422,
    "statistics_missing": 409,
    "reason_required": 422,
    # PII run G3/G4 (2026-10-20): a stored runner failure, and Data Designer's template rules
    "designer_failed": 409,
    "datajuicer_failed": 409,
    "template_invalid": 422,
    "designer_unavailable": 503,
    # e2e run gaps (2026-10-21): the identifier, text and column operators' refusals
    "column_not_found": 422,
    "column_not_text": 422,
    "column_not_integer": 422,
    "output_column_exists": 409,
    "column_protected": 409,
    "rule_type_mismatch": 422,
    # ENH-006 D116 G8: dataworks_run_version_check runs what its manifest calls a check, and only that
    "operator_not_a_check": 409,
    # MCP gap G-4 (FU-7a, 2026-11-25): system columns are read-only, and Data Designer never sees them
    "system_column_write": 409,
    "system_column_not_visible": 422,
    # ENH-011 DW-2: marked rows refused to an external endpoint (services/endpoint_data_guard)
    "SENSITIVE_DATA_EXTERNAL_ENDPOINT": 409,
    "endpoint_data_undeclared": 409,
}


#: A step's refusal read back from a stored preview when its code has no row above. A step refuses
#: with its own code (``carrier_id_collision``, ``label_run_not_published``, ...), and a hand-kept row
#: for each is what let the first read 500 (ENH-006 D116 G8): the request was fine, the rows are not.
STEP_REFUSAL_STATUS = 409


class OperatorError(AppError, OperatorRefusal):
    """A refusal with a stable code; see :data:`STATUS_FOR_CODE`."""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        Exception.__init__(self, message)
        self.code = code
        self.message = message
        self.details = details or {}
        self.status_code = STATUS_FOR_CODE.get(code, 500)


class StepFailed(OperatorError):  # noqa: N818 - matches the FTID name feature 002 reads
    """A step violated the contract in the worker; feature 002's callback reads ``code``."""


def stored_refusal(error: Mapping[str, Any]) -> OperatorError:
    """The error a preview worker stored, as the route raises it: its code and details as they
    were, and a 4xx unless the table says otherwise (a timeout or a missing worker stays 5xx)."""
    code = str(error["code"])
    refusal = OperatorError(code, str(error["message"]), dict(error.get("details") or {}))
    if code not in STATUS_FOR_CODE:
        refusal.status_code = STEP_REFUSAL_STATUS
    return refusal


def not_found(name: str, version: str | None = None) -> OperatorError:
    ref = f"{name}@{version}" if version else name
    return OperatorError(
        "operator_not_found",
        f"No operator {ref} is installed. Open the Operators screen to see what is available.",
        {"operator": name, "version": version},
    )


def not_allowed(ref: str, why: str = "") -> OperatorError:
    return OperatorError(
        "operator_not_allowed",
        f"{ref} is installed but not allowed{': ' + why if why else ''}. "
        "Allow its entry point on the Operators screen, or choose another operator.",
        {"operator": ref},
    )

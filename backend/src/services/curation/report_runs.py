"""The curation report runner (feature 026 FTID I9; FTASKS 8.1), lifted from feature 004's routes
(``api/v1/endpoints/curation.py``) so the J-Lens overlap check runs its leakage and contamination
reports through the SAME function the curation routes call: one path, pinned by an AST test.

``run_report`` answers ``(status, body)``: ``200`` with a stored report when an identical one
exists, ``202`` with the running job when one is running, ``200`` after computing inline when the
inputs are under ``CURATION_INLINE_MAX_ROWS`` (and ``force_job`` is off), else ``202`` with a new
``curation_report`` job. ``latest`` reads the latest completed report of a kind or refuses with
``missing``.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from ...core.config import get_settings
from ..job_service import dispatch_queued
from . import api as curation_api
from . import report_service
from .codes import ReportInput
from .errors import CurationError
from .kinds import compute_for, guarded


def report_out(report: Any) -> dict[str, Any]:
    return {
        "id": report.id,
        "kind": report.kind,
        "state": report.state,
        "operator": f"{report.operator_name}@{report.operator_version}",
        "params": report.params,
        "inputs": report.inputs,
        "seed": report.seed,
        "result": report.result,
        "artefacts": report.artefacts,
        "job_id": report.job_id,
        "started_by": report.started_by,
        "completed_at": report.completed_at.isoformat() if report.completed_at else None,
    }


def input_rows(session: Session, inputs: list[ReportInput]) -> int:
    total = 0
    for ri in inputs:
        version = curation_api.require_version(session, ri.version_id)
        total += sum(int(s["rows"]) for s in version.splits if ri.split in (None, s["name"]))
    return total


def run_report(
    session: Session,
    kind: str,
    version_id: str,
    params: dict[str, Any],
    inputs: list[ReportInput],
    *,
    started_by: str,
    origin: str,
    force_job: bool = False,
) -> tuple[int, dict[str, Any]]:
    version = curation_api.require_version(session, version_id)
    existing = report_service.find_completed(session, kind, inputs, params)
    if existing is not None:
        return 200, {"outcome": "existing", "report": report_out(existing)}
    running = report_service.running_for(session, kind, inputs, params)
    if running is not None:
        return 202, {"outcome": "running", "job_id": running.job_id, "report_id": running.id}
    compute = guarded(compute_for(kind))
    rows = input_rows(session, inputs)
    if not force_job and rows <= get_settings().curation_inline_max_rows:
        _, report = report_service.find_or_run_inline(
            kind,
            inputs,
            params,
            int(version.seed),
            compute,
            started_by=started_by,
            origin=origin,
        )
        return 200, {"outcome": "inline", "report": report_out(report)}
    job, report = report_service.start_job(
        session,
        kind,
        inputs,
        params,
        int(version.seed),
        started_by=started_by,
        origin=origin,
    )
    dispatch_queued(session)
    return 202, {"outcome": "started", "job_id": job.id, "report_id": report.id}


def latest(session: Session, kind: str, version_id: str, missing: str, where: Any = None) -> Any:
    curation_api.require_version(session, version_id)
    report = report_service.latest_completed(session, version_id, kind, where=where)
    if report is None:
        raise CurationError(
            missing,
            f"No {kind.replace('_', ' ')} has been run for this version yet. Run it first.",
            {"version_id": version_id},
        )
    return report

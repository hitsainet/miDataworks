"""The J-Lens token check (feature 026, FR-026.23; FTID I12; PD-026-8; FTASKS 12.1 - 12.3).

A lens direction is one unembedding row, so a concept or answer string is strongest as a single
token of the set's model. miWorkbench answers that from the model's own tokenizer
(``POST /api/v1/jlens/token-check``, 1 - 32 strings per call). This module asks it for every unique
string a set names (a minimal-pairs set: its ``concept`` and ``answer`` values; a control
vocabulary: its ``token`` values) and stores the answer as a ``jlens_token_check`` version report.

It never refuses for a missing sibling (standalone first): with no miWorkbench configured, a
miWorkbench whose OpenAPI lacks either route, or a model miWorkbench does not hold, the report is
stored as ``not_measured`` with the reason, every string counted, and a build or publish goes on.
Only an unreachable or refusing miWorkbench is an error (nothing is stored). The detection reads
the served OpenAPI before any token-check call (control M-16).

:func:`block` is the mark's ``token_check`` (``marks.shipped_jlens``): the newest report's state,
reason, string count, unusable count and id, or ``not_run`` when the set was never checked.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import Any

import pyarrow.parquet as pq
from sqlalchemy.orm import Session

from ...clients import miworkbench_client as mc
from ...core.canonical_json import canonical_sha256
from ...core.clock import utc_now
from ...core.config import get_settings
from ...core.errors import AppError
from ...core.storage import resolve_under_data_dir
from ...models.curation import ReportKind, ReportState, VersionReport
from ...models.version import Version
from ..curation.api import require_version
from ..identity import bytes_sha256

KIND = ReportKind.JLENS_TOKEN_CHECK.value
OPERATOR = "jlens_token_check"
OPERATOR_VERSION = "1"
#: the columns whose values are checked, per set kind
CHECKED_COLUMNS: dict[str, tuple[str, ...]] = {
    "minimal_pairs": ("concept", "answer"),
    "control_vocabulary": ("token",),
}
NOT_CONFIGURED = "not_configured"
ROUTE_NOT_SERVED = "route_not_served"
MODEL_NOT_IN_MIWORKBENCH = "model_not_in_miworkbench"
NOT_RUN = "not_run"


def _marks(version: Version) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    return [(s, dict(s["jlens"])) for s in version.splits or [] if s.get("jlens")]


def checkable(version: Version) -> tuple[str, str] | None:
    """``(set kind, model id)`` when the version is a set whose strings are checked."""
    for _, mark in _marks(version):
        if mark.get("set_kind") in CHECKED_COLUMNS:
            return str(mark["set_kind"]), str(mark["model_id"])
    return None


def strings_of(version: Version, set_kind: str) -> list[str]:
    """Every unique non-empty value of the kind's checked columns, in first-seen order."""
    seen: dict[str, None] = {}
    for split, _ in _marks(version):
        path = resolve_under_data_dir(split["path"])
        names = pq.read_schema(path).names
        columns = [c for c in CHECKED_COLUMNS[set_kind] if c in names]
        if not columns:
            continue
        table = pq.read_table(path, columns=columns)
        for column in columns:
            for value in table.column(column).to_pylist():
                if value is not None and str(value).strip():
                    seen.setdefault(str(value), None)
    return list(seen)


def _detect(client: mc.MiWorkbenchClient) -> bool:
    paths = client.openapi().get("paths") or {}
    return "post" in (paths.get(mc.JLENS_TOKEN_CHECK_PATH) or {}) and "get" in (
        paths.get(mc.MODELS_PATH) or {}
    )


def measure(
    model_id: str, strings: Sequence[str], base_url: str | None
) -> tuple[str | None, list[dict[str, Any]]]:
    """``(reason, per-string results)``: reason ``None`` when measured."""
    if not base_url:
        return NOT_CONFIGURED, []
    try:
        with mc.MiWorkbenchClient(base_url) as client:
            if not _detect(client):
                return ROUTE_NOT_SERVED, []
            matches = [m for m in client.models() if m.get("repo_id") == model_id]
            if not matches:
                return MODEL_NOT_IN_MIWORKBENCH, []
            workbench_id = str(matches[0]["id"])
            results: list[dict[str, Any]] = []
            batch = mc.TOKEN_CHECK_BATCH
            for start in range(0, len(strings), batch):
                chunk = list(strings[start : start + batch])
                for sent, answer in zip(
                    chunk, client.token_check(workbench_id, chunk), strict=True
                ):
                    ids = [int(i) for i in answer.get("ids") or []]
                    single = bool(answer.get("usable")) and len(ids) == 1
                    results.append(
                        {
                            "string": sent,
                            "single_token": single,
                            "token_id": ids[0] if single else None,
                            "n_tokens": int(answer.get("n_tokens", len(ids))),
                        }
                    )
            return None, results
    except mc.MiWorkbenchError as exc:
        raise AppError(
            f"{exc.message} The token check stored nothing; run it again when miWorkbench answers.",
            code=exc.code,
            status_code=502,
            details={"status": exc.status},
        ) from exc


def run(
    session: Session,
    version_id: str,
    *,
    started_by: str,
    origin: str,
    base_url: str | None = None,
) -> dict[str, Any]:
    """Measure and store one ``jlens_token_check`` report; answers :func:`read`'s shape."""
    version = require_version(session, version_id)
    found = checkable(version)
    if found is None:
        raise AppError(
            f"Version {version.number} is not a J-Lens set whose strings are checked: only a "
            "minimal-pairs set (its concepts and answers) or a control vocabulary (its tokens).",
            code="jlens_token_check_not_applicable",
            status_code=409,
            details={"version_id": str(version.id), "kinds": sorted(CHECKED_COLUMNS)},
        )
    set_kind, model_id = found
    strings = strings_of(version, set_kind)
    url = base_url if base_url is not None else get_settings().mistudio_base_url
    reason, results = measure(model_id, strings, url)
    unusable = None if reason else sum(1 for r in results if not r["single_token"])
    measured_at = utc_now()
    params = {
        "model_id": model_id,
        "set_kind": set_kind,
        "strings_digest": canonical_sha256(strings),
        "measured_at": measured_at.isoformat(),
    }
    inputs = [{"version_id": str(version.id)}]
    row = VersionReport(
        id=str(uuid.uuid4()),
        version_id=str(version.id),
        kind=KIND,
        operator_name=OPERATOR,
        operator_version=OPERATOR_VERSION,
        manifest_hash=bytes_sha256(f"{OPERATOR}@{OPERATOR_VERSION}".encode()),
        params_hash=canonical_sha256(params),
        params=params,
        inputs=inputs,
        inputs_digest=canonical_sha256(inputs),
        seed=0,
        state=ReportState.COMPLETED,
        result={
            "state": "not_measured" if reason else "measured",
            "reason": reason,
            "model_id": model_id,
            "strings": len(strings),
            "unusable": unusable,
            "results": results,
        },
        artefacts=[],
        started_by=started_by,
        started_by_origin=origin,
        completed_at=measured_at,
    )
    session.add(row)
    session.flush()
    return read(session, version) or {}


def latest(session: Session, version: Version) -> VersionReport | None:
    from ..curation.report_service import latest_completed

    return latest_completed(session, str(version.id), KIND)


def read(session: Session, version: Version) -> dict[str, Any] | None:
    """The newest report as the route answers it (``None`` when the set was never checked)."""
    row = latest(session, version)
    if row is None or row.result is None:
        return None
    result = dict(row.result)
    return {
        "version_id": str(version.id),
        "report_id": str(row.id),
        "measured_at": row.completed_at.isoformat() if row.completed_at else None,
        **result,
    }


def block(session: Session, version: Version, set_kind: str) -> dict[str, Any] | None:
    """The mark's ``token_check`` (``JlensTokenCheck``); ``None`` for a kind that is not checked."""
    if set_kind not in CHECKED_COLUMNS:
        return None
    row = latest(session, version)
    if row is None or row.result is None:
        return {
            "state": "not_measured",
            "reason": NOT_RUN,
            "strings": 0,
            "unusable": None,
            "report_id": None,
        }
    r = row.result
    return {
        "state": r["state"],
        "reason": r["reason"],
        "strings": int(r["strings"]),
        "unusable": r["unusable"],
        "report_id": str(row.id),
    }

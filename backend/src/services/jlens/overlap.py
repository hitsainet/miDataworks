"""The fitting/evaluation overlap check (feature 026, FR-026.17 - .20; FTID I9; PD-026-23).

Composed from two existing report kinds, no new table: one leakage report on the fit version
against every evaluation version, and one contamination report per evaluation version with the
fit version as its benchmark. ``read`` sums them into the mark's ``overlap`` block. Overlap never
refuses (FR-026.20): publish reads the block only to emit caveats.

Both reports run through ``report_runs.run_report``, the function the curation routes call (one
path, FTASKS 8.1). Each pins the logical digests it read (the leakage report under
``logical_digests``, the contamination report under ``benchmark_logical_digests`` and
``version_logical_digest``); ``read`` answers ``not_checked`` when any pinned digest no longer
matches the version (control M-33), so a report over rows a version no longer holds is never
stated as current.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from sqlalchemy.orm import Session

from ...models.version import Version
from ..curation import report_runs, report_service
from ..curation.api import require_version
from ..curation.codes import ReportInput
from ..curation.contamination_service import (
    DEFAULT_N,
    SHORT_ROWS,
    reads_short_rows,
    version_logical_digest,
)
from ..curation.errors import CurationError
from ..curation.leakage_service import AGAINST_SEP, against_inputs, leakage_params
from ..duck import TEXT_CONTENT

#: PD-026-25 (T-B5): the containment N and the shortest row measured at its own length
N_MIN = 5


def contamination_params(
    fit: Version, eval_version: Version, n: int | None, n_min: int | None
) -> dict[str, Any]:
    return {
        "benchmark_source_ids": [],
        "n": int(n or DEFAULT_N),
        "content_read": TEXT_CONTENT,
        "short_rows": SHORT_ROWS,
        "benchmark_version_ids": [str(fit.id)],
        "benchmark_logical_digests": [version_logical_digest(fit)],
        "n_min": int(n_min or N_MIN),
        "version_logical_digest": version_logical_digest(eval_version),
    }


def run(
    session: Session,
    fit_version_id: str,
    eval_version_ids: Sequence[str],
    *,
    near_threshold: float | None = None,
    n: int | None = None,
    n_min: int | None = None,
    started_by: str,
    origin: str,
) -> dict[str, Any]:
    """Start (or find) the leakage report and one contamination report per evaluation version.
    Answers each report's ``(status, body)`` from the runner."""
    evals = list(dict.fromkeys(str(v) for v in eval_version_ids))
    fit = require_version(session, fit_version_id)
    inputs = against_inputs(session, str(fit.id), evals)
    params = leakage_params(None, near_threshold, against_version_ids=evals)
    versions = {str(fit.id): fit} | {e: require_version(session, e) for e in evals}
    params["logical_digests"] = {vid: version_logical_digest(v) for vid, v in versions.items()}
    status, body = report_runs.run_report(
        session, "leakage", str(fit.id), params, inputs, started_by=started_by, origin=origin
    )
    out: dict[str, Any] = {"leakage": {"status": status, **body}, "contamination": {}}
    for e in evals:
        status, body = report_runs.run_report(
            session,
            "contamination",
            e,
            contamination_params(fit, versions[e], n, n_min),
            [ReportInput(e)],
            started_by=started_by,
            origin=origin,
        )
        out["contamination"][e] = {"status": status, **body}
    return out


def _crosses(key: str, eval_id: str) -> bool:
    """A leakage pair key ``"<side>|<side>"`` between a fit split (a bare split name) and a split
    of ``eval_id`` (``"<split>@<eval id>"``)."""
    a, b = key.split("|", 1)
    suffix = f"{AGAINST_SEP}{eval_id}"
    return (a.endswith(suffix) and AGAINST_SEP not in b) or (
        b.endswith(suffix) and AGAINST_SEP not in a
    )


def _not_checked(against: list[str]) -> dict[str, Any]:
    return {"state": "not_checked", "against": against, "report_ids": [], "counts": None}


def read(session: Session, version: Version, against: Sequence[str]) -> dict[str, Any] | None:
    """The mark's ``overlap`` block: ``None`` when the declaration named no evaluation version,
    ``checked`` with counts summed over every named pair, or ``not_checked`` when a pair has no
    current report (none run, or a pinned digest no longer matches)."""
    if not against:
        return None
    names = [str(v) for v in against]
    fit_id = str(version.id)
    try:
        digests = {fit_id: version_logical_digest(version)} | {
            e: version_logical_digest(require_version(session, e)) for e in names
        }
    except CurationError:  # a named evaluation version is gone: nothing current pairs with it
        return _not_checked(names)

    leak = report_service.latest_completed(
        session,
        fit_id,
        "leakage",
        where=lambda r: set(names) <= set((r.params or {}).get("against_version_ids") or []),
    )
    if leak is None:
        return _not_checked(names)
    pinned = (leak.params or {}).get("logical_digests") or {}
    if any(pinned.get(vid) != d for vid, d in digests.items()):
        return _not_checked(names)
    result = leak.result or {}
    exact = sum(
        int(c)
        for k, c in (result.get("exact_pairs") or {}).items()
        if any(_crosses(k, e) for e in names)
    )
    near = sum(
        int(c)
        for k, c in (result.get("near_pairs") or {}).items()
        if any(_crosses(k, e) for e in names)
    )
    report_ids = [str(leak.id)]
    containment = unmeasured = 0
    for e in names:
        cont = report_service.latest_completed(
            session,
            e,
            "contamination",
            where=lambda r: (
                reads_short_rows(r.params)
                and fit_id in ((r.params or {}).get("benchmark_version_ids") or [])
            ),
        )
        if cont is None:
            return _not_checked(names)
        p = cont.params or {}
        pins = dict(
            zip(p["benchmark_version_ids"], p.get("benchmark_logical_digests") or [], strict=False)
        )
        if pins.get(fit_id) != digests[fit_id] or p.get("version_logical_digest") != digests[e]:
            return _not_checked(names)
        for entry in (cont.result or {}).get("benchmarks") or []:
            if entry.get("source_id") == fit_id:
                containment += int(entry["rows_overlapping"])
                unmeasured += int(entry["rows_unmeasured"])
        report_ids.append(str(cont.id))
    return {
        "state": "checked",
        "against": names,
        "report_ids": report_ids,
        "counts": {
            "exact": exact,
            "near": near,
            "containment": containment,
            "rows_unmeasured": unmeasured,
        },
    }

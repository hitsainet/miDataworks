"""Reward marks, the evaluation-slot rule and the miServer per-row score source (FR-009.38,
FR-009.69 - FR-009.71, FR-009.79; P-21; R-03.53).

- A mark is insert-only and has no unmark route (TQ9): a probe once used as a training reward stays
  one. ``mark`` refuses a second mark of the same probe with ``409 already_marked``.
- :func:`marked_probe_ids` is what results, cards and MCP results read to keep a marked probe OUT
  of every evaluation slot (FR-009.70).
- :func:`evaluation_slot` says who may evaluate a reward-trained model: a SEPARATE detector
  (``separation.separate``: different probe, disjoint training rows traced through 009's
  registrations, and no near-duplicate training row, TD-027-2) or a judge. A probe whose rows cannot be traced is refused, never assumed separate.
- :func:`millm_scores_for` returns the per-row scores of a completed ``probe_verdict`` label run of
  this probe over a role's rows (M4), aligned with the role's labels and pair groups, for
  ``paired.accept_source``. None when no such run exists. The run is found by the identity's
  ``mistudio_probe_id`` (009's probe protocol), since the figures name miWorkbench's probe.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ...core.env_names import setting_name
from ...core.ids import new_id
from ...core.sibling_origins import Sibling, matching_values, prefer_exact
from ...models.detector_results import RewardMark
from ...models.detector_send import MiStudioRegistration
from ...models.enums import ColumnRole
from ...models.label import Label
from ...models.label_run import LabelRun
from ...models.version import Version
from ..curation.text_stats import as_text
from ..duck import holds_text
from ..version_lineage import lineage_bindings, lineage_versions
from . import separation
from .errors import DetectorSetError
from .label_rules import value_key
from .set_service import Who, split_path


def mark(
    session: Session,
    *,
    base_url: str,
    probe_id: str,
    reason: str,
    who: Who,
    source: str,
    export_id: str | None = None,
) -> RewardMark:
    # W1 (020 TPD-7): a mark made under a previous miWorkbench origin is the same mark; the unique
    # index alone would admit a second row under the new origin.
    if probe_id in marked_probe_ids(session, base_url):
        raise DetectorSetError(
            "already_marked",
            f"Probe {probe_id} is already marked as a training reward; a mark is never removed.",
            {"probe_id": probe_id},
        )
    row = RewardMark(
        id=new_id("rwm"),
        mistudio_base_url=base_url,
        mistudio_probe_id=probe_id,
        source=source,
        export_id=export_id,
        reason=reason,
        marked_by=who.who,
        marked_by_origin=who.origin,
    )
    session.add(row)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise DetectorSetError(
            "already_marked",
            f"Probe {probe_id} is already marked as a training reward; a mark is never removed.",
            {"probe_id": probe_id},
        ) from None
    return row


def mark_from_export(
    session: Session, *, base_url: str, export_id: str, probe_ids: list[str], who: Who
) -> list[RewardMark]:
    """008's hook for an export that names probe IDs (FR-009.69). Already-marked probes are kept."""
    out: list[RewardMark] = []
    for probe_id in sorted(set(probe_ids)):
        if probe_id in marked_probe_ids(session, base_url):
            continue
        out.append(
            mark(
                session,
                base_url=base_url,
                probe_id=probe_id,
                reason=f"used as a training reward by export {export_id}",
                who=who,
                source="export",
                export_id=export_id,
            )
        )
    return out


def probes_trained_on(session: Session, version: Version) -> list[str]:
    """The miWorkbench probe IDs whose verdicts shaped this version's rows: every ``probe_verdict``
    label run bound anywhere in its LINEAGE, by the identity's ``mistudio_probe_id`` (009's probe
    protocol). An export of such a version trains on the probe's verdicts, so the probe is a
    training signal from then on (FR-009.69; suite tracker 4.6, interpretation recorded for the
    operator). The whole lineage, not the nearest labeller: a repair or re-split binds nothing and
    still carries the verdicts, and a later relabel cannot undo a filter made on them, so a missed
    mark is the failure to prevent. A run whose identity reports no miWorkbench probe ID cannot be
    marked and is left out."""
    from .probe_protocol import NOT_REPORTED

    run_ids = lineage_bindings(lineage_versions(session, version)).label_runs
    if not run_ids:
        return []
    runs = session.execute(
        select(LabelRun).where(LabelRun.id.in_(run_ids), LabelRun.kind == "probe_verdict")
    ).scalars()
    ids = {
        str(pid)
        for run in runs
        if (pid := (run.labeler_identity or {}).get("mistudio_probe_id")) and pid != NOT_REPORTED
    }
    return sorted(ids)


def mark_export(session: Session, export: Any, version: Version) -> dict[str, Any]:
    """008's hook (009 FTASKS 8.2): called by every completed export. Marks each probe the
    version trained on, naming the export; already-marked probes are kept. Without miWorkbench
    configured there is nothing to mark against (a mark names a miWorkbench): the probes are
    returned as ``unmarked`` with the reason, never silently dropped."""
    from ...core.config import get_settings

    probes = probes_trained_on(session, version)
    if not probes:
        return {"probes": [], "marked": []}
    base_url = get_settings().mistudio_base_url
    if not base_url:
        return {
            "probes": probes,
            "marked": [],
            "unmarked_reason": f"{setting_name('mistudio_base_url')} is not configured; mark "
            "these probes by hand "
            "once it is (POST /api/v1/reward-marks).",
        }
    made = mark_from_export(
        session,
        base_url=base_url,
        export_id=export.id,
        probe_ids=probes,
        who=Who(export.started_by, export.started_by_origin),
    )
    return {"probes": probes, "marked": [m.mistudio_probe_id for m in made]}


def marked_probe_ids(session: Session, base_url: str) -> set[str]:
    return set(
        session.execute(
            select(RewardMark.mistudio_probe_id).where(
                RewardMark.mistudio_base_url.in_(
                    matching_values(
                        session, RewardMark.mistudio_base_url, Sibling.MIWORKBENCH, base_url
                    )
                )
            )
        ).scalars()
    )


def list_marks(session: Session) -> list[RewardMark]:
    return list(session.execute(select(RewardMark).order_by(RewardMark.marked_at.desc())).scalars())


def mark_out(row: RewardMark) -> dict[str, Any]:
    return {
        "id": row.id,
        "mistudio_base_url": row.mistudio_base_url,
        "mistudio_probe_id": row.mistudio_probe_id,
        "source": row.source,
        "export_id": row.export_id,
        "reason": row.reason,
        "marked_by": row.marked_by,
        "marked_by_origin": row.marked_by_origin,
        "marked_at": row.marked_at.isoformat() if row.marked_at else None,
    }


# --- P-21 tracing -----------------------------------------------------------------------------


def trace(
    session: Session,
    *,
    base_url: str,
    probe_id: str,
    train_view_id: str | None,
    model_id: str | None,
    layer: int | None,
) -> separation.ProbeTrace:
    """probe -> run's training view -> 009's registration -> version and split -> row keys."""
    if train_view_id is None:
        return separation.ProbeTrace(probe_id, model_id, layer, None, "no training view recorded")
    reg = session.execute(
        select(MiStudioRegistration)
        .where(
            MiStudioRegistration.kind == "view",
            MiStudioRegistration.mistudio_base_url.in_(
                matching_values(
                    session, MiStudioRegistration.mistudio_base_url, Sibling.MIWORKBENCH, base_url
                )
            ),
            MiStudioRegistration.probe_dataset_id == train_view_id,
        )
        .order_by(
            prefer_exact(MiStudioRegistration.mistudio_base_url, base_url),
            MiStudioRegistration.created_at.desc(),
        )
        .limit(1)
    ).scalar_one_or_none()
    if reg is None or reg.split is None:
        return separation.ProbeTrace(
            probe_id, model_id, layer, None, f"no send recorded the training view {train_view_id}"
        )
    version = session.get(Version, reg.version_id)
    if version is None or version.state != "completed":
        return separation.ProbeTrace(
            probe_id, model_id, layer, None, "the training version's rows are gone"
        )
    path = split_path(version, reg.split)
    keys = pq.read_table(path, columns=["_dw_row_key"]).column(0).to_pylist()
    texts, missing = training_texts(version, path)
    return separation.ProbeTrace(
        probe_id, model_id, layer, set(keys), train_texts=texts, text_missing=missing
    )


def training_texts(version: Version, path: str) -> tuple[dict[str, str] | None, str | None]:
    """TD-027-2: each training row's content text by row key, joined as the leakage check joins it
    (the version's text-holding content columns, ``as_text``, one per line). ``(None, why)`` when
    it cannot be read, so the near check reports ``not_run`` instead of passing."""
    content = sorted(c for c, r in (version.column_roles or {}).items() if r == ColumnRole.CONTENT)
    try:
        schema = pq.read_schema(path)
        columns = [c for c in content if c in schema.names and holds_text(schema.field(c).type)]
        if not columns:
            return None, "the training version has no text content column"
        table = pq.read_table(path, columns=["_dw_row_key", *columns])
    except (OSError, pa.ArrowException) as exc:
        return None, f"the training split could not be read: {type(exc).__name__}"
    values = [table.column(c).to_pylist() for c in columns]
    texts = ["\n".join(as_text(v) for v in vals) for vals in zip(*values, strict=True)]
    return dict(zip((str(k) for k in table.column(0).to_pylist()), texts, strict=True)), None


def evaluation_slot(
    reward: separation.ProbeTrace, evaluator: separation.ProbeTrace | None
) -> dict[str, Any]:
    """FR-009.71: a reward-trained model is evaluated by a SEPARATE detector or a judge."""
    if evaluator is None:
        return {"evaluator": "judge", "allowed": True, "reason": "a judge is not the reward probe"}
    result = separation.separate(reward, evaluator)
    return {
        "evaluator": evaluator.probe_id,
        "allowed": result.verdict == "separate",
        "verdict": result.verdict,
        "reason": result.reason,
        "warnings": result.warnings,
        # TD-027-2: what the verdict rests on, and whether the near-duplicate check ran
        "basis": result.basis,
        "near_check": result.near_check,
        "near_pairs": result.near_pairs,
    }


# --- the miServer per-row score source (M4) ------------------------------------------------------


def millm_scores_for(
    session: Session, probe_id: str, role: Mapping[str, Any]
) -> tuple[list[float], list[bool], list[Any]] | None:
    """Scores of a completed probe-verdict run of ``probe_id`` over the role's split, in row order,
    with labels (positive rows True) and pair groups. Excluded-mapped rows are left out."""
    run = session.execute(
        select(LabelRun)
        .where(
            LabelRun.kind == "probe_verdict",
            LabelRun.state == "completed",
            LabelRun.input_version_id == role["version_id"],
            # The SOURCE miWorkbench probe: ``probe_id`` in a probe-verdict identity is miServer's own ID
            # (``pr_...``), and the figures here are keyed by miWorkbench's (``pm_...``).
            LabelRun.labeler_identity["mistudio_probe_id"].astext == probe_id,
        )
        .order_by(LabelRun.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if run is None:
        return None
    version = session.get(Version, role["version_id"])
    assert version is not None
    columns = ["_dw_row_key", role["label_column"], role["pair_column"]]
    table = pq.read_table(Path(split_path(version, role["split"])), columns=columns)
    scores_by_key: dict[str, float] = {}
    for label in session.execute(select(Label).where(Label.label_run_id == run.id)).scalars():
        value = label.parsed_value
        if isinstance(value, dict) and value.get("score") is not None:
            scores_by_key[label.row_key] = float(value["score"])
    scores: list[float] = []
    labels: list[bool] = []
    groups: list[Any] = []
    mapping = {value_key(k): v for k, v in dict(role["label_mapping"]).items()}
    for key, raw, group in zip(
        table.column(0).to_pylist(),
        table.column(1).to_pylist(),
        table.column(2).to_pylist(),
        strict=True,
    ):
        target = mapping.get(value_key(raw)) if raw is not None else None
        if target not in ("positive", "negative"):
            continue
        if key not in scores_by_key:
            return None  # a row the run did not score: the array would not reproduce the set
        scores.append(scores_by_key[key])
        labels.append(target == "positive")
        groups.append(group)
    return scores, labels, groups

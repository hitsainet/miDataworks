"""The re-run list (027 FR-027.24; ENH-018 BR-003, E1; FTDD 027 sections 4 and 6).

One registry, ``FIXES``, names every artifact kind 027 changed: its ENH-018 fix ids, the stored field
that says which method computed it, the test that finds an artifact computed BEFORE the fix, and the
action that computes it again (a UI path and an MCP tool). :func:`reruns` lists every such artifact.

Guarantees:
- read only: a detector selects, never updates (no row is back-filled, FTDD section 2);
- each detector reads a field that already exists (FTID IC-3) and the current method's name from its
  module at call time (FTID IC-4), so a later fix version changes one constant, not this file;
- every artifact appears once, under one kind, with its fix ids and its action.

The ENH-007 chains add a kind by appending a :class:`FixKind` to ``FIXES`` (FTID section 10).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import Integer, and_, cast, not_, or_, select
from sqlalchemy.orm import Session

from ..models.calibration import CalibrationRecord
from ..models.curation import VersionReport
from ..models.detector_results import AgreementReport
from ..models.generation import GenerationRun
from ..models.label_run import LabelRun
from ..models.publish import Publish
from ..models.recipe import RecipeBody
from ..models.text_separability import TextSeparability
from ..models.version import Version

#: Shown before each label (E1): "Computed before ENH-018 fix <ids>. <consequence>. Re-run: <action>."
LABEL_HEAD = "Computed before ENH-018 fix"


@dataclass(frozen=True)
class RerunItem:
    id: str
    title: str
    computed_with: str | None
    created_at: datetime | None
    mcp_args: dict[str, Any]


@dataclass(frozen=True)
class FixKind:
    """One changed artifact kind (FTDD section 6)."""

    kind: str
    fix_ids: tuple[str, ...]
    #: the stored field that names the method (FTDD section 4, "Fix-version field")
    version_field: str
    #: the current method's name, read live from its module
    current: Callable[[], str]
    consequence: str
    ui_path: str
    mcp_tool: str
    find: Callable[[Session], Iterable[RerunItem]]

    def label(self) -> str:
        return f"{LABEL_HEAD} {', '.join(self.fix_ids)}. {self.consequence} Re-run: {self.ui_path}."

    def item(self, found: RerunItem) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "id": found.id,
            "title": found.title,
            "fix_ids": list(self.fix_ids),
            "computed_with": found.computed_with,
            "current": self.current(),
            "label": self.label(),
            "action": {
                "ui_path": self.ui_path,
                "mcp_tool": self.mcp_tool,
                "mcp_args": found.mcp_args,
            },
            "created_at": found.created_at.isoformat() if found.created_at else None,
        }


def _fix(*ids: str) -> tuple[str, ...]:
    return tuple(f"DW-027-{i}" for i in ids)


# --- current method names, read at call time (IC-4) ----------------------------------------------


def _calibration_version() -> str:
    from .calibration.constants import CODE_VERSION

    return CODE_VERSION


def _aggregation_version() -> str:
    from .labeling.aggregation import METHOD_VERSION

    return METHOD_VERSION


def _near_pairs() -> str:
    from .curation.leakage_service import NEAR_PAIRS_EXACT

    return NEAR_PAIRS_EXACT


def _boilerplate() -> str:
    from .curation.contamination_service import BOILERPLATE

    return BOILERPLATE


def _overlap_floor() -> int:
    from .jlens.overlap import N_MIN

    return N_MIN


def _wording_version() -> str:
    from .detector_sets.separation_wording import MEASURE_VERSION

    return MEASURE_VERSION


def _agreement_version() -> str:
    from .detector_sets.agreement import METHOD_VERSION

    return METHOD_VERSION


#: Recipe steps whose operator version predates its 027 fix: operator -> versions computed before
OLD_OPERATOR_VERSIONS: dict[str, frozenset[str]] = {
    "dedup_minhash": frozenset({"1.0.0"}),
    "leakage_check": frozenset({"1.0.0"}),
    "decontaminate": frozenset({"1.0.0", "1.1.0"}),
}
#: their current versions, for the label
CURRENT_OPERATOR_VERSIONS = {
    "dedup_minhash": "1.1.0",
    "leakage_check": "1.1.0",
    "decontaminate": "1.2.0",
}


# --- detectors -------------------------------------------------------------------------------------


def _calibration_records(session: Session) -> Iterable[RerunItem]:
    code = CalibrationRecord.settings["code_version"].astext
    rows = session.execute(
        select(CalibrationRecord.id, code, CalibrationRecord.created_at)
        .where(or_(code.is_(None), code != _calibration_version()))
        .order_by(CalibrationRecord.created_at, CalibrationRecord.id)
    ).all()
    for rid, used, created in rows:
        yield RerunItem(
            str(rid),
            f"Calibration record {rid}",
            used,
            created,
            {"record_id": str(rid)},
        )


def _manifest_entries(session: Session) -> Iterable[RerunItem]:
    """A published version whose manifest holds a recorded calibration entry without
    ``method_version``."""
    rows = session.execute(
        select(Publish.id, Publish.version_id, Publish.published_manifest, Publish.created_at)
        .where(Publish.published_manifest.is_not(None))
        .order_by(Publish.created_at, Publish.id)
    ).all()
    for pid, vid, manifest, created in rows:
        content = (manifest or {}).get("content") or {}
        entries = (content.get("calibration") or []) if isinstance(content, dict) else []
        stale = [
            e
            for e in entries
            if isinstance(e, dict) and e.get("status") == "recorded" and not e.get("method_version")
        ]
        if stale:
            yield RerunItem(
                str(pid),
                f"Publish {pid} of version {vid} ({len(stale)} calibration entr"
                f"{'y' if len(stale) == 1 else 'ies'})",
                None,
                created,
                {"version_id": str(vid)},
            )


def _aggregate_runs(session: Session) -> Iterable[RerunItem]:
    snapshot_version = LabelRun.endpoint_snapshot["aggregation"]["method_version"].astext
    rows = session.execute(
        select(LabelRun.id, LabelRun.parent_run_ids, LabelRun.created_at)
        .where(
            LabelRun.kind == "aggregate",
            LabelRun.aggregation.is_(None),
            snapshot_version.is_(None),
        )
        .order_by(LabelRun.created_at, LabelRun.id)
    ).all()
    for rid, parents, created in rows:
        yield RerunItem(
            str(rid),
            f"Aggregate run {rid}",
            "majority (FR-005.45, no winning share)",
            created,
            {"run_ids": [str(p) for p in parents or []]},
        )


def _annotation_label_sets(session: Session) -> Iterable[RerunItem]:
    """A J-Lens annotation-labels version whose judge runs a computed-before aggregate run
    combined: the set may have read that run's verdicts (the build does not store which aggregate
    run it named, so this lists every candidate)."""
    stale_aggregates = [
        {str(p) for p in parents or []}
        for (parents,) in session.execute(
            select(LabelRun.parent_run_ids).where(
                LabelRun.kind == "aggregate",
                LabelRun.aggregation.is_(None),
                LabelRun.endpoint_snapshot["aggregation"]["method_version"].astext.is_(None),
            )
        ).all()
    ]
    if not stale_aggregates:
        return
    rows = session.execute(
        select(Version.id, Version.dataset_id, RecipeBody.body, Version.created_at)
        .join(RecipeBody, RecipeBody.hash == Version.recipe_hash)
        .where(
            RecipeBody.body["jlens"]["set_kind"].astext == "annotation_labels",
            Version.deleted_at.is_(None),
        )
        .order_by(Version.created_at, Version.id)
    ).all()
    for vid, dataset_id, body, created in rows:
        params = ((body or {}).get("jlens") or {}).get("params") or {}
        judges = {str(r) for r in params.get("judge_label_run_ids") or []}
        if any(judges and parents <= judges for parents in stale_aggregates):
            yield RerunItem(
                str(vid),
                f"J-Lens annotation-labels version {vid}",
                None,
                created,
                {"dataset_id": str(dataset_id), "judge_label_run_ids": sorted(judges)},
            )


def _same_family_runs(session: Session) -> Iterable[RerunItem]:
    """Generation runs and label runs a judge of the generator's family was allowed to grade
    (decided live from stored identities, FTDD section 4)."""
    from .generation import family_aliases, independence, rules

    aliases = family_aliases.load(session)  # TD-027-1: the operator's alias table, read now
    for rid, judge, generators, created in session.execute(
        select(
            GenerationRun.id,
            GenerationRun.judge_identity,
            GenerationRun.generator_identities,
            GenerationRun.created_at,
        )
        .where(GenerationRun.judge_identity.is_not(None))
        .order_by(GenerationRun.created_at, GenerationRun.id)
    ).all():
        if not judge or not judge.get("model_id"):
            continue
        conflicts = rules.judge_family_conflicts(
            rules.identity_from(judge),
            [rules.identity_from(g) for g in generators or []],
            aliases,
        )
        if conflicts:
            yield RerunItem(
                str(rid),
                f"Generation run {rid} (judge family {conflicts[0]['family']})",
                "identity rule (before the family rule)",
                created,
                {"run_id": str(rid)},
            )
    for rid, identity, version_id, created in session.execute(
        select(
            LabelRun.id, LabelRun.labeler_identity, LabelRun.input_version_id, LabelRun.created_at
        )
        .where(LabelRun.kind.in_(("judge", "classifier")), LabelRun.state == "completed")
        .order_by(LabelRun.created_at, LabelRun.id)
    ).all():
        model_id = (identity or {}).get("model_id")
        if not model_id:
            continue
        run_ids = independence.bound_generation_runs(session, str(version_id))
        if not run_ids:
            continue
        conflicts = rules.judge_family_conflicts(
            rules.generator_identity(str(model_id), None, None),
            independence.generator_identities(session, run_ids),
            aliases,
        )
        if conflicts:
            yield RerunItem(
                str(rid),
                f"Label run {rid} (labeler family {conflicts[0]['family']})",
                "identity rule (before the family rule)",
                created,
                {"run_id": str(rid)},
            )


def _reports(
    kind: str, stale: Any, describe: Callable[[dict[str, Any]], str | None]
) -> Callable[[Session], Iterable[RerunItem]]:
    def found(session: Session) -> Iterable[RerunItem]:
        rows = session.execute(
            select(
                VersionReport.id,
                VersionReport.version_id,
                VersionReport.params,
                VersionReport.created_at,
            )
            .where(VersionReport.kind == kind, VersionReport.state == "completed", stale())
            .order_by(VersionReport.created_at, VersionReport.id)
        ).all()
        for rid, vid, params, created in rows:
            yield RerunItem(
                str(rid),
                f"{kind.replace('_', ' ').capitalize()} report {rid} of version {vid}",
                describe(params or {}),
                created,
                {"version_id": str(vid)},
            )

    return found


def _leakage_stale() -> Any:
    near = VersionReport.params["near_pairs"].astext
    return or_(near.is_(None), near != _near_pairs())


def _overlap_stale() -> Any:
    """A J-Lens overlap containment report (a contamination report carrying ``n_min``) read under
    the floor of 8."""
    n_min = VersionReport.params["n_min"].astext
    return and_(n_min.is_not(None), cast(n_min, Integer) < _overlap_floor())


def _contamination_stale() -> Any:
    """No boilerplate mark, and not already listed as an overlap report (each artifact once)."""
    return and_(
        not_(VersionReport.params.has_key("boilerplate")),  # noqa: W601 - the JSONB ? operator
        not_(_overlap_stale()),
    )


def _old_operator_versions(session: Session) -> Iterable[RerunItem]:
    rows = session.execute(
        select(Version.id, Version.dataset_id, RecipeBody.body, Version.created_at)
        .join(RecipeBody, RecipeBody.hash == Version.recipe_hash)
        .where(Version.deleted_at.is_(None), Version.state == "completed")
        .order_by(Version.created_at, Version.id)
    ).all()
    for vid, dataset_id, body, created in rows:
        steps = [s for s in (body or {}).get("steps") or [] if isinstance(s, dict)]
        old = sorted(
            f"{s.get('operator')}@{s.get('version')}"
            for s in steps
            if str(s.get("version")) in OLD_OPERATOR_VERSIONS.get(str(s.get("operator")), ())
        )
        if old:
            yield RerunItem(
                str(vid),
                f"Version {vid} built with {', '.join(old)}",
                ", ".join(old),
                created,
                {"dataset_id": str(dataset_id)},
            )


def _wording_figures(session: Session) -> Iterable[RerunItem]:
    rows = session.execute(
        select(
            TextSeparability.version_id,
            TextSeparability.split,
            TextSeparability.sample_n,
            TextSeparability.measure_version,
            TextSeparability.computed_at,
        )
        .where(TextSeparability.measure_version == "dw.wording/v2")
        .order_by(TextSeparability.computed_at, TextSeparability.version_id)
    ).all()
    for vid, split, n, used, created in rows:
        yield RerunItem(
            f"{vid}/{split}/{n}",
            f"Wording figure of version {vid}, split {split} (n={n})",
            used,
            created,
            {"version_id": str(vid)},
        )


def _agreement_reports(session: Session) -> Iterable[RerunItem]:
    used = AgreementReport.figures["method_version"].astext
    rows = session.execute(
        select(AgreementReport.id, AgreementReport.version_id, AgreementReport.created_at)
        .where(or_(used.is_(None), used != _agreement_version()))
        .order_by(AgreementReport.created_at, AgreementReport.id)
    ).all()
    for rid, vid, created in rows:
        yield RerunItem(
            str(rid),
            f"Detector-set agreement report {rid}",
            None,
            created,
            {"version_id": str(vid)},
        )


FIXES: tuple[FixKind, ...] = (
    FixKind(
        "calibration_record",
        _fix("F01", "N01", "F09"),
        "settings.code_version",
        _calibration_version,
        "Only the ranking gate (AUROC) was measured: no calibration gate, the rater rule compared a "
        "point with an interval, and a small class was not flagged.",
        "Calibration → record → Compute again",
        "dataworks_compute_calibration",
        _calibration_records,
    ),
    FixKind(
        "manifest_calibration_entry",
        _fix("F01", "N01", "F09"),
        "CalibrationRef.method_version",
        _calibration_version,
        "The published manifest carries no calibration gate for this labeler.",
        "Publish → new version",
        "dataworks_publish_version",
        _manifest_entries,
    ),
    FixKind(
        "aggregate_label_run",
        _fix("F02", "F04"),
        "dw_label_runs.aggregation.method_version",
        _aggregation_version,
        "The aggregate states no winning share or agreement, and a tie read as a majority.",
        "Labeling → run → Aggregate again",
        "dataworks_aggregate_judges",
        _aggregate_runs,
    ),
    FixKind(
        "jlens_annotation_labels",
        _fix(
            "F02",
        ),
        "its aggregate run's aggregation.method_version",
        _aggregation_version,
        "The set's verdicts may come from an aggregate computed before the fix.",
        "J-Lens → annotation labels → Rebuild the set",
        "dataworks_build_annotation_labels",
        _annotation_label_sets,
    ),
    FixKind(
        "same_family_judge_run",
        _fix(
            "F03",
        ),
        "none (decided live from stored identities)",
        lambda: "family rule",
        "A judge of the generator's model family graded its output.",
        "Run again with a judge of another family",
        "dataworks_start_generation",
        _same_family_runs,
    ),
    FixKind(
        "leakage_report",
        _fix("F05", "N06"),
        "params.near_pairs",
        _near_pairs,
        "Near pairs were MinHash estimates, never confirmed exactly.",
        "Curation → Leakage → Run",
        "dataworks_run_leakage_check",
        _reports("leakage", _leakage_stale, lambda p: p.get("near_pairs")),
    ),
    FixKind(
        "old_operator_version",
        _fix("F06", "N03", "N04", "F05", "F10"),
        "the recipe step's operator version",
        lambda: ", ".join(f"{k}@{v}" for k, v in sorted(CURRENT_OPERATOR_VERSIONS.items())),
        "A step ran an operator version from before the fix.",
        "Recipes → Upgrade, then build",
        "dataworks_plan_recipe_upgrade",
        _old_operator_versions,
    ),
    FixKind(
        "contamination_report",
        _fix(
            "F10",
        ),
        "params.boilerplate",
        _boilerplate,
        "Boilerplate n-grams counted as contamination.",
        "Curation → Contamination → Run",
        "dataworks_run_contamination_check",
        _reports("contamination", _contamination_stale, lambda p: None),
    ),
    FixKind(
        "jlens_overlap_report",
        _fix(
            "F11",
        ),
        "params.n_min",
        lambda: f"n_min >= {_overlap_floor()}",
        "Containment was measured on rows shorter than 8 words.",
        "J-Lens → Overlap → Run",
        "dataworks_run_jlens_overlap",
        _reports("contamination", _overlap_stale, lambda p: f"n_min {p.get('n_min')}"),
    ),
    FixKind(
        "wording_figure",
        _fix(
            "F13",
        ),
        "measure_version",
        _wording_version,
        "The wording rule compared points with a fixed margin, without an interval.",
        "Detector set → Check",
        "dataworks_check_detector_set",
        _wording_figures,
    ),
    FixKind(
        "detector_agreement_report",
        _fix(
            "N05",
        ),
        "figures.method_version",
        _agreement_version,
        "Resamples without a class were not counted, and a small class was not flagged.",
        "Detector set → Agreement → New",
        "dataworks_create_agreement_report",
        _agreement_reports,
    ),
)


def kinds() -> list[str]:
    return [f.kind for f in FIXES]


def reruns(
    session: Session, *, kind: str | None = None, page: int = 1, limit: int = 50
) -> dict[str, Any]:
    """Every computed-before artifact, in registry order, one page of them, with counts by kind."""
    chosen: Sequence[FixKind] = [f for f in FIXES if kind is None or f.kind == kind]
    items: list[dict[str, Any]] = []
    counts: dict[str, int] = {}
    for fix in chosen:
        found = [fix.item(i) for i in fix.find(session)]
        counts[fix.kind] = len(found)
        items.extend(found)
    start = (page - 1) * limit
    return {
        "items": items[start : start + limit],
        "counts_by_kind": counts,
        "total": len(items),
        "page": page,
        "limit": limit,
    }

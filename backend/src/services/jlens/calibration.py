"""Watchlist calibration sets (feature 026, FR-026.25 - .29; FTDD §6.8; FTASKS 14.x).

A watchlist calibration set is a labelled version, per watchlist, that miWorkbench fits and checks
a watchlist threshold on. It never carries the threshold (FR-026.29, D37): its column contract is
the text plus ``label`` (``present``/``absent``), ``source_kind`` and ``label_origin``
(``human``/``judge``), and the mark names the judges, the human deciders' count and the split sizes.

:func:`build` saves a recipe of one step, ``jlens_calibration_split@1`` (the real-usage session and
synthetic rows each to their own split, the rest stratified on the label into ``threshold_fit`` and
the held-out ``held_out``), with the ``watchlist_calibration`` declaration, and requests its build.
The watchlist is named directly or by a miWorkbench watchlist document (validated against the
vendored contract first, ``watchlist.validate``).

Finalize (:func:`finalize_marks`) proves the separation over the written files (D39, FR-026.26): a
session row outside ``real_usage_session``, a synthetic row outside ``real_usage_synthetic``, or any
real-usage row in ``threshold_fit`` is refused ``jlens_real_usage_mixed`` with the split and row
keys (control M-18). A missing real-usage split reads ``null`` in the mark, never relabelled.

:func:`refuse_heldout_unlabelled` runs at publish and export (FR-026.27, control M-19): a
``held_out`` row whose ``label_origin`` is not ``human`` or whose ``label`` is empty refuses
``jlens_heldout_unlabelled``. It reads the version's shipped ``label`` and ``label_origin`` columns.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyarrow.parquet as pq
from sqlalchemy.orm import Session

from ...core.errors import AppError
from ...core.storage import resolve_under_data_dir
from ...models.version import Version
from ...operators.native.curation.jlens_splits import CALIBRATION_SPLITS, REAL_USAGE
from . import watchlist as watchlist_mod

LABEL = "label"
SOURCE_KIND = "source_kind"
LABEL_ORIGIN = "label_origin"
#: FR-026.29: the shipped columns besides the text (``contracts.COLUMNS`` holds the same names)
CONTRACT_COLUMNS: tuple[str, ...] = (LABEL, SOURCE_KIND, LABEL_ORIGIN)
DECIDER = "decided_by"
MAX_KEYS = 20


def _unformable(problem: str, message: str, **details: Any) -> AppError:
    return AppError(
        message,
        code="jlens_set_unformable",
        status_code=422,
        details={"problem": problem, **details},
    )


def watchlist_of(req: Any) -> tuple[str, str]:
    """``(watchlist name, scoring definition)``: typed, or read from a validated document."""
    if req.watchlist is not None:
        if req.watchlist_name is not None or req.scoring_definition is not None:
            raise _unformable(
                "watchlist_source", "Give a watchlist document or its name and scoring, not both."
            )
        doc = watchlist_mod.validate(req.watchlist)
        return str(doc["name"]), str(doc["scoring_definition"])
    if not req.watchlist_name or not req.scoring_definition:
        raise _unformable(
            "watchlist_source",
            "Name the watchlist and its scoring definition, or give its watchlist document.",
        )
    return str(req.watchlist_name), str(req.scoring_definition)


def recipe_body(req: Any, name: str, scoring: str) -> dict[str, Any]:
    params: dict[str, Any] = {"watchlist_name": name, "scoring_definition": scoring}
    if req.judge_label_run_ids:
        params["judge_label_run_ids"] = list(req.judge_label_run_ids)
    return {
        "format": "dw.recipe/v1",
        "steps": [
            {
                "operator": "jlens_calibration_split",
                "version": "1.0.0",
                "params": {
                    "source_kind_column": SOURCE_KIND,
                    "label_column": LABEL,
                    "held_out_fraction": req.held_out_fraction,
                },
            }
        ],
        "jlens": {
            "set_kind": "watchlist_calibration",
            "model_id": req.model_id,
            **({"subject_model": req.subject_model} if req.subject_model else {}),
            "params": params,
        },
    }


#: FR-026.28 (PD-026-31): the built-in realism-edit rubric, seeded on first use (a calibration
#: build). A chain with ``flip_from: evaluation``, ``flip_to: ordinary`` makes realism-edit rows.
REALISM_RUBRIC_SEED = (
    Path(__file__).resolve().parents[2]
    / "seed"
    / "jlens"
    / "rubrics"
    / "jlens_realism_edit_v1.json"
)


async def ensure_builtin_rubric(db: Any, seed: Path) -> str:
    """A built-in rubric's id: the seed file's version, inserted once (found by name and version,
    so a second call returns the same row). Recorded as the system's, whoever's build seeded it.

    The stored row must carry the seed's content hash: an operator's own rubric under the same
    name and version is refused (``RUBRIC_VERSION_EXISTS``), never answered as the built-in one.
    Two concurrent first seeds race on the unique keys; the loser's insert runs in a savepoint and,
    on ``IntegrityError``, re-reads the winner's row."""
    import json

    from sqlalchemy import select
    from sqlalchemy.exc import IntegrityError

    from ...core.errors import ConflictError
    from ...models.rubric import Rubric
    from ...schemas.labeling import RubricBody
    from ..decision_template_service import Who, _body_json, _insert_rubric, library_hash

    doc = json.loads(seed.read_text(encoding="utf-8"))
    name, version = doc["name"], int(doc["version"])
    body = RubricBody.model_validate(doc["body"])
    digest = library_hash(name, version, _body_json(body))

    async def _stored() -> str | None:
        row = (
            await db.execute(
                select(Rubric.id, Rubric.content_hash).where(
                    Rubric.name == name, Rubric.version == version
                )
            )
        ).one_or_none()
        if row is None:
            return None
        if row.content_hash != digest:
            raise ConflictError(
                f"{name}@{version} is a built-in rubric name, but the stored rubric of that name "
                "and version has a different body. Rename or clone the stored one so the built-in "
                "rubric can be seeded.",
                code="RUBRIC_VERSION_EXISTS",
                details={"existing_id": row.id, "builtin": True},
            )
        return str(row.id)

    found = await _stored()
    if found is not None:
        return found
    try:
        async with db.begin_nested():
            row = await _insert_rubric(db, name, version, body, Who("midataworks", "system"))
        return str(row.id)
    except IntegrityError:
        found = await _stored()
        if found is None:
            raise
        return found


async def ensure_realism_rubric(db: Any) -> str:
    """The realism-edit rubric's id (FR-026.28), seeded on first use."""
    return await ensure_builtin_rubric(db, REALISM_RUBRIC_SEED)


async def build(db: Any, req: Any, who: Any, actor: Any) -> dict[str, Any]:
    from ...schemas.versions import VersionBuildRequest
    from ..version_build_service import request_build
    from .fit_corpus import instantiate

    realism_rubric_id = await ensure_realism_rubric(db)

    name, scoring = watchlist_of(req)
    body = recipe_body(req, name, scoring)
    seed = SimpleNamespace(
        name=f"jlens-calibration-{name}"[:80],
        description=f"J-Lens watchlist calibration set for {name} (feature 026).",
    )
    recipe_id, revision_id = await instantiate(db, who, seed, body)
    outcome = await request_build(
        db,
        VersionBuildRequest(
            dataset_id=req.dataset_id,
            recipe_revision_id=revision_id,
            inputs=[{"kind": "version", "version_id": req.input_version_id}],
            seed=req.seed,
        ),
        who,
        actor,
    )
    return {
        "model_id": req.model_id,
        "watchlist_name": name,
        "scoring_definition": scoring,
        "recipe_id": recipe_id,
        "recipe_revision_id": revision_id,
        "build": outcome.kind,
        "job_id": outcome.job_id,
        "version_id": outcome.version_id,
        "realism_rubric_id": realism_rubric_id,
    }


def check_separation(written: Sequence[tuple[str, Path]]) -> dict[str, int]:
    """Rows per split, after refusing a real-usage row outside its own split (M-18)."""
    rows: dict[str, int] = {}
    for name, path in written:
        names = pq.read_schema(path).names
        wanted = [c for c in (SOURCE_KIND, "_dw_row_key") if c in names]
        table = pq.read_table(path, columns=wanted)
        rows[name] = table.num_rows
        if SOURCE_KIND not in names:
            raise _unformable(
                "calibration_columns",
                "A watchlist calibration set ships label, source_kind and label_origin.",
                split=name,
                missing=[SOURCE_KIND],
            )
        kinds = [None if k is None else str(k) for k in table.column(SOURCE_KIND).to_pylist()]
        keys = table.column("_dw_row_key").to_pylist() if "_dw_row_key" in names else []
        bad = [k is not None and k in REAL_USAGE and k != name for k in kinds]
        if any(bad):
            raise AppError(
                f"{sum(bad)} real-usage row(s) sit in split {name!r}: a session row belongs only in "
                "real_usage_session, a synthetic row only in real_usage_synthetic, and neither in "
                "threshold_fit.",
                code="jlens_real_usage_mixed",
                status_code=422,
                details={
                    "split": name,
                    "count": sum(bad),
                    "row_keys": [str(k) for k, b in zip(keys, bad, strict=False) if b][:MAX_KEYS],
                },
            )
    return rows


def _judges(session: Session, run_ids: Sequence[str]) -> list[dict[str, Any]]:
    from ...models.calibration import CalibrationRecord
    from ...models.label_run import LabelRun

    out: list[dict[str, Any]] = []
    for run_id in run_ids:
        run = session.get(LabelRun, run_id)
        if run is None:
            raise _unformable("judge_run_unknown", f"No label run {run_id}.", label_run_id=run_id)
        identity = dict(run.labeler_identity or {})
        record = (
            session.query(CalibrationRecord.id)
            .filter(CalibrationRecord.labeler_identity_hash == run.labeler_identity_hash)
            .order_by(CalibrationRecord.created_at.desc())
            .first()
        )
        out.append(
            {
                "model_id": str(identity.get("model_id") or "not reported"),
                "revision": str(identity.get("model_revision") or "not reported"),
                "label_run_id": str(run.id),
                "calibration_record_id": str(record[0]) if record is not None else None,
            }
        )
    return out


def finalize_marks(
    session: Session, decl: Any, written: Sequence[tuple[str, Path]]
) -> dict[str, dict[str, Any]]:
    names = [n for n, _ in written]
    unknown = [n for n in names if n not in CALIBRATION_SPLITS]
    if unknown or not {"threshold_fit", "held_out"} <= set(names):
        raise _unformable(
            "splits",
            "A watchlist calibration set has threshold_fit and held_out, and optionally the two "
            "real-usage splits; nothing else.",
            splits=names,
        )
    for name, path in written:
        missing = [c for c in CONTRACT_COLUMNS if c not in pq.read_schema(path).names]
        if missing:
            raise _unformable(
                "calibration_columns",
                "A watchlist calibration set ships label, source_kind and label_origin.",
                split=name,
                missing=missing,
            )
    rows = check_separation(written)
    deciders: set[str] = set()
    for _, path in written:
        if DECIDER in pq.read_schema(path).names:
            table = pq.read_table(path, columns=[DECIDER, LABEL_ORIGIN])
            for who, origin in zip(
                table.column(DECIDER).to_pylist(),
                table.column(LABEL_ORIGIN).to_pylist(),
                strict=True,
            ):
                if who and origin == "human":
                    deciders.add(str(who))
    p = decl.params
    judges = _judges(session, list(getattr(p, "judge_label_run_ids", []) or []))
    real = {
        "session_rows": rows.get("real_usage_session"),
        "synthetic_rows": rows.get("real_usage_synthetic"),
    }
    return {
        name: {
            "set_kind": "watchlist_calibration",
            "model_id": decl.model_id,
            "subject_model": decl.subject_model,
            "watchlist_name": p.watchlist_name,
            "scoring_definition": p.scoring_definition,
            "split_role": name,
            "real_usage": dict(real),
            "judges": judges,
            "human_deciders": len(deciders),
            "judge_agreement": None,
            "overlap_with": list(decl.overlap_with),
        }
        for name in names
    }


def refuse_heldout_unlabelled(version: Version) -> None:
    """FR-026.27 (M-19): every ``held_out`` row of a calibration set has a human label."""
    for split in version.splits or []:
        mark = split.get("jlens") or {}
        if mark.get("set_kind") != "watchlist_calibration" or split.get("name") != "held_out":
            continue
        path = resolve_under_data_dir(split["path"])
        names = pq.read_schema(path).names
        cols = [c for c in (LABEL, LABEL_ORIGIN, "_dw_row_key") if c in names]
        table = pq.read_table(path, columns=cols)
        labels = table.column(LABEL).to_pylist() if LABEL in names else [None] * table.num_rows
        origins = (
            table.column(LABEL_ORIGIN).to_pylist()
            if LABEL_ORIGIN in names
            else [None] * table.num_rows
        )
        keys = table.column("_dw_row_key").to_pylist() if "_dw_row_key" in names else []
        bad = [
            lab is None or str(lab) == "" or o != "human"
            for lab, o in zip(labels, origins, strict=True)
        ]
        if any(bad):
            raise AppError(
                f"{sum(bad)} held-out row(s) of the calibration set have no human label; a "
                "threshold is checked only against human labels. Label them through a "
                "calibration_labeling queue first.",
                code="jlens_heldout_unlabelled",
                status_code=409,
                details={
                    "count": sum(bad),
                    "row_keys": [str(k) for k, b in zip(keys, bad, strict=False) if b][:MAX_KEYS],
                },
            )

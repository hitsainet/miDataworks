"""Annotation sets (feature 026 phase 5; FR-026.31 - .35; FTID I14; FTDD §6.7).

Features to annotate come in two ways (FR-026.31):

- **upload**: ``rows`` given in the request (the standalone path; it works with no miWorkbench);
- **pull**: miWorkbench's ``GET /api/v1/jlens/annotations?sae_id=`` paged (500, its maximum) until
  ``total``. Before the first page :func:`served_fields_check` reads the answer model in
  miWorkbench's served OpenAPI and refuses ``jlens_annotation_fields_not_served`` naming every
  field miWorkbench 054 serves that is absent (R5): nothing is guessed and no page is fetched. A
  short page refuses ``jlens_pull_short_read`` and writes nothing.

Every row is checked by :func:`check_rows` (all sixteen columns; a gate that is not open needs an
override whose ``lens_sha256`` is the row's), written as an upload-kind source identified by its
content, and built into one split ``features`` with the ``annotation_features`` declaration.

The labels set (FR-026.35) joins a features version with each judge run's verdict (``Label``),
the aggregated verdict (an aggregate run's, else the judges' plurality from
``labeling.aggregation.aggregate_labels``, called once per table) and the reviewed effective
label (006's resolver), keeping the four gate columns on every row. ``go`` and
``go_at_larger_scale`` pass; ``none``, ``stale`` and ``no_go`` pass only under an override for
the same lens, and the version then carries the amber caveat ``jlens_lens_ungated``
(:func:`ungated_caveat`). A public push is not refused on this account (D21).

Queues (FR-026.34): four in one call, each its own transaction (:func:`create_queues`).
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
from sqlalchemy.orm import Session

from ...core.canonical_json import canonical_sha256
from ...core.errors import AppError
from ...core.storage import resolve_under_data_dir
from ...models.source import Source
from ...models.source_enums import LicenceOrigin, SourceKind
from ..generation import family_aliases
from ..identity import bytes_sha256
from ..labeling import aggregation
from ..labeling.aggregation import RowAggregate
from ..sources import detection
from .contracts import ANNOTATION_FEATURES, ANNOTATION_KEY_COLUMNS

FEATURES_SPLIT = "features"
LABELS_SPLIT = "labels"
GATE_OPEN = ("go", "go_at_larger_scale")
GATE_DECISIONS = ("go", "go_at_larger_scale", "no_go", "none", "stale")
IDENTITY_CHECKS = ("match", "stale", "not_checked")
GATE_COLUMNS = ("gate_decision", "gate_lens_sha256", "gate_override", "lens_identity_check")
OVERRIDE_FIELDS = ("approval_id", "approved_at", "reason", "lens_sha256", "decided_in")
#: miWorkbench's flag for a label disagreeing with the readout (``jlens.py:1835``).
LEXICAL_FLAG = 0.8
PULL_PATH = "/api/v1/jlens/annotations"
PAGE = 500
#: the fields 054 serves per row; ``lexical_disagreement`` may be served as its alias.
SERVED_REQUIRED = ("model_id", "lens_ref", "existing_label", "existing_labeler", "gate")
MAX_KEYS = 20
#: why a pulled row has no J-lens to annotate against (operator 2026-12-12, option A): skipped, not
#: refused, and counted per reason in the answer's ``skipped`` block.
SKIP_REASONS = ("no_lens", "lens_missing")


def _refuse(code: str, message: str, status: int, **details: Any) -> AppError:
    return AppError(message, code=code, status_code=status, details=details)


# --- rows ----------------------------------------------------------------------------------------


def _override(value: Any) -> dict[str, Any] | None:
    if value is None or value == "":
        return None
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return None
    return dict(value) if isinstance(value, Mapping) else None


def gate_ok(row: Mapping[str, Any]) -> tuple[bool, str | None]:
    """(passes, the refusal code when it does not). Open gates pass; any other needs an override
    of the same lens (``lens_sha256`` equal to the row's ``gate_lens_sha256``)."""
    decision = row.get("gate_decision")
    if decision in GATE_OPEN:
        return True, None
    override = _override(row.get("gate_override"))
    if override is None or any(not override.get(f) for f in OVERRIDE_FIELDS):
        return False, "jlens_lens_ungated_unacknowledged"
    if override.get("lens_sha256") != row.get("gate_lens_sha256"):
        return False, "jlens_override_lens_mismatch"
    return True, None


def check_rows(rows: Sequence[Mapping[str, Any]], model_id: str | None) -> list[dict[str, Any]]:
    """Refuse a row missing a column, an unknown gate or identity literal, an ungated row without
    its override, or a ``model_id`` other than the request's; answer the rows normalised (the
    override as canonical JSON)."""
    if not rows:
        raise _refuse(
            "jlens_set_unformable",
            "An annotation set holds at least one feature.",
            422,
            problem="annotation_empty",
        )
    out: list[dict[str, Any]] = []
    for i, row in enumerate(rows):
        missing = [c for c in ANNOTATION_FEATURES if c not in row]
        if missing:
            raise _refuse(
                "jlens_set_unformable",
                f"Feature row {i} lacks {', '.join(missing)}.",
                422,
                problem="annotation_columns",
                row=i,
                missing=missing,
            )
        if row["gate_decision"] not in GATE_DECISIONS:
            raise _refuse(
                "jlens_set_unformable",
                f"Feature row {i} has gate decision {row['gate_decision']!r}.",
                422,
                problem="gate_decision",
                row=i,
                allowed=list(GATE_DECISIONS),
            )
        if row["lens_identity_check"] not in IDENTITY_CHECKS:
            raise _refuse(
                "jlens_set_unformable",
                f"Feature row {i} has identity check {row['lens_identity_check']!r}.",
                422,
                problem="lens_identity_check",
                row=i,
                allowed=list(IDENTITY_CHECKS),
            )
        if model_id is not None and row["model_id"] != model_id:
            raise _refuse(
                "jlens_set_unformable",
                f"Feature row {i} is for {row['model_id']!r}, not {model_id!r}.",
                422,
                problem="model_id",
                row=i,
                served=row["model_id"],
                requested=model_id,
            )
        ok, code = gate_ok(row)
        if not ok:
            assert code is not None
            raise _refuse(
                code,
                f"Feature row {i}'s lens is not gated open ({row['gate_decision']}) and "
                + (
                    "carries no override record."
                    if code.endswith("unacknowledged")
                    else "its override names another lens."
                ),
                409,
                row=i,
                gate_decision=row["gate_decision"],
            )
        normal = {c: row[c] for c in ANNOTATION_FEATURES}
        override = _override(row["gate_override"])
        normal["gate_override"] = None if override is None else json.dumps(override, sort_keys=True)
        if not isinstance(normal["lens_ref"], str):
            normal["lens_ref"] = json.dumps(normal["lens_ref"], sort_keys=True)
        if not isinstance(normal["top_tokens"], str) and normal["top_tokens"] is not None:
            normal["top_tokens"] = json.dumps(normal["top_tokens"])
        normal["feature_id"] = str(normal["feature_id"])
        out.append(normal)
    return out


# --- the pull ------------------------------------------------------------------------------------


def _resolve(doc: Mapping[str, Any], node: Any) -> dict[str, Any]:
    while isinstance(node, Mapping) and "$ref" in node:
        name = str(node["$ref"]).rsplit("/", 1)[-1]
        node = ((doc.get("components") or {}).get("schemas") or {}).get(name) or {}
    if isinstance(node, Mapping) and "anyOf" in node:
        for option in node["anyOf"]:
            resolved = _resolve(doc, option)
            if resolved.get("properties") or resolved.get("items"):
                return resolved
    return dict(node) if isinstance(node, Mapping) else {}


def served_fields_check(openapi: Mapping[str, Any]) -> None:
    """Refuse before any page when miWorkbench does not serve the route, or its row model lacks a
    field 054 serves (FTID I14; R5)."""
    route = ((openapi.get("paths") or {}).get(PULL_PATH) or {}).get("get")
    if route is None:
        raise _refuse(
            "jlens_route_not_served",
            f"miWorkbench does not serve GET {PULL_PATH}. Upload the features instead.",
            409,
            route=PULL_PATH,
            next=["dataworks_import_annotation_features (rows)"],
        )
    answer = (
        (((route.get("responses") or {}).get("200") or {}).get("content") or {})
        .get("application/json", {})
        .get("schema")
    )
    page = _resolve(openapi, answer)
    items = _resolve(openapi, (page.get("properties") or {}).get("annotations"))
    row = _resolve(openapi, items.get("items"))
    props = set(row.get("properties") or {})
    missing = [f for f in SERVED_REQUIRED if f not in props]
    if "lexical_disagreement" not in props and "disagreement_score" not in props:
        missing.append("lexical_disagreement")
    if missing:
        raise _refuse(
            "jlens_annotation_fields_not_served",
            f"miWorkbench's annotation rows lack {', '.join(sorted(missing))} (miWorkbench 054 "
            "serves them). Nothing was fetched or written; upload the features instead.",
            409,
            missing=sorted(missing),
            next=["dataworks_import_annotation_features (rows)"],
        )


def _labeler(value: Any) -> Any:
    """054 serves ``existing_labeler`` as ``{label_source, label_model}`` or a string. Store the
    identity a judge is compared against (the model, else the source), never a ``repr`` of the
    dict, which no judge id can ever match (review 2026-12-12)."""
    if isinstance(value, Mapping):
        return value.get("label_model") or value.get("label_source") or "not reported"
    return value


def row_from_served(item: Mapping[str, Any], sae_id: str) -> dict[str, Any]:
    """FTDD §6.7's mapping, every value as served; a missing field refuses (nothing guessed)."""
    lexical = item.get("lexical_disagreement", item.get("disagreement_score", KeyError))
    gate = item.get("gate")
    missing = [f for f in SERVED_REQUIRED if f not in item]
    if lexical is KeyError:
        missing.append("lexical_disagreement")
    if not isinstance(gate, Mapping) and "gate" not in missing:
        missing.append("gate")
    if missing:
        raise _refuse(
            "jlens_annotation_fields_not_served",
            f"A pulled row lacks {', '.join(sorted(missing))}; nothing was written.",
            409,
            missing=sorted(missing),
        )
    assert isinstance(gate, Mapping)
    return {
        "feature_id": str(item.get("feature_index", item.get("feature_id"))),
        "sae_id": sae_id,
        "model_id": item["model_id"],
        "layer": item.get("layer"),
        "surface": item.get("surface"),
        "existing_label": item["existing_label"],
        "existing_labeler": _labeler(item["existing_labeler"]),
        "top_tokens": item.get("top_tokens"),
        "workspace_class": item.get("workspace_class"),
        "lens_kurtosis": item.get("lens_kurtosis"),
        "lexical_disagreement": lexical,
        "lens_ref": json.dumps(item["lens_ref"], sort_keys=True),
        "gate_decision": gate.get("state"),
        "gate_lens_sha256": gate.get("lens_sha256"),
        "gate_override": gate.get("override"),
        "lens_identity_check": gate.get("identity_check"),
    }


def skip_reason(item: Mapping[str, Any]) -> str | None:
    """The reason a served row has no J-lens (``SKIP_REASONS``), or None for a row with a real gate.

    054 answers ``gate: {applies: false, reason: "no_lens"}`` for a logit-lens row or a null
    ``lens_ref``, and ``gate.state == "lens_missing"`` when the recorded lens is gone. Any other
    gate (``no_go``, ``stale``, ...) is not skipped: it keeps the override rule."""
    gate = item.get("gate")
    if not isinstance(gate, Mapping):
        return None
    if gate.get("applies") is False and gate.get("reason") == "no_lens":
        return "no_lens"
    if gate.get("state") == "lens_missing":
        return "lens_missing"
    return None


def skipped_block(counts: Mapping[str, int]) -> dict[str, Any]:
    by_reason = {r: int(counts.get(r, 0)) for r in SKIP_REASONS}
    return {"total": sum(by_reason.values()), "by_reason": by_reason}


def pull(client: Any, sae_id: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Every page until ``total``; a short page refuses ``jlens_pull_short_read``. Rows with no
    J-lens are skipped and counted (``skipped`` block); a pull that is all lens-less refuses
    ``jlens_pull_all_lensless`` rather than answer an empty set."""
    served_fields_check(client.openapi())
    rows: list[dict[str, Any]] = []
    skipped: Counter[str] = Counter()
    seen = 0
    offset, total = 0, None
    while total is None or offset < total:
        page = client.jlens_annotations(sae_id, offset, PAGE)
        served_total = int(page.get("total") or 0)
        if total is not None and served_total != total:
            # the feature list changed under the pull: the pages are no longer one snapshot
            raise _refuse(
                "jlens_pull_short_read",
                f"miWorkbench's total moved from {total} to {served_total} during the pull; "
                "nothing was written. Pull again.",
                502,
                offset=offset,
                total=total,
                served_total=served_total,
            )
        total = served_total
        items = list(page.get("annotations") or [])
        expected = min(PAGE, total - offset)
        if len(items) < expected:
            raise _refuse(
                "jlens_pull_short_read",
                f"miWorkbench answered {len(items)} rows at offset {offset} of {total}; "
                "nothing was written.",
                502,
                offset=offset,
                total=total,
                got=len(items),
                expected=expected,
            )
        for item in items[:expected]:
            seen += 1
            reason = skip_reason(item)
            if reason is not None:
                skipped[reason] += 1
                continue
            rows.append(row_from_served(item, sae_id))
        offset += expected
        if expected <= 0:
            break
    if seen != (total or 0):
        raise _refuse(
            "jlens_pull_short_read",
            "The pulled rows do not add up to miWorkbench's total; nothing was written.",
            502,
            total=total,
            got=seen,
        )
    block = skipped_block(skipped)
    if seen and not rows:
        raise _refuse(
            "jlens_pull_all_lensless",
            f"Every one of the SAE's {seen} annotation rows has no J-lens "
            f"({', '.join(f'{k}: {v}' for k, v in block['by_reason'].items() if v)}); there is "
            "nothing to annotate and nothing was written. Fit or acquire a J-lens for the SAE's "
            "model and re-run the annotation sweep in miWorkbench, then pull again.",
            409,
            skipped=block,
            next=["fit_jlens_artifact", "start_jlens_annotation_sweep"],
        )
    return rows, block


# --- sources and recipes -----------------------------------------------------------------------


_ARROW = {
    "layer": pa.int64(),
    "lens_kurtosis": pa.float64(),
    "lexical_disagreement": pa.float64(),
}


def _table(rows: Sequence[Mapping[str, Any]], columns: Sequence[str]) -> pa.Table:
    arrays = {}
    for c in columns:
        values = [r.get(c) for r in rows]
        kind = _ARROW.get(c, pa.string())
        if kind == pa.string():
            values = [None if v is None else str(v) for v in values]
        arrays[c] = pa.array(values, kind)
    return pa.table(arrays)


def source_for(
    session: Session,
    rows: Sequence[Mapping[str, Any]],
    columns: Sequence[str],
    split: str,
    kind_tag: str,
    started_by: str,
    origin: str,
) -> str:
    """An upload-kind source holding exactly these rows (created once per content)."""
    from ..sources import source_service
    from ..sources.source_service import create_importing

    digest = canonical_sha256([kind_tag, list(columns), [dict(r) for r in rows]])
    created = create_importing(
        session,
        fields={
            "kind": SourceKind.UPLOAD,
            "display_name": f"{kind_tag} ({len(rows)} rows)",
            "content_hash": digest,
            "parse_options": None,
            "licence_raw": None,
            "licence_display": "not stated",
            "licence_origin": LicenceOrigin.NONE.value,
            "library_versions": {"pyarrow": pa.__version__},
            "created_by": started_by,
            "created_by_origin": origin,
        },
        identity={"kind": SourceKind.UPLOAD, "content_hash": digest},
    )
    source = created.source
    if created.existing:
        return str(source.id)
    relative = f"sources/{source.id}/{split}.parquet"
    path = resolve_under_data_dir(relative)
    path.parent.mkdir(parents=True, exist_ok=True)
    table = _table(rows, columns)
    pq.write_table(table, path)
    raw = path.read_bytes()
    source_service.commit_ready(
        session,
        session.get(Source, source.id) or source,
        [
            {
                "split": split,
                "path": relative,
                "rows": len(rows),
                "bytes": len(raw),
                "sha256": bytes_sha256(raw),
                "columns": [{"name": f.name, "type": str(f.type)} for f in table.schema],
                "original_name": None,
                "original_sha256": None,
                "original_bytes": None,
            }
        ],
        detection.declared(
            ["existing_label"], "A J-Lens annotation-features set: one feature per row."
        ),
    )
    return str(source.id)


def recipe_body(
    set_kind: str,
    model_id: str,
    split: str,
    params: dict[str, Any],
    subject_model: str | None = None,
) -> dict[str, Any]:
    decl: dict[str, Any] = {"set_kind": set_kind, "model_id": model_id, "params": params}
    if subject_model is not None:
        decl["subject_model"] = subject_model
    return {
        "format": "dw.recipe/v1",
        "steps": [
            {"operator": "jlens_single_split", "version": "1.0.0", "params": {"split": split}}
        ],
        "jlens": decl,
    }


async def _build(
    db: Any,
    who: Any,
    actor: Any,
    dataset_id: str,
    source_id: str,
    body: dict[str, Any],
    name: str,
    description: str,
) -> dict[str, Any]:
    from ...schemas.versions import VersionBuildRequest
    from ..version_build_service import request_build
    from .fit_corpus import instantiate

    recipe_id, revision_id = await instantiate(
        db, who, SimpleNamespace(name=name[:80], description=description), body
    )
    outcome = await request_build(
        db,
        VersionBuildRequest(
            dataset_id=dataset_id,
            recipe_revision_id=revision_id,
            inputs=[{"kind": "source", "source_id": source_id}],
            seed=0,
            column_roles=dict.fromkeys(ANNOTATION_KEY_COLUMNS, "content"),
        ),
        who,
        actor,
    )
    return {
        "source_id": source_id,
        "recipe_id": recipe_id,
        "recipe_revision_id": revision_id,
        "build": outcome.kind,
        "job_id": outcome.job_id,
        "version_id": outcome.version_id,
    }


#: FR-026.32: the built-in judge questions for an annotation set, seeded on first use (an import),
#: answered as ``rubric_ids`` so the operator starts each judge label run with them.
ANNOTATION_RUBRIC_SEEDS = {
    "label_agreement": Path(__file__).resolve().parents[2]
    / "seed"
    / "jlens"
    / "rubrics"
    / "jlens_label_agreement_v1.json",
    "readout_class": Path(__file__).resolve().parents[2]
    / "seed"
    / "jlens"
    / "rubrics"
    / "jlens_readout_class_v1.json",
}


async def ensure_annotation_rubrics(db: Any) -> dict[str, str]:
    """``jlens-label-agreement-v1`` and ``jlens-readout-class-v1`` (FR-026.32), each inserted once."""
    from .calibration import ensure_builtin_rubric

    return {
        key: await ensure_builtin_rubric(db, seed) for key, seed in ANNOTATION_RUBRIC_SEEDS.items()
    }


async def import_features(db: Any, req: Any, who: Any, actor: Any) -> dict[str, Any]:
    """FR-026.31: upload (``rows``) or pull (``sae_id`` with no rows); then build."""
    from fastapi.concurrency import run_in_threadpool

    from ...core.database import sync_session_factory
    from ..detector_sets import integration

    if (req.rows is None) == (req.sae_id is None):
        raise _refuse(
            "jlens_set_unformable",
            "Give exactly one of rows (upload) or sae_id (pull).",
            422,
            problem="annotation_source",
        )
    if req.rows is not None:
        rows = check_rows(req.rows, req.model_id)
        skipped = skipped_block({})
        pulled_from = "upload"
    else:
        base_url = integration.require_mistudio("Pulling J-Lens annotation features")
        from ...clients import miworkbench_client as mc

        def fetch() -> tuple[list[dict[str, Any]], dict[str, Any]]:
            try:
                with mc.MiWorkbenchClient(base_url) as client:
                    return pull(client, str(req.sae_id))
            except mc.MiWorkbenchError as exc:
                raise AppError(
                    f"{exc.message} Nothing was written; pull again when miWorkbench answers.",
                    code=exc.code,
                    status_code=502,
                    details={"status": exc.status},
                ) from exc

        pulled, skipped = await run_in_threadpool(fetch)
        rows = check_rows(pulled, req.model_id)
        pulled_from = "miworkbench"
    sae_ids = sorted({str(r["sae_id"]) for r in rows})
    models = sorted({str(r["model_id"]) for r in rows})
    if len(sae_ids) != 1 or len(models) != 1:
        raise _refuse(
            "jlens_set_unformable",
            "An annotation set is one SAE of one model.",
            422,
            problem="annotation_mixed",
            sae_ids=sae_ids[:MAX_KEYS],
            models=models[:MAX_KEYS],
        )

    def make() -> str:
        with sync_session_factory()() as session:
            return source_for(
                session,
                rows,
                ANNOTATION_FEATURES,
                FEATURES_SPLIT,
                "midataworks.annotation-features/v1",
                who.who,
                who.origin,
            )

    source_id = await run_in_threadpool(make)
    rubric_ids = await ensure_annotation_rubrics(db)
    body = recipe_body(
        "annotation_features",
        models[0],
        FEATURES_SPLIT,
        {"sae_id": sae_ids[0], "pulled_from": pulled_from},
        req.subject_model,
    )
    answer = await _build(
        db,
        who,
        actor,
        req.dataset_id,
        source_id,
        body,
        f"jlens-annotation-features-{sae_ids[0]}",
        "J-Lens features to annotate (feature 026): one split 'features'.",
    )
    return {
        "model_id": models[0],
        "sae_id": sae_ids[0],
        "pulled_from": pulled_from,
        "gate_counts": _gate_counts(rows),
        "rows": len(rows),
        "skipped": skipped,
        "rubric_ids": rubric_ids,
        **answer,
    }


# --- finalize ------------------------------------------------------------------------------------


def _one_split(written: Sequence[tuple[str, Path]], name: str) -> Path:
    names = [n for n, _ in written]
    if names != [name]:
        raise _refuse(
            "jlens_set_unformable",
            f"This set has exactly one split, named {name!r}.",
            422,
            problem="splits",
            splits=names,
        )
    return written[0][1]


def _rows(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = pq.read_table(path).to_pylist()
    return rows


def _gate_counts(rows: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    counts = Counter(str(r.get("gate_decision")) for r in rows)
    return {d: int(counts.get(d, 0)) for d in GATE_DECISIONS}


def finalize_features(decl: Any, written: Sequence[tuple[str, Path]]) -> dict[str, dict[str, Any]]:
    rows = _rows(_one_split(written, FEATURES_SPLIT))
    check_rows(rows, decl.model_id)
    return {
        FEATURES_SPLIT: {
            "set_kind": "annotation_features",
            "model_id": decl.model_id,
            "subject_model": decl.subject_model,
            "sae_id": decl.params.sae_id,
            "pulled_from": decl.params.pulled_from,
            "overlap_with": list(decl.overlap_with),
        }
    }


def finalize_labels(
    session: Session, decl: Any, written: Sequence[tuple[str, Path]]
) -> dict[str, dict[str, Any]]:
    """Every row keeps the four gate columns and passes the gate rule (M-22, M-23)."""
    from .calibration import _judges

    rows = _rows(_one_split(written, LABELS_SPLIT))
    for i, row in enumerate(rows):
        lacking = [c for c in GATE_COLUMNS if c not in row]
        if lacking:
            raise _refuse(
                "jlens_set_unformable",
                f"Label row {i} lacks {', '.join(lacking)}.",
                422,
                problem="gate_columns",
                row=i,
                missing=lacking,
            )
    check_rows([{c: r.get(c) for c in ANNOTATION_FEATURES} for r in rows], decl.model_id)
    from ...models.label_run import LabelRun
    from . import independence

    runs = [session.get(LabelRun, rid) for rid in decl.params.judge_label_run_ids]
    labelers = Counter(str(r["existing_labeler"]) for r in rows if r.get("existing_labeler"))
    # FR-026.33 (D49): recomputed from each bound run's identity at build, never copied.
    warnings = independence.recompute(
        [r for r in runs if r is not None],
        dict(labelers),
        decl.subject_model,
        family_aliases.load(session),
    )
    return {
        LABELS_SPLIT: {
            "independence_warnings": warnings,
            "set_kind": "annotation_labels",
            "model_id": decl.model_id,
            "subject_model": decl.subject_model,
            "sae_id": decl.params.sae_id,
            "judges": _judges(session, list(decl.params.judge_label_run_ids)),
            "gate_counts": _gate_counts(rows),
            "overlap_with": list(decl.overlap_with),
        }
    }


def ungated_caveat(version: Any) -> list[dict[str, Any]]:
    """FR-026.35: amber ``jlens_lens_ungated`` when any row passed its gate by override (M-24)."""
    for split in version.splits or []:
        mark = split.get("jlens") or {}
        if mark.get("set_kind") != "annotation_labels":
            continue
        counts = mark.get("gate_counts") or {}
        ungated = {d: int(counts.get(d, 0)) for d in ("none", "stale", "no_go")}
        if sum(ungated.values()):
            return [
                {
                    "code": "jlens_lens_ungated",
                    "severity": "amber",
                    "message": (
                        f"{sum(ungated.values())} row(s) of SAE {mark.get('sae_id')} were labelled "
                        "over a lens that is not gated open, under the operator's override."
                    ),
                    "detail": {"sae_id": mark.get("sae_id"), "rows_by_gate": ungated},
                }
            ]
    return []


# --- the labels build ----------------------------------------------------------------------------


def _verdicts(session: Session, run_id: str, keys: Sequence[str]) -> dict[str, str | None]:
    from sqlalchemy import select

    from ...models.label import Label

    out: dict[str, str | None] = {}
    for i in range(0, len(keys), 5000):
        for key, outcome in session.execute(
            select(Label.row_key, Label.outcome).where(
                Label.label_run_id == run_id, Label.row_key.in_(keys[i : i + 5000])
            )
        ).all():
            out[str(key)] = None if outcome is None else str(outcome)
    return out


def verdict_of(row: RowAggregate) -> str | None:
    """The labels table's ``verdict`` for one aggregated row: ``None`` where it is ``excluded``
    (a tie, or no verdict at all)."""
    return None if row.label == "excluded" else row.label


def labels_rows(
    session: Session,
    features_version_id: str,
    judge_run_ids: Sequence[str],
    aggregate_run_id: str | None,
) -> tuple[list[dict[str, Any]], Any]:
    """The labels table: each feature row, ``verdict_<n>`` per judge, ``verdict`` (the aggregate
    run's, else the judges' plurality through ``aggregate_labels``), ``effective_label`` (a review decision, else ``verdict``).
    """
    from ...models.version import Version
    from ..review.effective_label import resolve_with

    version = session.get(Version, features_version_id)
    marks = [s.get("jlens") or {} for s in (version.splits or [])] if version else []
    if version is None or not marks or marks[0].get("set_kind") != "annotation_features":
        raise _refuse(
            "jlens_set_unformable",
            f"{features_version_id} is not an annotation features set.",
            422,
            problem="features_version",
            version_id=features_version_id,
        )
    split = version.splits[0]
    rows = pq.read_table(resolve_under_data_dir(split["path"])).to_pylist()
    keys = [str(r["_dw_row_key"]) for r in rows]
    per_judge = [_verdicts(session, run_id, keys) for run_id in judge_run_ids]
    aggregated = _verdicts(session, aggregate_run_id, keys) if aggregate_run_id else None
    effective = resolve_with(
        session, features_version_id, None, aggregate_run_id or judge_run_ids[0], keys
    )
    votes_by_row = {key: [v.get(key) for v in per_judge] for key in keys}
    # T6: an aggregate run's verdict is read, never aggregated twice; without one, ONE call to
    # the one aggregation function for the whole table (027 FR-027.3).
    combined = None if aggregated is not None else aggregation.aggregate_labels(votes_by_row)
    out: list[dict[str, Any]] = []
    for row, key in zip(rows, keys, strict=True):
        item = {c: row.get(c) for c in ANNOTATION_FEATURES}
        item["feature_row_key"] = key
        votes = votes_by_row[key]
        for n, vote in enumerate(votes, start=1):
            item[f"verdict_{n}"] = vote
        if combined is None:
            verdict = aggregated.get(key) if aggregated is not None else None
        else:
            verdict = verdict_of(combined.rows[key])
        item["verdict"] = verdict
        state = effective.get(key)
        decided = getattr(state, "decision_id", None) is not None
        item["effective_label"] = (
            str(state.label)
            if decided and state is not None and state.label is not None
            else verdict
        )
        out.append(item)
    return out, marks[0]


async def build_labels(db: Any, req: Any, who: Any, actor: Any) -> dict[str, Any]:
    from fastapi.concurrency import run_in_threadpool

    from ...core.database import sync_session_factory

    def make() -> tuple[str, dict[str, Any], int, dict[str, int]]:
        with sync_session_factory()() as session:
            rows, mark = labels_rows(
                session,
                req.features_version_id,
                list(req.judge_label_run_ids),
                req.aggregate_run_id,
            )
            check_rows([{c: r[c] for c in ANNOTATION_FEATURES} for r in rows], mark["model_id"])
            columns = list(rows[0])
            sid = source_for(
                session,
                rows,
                columns,
                LABELS_SPLIT,
                "midataworks.annotation-labels/v1",
                who.who,
                who.origin,
            )
            return sid, mark, len(rows), _gate_counts(rows)

    source_id, mark, count, gates = await run_in_threadpool(make)
    body = recipe_body(
        "annotation_labels",
        mark["model_id"],
        LABELS_SPLIT,
        {"sae_id": mark["sae_id"], "judge_label_run_ids": list(req.judge_label_run_ids)},
        mark.get("subject_model"),
    )
    answer = await _build(
        db,
        who,
        actor,
        req.dataset_id,
        source_id,
        body,
        f"jlens-annotation-labels-{mark['sae_id']}",
        "J-Lens annotation labels (feature 026): one split 'labels'.",
    )
    return {
        "model_id": mark["model_id"],
        "sae_id": mark["sae_id"],
        "rows": count,
        "gate_counts": gates,
        "pulled_from": None,
        "skipped": None,
        "rubric_ids": None,
        **answer,
    }


# --- queues --------------------------------------------------------------------------------------


def queue_selections(
    rows: Sequence[Mapping[str, Any]], sample: int, seed: int
) -> dict[str, list[str]]:
    """FR-026.34's four selections of row keys over a labels set:
    ``judges_disagree`` (the judges differ), ``lexical_disagree`` (aggregated ``agrees`` with
    lexical >= 0.8, or ``disagrees`` below it), ``stratified`` (up to ``sample`` per
    ``workspace_class``), ``gold`` (``sample`` rows, a seeded draw)."""
    import random

    judges_disagree: list[str] = []
    lexical: list[str] = []
    by_class: dict[str, list[str]] = {}
    for r in rows:
        key = str(r["feature_row_key"])
        votes = {r[c] for c in r if c.startswith("verdict_") and r[c] is not None}
        if len(votes) > 1:
            judges_disagree.append(key)
        score = r.get("lexical_disagreement")
        verdict = r.get("verdict")
        if score is not None and (
            (verdict == "agrees" and float(score) >= LEXICAL_FLAG)
            or (verdict == "disagrees" and float(score) < LEXICAL_FLAG)
        ):
            lexical.append(key)
        by_class.setdefault(str(r.get("workspace_class")), []).append(key)
    rng = random.Random(seed)  # noqa: S311 - a reproducible draw, not a secret
    stratified: list[str] = []
    for cls in sorted(by_class):
        keys = sorted(by_class[cls])
        stratified.extend(sorted(rng.sample(keys, min(sample, len(keys)))))
    everything = sorted(str(r["feature_row_key"]) for r in rows)
    gold = sorted(rng.sample(everything, min(sample, len(everything))))
    return {
        "judges_disagree": judges_disagree,
        "lexical_disagree": lexical,
        "stratified": stratified,
        "gold": gold,
    }


async def create_queues(db: Any, req: Any, who: Any) -> dict[str, Any]:
    """FR-026.34: four queues in one call, one transaction each, the four ids answered together."""
    from fastapi.concurrency import run_in_threadpool

    from ...core.database import sync_session_factory
    from ...models.version import Version
    from ...schemas.review import CalibrationLabelingQueueCreate, LabelReviewQueueCreate
    from ..review import queue_service

    def read() -> tuple[dict[str, list[str]], str]:
        with sync_session_factory()() as session:
            version = session.get(Version, req.labels_version_id)
            mark = (version.splits[0].get("jlens") or {}) if version and version.splits else {}
            if mark.get("set_kind") != "annotation_labels":
                raise _refuse(
                    "jlens_set_unformable",
                    f"{req.labels_version_id} is not an annotation labels set.",
                    422,
                    problem="labels_version",
                    version_id=req.labels_version_id,
                )
            assert version is not None  # the mark above was read from it
            rows = pq.read_table(resolve_under_data_dir(version.splits[0]["path"])).to_pylist()
            return queue_selections(rows, req.sample, req.seed), str(rows[0]["feature_row_key"])

    selections, _ = await run_in_threadpool(read)
    from ..label_run_service import get_run

    run = await get_run(db, req.label_run_id)
    features_version_id = str(run.input_version_id)
    out: dict[str, Any] = {}
    for name in ("judges_disagree", "lexical_disagree", "stratified"):
        keys = selections[name]
        if not keys:
            out[name] = {"queue_id": None, "rows": 0}
            continue
        queue = await queue_service.create_label_review(
            db,
            LabelReviewQueueCreate(
                kind="label_review", label_run_id=req.label_run_id, row_keys=keys[:5000]
            ),
            who,
        )
        out[name] = {"queue_id": str(queue.id), "rows": min(len(keys), 5000)}
    gold = await queue_service.create_calibration_labeling(
        db,
        CalibrationLabelingQueueCreate(
            kind="calibration_labeling",
            version_id=features_version_id,
            question=req.question,
            label_set=list(req.label_set),
            size=max(1, len(selections["gold"])),
            seed=req.seed,
        ),
        who,
    )
    out["gold"] = {"queue_id": str(gold.id), "rows": len(selections["gold"])}
    return {"labels_version_id": req.labels_version_id, "queues": out}


def families_differ(families: Sequence[str]) -> None:
    """FR-026.32: at least two judge families, compared case-insensitively."""
    folded = [f.strip().lower() for f in families]
    if len(folded) < 2 or len(set(folded)) < len(folded):
        raise _refuse(
            "jlens_judges_same_family",
            f"Annotation judges must come from different model families ({', '.join(families)}).",
            422,
            families=list(families),
        )


async def start_judging(db: Any, req: Any, who: Any) -> dict[str, Any]:
    """FR-026.32: the judge runs exist, are distinct, read the features version, and come from
    different declared families; then one aggregate run over them."""
    from fastapi.concurrency import run_in_threadpool

    from ...core.database import sync_session_factory
    from ...models.label_run import LabelRun
    from ...models.version import Version
    from .. import label_run_service as svc
    from . import independence

    if len(req.families) != len(req.judge_label_run_ids):
        raise _refuse(
            "jlens_set_unformable",
            "Name one family per judge run.",
            422,
            problem="families",
            runs=len(req.judge_label_run_ids),
            families=len(req.families),
        )
    if len(set(req.judge_label_run_ids)) != len(req.judge_label_run_ids):
        raise _refuse("jlens_set_unformable", "The judge runs repeat.", 422, problem="judge_runs")
    families_differ(req.families)

    def read() -> tuple[list[dict[str, Any]], str | None]:
        with sync_session_factory()() as session:
            version = session.get(Version, req.features_version_id)
            mark = (version.splits[0].get("jlens") or {}) if version and version.splits else {}
            if mark.get("set_kind") != "annotation_features":
                raise _refuse(
                    "jlens_set_unformable",
                    f"{req.features_version_id} is not an annotation features set.",
                    422,
                    problem="features_version",
                    version_id=req.features_version_id,
                )
            runs = []
            for rid in req.judge_label_run_ids:
                run = session.get(LabelRun, rid)
                if run is None or str(run.input_version_id) != req.features_version_id:
                    raise _refuse(
                        "jlens_set_unformable",
                        f"Label run {rid} does not label {req.features_version_id}.",
                        422,
                        problem="judge_run_input",
                        label_run_id=rid,
                    )
                runs.append(run)
            assert version is not None  # the mark above was read from it
            table = pq.read_table(
                resolve_under_data_dir(version.splits[0]["path"]), columns=["existing_labeler"]
            )
            labelers = Counter(str(v) for v in table.column(0).to_pylist() if v)
            return (
                independence.recompute(
                    runs, dict(labelers), mark.get("subject_model"), family_aliases.load(session)
                ),
                mark.get("subject_model"),
            )

    warnings, _ = await run_in_threadpool(read)
    aggregate = await svc.aggregate(db, list(req.judge_label_run_ids), who)
    return {
        "features_version_id": req.features_version_id,
        "judge_label_run_ids": list(req.judge_label_run_ids),
        "families": list(req.families),
        "aggregate_run_id": str(aggregate.id),
        "independence_warnings": warnings,
    }

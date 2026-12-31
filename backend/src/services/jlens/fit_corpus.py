"""The J-Lens fitting corpus (feature 026, FR-026.11, FR-026.12; FTDD §6.12; FTID I17).

:data:`JLENS_FIT_MIN_ROWS` is the consumer's floor: miWorkbench's fit route takes a corpus of at
least 100 rows (``api/v1/endpoints/jlens.py:441``, ``Field(ge=100)``, read at ``7ea869999``), so a
set below it could never be fitted. It is checked where the count is first known (the declared
``n`` at request_build, R7) and again on the built rows at finalize.

The built-in recipes live in ``src/seed/jlens/recipes/*.json`` (PD-026-31): one per model, the
model id written only there (D11). They are instantiated on first use into ordinary saved recipes,
idempotent by content hash: the same parameters give the same recipe id.

The band (R6, PD-026-4 as changed): a seed whose ``band_basis`` is miWorkbench's fit default is used
as it stands, with no call. Otherwise :func:`band_from_miworkbench` reads miWorkbench's measured
bands when miWorkbench is configured and its served OpenAPI lists the read; a served band wins, an
operator entry that differs from it is refused ``jlens_band_conflict`` (PD-026-39), and a served
read with no row for the model is refused ``jlens_band_unmeasured`` naming miWorkbench's measuring
tool. With miWorkbench absent, unreachable or not serving the read, the operator's entry is used.
The chosen band and its basis are written into the saved recipe, so finalize, a rebuild and a
verify-rebuild never call miWorkbench (standalone).
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any

from ...clients import miworkbench_client as mc
from ...core.config import get_settings
from ...core.errors import AppError

#: miWorkbench ``api/v1/endpoints/jlens.py:441`` (``ge=100``, at ``7ea869999``).
JLENS_FIT_MIN_ROWS = 100

SEED_DIR = Path(__file__).resolve().parents[2] / "seed" / "jlens" / "recipes"

#: The reasons a served band is not used (FTID I17).
NOT_CONFIGURED = "not_configured"
ROUTE_NOT_SERVED = "route_not_served"
UNREACHABLE = "unreachable"
NO_MEASUREMENT = "no_measurement"

#: miWorkbench's tool that measures a model's band (055 FR-1), named in a refusal's ``next``.
MEASURE_TOOL = "measure_jlens_corpus_band"


@dataclass(frozen=True)
class Seed:
    key: str
    name: str
    description: str
    model_id: str
    column: str
    params: dict[str, Any]
    steps: list[dict[str, Any]]


@cache
def _load() -> tuple[Seed, ...]:
    out = []
    for path in sorted(SEED_DIR.glob("*.json")):
        raw = json.loads(path.read_text(encoding="utf-8"))
        out.append(
            Seed(
                key=path.stem,
                name=raw["name"],
                description=raw["description"],
                model_id=raw["model_id"],
                column=raw["column"],
                params=dict(raw["params"]),
                steps=list(raw["steps"]),
            )
        )
    return tuple(out)


def seeds() -> list[Seed]:
    return list(_load())


def seed_for(model_id: str) -> Seed:
    for seed in _load():
        if seed.model_id == model_id:
            return seed
    raise AppError(
        f"There is no built-in fitting-corpus recipe for {model_id!r}.",
        code="jlens_set_unformable",
        status_code=422,
        details={
            "problem": "no_seed_recipe",
            "model_id": model_id,
            "models": sorted(s.model_id for s in _load()),
        },
    )


# --- the band ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class BandRead:
    """A served band (``basis`` set) or the reason there is none."""

    min_chars: int | None = None
    max_chars: int | None = None
    basis: dict[str, Any] | None = None
    reason: str | None = None


@dataclass(frozen=True)
class BandEntry:
    """The operator's band, with the measurement it comes from (PD-026-4)."""

    min_chars: int
    max_chars: int
    reason: str
    reference: str
    tokenizer_revision: str | None = None


def band_from_miworkbench(model_id: str, base_url: str | None = None) -> BandRead:
    """miWorkbench's newest measured band for ``model_id`` (055 FR-1), or why there is none."""
    url = base_url if base_url is not None else get_settings().mistudio_base_url
    if not url:
        return BandRead(reason=NOT_CONFIGURED)
    try:
        with mc.MiWorkbenchClient(url) as client:
            paths = client.openapi().get("paths") or {}
            if "get" not in (paths.get(mc.JLENS_CORPUS_BANDS_PATH) or {}):
                return BandRead(reason=ROUTE_NOT_SERVED)
            rows = client.jlens_corpus_bands()
    except mc.MiWorkbenchError:
        return BandRead(reason=UNREACHABLE)
    mine = [r for r in rows if r.get("target_model") == model_id]
    if not mine:
        return BandRead(reason=NO_MEASUREMENT)
    row = max(mine, key=lambda r: str(r.get("created_at") or ""))
    low, high = (int(v) for v in row["target_band"])
    return BandRead(
        min_chars=low,
        max_chars=high,
        basis={
            "source": "miworkbench_measurement",
            "reason": "measured by miWorkbench with the model's tokenizer (D33)",
            "reference": str(row["id"]),
            "tokenizer_revision": row.get("target_revision"),
            "upstream_max_chars": None,
        },
    )


@dataclass(frozen=True)
class Band:
    min_chars: int
    max_chars: int
    basis: dict[str, Any]
    #: what was read from miWorkbench, for the answer (``None`` when nothing was read)
    read: str | None = field(default=None)


def _unmeasured(model_id: str, why: str, *, measure: bool) -> AppError:
    nxt: dict[str, Any] = (
        {
            "tool": MEASURE_TOOL,
            "app": "miWorkbench",
            "args": {"target_model": model_id},
            "why": "miWorkbench serves no measured band for this model; measure it there",
        }
        if measure
        else {
            "tool": "dataworks_plan_fit_corpus",
            "args": {"model_id": model_id, "band": {"min_chars": "?", "max_chars": "?"}},
            "why": "enter the band with the measurement it comes from (reason, reference)",
        }
    )
    return AppError(
        f"The fitting corpus for {model_id} has no character band: {why}",
        code="jlens_band_unmeasured",
        status_code=422,
        details={"model_id": model_id, "reason": why, "next": nxt},
    )


def resolve_band(seed: Seed, entry: BandEntry | None) -> Band:
    """The band and its basis for a plan or build (FR-026.11 steps 1 and 2)."""
    default = seed.params.get("band_basis")
    if entry is None and default is not None and default["source"] == "miworkbench_fit_default":
        return Band(int(seed.params["min_chars"]), int(seed.params["max_chars"]), dict(default))
    read = band_from_miworkbench(seed.model_id)
    if read.basis is not None:
        assert read.min_chars is not None and read.max_chars is not None
        if entry is not None and (entry.min_chars, entry.max_chars) != (
            read.min_chars,
            read.max_chars,
        ):
            raise AppError(
                f"The band entered ({entry.min_chars} - {entry.max_chars} characters) differs from "
                f"the band miWorkbench measured for {seed.model_id} ({read.min_chars} - "
                f"{read.max_chars}). Leave the band out to use miWorkbench's.",
                code="jlens_band_conflict",
                status_code=409,
                details={
                    "model_id": seed.model_id,
                    "entered": {"min_chars": entry.min_chars, "max_chars": entry.max_chars},
                    "served": {
                        "min_chars": read.min_chars,
                        "max_chars": read.max_chars,
                        "reference": read.basis["reference"],
                    },
                },
            )
        return Band(read.min_chars, read.max_chars, read.basis, read="served")
    if read.reason == NO_MEASUREMENT:
        raise _unmeasured(seed.model_id, "miWorkbench has measured no band for it.", measure=True)
    if entry is None:
        raise _unmeasured(
            seed.model_id,
            f"miWorkbench's band is not available ({read.reason}) and none was entered.",
            measure=False,
        )
    return Band(
        entry.min_chars,
        entry.max_chars,
        {
            "source": "operator_entered",
            "reason": entry.reason,
            "reference": entry.reference,
            "tokenizer_revision": entry.tokenizer_revision,
            "upstream_max_chars": None,
        },
        read=read.reason,
    )


# --- the recipe ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class FitParams:
    n: int
    seed: int
    concept_share_cap: float
    overlap_with: tuple[str, ...] = ()


def params_for(
    seed: Seed,
    *,
    n: int | None,
    sample_seed: int | None,
    concept_share_cap: float | None,
    overlap_with: Sequence[str] = (),
) -> FitParams:
    return FitParams(
        n=int(n if n is not None else seed.params["n"]),
        seed=int(sample_seed if sample_seed is not None else seed.params["seed"]),
        concept_share_cap=float(
            concept_share_cap
            if concept_share_cap is not None
            else seed.params.get("concept_share_cap", 0.10)
        ),
        overlap_with=tuple(overlap_with),
    )


def _fill(value: Any, values: Mapping[str, Any]) -> Any:
    if isinstance(value, str) and value.startswith("$"):
        return values[value[1:]]
    if isinstance(value, list):
        return [_fill(v, values) for v in value]
    if isinstance(value, dict):
        return {k: _fill(v, values) for k, v in value.items()}
    return value


# --- the corpus' sensitivity ---------------------------------------------------------------------


def _public_source(session: Any, source_id: str) -> tuple[bool, str]:
    """``(public, why)``: a Hub source the Hub recorded as ungated, not session data."""
    from ...models.source import Source
    from ..publishing.check_inputs import _gated

    row = session.get(Source, source_id)
    if row is None:
        return False, "source_missing"
    if row.session_data:
        return False, "session_data"
    if row.kind != "hf":
        return False, "not_a_hub_source"
    if _gated(row.gated) is not False:
        return False, "gated" if row.gated is not None else "gating_unrecorded"
    return True, "public_hub_source"


def derive_sensitivity(session: Any, inputs: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The sensitivity a fitting corpus declares, read from its inputs (miWorkbench reads a
    manifest that states none as sensitive, ``jlens_sensitive_fit_corpus``).

    ``not_sensitive`` only when every input is a public Hub source (``kind`` hf, recorded
    ungated, not session data) or a version whose effective sensitivity is ``not_sensitive``;
    ``sensitive`` otherwise, with each input's reason. Never assumed: the value comes from the
    rows. An agent's build that declares ``not_sensitive`` still waits for the operator
    (``sensitivity_declare``, P42)."""
    from ...models.version import Version
    from .. import sensitivity

    reasons: list[dict[str, Any]] = []
    for item in inputs:
        if item.get("kind") == "source":
            public, why = _public_source(session, str(item["source_id"]))
            reasons.append(
                {
                    "source_id": str(item["source_id"]),
                    "version_id": None,
                    "public": public,
                    "why": why,
                }
            )
        else:
            row = session.get(Version, str(item.get("version_id")))
            now = sensitivity.effective(session, row)[0] if row is not None else None
            reasons.append(
                {
                    "source_id": None,
                    "version_id": str(item.get("version_id")),
                    "public": now == "not_sensitive",
                    "why": f"version_{now or 'not_declared'}",
                }
            )
    value = "not_sensitive" if reasons and all(r["public"] for r in reasons) else "sensitive"
    return {"value": value, "inputs": reasons}


def recipe_body(
    seed: Seed, params: FitParams, band: Band, sensitivity: str | None = None
) -> dict[str, Any]:
    """The seed's steps with the parameters filled, the J-Lens declaration carrying the band,
    and the sensitivity :func:`derive_sensitivity` read from the inputs."""
    values = {
        "column": seed.column,
        "n": params.n,
        "seed": params.seed,
        "min_chars": band.min_chars,
        "max_chars": band.max_chars,
    }
    out: dict[str, Any] = {
        "format": "dw.recipe/v1",
        "steps": _fill(seed.steps, values),
        "jlens": {
            "set_kind": "fit_corpus",
            "model_id": seed.model_id,
            "subject_model": None,
            "overlap_with": list(params.overlap_with),
            "params": {
                "n": params.n,
                "min_chars": band.min_chars,
                "max_chars": band.max_chars,
                "seed": params.seed,
                "concept_share_cap": params.concept_share_cap,
                "band_basis": band.basis,
            },
        },
    }
    if sensitivity is not None:
        out["sensitivity"] = sensitivity
    return out


async def instantiate(db: Any, who: Any, seed: Seed | Any, body: dict[str, Any]) -> tuple[str, str]:
    """``(recipe id, head revision id)`` of the saved recipe holding ``body``: an existing,
    unarchived recipe whose head holds the same hash, else a new one (PD-026-31)."""
    from sqlalchemy import select

    from ...models.recipe import Recipe, RecipeRevision
    from .. import recipe_service
    from ..identity import recipe_hash

    parsed = recipe_service.require_valid(body)
    digest = recipe_hash(parsed.model_dump(mode="json"))
    row = (
        await db.execute(
            select(Recipe.id, Recipe.head_revision_id)
            .join(RecipeRevision, RecipeRevision.id == Recipe.head_revision_id)
            .where(RecipeRevision.recipe_hash == digest, Recipe.archived.is_(False))
            .order_by(Recipe.created_at)
            .limit(1)
        )
    ).first()
    if row is not None:
        return str(row[0]), str(row[1])
    recipe = await recipe_service.create(
        db,
        who,
        name=f"{seed.name} ({digest[:12]})"[:100],
        description=seed.description,
        body=body,
    )
    assert recipe.head_revision_id is not None
    return str(recipe.id), str(recipe.head_revision_id)


# --- the plan's row count ------------------------------------------------------------------------


def rows_available(paths: Sequence[Path], column: str, min_chars: int, max_chars: int) -> int:
    """Rows the seed's filters keep: non-empty after the strip, and at least ``min_chars`` once
    cut to ``max_chars`` the way ``truncate_chars`` cuts (strip, cut, strip the cut end)."""
    import pyarrow.parquet as pq

    kept = 0
    for path in paths:
        handle = pq.ParquetFile(path)
        if column not in handle.schema_arrow.names:
            continue
        for batch in handle.iter_batches(columns=[column], batch_size=65_536):
            for value in batch.column(0).to_pylist():
                if value is None:
                    continue
                text = str(value).strip()[:max_chars].rstrip()
                if text and len(text) >= min_chars:
                    kept += 1
    return kept


# --- the routes' work (POST /jlens/fit-corpus/plan, POST /jlens/fit-corpus) -----------------------


def _entry(band: Any) -> BandEntry | None:
    if band is None:
        return None
    return BandEntry(
        min_chars=band.min_chars,
        max_chars=band.max_chars,
        reason=band.reason,
        reference=band.reference,
        tokenizer_revision=band.tokenizer_revision,
    )


def _band_out(band: Band) -> dict[str, Any]:
    return {
        "min_chars": band.min_chars,
        "max_chars": band.max_chars,
        "band_basis": band.basis,
        "miworkbench_read": band.read,
    }


async def _prepare(
    db: Any, req: Any
) -> tuple[Seed, FitParams, Band, dict[str, Any], dict[str, Any]]:
    """The seed, its parameters, its band (miWorkbench is read here, and only here), the body,
    and the sensitivity read from the inputs."""
    from fastapi.concurrency import run_in_threadpool

    from ..version_build_service import resolve_inputs

    seed = seed_for(req.model_id)
    canonical = [i.canonical for i in await resolve_inputs(db, req.inputs)]
    derived: dict[str, Any] = await db.run_sync(lambda s: derive_sensitivity(s, canonical))
    band = await run_in_threadpool(resolve_band, seed, _entry(req.band))
    params = params_for(
        seed,
        n=req.n,
        sample_seed=req.seed,
        concept_share_cap=req.concept_share_cap,
        overlap_with=req.overlap_with,
    )
    return seed, params, band, recipe_body(seed, params, band, derived["value"]), derived


async def plan(db: Any, req: Any) -> dict[str, Any]:
    """The dry run: the band, the rows the filters keep, and every refusal a build would meet.
    Writes nothing."""
    from fastapi.concurrency import run_in_threadpool

    from .. import recipe_service
    from ..build_plan_service import _input_files
    from ..version_build_service import check_jlens_declaration, resolve_inputs

    seed, params, band, body, derived = await _prepare(db, req)
    inputs = await resolve_inputs(db, req.inputs)
    recipe_service.require_valid(body, {c["name"] for i in inputs for c in i.columns})
    refusals: list[dict[str, Any]] = []
    try:
        await check_jlens_declaration(db, body, [i.canonical for i in inputs], [])
    except AppError as exc:
        refusals.append({"code": exc.code, "message": exc.message, "details": exc.details})
    paths = await _input_files(db, list(req.inputs))
    rows = await run_in_threadpool(
        rows_available, paths, seed.column, band.min_chars, band.max_chars
    )
    if rows < JLENS_FIT_MIN_ROWS:
        refusals.append(
            {
                "code": "jlens_fit_corpus_too_small",
                "message": f"The inputs hold {rows} rows inside the band; a fitting corpus needs "
                f"at least {JLENS_FIT_MIN_ROWS}.",
                "details": {"rows_available": rows, "floor": JLENS_FIT_MIN_ROWS},
            }
        )
    elif rows < params.n:
        refusals.append(
            {
                "code": "jlens_set_unformable",
                "message": f"The inputs hold {rows} rows inside the band, fewer than n = "
                f"{params.n}; lower n or add inputs (a corpus is never shipped short).",
                "details": {"problem": "input_short", "rows_available": rows, "n": params.n},
            }
        )
    return {
        "model_id": seed.model_id,
        "recipe": seed.name,
        "n": params.n,
        "seed": params.seed,
        "concept_share_cap": params.concept_share_cap,
        "band": _band_out(band),
        "rows_available": rows,
        "floor": JLENS_FIT_MIN_ROWS,
        "sensitivity": derived,
        "buildable": not refusals,
        "refusals": refusals,
    }


async def build(db: Any, req: Any, who: Any, actor: Any) -> dict[str, Any]:
    """Save the recipe (idempotent by hash) and request its build (``request_build``, with every
    check a ``POST /versions`` makes)."""
    from ...schemas.versions import VersionBuildRequest
    from ..version_build_service import request_build

    seed, params, band, body, derived = await _prepare(db, req)
    recipe_id, revision_id = await instantiate(db, who, seed, body)
    # The build's seed is the sample's, so the same parameters are the same request: a second
    # call answers the version the first one built (FR-002.5), never a second corpus.
    request = VersionBuildRequest(
        dataset_id=req.dataset_id,
        recipe_revision_id=revision_id,
        inputs=[i.model_dump() for i in req.inputs],
        seed=params.seed,
    )
    try:
        outcome = await request_build(db, request, who, actor)
    except AppError as exc:
        if exc.code == "sensitivity_declare_needs_approval":
            # An agent's not_sensitive declaration waits for the operator: name the exact build.
            exc.details = {
                **(exc.details or {}),
                "recipe_id": recipe_id,
                "next": {
                    "tool": "dataworks_build_version",
                    "args": request.model_dump(mode="json"),
                    "why": "the corpus declares not_sensitive; the operator approves it there",
                },
            }
        raise
    return {
        "model_id": seed.model_id,
        "recipe_id": recipe_id,
        "recipe_revision_id": revision_id,
        "band": _band_out(band),
        "sensitivity": derived,
        "build": outcome.kind,
        "job_id": outcome.job_id,
        "version_id": outcome.version_id,
        "seed": outcome.seed,
        "request_digest": outcome.request_digest,
    }

"""Recipes: validate, save, revise, clone, archive, export, import (FR-002.10–002.17).

FTID 002 section 3.3. What it guarantees:
- A revision is saved only when every step's operator exists at the named version, is allowlisted,
  and its parameters validate (FR-002.12). Every failing step is reported together; a missing
  version is never replaced by a newer one (T-11 names the current one and offers a clone).
- The recipe hash is the SHA-256 of the canonical body bytes; bodies are content-addressed and
  insert-only, so equal bodies share one row (FR-002.11).
- An export's bytes are the canonical JSON of the stored body plus its name, description and
  labels: the file carries a hash that describes it (FR-002.15).

Services import no FastAPI (ADR section 3.1).
"""

from __future__ import annotations

import json
import logging
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.agent_origin import Who
from ..core.canonical_json import canonical_json
from ..core.clock import utc_now
from ..core.config import get_settings
from ..core.errors import AppError, ConflictError, NotFoundError
from ..models.recipe import Recipe, RecipeBody, RecipeRevision
from ..models.version import Version
from ..schemas.dataset_version import PROTECTED_WSP_ROLES
from ..schemas.recipes import (
    MAX_STEPS,
    RECIPE_FILE_FORMAT,
    RECIPE_FILE_MAX_BYTES,
    RECIPE_LEVEL_KEYS,
    ImportOut,
    RecipeOut,
    RecipeSummary,
    RevisionOut,
    StepError,
    StepValidation,
    ValidationOut,
)
from ..schemas.recipes import RecipeBody as RecipeBodySchema
from . import step_params
from .identity import canonical_body, recipe_hash
from .operator_port import OperatorRefusal, registry
from .step_contract import RESERVED_PREFIX, SYSTEM_COLUMNS
from .step_params import mapping_lookup, needs_resolution, resolve_step

log = logging.getLogger(__name__)


class RecipeInvalid(AppError):
    status_code = 422
    code = "recipe_invalid"

    def __init__(self, result: ValidationOut) -> None:
        failing = [s.index for s in result.steps if s.errors]
        super().__init__(
            "The recipe is not runnable: "
            + (f"steps {failing} have problems" if failing else "the body is malformed")
            + ". Fix each listed step, or save it as a draft and come back to it.",
            details=result.model_dump(mode="json"),
        )


# --------------------------------------------------------------------------------------------
# Validation (FR-002.12)
# --------------------------------------------------------------------------------------------


def step_columns(
    reg: Any, operator: str, version: str, params: dict[str, Any], before: set[str]
) -> tuple[list[str], list[str], list[str]]:
    """``(reads, writes, removes)`` of one step over the columns ``before`` it.

    A native operator that names its columns in parameters says so through ``columns_for`` (and
    ``removes`` for drop_columns); a Data Designer step writes its ``output_column``; otherwise
    the manifest's declared input and output columns. Before the end-to-end run (2026-10-21) only the
    manifest was read, so a parameter-named column and a designer output were invisible here."""
    info = reg.get(operator, version)
    entry = getattr(reg, "entry", None)
    impl = None
    extra: dict[str, Any] = {}
    if callable(entry):
        try:
            found = entry(operator, version)
            impl, extra = getattr(found, "impl", None), dict(getattr(found, "extra", {}) or {})
        except Exception:  # noqa: BLE001 - an unknown operator is reported by the caller
            impl = None
    columns_for = getattr(impl, "columns_for", None)
    if callable(columns_for):
        reads, writes, removes = columns_for(params)
        removes_fn = getattr(impl, "removes", None)
        if callable(removes_fn):
            removes = removes_fn(params, sorted(before))
        return list(reads), list(writes), list(removes)
    if "column_class" in extra:  # a Data Designer step: its reads are its templates' names
        manifest = getattr(found, "manifest", None)
        default = None
        if manifest is not None:
            default = manifest.params_schema["properties"]["output_column"].get("default")
        return [], [str(params.get("output_column") or default)], []
    return list(info.input_columns), list(info.output_columns), []


def step_column_problems(
    reg: Any, operator: str, version: str, params: dict[str, Any], columns: set[str]
) -> list[tuple[str, str]]:
    """What an operator refuses over the columns its step will see, beyond missing reads, as
    ``(code, message)``, from its own ``column_problems`` hook (``drop_columns``: a pattern that
    matches nothing; FU-7a gap (m)). An operator without the hook has none."""
    entry = getattr(reg, "entry", None)
    if not callable(entry):
        return []
    try:
        impl = getattr(entry(operator, version), "impl", None)
    except Exception:  # noqa: BLE001 - an unknown operator is reported by the caller
        return []
    check = getattr(impl, "column_problems", None)
    return list(check(params, sorted(columns))) if callable(check) else []


def system_column_problems(
    index: int, reads: Sequence[str], writes: Sequence[str], columns: set[str] | None
) -> list[StepError]:
    """The system-column rules of one step (MCP gap G-4, FU-7a 2026-11-25).

    Every build input carries the ``SYSTEM_COLUMNS`` (``assembly.assemble`` writes all of them), so
    a step may READ any of them wherever it reads a column: a rule over ``_dw_split``, a pattern
    over ``_dw_source_locator``, a stratum of ``_dw_split``. Before, the readers checked against the
    inputs' columns with the system columns taken out and refused ``missing_input_column``, while
    ``metadata_value_filter`` (which declared no reads) accepted the same names. No step may WRITE
    a ``_dw_`` column (``system_column_write``), whether or not the inputs' columns are known; a
    read of a ``_dw_`` name that is not a system column is ``unknown_system_column``."""
    problems: list[StepError] = []
    for column in sorted({c for c in writes if c.startswith(RESERVED_PREFIX)}):
        problems.append(
            StepError(
                code="system_column_write",
                message=(
                    f"Step {index} would write column {column!r}. The {RESERVED_PREFIX} prefix is "
                    "reserved for miDataworks' system columns, which a step may read but never "
                    "write; name the output (output_column or output_prefix) without it."
                ),
            )
        )
    if columns is None:
        return problems
    for column in sorted(
        {c for c in reads if c.startswith(RESERVED_PREFIX) and c not in SYSTEM_COLUMNS}
    ):
        problems.append(
            StepError(
                code="unknown_system_column",
                message=(
                    f"Step {index} reads {column!r}, which is not a system column. The system "
                    f"columns a step may read are: {', '.join(SYSTEM_COLUMNS)}."
                ),
            )
        )
    return problems


def validate_body(
    raw: dict[str, Any],
    available_columns: set[str] | None = None,
    columns_seen: list[set[str] | None] | None = None,
    *,
    rule_sets: Mapping[tuple[str, int], tuple[str, str]] | None = None,
) -> tuple[ValidationOut, RecipeBodySchema | None]:
    """Validate a body against the shape and feature 003's registry; collect EVERY error.

    ``available_columns`` is the input's column set when known (at build time, or given); then
    each step's input columns must exist where the step runs, and its outputs become available.
    ``columns_seen`` receives, per step, the columns that step will see (None when unknown), for
    the Data Designer template check.

    ``rule_sets`` (feature 016; FTID 016 section 3.6, I1): the stored records the body's pinned steps
    name, preloaded by the async caller (``step_params.preload``). A step whose operator fills its
    parameters from a stored record (``rule_set@1``) is resolved with them, so its pin is checked and
    its output columns are known downstream; with ``rule_sets=None`` such a step is reported
    ``rule_set_not_resolved``, never passed silently. ``RECIPE_MAX_RULE_SETS`` caps the distinct
    pins.
    """
    steps_raw = raw.get("steps") if isinstance(raw, dict) else None
    if isinstance(steps_raw, list) and len(steps_raw) > MAX_STEPS:
        return (
            ValidationOut(
                valid=False,
                body_errors=[
                    StepError(
                        code="too_many_steps",
                        rule="max_steps",
                        message=f"The recipe has {len(steps_raw)} steps; a recipe holds at most "
                        f"{MAX_STEPS}. Split it into recipes chained version -> version, or use "
                        "the native operators that replace long template chains "
                        "(checksum_validate, phrase_proximity, rule_label).",
                    )
                ],
            ),
            None,
        )
    try:
        body = RecipeBodySchema.model_validate(raw)
    except ValidationError as exc:
        problems = [
            StepError(
                code="body_invalid",
                message=f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}",
            )
            for err in exc.errors()
        ]
        return ValidationOut(valid=False, body_errors=problems), None

    reg = registry()
    columns = set(available_columns) if available_columns is not None else None
    steps: list[StepValidation] = []
    from .rules.step_resolution import pins_a_rule_set

    pins = {
        (str(s.params.get("rule_set_name")), s.params.get("rule_set_version"))
        for s in body.steps
        if needs_resolution({"operator": s.operator})
        and pins_a_rule_set({"operator": s.operator, "params": s.params})
    }
    cap = get_settings().recipe_max_rule_sets
    if len(pins) > cap:
        return (
            ValidationOut(
                valid=False,
                body_errors=[
                    StepError(
                        code="cap_exceeded",
                        rule="RECIPE_MAX_RULE_SETS",
                        message=f"The recipe pins {len(pins)} rule-set versions; "
                        f"RECIPE_MAX_RULE_SETS allows {cap}. Combine rule sets or split the "
                        "recipe.",
                    )
                ],
            ),
            body,
        )
    for index, step in enumerate(body.steps, start=1):
        errors: list[StepError] = []
        try:
            info = reg.get(step.operator, step.version)
        except OperatorRefusal as refusal:
            current = reg.current_version(step.operator)
            if current is not None and current != step.version:
                errors.append(
                    StepError(
                        code="version_unavailable",
                        message=(
                            f"This recipe pins {step.operator} {step.version}, which is not "
                            f'installed. Install it, or use "Clone recipe with current '
                            f'operators" to move to {step.operator} {current}.'
                        ),
                    )
                )
            else:
                errors.append(StepError(code=refusal.code, message=refusal.message))
            if columns_seen is not None:
                columns_seen.append(None)
            columns = None  # an unknown step's outputs are unknown: stop checking columns
            steps.append(
                StepValidation(
                    index=index, operator=step.operator, version=step.version, errors=errors
                )
            )
            continue
        if not reg.is_allowed(step.operator, step.version):
            errors.append(
                StepError(
                    code="operator_not_allowed",
                    message=(
                        f"{step.operator} {step.version} is installed but not allowlisted. "
                        "Allow it on the Operators screen, or choose another operator."
                    ),
                )
            )
        params = dict(step.params)
        for problem in reg.validate_params(step.operator, step.version, step.params):
            errors.append(StepError(code="params_invalid", message=problem))
        if (
            not errors
            and needs_resolution({"operator": step.operator})
            and pins_a_rule_set({"operator": step.operator, "params": params})
        ):
            if rule_sets is None:
                errors.append(
                    StepError(
                        code="rule_set_not_resolved",
                        message=f"Step {index} pins a stored rule set that this check did not "
                        "load; validate through the recipe routes, which load it.",
                    )
                )
            else:
                try:
                    params = resolve_step(
                        {"operator": step.operator, "params": params}, mapping_lookup(rule_sets)
                    )["params"]
                except AppError as refusal:
                    errors.append(StepError(code=refusal.code, message=refusal.message))
        if columns_seen is not None:
            columns_seen.append(set(columns) if columns is not None else None)
        try:
            reads, writes, removes = step_columns(
                reg, step.operator, step.version, params, columns if columns is not None else set()
            )
        except Exception:  # noqa: BLE001 - a malformed parameter is reported above
            reads, writes, removes = list(info.input_columns), list(info.output_columns), []
        errors.extend(system_column_problems(index, reads, writes, columns))
        if columns is not None:
            # A _dw_ name is never "missing": a system column is always there, and any other _dw_
            # name is system_column_problems' unknown_system_column.
            for column in [
                c for c in reads if c not in columns and not c.startswith(RESERVED_PREFIX)
            ]:
                errors.append(
                    StepError(
                        code="missing_input_column",
                        message=(
                            f"Step {index} reads column {column!r}, which does not exist at "
                            f"this point in the recipe. It has: {', '.join(sorted(columns))} "
                            f"(and the read-only system columns {', '.join(SYSTEM_COLUMNS)})."
                        ),
                    )
                )
            for code, message in step_column_problems(
                reg, step.operator, step.version, params, columns
            ):
                errors.append(StepError(code=code, message=f"Step {index}: {message}"))
            columns.difference_update(removes)
            columns.update(writes)
        steps.append(
            StepValidation(index=index, operator=step.operator, version=step.version, errors=errors)
        )
    valid = all(not s.errors for s in steps)
    out = ValidationOut(valid=valid, steps=steps)
    if available_columns is not None:
        out.columns_checked = "given"
    return out, body


def report_generated_heldout(
    result: ValidationOut, raw: Any, inputs: Sequence[Mapping[str, Any]] | None
) -> ValidationOut:
    """Add finalize's ``wsp_heldout_contains_generated`` (check 6, P43) to the steps that would
    meet it, before a build (MCP gap G-c, 2026-11-25): an error where finalize refuses for certain,
    a step warning (the recipe stays valid) where generated rows only may land in the split. The
    validate route passes ``inputs=None`` (the steps alone are checked); ``plan_build`` passes the
    inputs' generated rows. Not part of :func:`validate_body`, so saving a recipe is not refused
    on what its inputs may hold."""
    from . import wsp_partitions

    steps_raw = raw.get("steps") if isinstance(raw, dict) else None
    if not isinstance(steps_raw, list):
        return result
    reg = registry()
    facts: list[tuple[int, str, Mapping[str, Any]]] = []
    marks = False
    for index, step in enumerate(steps_raw, start=1):
        if not isinstance(step, dict):
            continue
        given = step.get("params")
        params: dict[str, Any] = given if isinstance(given, dict) else {}
        try:
            kind = reg.get(str(step.get("operator")), str(step.get("version"))).kind
        except OperatorRefusal:
            continue  # reported by validate_body
        marks = marks or any(
            m["role"] in PROTECTED_WSP_ROLES
            for m in wsp_partitions.declared_from_params(params).values()
        )
        facts.append((index, kind, params))
    if not marks:
        return result
    result.wsp_heldout_checked = "steps" if inputs is None else "steps_and_inputs"
    by_index = {s.index: s for s in result.steps}
    for index, severity, message in wsp_partitions.generated_heldout_problems(facts, inputs):
        step = by_index.get(index)
        if step is None:
            continue
        finding = StepError(
            code=wsp_partitions.GENERATED_IN_HELDOUT,
            rule=wsp_partitions.GENERATED_IN_HELDOUT_RULE,
            message=message,
        )
        if severity == "warning":
            step.warnings.append(finding)  # may be refused: the recipe stays valid
            continue
        step.errors.append(finding)
        result.valid = False
    return result


async def report_run_references(
    db: AsyncSession, result: ValidationOut, raw: Any, *, incomplete_is_error: bool
) -> ValidationOut:
    """Add each step reference that names no run or source, or an unfinished run, to its step
    (MCP gap W3-c, 2026-11-26; ``run_references``). A missing run or source is an error. An
    unfinished run is an error for a build plan (``incomplete_is_error``: the build refuses it
    now) and a step warning for the validate route (it may complete before the build). Not part
    of :func:`validate_body`, so saving or cloning a draft is never refused for it."""
    from . import run_references

    by_index = {s.index: s for s in result.steps}
    for found in await run_references.find(db, raw):
        step = by_index.get(found.step)
        if step is None:
            continue
        finding = StepError(code=found.problem, message=found.message())
        if found.problem == "binding_incomplete" and not incomplete_is_error:
            step.warnings.append(finding)
            continue
        step.errors.append(finding)
        result.valid = False
    return result


async def reference_warnings(db: AsyncSession, digest: str) -> list[dict[str, Any]]:
    """A saved body's reference findings as notes for a save or clone answer (W3-c)."""
    from . import run_references

    return [f.as_dict() for f in await run_references.find(db, await body_of(db, digest))]


async def preload_rule_sets(db: AsyncSession, raw: Any) -> dict[tuple[str, int], tuple[str, str]]:
    """The stored records a body's pinned steps name (feature 016), for ``validate_body``."""
    steps = raw.get("steps") if isinstance(raw, dict) else None
    if not isinstance(steps, list):
        return {}
    return await step_params.preload(db, [s for s in steps if isinstance(s, dict)])


def require_valid(
    raw: dict[str, Any],
    available_columns: set[str] | None = None,
    *,
    rule_sets: Mapping[tuple[str, int], tuple[str, str]] | None = None,
) -> RecipeBodySchema:
    result, body = validate_body(raw, available_columns, rule_sets=rule_sets)
    if not result.valid or body is None:
        raise RecipeInvalid(result)
    return body


# --------------------------------------------------------------------------------------------
# Persistence
# --------------------------------------------------------------------------------------------


async def save_body(db: AsyncSession, body: RecipeBodySchema) -> str:
    """Insert the canonical body once; return its hash (content-addressed, insert-only)."""
    as_dict = body.model_dump(mode="json")
    digest = recipe_hash(as_dict)
    await db.execute(
        pg_insert(RecipeBody)
        .values(hash=digest, canonical=canonical_body(as_dict), body=as_dict)
        .on_conflict_do_nothing(index_elements=["hash"])
    )
    return digest


def _check_labels(labels: Sequence[str], body: RecipeBodySchema) -> list[str]:
    if labels and len(labels) != len(body.steps):
        raise AppError(
            f"step_labels has {len(labels)} entries for {len(body.steps)} steps; give one label "
            "per step or none.",
            code="recipe_labels_mismatch",
            status_code=422,
        )
    return [label[:120] for label in labels]


async def _name_free(db: AsyncSession, name: str) -> None:
    taken = (await db.execute(select(Recipe.id).where(Recipe.name == name))).scalar_one_or_none()
    if taken is not None:
        raise ConflictError(
            f"A recipe named {name!r} already exists. Choose another name, or add a revision to "
            "the existing recipe.",
            code="recipe_name_taken",
            details={"recipe_id": taken},
        )


async def get_recipe_row(db: AsyncSession, recipe_id: str) -> Recipe:
    row = await db.get(Recipe, _uuid(recipe_id, "recipe_not_found"), populate_existing=True)
    if row is None:
        raise NotFoundError(f"No recipe {recipe_id}.", code="recipe_not_found")
    return row


async def get_revision_row(db: AsyncSession, revision_id: str) -> RecipeRevision:
    row = await db.get(RecipeRevision, _uuid(revision_id, "revision_not_found"))
    if row is None:
        raise NotFoundError(f"No recipe revision {revision_id}.", code="revision_not_found")
    return row


def _uuid(value: str, code: str) -> str:
    try:
        return str(uuid.UUID(str(value)))
    except ValueError:
        raise NotFoundError(f"{value!r} is not a valid identifier.", code=code) from None


async def _add_revision(
    db: AsyncSession,
    recipe: Recipe,
    digest: str,
    labels: list[str],
    who: Who,
    *,
    cloned_from: str | None = None,
    imported: bool = False,
) -> RecipeRevision:
    number = (
        await db.execute(
            select(func.coalesce(func.max(RecipeRevision.revision_number), 0)).where(
                RecipeRevision.recipe_id == recipe.id
            )
        )
    ).scalar_one() + 1
    revision = RecipeRevision(
        id=str(uuid.uuid4()),
        recipe_id=recipe.id,
        revision_number=int(number),
        recipe_hash=digest,
        step_labels=labels,
        cloned_from_revision_id=cloned_from,
        imported=imported,
        created_by=who.who,
        created_by_origin=who.origin,
    )
    db.add(revision)
    await db.flush()
    recipe.head_revision_id = revision.id
    recipe.updated_at = utc_now()
    await db.flush()
    return revision


async def create(
    db: AsyncSession,
    who: Who,
    *,
    name: str,
    description: str | None,
    body: dict[str, Any],
    step_labels: Sequence[str] = (),
    behaviour_key: str | None = None,
) -> Recipe:
    parsed = require_valid(body, rule_sets=await preload_rule_sets(db, body))
    labels = _check_labels(step_labels, parsed)
    await _name_free(db, name)
    digest = await save_body(db, parsed)
    recipe = Recipe(
        id=str(uuid.uuid4()),
        name=name,
        description=description,
        behaviour_key=behaviour_key,
        archived=False,
        created_by=who.who,
        created_by_origin=who.origin,
    )
    db.add(recipe)
    await db.flush()
    await _add_revision(db, recipe, digest, labels, who)
    await db.commit()
    return recipe


def _refuse_archived(recipe: Recipe) -> None:
    if recipe.archived:
        raise ConflictError(
            f"Recipe {recipe.name!r} is archived. Clone it to keep working on it.",
            code="recipe_archived",
            details={"recipe_id": recipe.id},
        )


async def dropped_declarations(db: AsyncSession, revision: RecipeRevision) -> list[str]:
    """021 FR-021.30 (FTID I9): the recipe-level declarations (``visibility_floor``,
    ``sensitivity``) the revision BEFORE ``revision`` had and ``revision`` does not. A note for the
    revise answer, never a refusal."""
    previous = (
        await db.execute(
            select(RecipeRevision).where(
                RecipeRevision.recipe_id == revision.recipe_id,
                RecipeRevision.revision_number == revision.revision_number - 1,
            )
        )
    ).scalar_one_or_none()
    if previous is None:
        return []
    before = await body_of(db, previous.recipe_hash)
    after = await body_of(db, revision.recipe_hash)
    return _dropped(before, after)


# --------------------------------------------------------------------------------------------
# Train D4 (operator decision D4-Q1, 2026-11-29): an agent lowering a recipe's visibility floor
# waits for the operator. The approval action is ``sensitivity_declare`` (a privacy declaration
# lowered), so the answer contract's action set is unchanged; the payload's ``floor_digest`` keeps
# a floor approval from ever passing for a build, and a build's from passing here.
# --------------------------------------------------------------------------------------------

FLOOR_ACTION = "sensitivity_declare"
FLOOR_REFUSAL = "visibility_floor_lowering_needs_approval"


def lowers_floor(before: Mapping[str, Any] | None, after: Mapping[str, Any]) -> bool:
    """Whether ``after`` drops (or changes) the ``visibility_floor`` ``before`` declares."""
    floor = (before or {}).get("visibility_floor")
    return floor is not None and after.get("visibility_floor") != floor


def floor_digest(recipe_id: str, head_revision_id: str | None, body: Mapping[str, Any]) -> str:
    """What a floor-lowering approval binds to: the recipe, the head it lowers and the new body."""
    from ..core.canonical_json import canonical_sha256

    return canonical_sha256(
        {"recipe_id": recipe_id, "head_revision_id": head_revision_id, "body": dict(body)}
    )


async def head_body(db: AsyncSession, recipe: Recipe) -> dict[str, Any] | None:
    if recipe.head_revision_id is None:
        return None
    head = await get_revision_row(db, recipe.head_revision_id)
    return await body_of(db, head.recipe_hash)


async def floor_approved(db: AsyncSession, approval_id: str | None, digest: str) -> bool:
    """Whether this revise runs under the operator's floor approval for THIS change: the approval
    executing now, its action ``sensitivity_declare`` and its stored ``floor_digest`` this one."""
    from ..models.approval import Approval

    if not approval_id:
        return False
    row = await db.get(Approval, approval_id)
    return (
        row is not None
        and row.action == FLOOR_ACTION
        and row.status == "executing"
        and (row.payload or {}).get("floor_digest") == digest
    )


def floor_lowering_refused(recipe: Recipe, before: Mapping[str, Any] | None) -> AppError:
    """The 409 for an agent's new head revision that drops ``before``'s ``visibility_floor``
    without the operator's approval (D4-Q1): from ``revise``, and from an import that would add
    the revision to an existing recipe (review of train D-4, finding R-1)."""
    return AppError(
        "This revision removes the recipe's visibility floor (private_only), and an agent "
        "cannot decide that: it would let versions of this recipe be pushed publicly. "
        "Request it with dataworks_revise_recipe and lower_visibility_floor=true: it "
        "waits for the operator's approval.",
        code=FLOOR_REFUSAL,
        status_code=409,
        details={
            "recipe_id": recipe.id,
            "head_revision_id": recipe.head_revision_id,
            "visibility_floor": (before or {}).get("visibility_floor"),
            "next": {
                "tool": "dataworks_revise_recipe",
                "args": {"recipe_id": recipe.id, "lower_visibility_floor": True},
                "why": "this change waits for the operator there",
            },
        },
    )


async def revise(
    db: AsyncSession,
    who: Who,
    recipe_id: str,
    *,
    body: dict[str, Any],
    step_labels: Sequence[str] = (),
    approval_id: str | None = None,
) -> RecipeRevision:
    """A new revision. An AGENT's revision that drops or changes the head's ``visibility_floor``
    is refused ``visibility_floor_lowering_needs_approval`` unless it runs under the operator's
    approval of exactly that change (``floor_approved``): THE authority, so no route or tool
    lowers a floor for an agent without it (D4-Q1). The operator's own edits are theirs."""
    recipe = await get_recipe_row(db, recipe_id)
    _refuse_archived(recipe)
    parsed = require_valid(body, rule_sets=await preload_rule_sets(db, body))
    labels = _check_labels(step_labels, parsed)
    if who.origin == "agent":
        before = await head_body(db, recipe)
        after = parsed.model_dump(mode="json")
        if lowers_floor(before, after) and not await floor_approved(
            db, approval_id, floor_digest(recipe.id, recipe.head_revision_id, after)
        ):
            raise floor_lowering_refused(recipe, before)
    digest = await save_body(db, parsed)
    revision = await _add_revision(db, recipe, digest, labels, who)
    await db.commit()
    dropped = await dropped_declarations(db, revision)
    if dropped:
        # A note, never a refusal (FR-021.30); recorded here and on every read of the revision.
        log.warning(
            "recipe %s revision %s drops %s, declared by revision %s (by %s, %s)",
            recipe.id,
            revision.id,
            dropped,
            revision.revision_number - 1,
            who.who,
            who.origin,
        )
    return revision


async def clone(
    db: AsyncSession,
    who: Who,
    recipe_id: str,
    *,
    name: str,
    revision_id: str | None = None,
    description: str | None = None,
    keep_description: bool = True,
    behaviour_key: str | None = None,
    keep_key: bool = True,
    substitutions: Sequence[Mapping[str, Any]] = (),
) -> Recipe:
    """A new recipe from one revision of another. 017 FR-017.9: the clone keeps the source's
    ``behaviour_key`` while ``keep_key``; else it takes ``behaviour_key`` (None clears it). Its
    description works the same way: a clone with another purpose should say so (a clone named for
    pass 2 read "D104 test: ..." in the dry run, 2026-11-01).

    017 FR-017.59: ``substitutions`` (``[{pointer, value}]``, RFC 6901 JSON Pointers into the
    body, applied in order) change the copied body; the result is validated like any saved body
    and stored under its own hash. A pointer that names nothing is refused, naming it; nothing is
    saved."""
    source = await get_recipe_row(db, recipe_id)
    revision_id = revision_id or source.head_revision_id
    if revision_id is None:
        raise ConflictError("The recipe has no revision to clone.", code="revision_not_found")
    revision = await get_revision_row(db, revision_id)
    if revision.recipe_id != source.id:
        raise NotFoundError(
            f"Revision {revision_id} does not belong to recipe {recipe_id}.",
            code="revision_not_found",
        )
    await _name_free(db, name)
    digest = revision.recipe_hash
    if substitutions:
        body = substitute(
            await body_of(db, digest),
            substitutions,
            what=f"recipe {source.name}",
            read_with={"tool": "dataworks_get_recipe", "args": {"recipe_id": source.id}},
        )
        parsed = require_valid(body, rule_sets=await preload_rule_sets(db, body))
        digest = await save_body(db, parsed)
    recipe = Recipe(
        id=str(uuid.uuid4()),
        name=name,
        description=source.description if keep_description else description,
        behaviour_key=source.behaviour_key if keep_key else behaviour_key,
        archived=False,
        created_by=who.who,
        created_by_origin=who.origin,
    )
    db.add(recipe)
    await db.flush()
    await _add_revision(
        db, recipe, digest, list(revision.step_labels), who, cloned_from=revision.id
    )
    await db.commit()
    return recipe


async def archive(db: AsyncSession, who: Who, recipe_id: str) -> Recipe:
    recipe = await get_recipe_row(db, recipe_id)
    if not recipe.archived:
        recipe.archived = True
        recipe.archived_at = utc_now()
        recipe.archived_by = who.who
        recipe.archived_by_origin = who.origin
        # Set here, not by the column's onupdate: a server-side value expires the attribute, and
        # the response would then lazy-load it outside the async context.
        recipe.updated_at = utc_now()
        await db.commit()
    return recipe


# --------------------------------------------------------------------------------------------
# Reads
# --------------------------------------------------------------------------------------------


async def body_of(db: AsyncSession, digest: str) -> dict[str, Any]:
    """The stored body, parsed from its canonical bytes (never from the JSONB query copy)."""
    row = await db.get(RecipeBody, digest)
    if row is None:
        raise NotFoundError(f"No recipe body {digest}.", code="recipe_body_not_found")
    parsed: dict[str, Any] = json.loads(row.canonical)
    return parsed


MAX_INCLUDE_DEPTH = 3


async def resolve_body(
    db: AsyncSession, body: dict[str, Any] | None, revision_id: str | None, *, depth: int = 0
) -> dict[str, Any]:
    """The recipe body a request means: given inline, or a saved revision's by reference, with
    every ``{"include": "<revision id>", "from": i, "to": j}`` step replaced by that revision's
    steps i..j (1-based, inclusive; all when omitted). e2e run G6 (2026-10-21): 120 KB of recipe
    JSON was pasted inline and a shared validator chain duplicated into 12 recipes. The stored
    body is the EXPANDED one, so its hash still describes exactly the steps that run."""
    if (body is None) == (revision_id is None):
        raise AppError(
            "Give the recipe body, or recipe_revision_id to use a saved revision - one of them.",
            code="recipe_body_ambiguous",
            status_code=422,
        )
    if revision_id is not None:
        revision = await get_revision_row(db, revision_id)
        return await body_of(db, revision.recipe_hash)
    assert body is not None
    steps = body.get("steps")
    if not isinstance(steps, list) or not any(
        isinstance(s, dict) and "include" in s for s in steps
    ):
        return body
    if depth >= MAX_INCLUDE_DEPTH:
        raise AppError(
            f"Includes nest more than {MAX_INCLUDE_DEPTH} deep.",
            code="recipe_include_invalid",
            status_code=422,
        )
    expanded: list[Any] = []
    for position, step in enumerate(steps, start=1):
        if not (isinstance(step, dict) and "include" in step):
            expanded.append(step)
            continue
        extra = set(step) - {"include", "from", "to"}
        if extra or not isinstance(step["include"], str):
            raise AppError(
                f"Step {position}: an include is {{include: <revision id>, from?, to?}}; "
                f"{sorted(extra) or 'include must be a revision id'} is not.",
                code="recipe_include_invalid",
                status_code=422,
            )
        included = await resolve_body(db, None, step["include"], depth=depth + 1)
        block = list(included.get("steps") or [])
        start = _include_position(step, "from", 1, position)
        end = _include_position(step, "to", len(block), position)
        if not 1 <= start <= end <= len(block):
            raise AppError(
                f"Step {position}: steps {start}..{end} are outside the included revision's "
                f"1..{len(block)}.",
                code="recipe_include_invalid",
                status_code=422,
            )
        expanded.extend(block[start - 1 : end])
    return {**body, "steps": expanded}


def _include_position(step: dict[str, Any], key: str, default: int, position: int) -> int:
    """An include's ``from`` or ``to``, counted from 1. A 0 is a position like any other and is
    refused as out of range: read with ``or``, it meant "the whole revision" (dry run, 2026-11-01:
    ``from: 0, to: 0`` silently copied every step)."""
    value = step.get(key)
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int):
        raise AppError(
            f"Step {position}: {key!r} is a step number, counted from 1; {value!r} is not.",
            code="recipe_include_invalid",
            status_code=422,
        )
    return value


async def saved_summary(
    db: AsyncSession, recipe: Recipe, revision: RecipeRevision
) -> dict[str, Any]:
    """What a save answers when the body is not echoed: ids, number, hash and a step census."""
    body = await body_of(db, revision.recipe_hash)
    operators: dict[str, int] = {}
    for step in body.get("steps", []):
        key = f"{step['operator']}@{step['version']}"
        operators[key] = operators.get(key, 0) + 1
    return {
        "recipe_id": recipe.id,
        "name": recipe.name,
        "revision_id": revision.id,
        "revision_number": revision.revision_number,
        "recipe_hash": revision.recipe_hash,
        "step_count": len(body.get("steps", [])),
        "operators": operators,
        "body_bytes": len(canonical_body(body)),
        "note": "The body is not echoed; read it with dataworks_get_recipe.",
    }


async def _versions_built(db: AsyncSession, revision_ids: Sequence[str]) -> dict[str, int]:
    if not revision_ids:
        return {}
    rows = await db.execute(
        select(Version.recipe_revision_id, func.count())
        .where(Version.recipe_revision_id.in_(list(revision_ids)))
        .group_by(Version.recipe_revision_id)
    )
    return {str(rid): int(n) for rid, n in rows.all()}


def _providers(body: dict[str, Any]) -> list[str]:
    reg = registry()
    providers: set[str] = set()
    for step in body.get("steps", []):
        try:
            providers.add(reg.get(step["operator"], step["version"]).provider)
        except OperatorRefusal:
            providers.add("not installed")
    return sorted(providers)


def _dropped(before: Mapping[str, Any] | None, after: Mapping[str, Any]) -> list[str]:
    """The recipe-level declarations ``before`` had and ``after`` does not (021 FR-021.30)."""
    if before is None:
        return []
    return [k for k in RECIPE_LEVEL_KEYS if before.get(k) is not None and after.get(k) is None]


async def revision_out(
    db: AsyncSession,
    revision: RecipeRevision,
    built: dict[str, int] | None = None,
    *,
    previous_body: Mapping[str, Any] | None = None,
) -> RevisionOut:
    """One revision. ``dropped_declarations`` is read against the revision before it on every read
    (train D4, 2026-11-29: it was the field's default, ``[]``, on every read but the revise answer,
    so ``dataworks_get_recipe`` said nothing was dropped on a revision that had dropped a floor).
    ``previous_body`` saves the lookup when the caller has it."""
    built = built if built is not None else await _versions_built(db, [revision.id])
    body = await body_of(db, revision.recipe_hash)
    if previous_body is None and revision.revision_number > 1:
        previous = (
            await db.execute(
                select(RecipeRevision.recipe_hash).where(
                    RecipeRevision.recipe_id == revision.recipe_id,
                    RecipeRevision.revision_number == revision.revision_number - 1,
                )
            )
        ).scalar_one_or_none()
        previous_body = await body_of(db, previous) if previous is not None else None
    return RevisionOut(
        id=revision.id,
        recipe_id=revision.recipe_id,
        revision_number=revision.revision_number,
        recipe_hash=revision.recipe_hash,
        body=body,
        dropped_declarations=_dropped(previous_body, body),
        step_labels=list(revision.step_labels),
        cloned_from_revision_id=revision.cloned_from_revision_id,
        imported=revision.imported,
        created_by=revision.created_by,
        created_by_origin=revision.created_by_origin,
        created_at=revision.created_at,
        versions_built=built.get(revision.id, 0),
    )


async def _summary(db: AsyncSession, recipe: Recipe) -> tuple[RecipeSummary, list[RecipeRevision]]:
    revisions = list(
        (
            await db.execute(
                select(RecipeRevision)
                .where(RecipeRevision.recipe_id == recipe.id)
                .order_by(RecipeRevision.revision_number)
            )
        ).scalars()
    )
    built = await _versions_built(db, [r.id for r in revisions])
    head = next((r for r in revisions if r.id == recipe.head_revision_id), None)
    head_body = await body_of(db, head.recipe_hash) if head else {"steps": []}
    summary = RecipeSummary(
        id=recipe.id,
        name=recipe.name,
        description=recipe.description,
        archived=recipe.archived,
        head_revision_id=recipe.head_revision_id,
        head_hash=head.recipe_hash if head else None,
        step_count=len(head_body.get("steps", [])),
        providers=_providers(head_body),
        revision_count=len(revisions),
        versions_built=sum(built.values()),
        created_by=recipe.created_by,
        created_at=recipe.created_at,
        updated_at=recipe.updated_at,
        behaviour_key=recipe.behaviour_key,
    )
    return summary, revisions


async def recipe_out(db: AsyncSession, recipe: Recipe) -> RecipeOut:
    summary, revisions = await _summary(db, recipe)
    built = await _versions_built(db, [r.id for r in revisions])
    # Ordered by revision_number: each revision's drop is read against the one before it.
    outs: list[RevisionOut] = []
    for r in revisions:
        before = outs[-1].body if outs and outs[-1].revision_number == r.revision_number - 1 else {}
        outs.append(await revision_out(db, r, built, previous_body=before))
    return RecipeOut(
        **summary.model_dump(),
        revisions=outs,
        archived_at=recipe.archived_at,
        archived_by=recipe.archived_by,
    )


async def list_recipes(
    db: AsyncSession,
    *,
    q: str | None,
    archived: bool,
    page: int,
    limit: int,
    behaviour_key: str | None = None,
) -> tuple[list[RecipeSummary], int]:
    query = select(Recipe)
    if behaviour_key:  # 017 FR-017.53, answered from the partial index (0039)
        query = query.where(Recipe.behaviour_key == behaviour_key)
    if not archived:
        query = query.where(Recipe.archived.is_(False))
    if q:
        query = query.where(Recipe.name.ilike(f"%{q}%"))
    total = (await db.execute(select(func.count()).select_from(query.subquery()))).scalar_one()
    rows = (
        await db.execute(
            query.order_by(Recipe.updated_at.desc()).offset((page - 1) * limit).limit(limit)
        )
    ).scalars()
    return [(await _summary(db, r))[0] for r in rows], int(total)


# --------------------------------------------------------------------------------------------
# Export and import (FR-002.15)
# --------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class ExportFile:
    filename: str
    content: bytes
    recipe_hash: str


async def export(db: AsyncSession, recipe_id: str, revision_id: str) -> ExportFile:
    recipe = await get_recipe_row(db, recipe_id)
    revision = await get_revision_row(db, revision_id)
    if revision.recipe_id != recipe.id:
        raise NotFoundError(
            f"Revision {revision_id} does not belong to recipe {recipe_id}.",
            code="revision_not_found",
        )
    document = {
        "format": RECIPE_FILE_FORMAT,
        "name": recipe.name,
        "description": recipe.description,
        "step_labels": list(revision.step_labels),
        "recipe_hash": revision.recipe_hash,
        "body": await body_of(db, revision.recipe_hash),
    }
    return ExportFile(
        filename=f"{recipe.name}.recipe.json",
        content=canonical_json(document),
        recipe_hash=revision.recipe_hash,
    )


def _refuse(reasons: list[StepError], digest: str | None = None) -> ImportOut:
    return ImportOut(outcome="refused", hash=digest, reasons=reasons)


async def import_file(db: AsyncSession, who: Who, raw: bytes) -> ImportOut:
    """Import a recipe file: validate, recompute the hash from canonical bytes, and report."""
    if len(raw) > RECIPE_FILE_MAX_BYTES:
        raise AppError(
            f"The recipe file is {len(raw):,} bytes; the limit is {RECIPE_FILE_MAX_BYTES:,}.",
            code="recipe_import_invalid",
            status_code=413,
        )
    try:
        document = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AppError(
            f"The file is not JSON ({exc}). Export the recipe from miDataworks and try again.",
            code="recipe_import_invalid",
            status_code=422,
        ) from None
    if not isinstance(document, dict) or document.get("format") != RECIPE_FILE_FORMAT:
        raise AppError(
            f"The file is not a {RECIPE_FILE_FORMAT} recipe file.",
            code="recipe_import_invalid",
            status_code=422,
        )
    name = document.get("name")
    body = document.get("body")
    if not isinstance(name, str) or not name or len(name) > 100 or not isinstance(body, dict):
        raise AppError(
            "The recipe file needs a name (1-100 characters) and a body.",
            code="recipe_import_invalid",
            status_code=422,
        )
    notes: list[str] = []
    if canonical_json(document) != raw:
        notes.append("file_not_canonical: the file was re-serialised; its hash was recomputed")
    result, parsed = validate_body(body, rule_sets=await preload_rule_sets(db, body))
    if parsed is None:
        return _refuse(result.body_errors)
    digest = recipe_hash(parsed.model_dump(mode="json"))
    claimed = document.get("recipe_hash")
    if claimed != digest:
        return _refuse(
            [
                StepError(
                    code="hash_mismatch",
                    message=(
                        f"The file says its recipe hash is {claimed}; its body hashes to {digest}. "
                        "The file was edited after export."
                    ),
                )
            ],
            digest,
        )
    if not result.valid:
        return _refuse([e for s in result.steps for e in s.errors], digest)
    labels_raw = document.get("step_labels") or []
    if not isinstance(labels_raw, list) or not all(isinstance(x, str) for x in labels_raw):
        return _refuse([StepError(code="labels_invalid", message="step_labels must be strings")])
    labels = _check_labels(labels_raw, parsed)

    existing = (await db.execute(select(Recipe).where(Recipe.name == name))).scalar_one_or_none()
    if existing is not None:
        same = (
            await db.execute(
                select(RecipeRevision.id).where(
                    RecipeRevision.recipe_id == existing.id, RecipeRevision.recipe_hash == digest
                )
            )
        ).first()
        if same is not None:
            return ImportOut(
                outcome="already_present",
                hash=digest,
                recipe=await recipe_out(db, existing),
                notes=notes,
            )
        _refuse_archived(existing)
        if who.origin == "agent":
            # The file becomes the head of ``existing`` without ``revise``: the same D4-Q1 gate
            # (review of train D-4, R-1). An import has no approval path; ``next`` names the one.
            head = await head_body(db, existing)
            if lowers_floor(head, parsed.model_dump(mode="json")):
                raise floor_lowering_refused(existing, head)
        await save_body(db, parsed)
        await _add_revision(db, existing, digest, labels, who, imported=True)
        await db.commit()
        notes.append(f"added as a new revision of the existing recipe {name!r}")
        return ImportOut(
            outcome="created", hash=digest, recipe=await recipe_out(db, existing), notes=notes
        )
    await save_body(db, parsed)
    description = document.get("description")
    recipe = Recipe(
        id=str(uuid.uuid4()),
        name=name,
        description=description if isinstance(description, str) else None,
        archived=False,
        created_by=who.who,
        created_by_origin=who.origin,
    )
    db.add(recipe)
    await db.flush()
    await _add_revision(db, recipe, digest, labels, who, imported=True)
    await db.commit()
    return ImportOut(
        outcome="created", hash=digest, recipe=await recipe_out(db, recipe), notes=notes
    )


def substitute(
    document: dict[str, Any],
    substitutions: Sequence[Mapping[str, Any]],
    *,
    what: str,
    read_with: Mapping[str, Any],
) -> dict[str, Any]:
    """``document`` with each ``{pointer, value}`` applied in order (017 FR-017.59; the JSON
    Pointer rule of 016's rule-set clone). A pointer that names nothing is refused, naming it."""
    from ..rules.difference import apply_pointer

    out = document
    for sub in substitutions:
        pointer = str(sub["pointer"])
        try:
            out = apply_pointer(out, pointer, sub["value"])
        except (KeyError, IndexError, ValueError, TypeError):
            raise AppError(
                f"The substitution pointer {pointer} names nothing in {what}.",
                code="substitution_pointer_invalid",
                status_code=422,
                details={
                    "pointer": pointer,
                    "next": {
                        **read_with,
                        "why": "read the source and point at a member it has",
                    },
                },
            ) from None
    return out

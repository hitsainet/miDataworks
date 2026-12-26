"""Recipes REST (FR-002.13–002.17, FR-002.45; FTDD 002 section 5.2).

Shape follows miWorkbench's ``backend/src/api/v1/endpoints/training_templates.py`` (create, list,
get, export, import), with delete replaced by archive and revisions added. "Who" comes from the
agent header or the Settings operator name (C5), never from a body.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.ext.asyncio import AsyncSession

from ....core.agent_origin import Actor, get_actor, requires_approval_when_agent, resolve_who
from ....core.database import get_db
from ....core.errors import ConflictError
from ....schemas.answers_common import attachment_answer
from ....schemas.recipes import (
    RECIPE_FILE_MAX_BYTES,
    CloneIn,
    ImportOut,
    RecipeCreate,
    RecipeList,
    RecipeOut,
    RecipeSaved,
    RevisionCreate,
    RevisionOut,
    StepError,
    ValidateIn,
    ValidationOut,
)
from ....schemas.versions import BuildAccepted, RecipeBuildRequest, VersionOut
from ....services import recipe_service
from ....services.agent_label_ledger import build_action, build_gate_when, recipe_build_enrich
from ._builds import respond
from ._paging import Page, behaviour_filter, paging

router = APIRouter(prefix="/api/v1/recipes", tags=["recipes"])


@router.get("", response_model=RecipeList)
async def list_recipes(
    q: str | None = Query(None, max_length=100),
    archived: bool = Query(False),
    page: Page = Depends(paging),
    behaviour_key: str | None = Depends(behaviour_filter),
    db: AsyncSession = Depends(get_db),
) -> RecipeList:
    items, total = await recipe_service.list_recipes(
        db,
        q=q,
        archived=archived,
        page=page.page,
        limit=page.limit,
        behaviour_key=behaviour_key,
    )
    return RecipeList(items=items, total=total, page=page.page, limit=page.limit)


@router.post("", response_model=RecipeOut | RecipeSaved, status_code=201)
async def create_recipe(
    body: RecipeCreate,
    view: Literal["full", "summary"] = Query("full"),
    db: AsyncSession = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> RecipeOut | RecipeSaved:
    """Create a recipe. ``view=summary`` answers ids, hash and a step census instead of echoing
    the body (e2e run G6)."""
    who = await resolve_who(actor, db)
    raw = await recipe_service.resolve_body(db, body.body, body.recipe_revision_id)
    recipe = await recipe_service.create(
        db,
        who,
        name=body.name,
        description=body.description,
        body=raw,
        step_labels=body.step_labels,
        behaviour_key=body.behaviour_key,
    )
    revision = await recipe_service.get_revision_row(db, str(recipe.head_revision_id))
    notes = await recipe_service.reference_warnings(db, revision.recipe_hash)  # W3-c
    if view == "summary":
        saved = await recipe_service.saved_summary(db, recipe, revision)
        return RecipeSaved(**{**saved, "reference_warnings": notes})
    out = await recipe_service.recipe_out(db, recipe)
    return out.model_copy(update={"reference_warnings": notes})


def with_designer_rules(
    result: ValidationOut,
    raw: dict[str, Any],
    columns_seen: list[set[str] | None] | None = None,
) -> ValidationOut:
    """Add Data Designer's template-rule failures to each ``dd_*`` step that is otherwise valid
    (PII run G4), each naming its rule (``too_deep``, ``too_many_nodes``, ``unknown_reference``
    ...). With ``columns_seen`` every template is checked against the columns THAT step will see
    - the real input columns plus earlier steps' outputs - so an unknown reference is caught
    before a build (e2e run G2/G7: plan_build said "valid" and the build failed on depth 13).
    A worker that does not answer is a step error ``designer_unavailable``: an unchecked template
    is never reported valid."""
    from ....operators.data_designer import validation
    from ....operators.errors import OperatorError
    from ....operators.registry import current

    reg = current()
    raw_steps = list(raw.get("steps") or [])
    for step in result.steps:
        if step.errors or step.operator is None or step.version is None:
            continue
        entry = reg.entry(step.operator, step.version)
        if not validation.is_designer(entry):
            continue
        params = dict((raw_steps[step.index - 1] or {}).get("params") or {})
        seen = None
        if columns_seen is not None and step.index - 1 < len(columns_seen):
            visible = columns_seen[step.index - 1]
            seen = sorted(visible) if visible is not None else None
        try:
            answer = validation.check_templates(entry, params, seen)
        except OperatorError as exc:
            step.errors.append(StepError(code=exc.code, message=exc.message))
            continue
        if answer.get("limits"):
            limits = dict(answer["limits"])
            result.limits.update(
                {
                    "designer_max_depth": limits.get("max_depth"),
                    "designer_max_nodes": limits.get("max_nodes"),
                    "designer_filters": limits.get("filters"),
                }
            )
        for problem in answer.get("errors") or []:
            step.errors.append(
                StepError(
                    code="template_invalid",
                    rule=problem.get("rule"),
                    message=f"{problem.get('field') or 'config'}: {problem.get('message')}",
                )
            )
    result.valid = not result.body_errors and all(not s.errors for s in result.steps)
    return result


@router.post("/validate", response_model=ValidationOut)
async def validate_recipe(body: ValidateIn, db: AsyncSession = Depends(get_db)) -> ValidationOut:
    """Validate a body - or a saved revision, by ``recipe_revision_id`` - without saving; every
    failing step is listed (FR-002.12) and the limits are stated. With ``columns`` (the input's
    columns), each step's column references and each Data Designer template are checked against
    what that step will see. A Data Designer step whose shape is valid is also checked against
    Data Designer's own template rules by the designer worker (PII run G4)."""
    raw = await recipe_service.resolve_body(db, body.body, body.recipe_revision_id)
    seen: list[set[str] | None] = []
    columns = set(body.columns) if body.columns is not None else None
    result, _ = recipe_service.validate_body(
        raw,
        columns,
        seen if columns is not None else None,
        rule_sets=await recipe_service.preload_rule_sets(db, raw),
    )
    # MCP gap G-c: finalize's P43 refusal, from the steps (the inputs are not known here).
    recipe_service.report_generated_heldout(result, raw, None)
    # MCP gap W3-c: a step naming no run or source (an error), or an unfinished run (a warning).
    await recipe_service.report_run_references(db, result, raw, incomplete_is_error=False)
    return await run_in_threadpool(
        with_designer_rules, result, raw, seen if columns is not None else None
    )


@router.post("/import", response_model=ImportOut)
async def import_recipe(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> ImportOut:
    who = await resolve_who(actor, db)
    raw = await file.read(RECIPE_FILE_MAX_BYTES + 1)
    return await recipe_service.import_file(db, who, raw)


@router.get("/{recipe_id}", response_model=RecipeOut)
async def get_recipe(recipe_id: str, db: AsyncSession = Depends(get_db)) -> RecipeOut:
    return await recipe_service.recipe_out(db, await recipe_service.get_recipe_row(db, recipe_id))


@router.post("/{recipe_id}/revisions", response_model=RevisionOut | RecipeSaved, status_code=201)
async def add_revision(
    recipe_id: str,
    body: RevisionCreate,
    view: Literal["full", "summary"] = Query("full"),
    db: AsyncSession = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> RevisionOut | RecipeSaved:
    who = await resolve_who(actor, db)
    raw = await recipe_service.resolve_body(db, body.body, body.recipe_revision_id)
    revision = await recipe_service.revise(
        db, who, recipe_id, body=raw, step_labels=body.step_labels
    )
    dropped = await recipe_service.dropped_declarations(db, revision)
    notes = await recipe_service.reference_warnings(db, revision.recipe_hash)  # W3-c
    if view == "summary":
        recipe = await recipe_service.get_recipe_row(db, recipe_id)
        saved = await recipe_service.saved_summary(db, recipe, revision)
        return RecipeSaved(
            **{**saved, "dropped_declarations": dropped, "reference_warnings": notes}
        )
    out = await recipe_service.revision_out(db, revision)
    return out.model_copy(update={"dropped_declarations": dropped, "reference_warnings": notes})


async def _floor_enrich(values: dict[str, Any], db: AsyncSession) -> dict[str, Any]:
    """The approval card's facts and what it binds to (D4-Q1): the head it lowers, the floor it
    removes and the digest of exactly this change. A body that lowers no floor is refused before
    anything is queued: there is nothing for the operator to decide."""
    recipe = await recipe_service.get_recipe_row(db, values["recipe_id"])
    body: RevisionCreate = values["body"]
    raw = await recipe_service.resolve_body(db, body.body, body.recipe_revision_id)
    parsed = recipe_service.require_valid(
        raw, rule_sets=await recipe_service.preload_rule_sets(db, raw)
    ).model_dump(mode="json")
    before = await recipe_service.head_body(db, recipe)
    if not recipe_service.lowers_floor(before, parsed):
        raise ConflictError(
            "This revision keeps the recipe's visibility floor (or the recipe declares none), so "
            "nothing waits for the operator. Save it with dataworks_revise_recipe.",
            code="no_floor_lowering",
            details={"recipe_id": recipe.id, "head_revision_id": recipe.head_revision_id},
        )
    return {
        "expected_head_revision_id": recipe.head_revision_id,
        "recipe_name": recipe.name,
        "visibility_floor": (before or {}).get("visibility_floor"),
        "floor_digest": recipe_service.floor_digest(recipe.id, recipe.head_revision_id, parsed),
    }


def _floor_summary(payload: dict[str, Any]) -> str:
    return (
        f"Remove the visibility floor ({payload.get('visibility_floor')}) of recipe "
        f"{payload.get('recipe_name')!r}: its versions could then be pushed publicly"
    )


@router.post("/{recipe_id}/revisions/lower-floor", response_model=RevisionOut, status_code=201)
@requires_approval_when_agent(
    recipe_service.FLOOR_ACTION, enrich=_floor_enrich, summary=_floor_summary
)
async def lower_floor_revision(
    recipe_id: str,
    body: RevisionCreate,
    # Set only by the stored approval (``_floor_enrich``): the head the operator approved lowering.
    expected_head_revision_id: str | None = Query(None, max_length=64, include_in_schema=False),
    db: AsyncSession = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> RevisionOut:
    """A revision that removes the recipe's ``visibility_floor`` (train D4, D4-Q1). An agent's
    request waits for the operator (``sensitivity_declare``); once approved, miDataworks saves it,
    unless the head moved since the request (``recipe_head_moved``, nothing saved). The operator's
    own call saves it at once, as ``POST /recipes/{id}/revisions`` does."""
    who = await resolve_who(actor, db)
    recipe = await recipe_service.get_recipe_row(db, recipe_id)
    if actor.approval_id is not None and recipe.head_revision_id != expected_head_revision_id:
        raise ConflictError(
            "The recipe's head revision changed after this floor removal was requested, so the "
            "operator approved lowering a different recipe than the one that would change. "
            "Nothing was saved. Ask again for the current head.",
            code="recipe_head_moved",
            details={
                "recipe_id": recipe_id,
                "approved_head_revision_id": expected_head_revision_id,
                "head_revision_id": recipe.head_revision_id,
            },
        )
    raw = await recipe_service.resolve_body(db, body.body, body.recipe_revision_id)
    revision = await recipe_service.revise(
        db, who, recipe_id, body=raw, step_labels=body.step_labels, approval_id=actor.approval_id
    )
    out = await recipe_service.revision_out(db, revision)
    return out.model_copy(
        update={
            "reference_warnings": await recipe_service.reference_warnings(db, revision.recipe_hash)
        }
    )


@router.post("/{recipe_id}/clone", response_model=RecipeOut, status_code=201)
async def clone_recipe(
    recipe_id: str,
    body: CloneIn,
    db: AsyncSession = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> RecipeOut:
    who = await resolve_who(actor, db)
    recipe = await recipe_service.clone(
        db,
        who,
        recipe_id,
        name=body.name,
        revision_id=body.revision_id,
        description=body.description,
        keep_description="description" not in body.model_fields_set,
        behaviour_key=body.behaviour_key,
        keep_key="behaviour_key" not in body.model_fields_set,
        substitutions=[s.model_dump() for s in body.substitutions],
    )
    revision = await recipe_service.get_revision_row(db, str(recipe.head_revision_id))
    out = await recipe_service.recipe_out(db, recipe)
    # W3-c: a clone is never refused for a reference that is not there, but it says so.
    return out.model_copy(
        update={
            "reference_warnings": await recipe_service.reference_warnings(db, revision.recipe_hash)
        }
    )


@router.post("/{recipe_id}/archive", response_model=RecipeOut)
async def archive_recipe(
    recipe_id: str,
    db: AsyncSession = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> RecipeOut:
    who = await resolve_who(actor, db)
    return await recipe_service.recipe_out(db, await recipe_service.archive(db, who, recipe_id))


@router.get(
    "/{recipe_id}/revisions/{revision_id}/export",
    response_class=Response,
    responses={200: attachment_answer("the revision's recipe document, as a download")},
)
async def export_recipe(
    recipe_id: str, revision_id: str, db: AsyncSession = Depends(get_db)
) -> Response:
    """The canonical file bytes, served as-is: the browser downloads the blob, never re-serialises
    it, so the recipe hash inside describes the file (FR-002.15)."""
    exported = await recipe_service.export(db, recipe_id, revision_id)
    return Response(
        content=exported.content,
        media_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="{exported.filename}"',
            "X-Recipe-Hash": exported.recipe_hash,
        },
    )


@router.post(
    "/{recipe_id}/build",
    response_model=None,  # 023 DW3: documented in `responses`; every answer is a JSONResponse
    status_code=202,
    responses={200: {"model": VersionOut}, 202: {"model": BuildAccepted}},
)
@requires_approval_when_agent(
    "agent_label_rows",
    when=build_gate_when,
    action_for=build_action,
    actions=("sensitivity_declare",),
    enrich=recipe_build_enrich,
    when_marker="state:agent_label_plan_or_sensitivity_lowering",
)
async def build_from_recipe(
    recipe_id: str,
    body: RecipeBuildRequest,
    # Set only by the stored approval (``recipe_build_enrich``): the head revision the operator's
    # card was built from. Hidden from the schema, and compared only while an approval executes.
    expected_head_revision_id: str | None = Query(None, max_length=64, include_in_schema=False),
    db: AsyncSession = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> Any:
    """Build a version from this recipe's head revision (FR-002.16); delegates to POST /versions.

    An approved agent request builds only the head it was approved for (R2 review fix
    (OR2-021-1), 2026-11-16): a head revised after the request was queued is refused
    ``recipe_head_moved`` and nothing is built, whichever action (``agent_label_rows`` or
    ``sensitivity_declare``) the approval carried."""
    recipe = await recipe_service.get_recipe_row(db, recipe_id)
    head = str(recipe.head_revision_id) if recipe.head_revision_id else None
    if actor.approval_id is not None and head != expected_head_revision_id:
        # R3 review fix (OR3-021-4), 2026-11-16: an approval with no recorded head (queued before
        # heads were recorded, or the recipe unreadable when it was filed) is refused too (fail
        # closed), but its message says so: the head may well not have changed.
        message = (
            "This request was queued before miDataworks recorded which recipe revision an "
            "approval covers, so it cannot be built safely. Nothing was built. Ask the agent to "
            "request the build again."
            if expected_head_revision_id is None
            else "The recipe's head revision changed after this build was requested, so the "
            "operator approved a different recipe than the one that would run. Nothing was "
            "built. Ask again to build the current head."
        )
        raise ConflictError(
            message,
            code="recipe_head_moved",
            details={
                "recipe_id": recipe_id,
                "approved_head_revision_id": expected_head_revision_id,
                "head_revision_id": head,
            },
        )
    request = body.to_build_request(recipe.head_revision_id)
    return await respond(db, actor, request)

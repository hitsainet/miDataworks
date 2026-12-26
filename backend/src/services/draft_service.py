"""Recipe drafts and save-as-revision (FR-002.18, FR-002.48; FTID 002 section 3.3).

Drafts are the only mutable recipe data and may hold an invalid body, so the guided flow and the
editor can save as the user goes. Saving a draft as a revision runs the full validation of
FR-002.12 and refuses an invalid draft with every failing step listed.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.agent_origin import Who
from ..core.clock import utc_now
from ..core.errors import AppError, NotFoundError
from ..models.recipe import RecipeDraft, RecipeRevision
from ..schemas.drafts import DraftOut
from ..schemas.recipes import RECIPE_LEVEL_KEYS
from . import recipe_service

log = logging.getLogger(__name__)


def _uuid(value: str | None, code: str) -> str | None:
    if value is None:
        return None
    try:
        return str(uuid.UUID(str(value)))
    except ValueError:
        raise NotFoundError(f"{value!r} is not a valid identifier.", code=code) from None


def out(row: RecipeDraft) -> DraftOut:
    return DraftOut(
        id=row.id,
        recipe_id=row.recipe_id,
        dataset_id=row.dataset_id,
        name=row.name,
        body=dict(row.body),
        step_labels=list(row.step_labels),
        inputs=list(row.inputs),
        flow_state=dict(row.flow_state),
        updated_by=row.updated_by,
        updated_by_origin=row.updated_by_origin,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


async def get(db: AsyncSession, draft_id: str) -> RecipeDraft:
    row = await db.get(RecipeDraft, _uuid(draft_id, "draft_not_found"), populate_existing=True)
    if row is None:
        raise NotFoundError(f"No draft {draft_id}.", code="draft_not_found")
    return row


def _apply(row: RecipeDraft, fields: dict[str, Any], who: Who) -> None:
    row.recipe_id = _uuid(fields.get("recipe_id"), "recipe_not_found")
    row.dataset_id = _uuid(fields.get("dataset_id"), "dataset_not_found")
    row.name = fields.get("name")
    row.body = fields.get("body") or {}
    row.step_labels = list(fields.get("step_labels") or [])
    row.inputs = list(fields.get("inputs") or [])
    row.flow_state = dict(fields.get("flow_state") or {})
    row.updated_by = who.who
    row.updated_by_origin = who.origin
    row.updated_at = utc_now()


async def create(db: AsyncSession, who: Who, fields: dict[str, Any]) -> RecipeDraft:
    row = RecipeDraft(id=str(uuid.uuid4()), created_at=utc_now())
    _apply(row, fields, who)
    db.add(row)
    await db.commit()
    return row


async def update(db: AsyncSession, who: Who, draft_id: str, fields: dict[str, Any]) -> RecipeDraft:
    row = await get(db, draft_id)
    _apply(row, fields, who)
    await db.commit()
    return row


async def delete(db: AsyncSession, draft_id: str) -> None:
    row = await get(db, draft_id)
    await db.delete(row)
    await db.commit()


#: The list answers at most this many drafts, newest first; ``count_drafts`` gives the true total.
LIST_LIMIT = 200


async def list_drafts(db: AsyncSession, dataset_id: str | None = None) -> list[RecipeDraft]:
    query = select(RecipeDraft).order_by(RecipeDraft.updated_at.desc()).limit(LIST_LIMIT)
    if dataset_id:
        query = query.where(RecipeDraft.dataset_id == _uuid(dataset_id, "dataset_not_found"))
    return list((await db.execute(query)).scalars())


async def count_drafts(db: AsyncSession, dataset_id: str | None = None) -> int:
    """Every draft the same filter matches, not capped (ENH-014 FR-PW2.23: the list's ``total``
    was ``len(rows)`` after the cap, so it never exceeded 200)."""
    query = select(func.count()).select_from(RecipeDraft)
    if dataset_id:
        query = query.where(RecipeDraft.dataset_id == _uuid(dataset_id, "dataset_not_found"))
    return int((await db.execute(query)).scalar_one())


async def _carry_declarations(
    db: AsyncSession, row: RecipeDraft
) -> tuple[dict[str, Any], list[str]]:
    """The draft's body with every recipe-level declaration its recipe's head revision declares and
    the body lacks (absent or null), and the keys carried.

    Train D4 (2026-11-29; ENH-011 DW-1 3.1): the guided flow has no control that removes a
    declaration, so a draft body without the head's ``visibility_floor`` lost it in a client (a
    browser tab older than the DW-1 fix did, live): the save keeps it rather than trusting that
    client. A declaration the draft sets to another value is the draft's choice and is kept.
    """
    body = dict(row.body)
    if row.recipe_id is None:
        return body, []
    recipe = await recipe_service.get_recipe_row(db, row.recipe_id)
    if recipe.head_revision_id is None:
        return body, []
    head = await recipe_service.get_revision_row(db, recipe.head_revision_id)
    declared = await recipe_service.body_of(db, head.recipe_hash)
    carried = [k for k in RECIPE_LEVEL_KEYS if declared.get(k) is not None and body.get(k) is None]
    for key in carried:
        body[key] = declared[key]
    return body, carried


async def save_as_revision(
    db: AsyncSession, who: Who, draft_id: str, recipe_name: str | None
) -> tuple[RecipeRevision, list[str]]:
    """Validate the draft and save it: a new revision of its recipe, or a new recipe. Answers the
    revision and the recipe-level declarations carried from the head (``_carry_declarations``)."""
    row = await get(db, draft_id)
    if row.recipe_id is not None:
        body, carried = await _carry_declarations(db, row)
        if carried:
            # The draft keeps them too, so the flow re-reads a draft that declares them.
            row.body = body
            log.warning(
                "draft %s lacked %s declared by recipe %s's head revision; the save kept them",
                row.id,
                carried,
                row.recipe_id,
            )
        revision = await recipe_service.revise(
            db, who, row.recipe_id, body=body, step_labels=list(row.step_labels)
        )
        return revision, carried
    name = recipe_name or row.name
    if not name:
        raise AppError(
            "Name the recipe before saving the draft (recipe_name).",
            code="recipe_name_required",
            status_code=422,
        )
    recipe = await recipe_service.create(
        db,
        who,
        name=name,
        description=None,
        body=dict(row.body),
        step_labels=list(row.step_labels),
    )
    row = await get(db, draft_id)
    row.recipe_id = recipe.id
    row.updated_at = utc_now()
    await db.commit()
    assert recipe.head_revision_id is not None
    revision = await recipe_service.get_revision_row(db, recipe.head_revision_id)
    return revision, []

"""The model-family alias table's routes (TD-027-1, operator decision 2026-12-18; 027 FPRD OQ-3).

``GET /settings/model-families`` reads the aliases in force, their history and, given
``model_id``, a preview of the family key that id gives with and without them.
``PUT``/``DELETE /settings/model-families/{key}`` set or clear one key's alias. They follow the
shortcut warning-level pattern exactly (``endpoints/curation.py``, ENH-006 G30): a Settings write
(``SETTINGS_PIN``); the operator's write applies at once, recorded with who; an agent's always waits
for the operator (``family_alias_write``) and needs a reason; approved, it is recorded as the
operator's change with the agent and approval named in the reason (``_level_author``), so the
table's ``origin = 'operator'`` check stays the second wall.

Every family decision reads this table when it decides (``services/generation/family_aliases``).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Body, Depends, Query
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from ....core.agent_origin import Actor, get_actor, requires_approval_when_agent
from ....core.database import get_db, sync_session_factory
from ....core.errors import AppError
from ....core.settings_pin import SETTINGS_PIN
from ....schemas.model_families import FamilyAliasClear, FamilyAliasSet, ModelFamilies
from ....services.generation import family_aliases
from .curation import _level_author

router = APIRouter(prefix="/api/v1", tags=["settings"])

ACTION = "family_alias_write"


def _sync(fn: Callable[[Session], Any]) -> Any:
    def run() -> Any:
        with sync_session_factory()() as session:
            return fn(session)

    return run_in_threadpool(run)


@router.get(
    "/settings/model-families",
    responses={
        200: {
            "model": ModelFamilies,
            "description": "The aliases in force, their history and an optional preview.",
        }
    },
)
async def read_model_families(
    model_id: str | None = Query(
        default=None, description="A model id to preview: its family key with and without aliases."
    ),
) -> dict[str, Any]:
    result: dict[str, Any] = await _sync(lambda s: family_aliases.view(s, model_id))
    return result


def _require_agent_reason(values: dict[str, Any], actor: Actor) -> None:
    """An agent's alias request names its reason before anything is queued."""
    body = values.get("body")
    if not (getattr(body, "reason", None) or "").strip():
        raise AppError(
            "A request to change a model-family alias needs a reason: the operator reads it before "
            "approving, and it is kept in the alias history.",
            code="override_reason_required",
            status_code=422,
        )


def _alias_summary(payload: dict[str, Any]) -> str:
    body = payload.get("body") or {}
    key = payload.get("key")
    if body.get("family") is None:
        return f"Clear the model-family alias of {key}: {body.get('reason')}"
    return f"Treat the model family {key} as {body['family']}: {body.get('reason')}"


@router.put(
    "/settings/model-families/{key}",
    status_code=201,
    dependencies=[SETTINGS_PIN],  # 014: a Settings write
    response_model=None,
    responses={201: {"model": ModelFamilies, "description": "The alias set; the table now."}},
)
@requires_approval_when_agent(ACTION, before=_require_agent_reason, summary=_alias_summary)
async def set_model_family_alias(
    key: str,
    body: FamilyAliasSet,
    actor: Actor = Depends(get_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    set_by, origin, reason = await _level_author(actor, db, body.reason)

    def write(session: Session) -> dict[str, Any]:
        family_aliases.set_alias(
            session, key=key, family=body.family, reason=reason, set_by=set_by, origin=origin
        )
        return family_aliases.view(session)

    result: dict[str, Any] = await _sync(write)
    return result


@router.delete(
    "/settings/model-families/{key}",
    status_code=201,
    dependencies=[SETTINGS_PIN],  # 014: a Settings write
    response_model=None,
    responses={201: {"model": ModelFamilies, "description": "The alias cleared; the table now."}},
)
@requires_approval_when_agent(ACTION, before=_require_agent_reason, summary=_alias_summary)
async def clear_model_family_alias(
    key: str,
    body: FamilyAliasClear = Body(default_factory=FamilyAliasClear),
    actor: Actor = Depends(get_actor),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    set_by, origin, reason = await _level_author(actor, db, body.reason)

    def write(session: Session) -> dict[str, Any]:
        family_aliases.clear_alias(session, key=key, reason=reason, set_by=set_by, origin=origin)
        return family_aliases.view(session)

    result: dict[str, Any] = await _sync(write)
    return result

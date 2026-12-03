"""Behaviour routes (feature 017): a read of other objects' keys, never a registry (P-25).

``GET /api/v1/behaviours/{key}/resolve`` (FR-017.10) reads miWorkbench's catalogue at run time; with
miWorkbench absent the answer is "not verified against a catalogue", never an error, so every agent
step works standalone (FR-017.62). Not gated: it writes nothing and loads nothing.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Path
from fastapi.concurrency import run_in_threadpool

from ....core.database import get_sync_db
from ....schemas.answers_misc import BehaviourStatusAnswer
from ....schemas.behaviour import BEHAVIOUR_KEY_PATTERN
from ....schemas.behaviour_datasets import ResolveOut
from ....services.behaviour import resolve_service, status_service

router = APIRouter(prefix="/api/v1/behaviours", tags=["behaviours"])


@router.get("/{key}/resolve", response_model=ResolveOut)
async def resolve_behaviour(
    key: str = Path(..., pattern=BEHAVIOUR_KEY_PATTERN),
) -> dict[str, Any]:
    """The behaviour's definition as miWorkbench's catalogue holds it now, or why it is not
    verified. ``record`` is what a build records (pass it to ``carrier_plan@1.definition``)."""
    return await run_in_threadpool(resolve_service.resolve, key)


@router.get(
    "/{key}/status",
    responses={
        200: {"model": BehaviourStatusAnswer, "description": "The behaviour's dataset status."}
    },
)
async def behaviour_status(
    key: str = Path(..., pattern=BEHAVIOUR_KEY_PATTERN),
) -> dict[str, Any]:
    """The behaviour's objects (found by their key), what each last said, the ordered
    ``journey``, the next missing step with the tool to call, and every approval the remaining
    steps may need (FR-017.56). Derived at read time; writes nothing."""

    def run() -> dict[str, Any]:
        with get_sync_db() as session:
            return status_service.status(session, key)

    return await run_in_threadpool(run)

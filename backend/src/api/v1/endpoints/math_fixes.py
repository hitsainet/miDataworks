"""The re-run list and the threshold register (027 FR-027.24, .25; FTDD 027 section 5). Read only."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from ....core.database import get_db
from ....core.errors import UnprocessableError
from ....schemas.math_fixes import RerunsOut, ThresholdsOut
from ....services import math_fixes, threshold_register

router = APIRouter(prefix="/api/v1", tags=["math-fixes"])


@router.get("/math-fixes/reruns", response_model=RerunsOut)
async def list_reruns(
    kind: Annotated[str | None, Query(max_length=64)] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Every stored artifact computed before an ENH-018 fix, with its fix ids and the action
    that computes it again (FR-027.24)."""
    if kind is not None and kind not in math_fixes.kinds():
        raise UnprocessableError(
            f"No re-run kind {kind!r}; the kinds are {', '.join(math_fixes.kinds())}.",
            code="rerun_kind_unknown",
            details={"kinds": math_fixes.kinds()},
        )

    def read(session: Session) -> dict[str, Any]:
        return math_fixes.reruns(session, kind=kind, page=page, limit=limit)

    return await db.run_sync(read)


@router.get("/thresholds", response_model=ThresholdsOut)
async def list_thresholds(
    module: Annotated[str | None, Query(max_length=128)] = None,
) -> dict[str, Any]:
    """Every gate constant with its value now and its source (FR-027.25)."""
    return {"items": threshold_register.thresholds(module)}

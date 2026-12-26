"""The internal emit route (ADR-008; Foundation tasks 6.2, 6.3).

Mounted at ``/internal/ws/emit`` — deliberately OUTSIDE ``/api/``. The ingress routes ``/api/``
to the backend and everything else to the frontend, so this path is unreachable from outside the
cluster by construction; ``tests/unit/test_internal_route_not_exposed.py`` pins that. It also
requires the shared ``X-Internal-Token``.
"""

from __future__ import annotations

import hmac
from typing import Any

from fastapi import APIRouter, Depends, Header, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.config import get_settings
from ..core.database import get_db
from ..core.errors import AppError
from ..core.websocket import emit_to_room, valid_room

router = APIRouter(prefix="/internal", tags=["internal"], include_in_schema=False)

INTERNAL_PREFIX = "/internal"


class EmitRequest(BaseModel):
    room: str = Field(..., max_length=200)
    event: str = Field(..., pattern=r"^[a-z_]+:[a-z_]+$", max_length=64)
    data: dict[str, Any] = Field(default_factory=dict)


@router.post("/ws/emit", status_code=204)
async def internal_emit(
    body: EmitRequest, x_internal_token: str | None = Header(None, alias="X-Internal-Token")
) -> Response:
    expected = get_settings().internal_api_secret.get_secret_value()
    if x_internal_token is None or not hmac.compare_digest(x_internal_token, expected):
        raise AppError("Unknown caller.", code="FORBIDDEN", status_code=403)
    if not valid_room(body.room):
        raise AppError("Invalid room.", code="INVALID_ROOM", status_code=422)
    await emit_to_room(body.room, body.event, body.data)
    return Response(status_code=204)


# --------------------------------------------------------------------------------------------
# ENH-015 (025 FTDD §3.1, §3.7; contract IntrospectionAnswer, LegacyMcpTokenHealth): the MCP pod's
# token check and its old-token counts. The MCP pod has no database (ADR-016), so it asks here,
# under /internal, which no Ingress routes (test_internal_route_not_exposed.py).
# --------------------------------------------------------------------------------------------


def _require_internal(token: str | None) -> None:
    expected = get_settings().internal_api_secret.get_secret_value()
    if token is None or not hmac.compare_digest(token.encode("utf-8"), expected.encode("utf-8")):
        raise AppError("Unknown caller.", code="FORBIDDEN", status_code=403)


class McpIntrospectRequest(BaseModel):
    token: str = Field(..., max_length=400)
    #: ``{origin}/mcp`` of the Host the MCP request arrived on; None when it is not an origin.
    resource: str | None = Field(None, max_length=400)
    source_address: str | None = Field(None, max_length=200)
    user_agent: str | None = Field(None, max_length=500)


class McpLegacyUses(BaseModel):
    uses: list[dict[str, Any]] = Field(default_factory=list, max_length=1000)


@router.post("/mcp-auth/introspect")
async def mcp_auth_introspect(
    body: McpIntrospectRequest,
    db: AsyncSession = Depends(get_db),
    x_internal_token: str | None = Header(None, alias="X-Internal-Token"),
) -> JSONResponse:
    """``IntrospectionAnswer``: ``active`` with the client for a live access token of this
    resource or a per-client key, else ``{"active": false}``. Never carries the token."""
    _require_internal(x_internal_token)
    from ..services.mcp_auth import service

    return JSONResponse(
        await service.introspect(
            db,
            body.token,
            resource=body.resource,
            source=body.source_address,
            user_agent=body.user_agent,
        ),
        headers={"Cache-Control": "no-store"},
    )


@router.post("/mcp-auth/legacy-uses")
async def mcp_auth_legacy_uses(
    body: McpLegacyUses,
    db: AsyncSession = Depends(get_db),
    x_internal_token: str | None = Header(None, alias="X-Internal-Token"),
) -> JSONResponse:
    """FR-18: record the MCP pod's old-token uses; answers the updated ``legacy_mcp_token``."""
    _require_internal(x_internal_token)
    from ..services.mcp_auth import service

    await service.record_legacy_uses(db, body.uses)
    return JSONResponse(await service.legacy_block(db))


@router.get("/mcp-auth/legacy")
async def mcp_auth_legacy(
    db: AsyncSession = Depends(get_db),
    x_internal_token: str | None = Header(None, alias="X-Internal-Token"),
) -> JSONResponse:
    """FR-18: the ``legacy_mcp_token`` block the MCP pod's ``/health`` serves."""
    _require_internal(x_internal_token)
    from ..services.mcp_auth import service

    return JSONResponse(await service.legacy_block(db))

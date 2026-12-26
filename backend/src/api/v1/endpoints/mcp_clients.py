"""Connected clients (ENH-015 FR-14 to FR-17; 025 FTDD §3.6): the operator's page.

**Operator only** (BRD BR-10, FPRD FR-17): every route here refuses an agent
(``X-Dataworks-Agent``) with ``403 agent_forbidden`` before anything is read or written, and no MCP
tool reaches them. The UI/MCP parity guard records each as ``OPERATOR_ONLY`` citing FR-17.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from ....core.agent_origin import Actor, refusing_agents, resolve_who
from ....core.database import get_db
from ....schemas.mcp_clients import (
    McpClientKeyIssued,
    McpClientKeyRequest,
    McpClientList,
    McpClientOut,
)
from ....services.mcp_auth import service

router = APIRouter(prefix="/api/v1/mcp-clients", tags=["mcp-clients"])

operator_only = refusing_agents(
    "Only the operator manages connected MCP clients, in miDataworks' Connected clients page "
    "(ENH-015 FR-17): an agent can neither list, revoke nor issue client credentials."
)


@router.get("", response_model=McpClientList)
async def list_clients(
    include_revoked: bool = True,
    db: AsyncSession = Depends(get_db),
    actor: Actor = Depends(operator_only),
) -> McpClientList:
    """Every approved client and per-client key (FR-14), newest approval first."""
    rows = await service.list_clients(db, include_revoked=include_revoked)
    return McpClientList(clients=[McpClientOut.model_validate(service.client_row(r)) for r in rows])


@router.post("/{client_id}/revoke", response_model=McpClientOut)
async def revoke_client(
    client_id: str,
    db: AsyncSession = Depends(get_db),
    actor: Actor = Depends(operator_only),
) -> McpClientOut:
    """End every token of this client at once (FR-15); its next MCP call answers 401."""
    who = await resolve_who(actor, db)
    client = await service.revoke_client(db, client_id, who.who)
    return McpClientOut.model_validate(service.client_row(client))


@router.post("/keys", response_model=McpClientKeyIssued, status_code=201)
async def issue_key(
    body: McpClientKeyRequest,
    db: AsyncSession = Depends(get_db),
    actor: Actor = Depends(operator_only),
) -> McpClientKeyIssued:
    """A per-client key for a client that cannot connect itself (FR-16; D8). Shown once."""
    who = await resolve_who(actor, db)
    client, key = await service.issue_key(db, body.name, who.who)
    return McpClientKeyIssued.model_validate(service.key_answer(client, key))

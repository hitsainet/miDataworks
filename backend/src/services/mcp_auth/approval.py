"""The ``mcp_client_connect`` approval's executor (ENH-015 FR-6 to FR-9; 025 FTDD §3.4).

A client-connection request is filed by ``/authorize``, not by a gated route, so its executor is
registered here directly in ``core.agent_origin.EXECUTORS``. The approve route runs it through the
one existing path (``ApprovalService.approve``: lock, ``executing``, run once, ``executed``), after
the same ``_refuse_agent`` check every approval has: **only the operator, in the UI, decides**.

Running it marks the authorization ``approved`` and the client approved. The one-time code is
minted later, by ``/authorize/continue`` (``service.continue_``), so it never sits in the approval
row or its answer.

``main.create_app`` registers it, so every API process holds the executor; without it an approve
answers ``409 APPROVAL_EXECUTOR_MISSING`` (``tests/unit/mcp_auth/test_approval_flow.py``).
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.agent_origin import EXECUTORS, Actor, Executor
from ...core.errors import ConflictError, NotFoundError
from ...models.approval import Approval
from ...models.mcp_client import McpAuthorization, McpClient
from . import service

EXECUTOR_KEY = "src.services.mcp_auth.approval.approve_connection"


async def approve_connection(
    authorization_id: str, db: AsyncSession, actor: Actor
) -> dict[str, Any]:
    """Mark one pending authorization approved; answers the client, so the approval names it."""
    row = (
        await db.execute(
            select(McpAuthorization)
            .where(McpAuthorization.id == authorization_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError(
            f"No connection request {authorization_id}.", code="mcp_authorization_not_found"
        )
    when = service.now()
    if row.status != "pending" or when >= row.expires_at:
        raise ConflictError(
            "This connection request is no longer waiting (it expired or was answered).",
            code="mcp_authorization_not_pending",
            details={"status": row.status},
        )
    client = await db.get(McpClient, row.client_id)
    if client is None:
        raise NotFoundError(f"No client {row.client_id}.", code="mcp_client_not_found")
    if client.revoked_at is not None:
        # ENH015-REVOKED-REFUSE (operator 2026-12-02): revocation is final for a client_id, so a
        # request filed before the revoke cannot reconnect it. The client registers again.
        raise ConflictError(
            "This client was revoked; it must register again to connect.",
            code="mcp_client_revoked",
            details={"client_id": client.id},
        )
    approval = await db.get(Approval, row.approval_id) if row.approval_id else None
    row.status = "approved"
    client.approved_at = when
    client.approved_by = (approval.decided_by if approval else None) or "operator"
    client.resource = row.resource
    return {"id": client.id, "authorization_id": row.id, "client_name": client.name}


def register() -> None:
    """Put the executor in the live registry (idempotent)."""
    EXECUTORS[EXECUTOR_KEY] = Executor(
        key=EXECUTOR_KEY,
        action=service.ACTION,
        fn=approve_connection,
        db_param="db",
        actor_param="actor",
        value_params={"authorization_id": str},
        secret_fields=(),
    )

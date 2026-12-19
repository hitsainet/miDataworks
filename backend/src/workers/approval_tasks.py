"""Beat tasks: expire pending approvals (P-08) and prune old agent activity (010 FTDD 4.2)."""

from __future__ import annotations

from ..core.celery_app import celery_app
from ..core.database import get_sync_db
from ..services.agent_activity_service import prune_agent_requests
from ..services.approval_service import expire_due


@celery_app.task(name="midataworks.system.expire_approvals")
def expire_approvals_task() -> dict[str, int]:
    with get_sync_db() as db:
        return {"expired": expire_due(db)}


@celery_app.task(name="midataworks.system.prune_agent_requests")
def prune_agent_requests_task() -> dict[str, int]:
    with get_sync_db() as db:
        return {"pruned": prune_agent_requests(db)}


@celery_app.task(name="midataworks.system.prune_mcp_auth")
def prune_mcp_auth_task() -> dict[str, object]:
    """ENH-015 FR-5: never-authorized registrations after 24 h; expired codes and tokens."""
    from ..services.mcp_auth.service import prune

    with get_sync_db() as db:
        return prune(db).as_dict()

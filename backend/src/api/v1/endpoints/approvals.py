"""Approval routes (ADR-013; Foundation task 9.3). Agents cannot decide (C6)."""

from __future__ import annotations

from collections.abc import Callable, Sequence

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ....core.agent_origin import APPROVAL_ACTIONS, Actor, get_actor, resolve_who
from ....core.database import get_db
from ....core.errors import ForbiddenError, NotFoundError
from ....core.settings_pin import (
    SETTINGS_ACTIONS,
    check_pin,
    is_settings_change,
    settings_change_targets,
)
from ....models.approval import APPROVAL_STATUSES, Approval
from ....models.publish import Publish
from ....schemas.approvals import (
    ApprovalActionsOut,
    ApprovalList,
    ApprovalOut,
    ApproveBatchItem,
    ApproveBatchOut,
    ApproveBatchRequest,
    RejectRequest,
)
from ....schemas.archive import ArchiveRequest
from ....services import archive_service
from ....services.approval_service import PUBLISH_RESULT_KIND, ApprovalService
from ....services.mcp_auth import service as mcp_auth

router = APIRouter(prefix="/api/v1/approvals", tags=["approvals"])

#: ENH-006 D81: the one action a code-rule batch approves (an agent's save of an unapproved hash).
CODE_RULE_ACTION = "code_rule_save"
#: Approving one of these needs the Settings PIN when one is set. ``code_rule_save`` joined the
#: Settings actions on 2026-11-30 (operator decision ENH014-PIN-BYPASS, amending D81): the operator's
#: own code-rule save asks for the PIN (ENH-014 FR-PW2.3), so approving an agent's save without it
#: would let anyone send the save as an "agent" and approve it themselves.
PIN_ACTIONS: frozenset[str] = SETTINGS_ACTIONS | {CODE_RULE_ACTION}


def _settings_targets(request: Request) -> frozenset[str]:
    """The executor keys of the PIN-gated Settings writes, read once from the live route table."""
    targets: frozenset[str] | None = getattr(request.app.state, "settings_change_targets", None)
    if targets is None:
        targets = settings_change_targets(request.app.routes)
        request.app.state.settings_change_targets = targets
    return targets


def _out(
    row: Approval, targets: frozenset[str], publishes: dict[str, str] | None = None
) -> ApprovalOut:
    out = ApprovalOut.model_validate(row)
    update: dict[str, object] = {
        "settings_change": is_settings_change(row.action, row.target, targets),
        "client_connection": mcp_auth.connection_view(row),
    }
    if publishes and row.id in publishes:
        update |= {"result_kind": PUBLISH_RESULT_KIND, "result_id": publishes[row.id]}
    return out.model_copy(update=update)


async def _publishes_for(db: AsyncSession, rows: Sequence[Approval]) -> dict[str, str]:
    """FU-7a gap (x): an executed ``hub_push`` stored before its result was recorded (or by any
    route whose answer names none) is named on READ from the one publish row that names the
    approval (``dw_publishes.approval_id``). Nothing is written. An approval that made several
    publishes (a detector-set send) stays unnamed here: its own answer names the send."""
    wanted = [
        r.id
        for r in rows
        if r.action == "hub_push" and r.status == "executed" and r.result_id is None
    ]
    if not wanted:
        return {}
    found: dict[str, list[str]] = {}
    for approval_id, publish_id in (
        await db.execute(
            select(Publish.approval_id, Publish.id).where(Publish.approval_id.in_(wanted))
        )
    ).all():
        found.setdefault(str(approval_id), []).append(str(publish_id))
    return {a: ids[0] for a, ids in found.items() if len(ids) == 1}


def _hidden_from(actor: Actor) -> frozenset[str]:
    """ENH-015 FR-8, BR-10: no MCP tool lists client connections, so an agent's list and read of
    the queue leave ``mcp_client_connect`` out (the client's name, address and browser are the
    operator's to see). The operator sees everything."""
    return frozenset({mcp_auth.ACTION}) if actor.origin == "agent" else frozenset()


async def _refuse_hidden(db: AsyncSession, approval_id: str, actor: Actor) -> None:
    """An agent may not archive or unarchive what it may not read (ENH-015 FR-8): a client
    connection answers 404 to it, as its read does, so the archive answer cannot show the client's
    name, address and browser, nor can an agent hide a denied request from the operator's list."""
    hidden = _hidden_from(actor)
    if hidden and (await ApprovalService.get(db, approval_id)).action in hidden:
        raise NotFoundError(f"No approval {approval_id}.")


def _refuse_agent(actor: Actor) -> None:
    if actor.origin == "agent":
        raise ForbiddenError(
            "An agent cannot approve or reject; the operator decides.", code="AGENT_CANNOT_DECIDE"
        )


@router.get("", response_model=ApprovalList)
async def list_approvals(
    request: Request,
    status: str | None = Query(None, pattern="^(" + "|".join(APPROVAL_STATUSES) + ")$"),
    include_archived: bool = Query(False, description="Also list archived approvals."),
    decided: bool = Query(
        False,
        description="Only decided requests (not pending), the most recent decision first: the "
        "Approvals page's History.",
    ),
    limit: int | None = Query(None, ge=1, le=500, description="At most this many; omit for all."),
    offset: int = Query(0, ge=0, description="Skip this many (Show older)."),
    page: int | None = Query(
        None, ge=1, le=1_000_000, description="Page number (from 1) of `limit` (default 50)."
    ),
    db: AsyncSession = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> ApprovalList:
    if page is not None:  # 017 FR-017.53: the MCP list rule; the screens use limit/offset
        limit = limit or 50
        offset = (page - 1) * limit
    hidden = _hidden_from(actor)
    rows = await ApprovalService.list(
        db,
        status,
        include_archived=include_archived,
        decided=decided,
        limit=limit,
        offset=offset,
        exclude_actions=hidden,
    )
    targets = _settings_targets(request)
    publishes = await _publishes_for(db, rows)
    out = ApprovalList(approvals=[_out(a, targets, publishes) for a in rows])
    if page is None:
        return out
    every = await ApprovalService.list(
        db, status, include_archived=include_archived, decided=decided, exclude_actions=hidden
    )
    return out.model_copy(update={"total": len(every), "page": page, "limit": limit})


@router.get("/actions", response_model=ApprovalActionsOut)
async def list_actions() -> ApprovalActionsOut:
    """The registered approval action names."""
    return ApprovalActionsOut(actions=dict(APPROVAL_ACTIONS))


@router.post("/approve-batch", response_model=ApproveBatchOut)
async def approve_batch(
    body: ApproveBatchRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> ApproveBatchOut:
    """Approve every listed waiting request of ONE kind in ONE decision (ENH-006 D79, D81).

    ``kind`` is ``settings`` (a ``config_write`` or ``secret_write`` request through a PIN-gated
    Settings route) or ``code_rules`` (``code_rule_save``); the two are never mixed. Operator only,
    like a single approve. Every id must be a waiting request of that kind; otherwise ``409
    APPROVAL_BATCH_REFUSED`` names each refused id and nothing is approved. The PIN rule is the
    single approve's: the Settings PIN, when set, is asked once for either batch (a code-rule batch
    too since ENH014-PIN-BYPASS, 2026-11-30, amending D81). Each request is then approved through the single approve path
    (it runs once and is recorded on its own row, with the shared ``batch_id``; a code rule's
    approve row is written by its save, as for a single approval); one that fails does not stop
    the others. There is no "reject all"."""
    _refuse_agent(actor)
    eligible: Callable[[Approval], bool]
    if body.kind == "settings":
        await check_pin(request, db)
        targets = _settings_targets(request)
        label = "settings change"

        def eligible(row: Approval) -> bool:
            return is_settings_change(row.action, row.target, targets)

    else:
        await check_pin(request, db)  # ENH014-PIN-BYPASS (amends D81)
        label = "code rule"

        def eligible(row: Approval) -> bool:
            return row.action == CODE_RULE_ACTION

    who = await resolve_who(actor, db)
    batch_id, results = await ApprovalService.approve_batch(
        db, body.approval_ids, who.who, eligible=eligible, kind_label=label
    )
    return ApproveBatchOut(
        batch_id=batch_id,
        kind=body.kind,
        results=[ApproveBatchItem.model_validate(r) for r in results],
    )


@router.get("/{approval_id}", response_model=ApprovalOut)
async def get_approval(
    approval_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> ApprovalOut:
    row = await ApprovalService.get(db, approval_id)
    if row.action in _hidden_from(actor):
        raise NotFoundError(f"No approval {approval_id}.")
    return _out(row, _settings_targets(request), await _publishes_for(db, [row]))


@router.post("/{approval_id}/archive", response_model=ApprovalOut)
async def archive_approval(
    approval_id: str,
    body: ArchiveRequest | None = None,
    db: AsyncSession = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> ApprovalOut:
    """Hide a rejected or expired approval from the default list. Archiving decides nothing."""
    await _refuse_hidden(db, approval_id, actor)
    who = await resolve_who(actor, db)
    row = await archive_service.set_archived(
        db, "approval", approval_id, who, archived=True, reason=body.reason if body else None
    )
    return ApprovalOut.model_validate(row)


@router.post("/{approval_id}/unarchive", response_model=ApprovalOut)
async def unarchive_approval(
    approval_id: str,
    body: ArchiveRequest | None = None,
    db: AsyncSession = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> ApprovalOut:
    await _refuse_hidden(db, approval_id, actor)
    who = await resolve_who(actor, db)
    row = await archive_service.set_archived(
        db, "approval", approval_id, who, archived=False, reason=body.reason if body else None
    )
    return ApprovalOut.model_validate(row)


@router.post("/{approval_id}/approve", response_model=ApprovalOut)
async def approve(
    approval_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> ApprovalOut:
    """Run the stored action exactly once. 409 unless the approval is pending.

    Approving a Settings change (``config_write``, ``secret_write``) needs the Settings PIN when
    one is set (feature 014): the approved request then runs without it. So does approving an
    agent's code-rule save (``code_rule_save``; ENH014-PIN-BYPASS, 2026-11-30, amending D81)."""
    _refuse_agent(actor)
    if (await ApprovalService.get(db, approval_id)).action in PIN_ACTIONS:
        await check_pin(request, db)
    who = await resolve_who(actor, db)
    return _out(await ApprovalService.approve(db, approval_id, who.who), _settings_targets(request))


@router.post("/{approval_id}/reject", response_model=ApprovalOut)
async def reject(
    approval_id: str,
    body: RejectRequest,
    db: AsyncSession = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> ApprovalOut:
    _refuse_agent(actor)
    who = await resolve_who(actor, db)
    row = await ApprovalService.reject(db, approval_id, who.who, body.reason)
    return ApprovalOut.model_validate(row).model_copy(
        update={"client_connection": mcp_auth.connection_view(row)}
    )

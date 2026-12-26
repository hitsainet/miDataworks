"""The operator's one-run override of the marked-data refusal (ENH-011 DW-2; Q2b, locked 2026-11-15).

``POST /api/v1/endpoint-overrides`` names one refused run (the refusal's ``details.next.args``) and
the reason it may send marked rows to an external endpoint. An agent's call waits for the operator
(``external_endpoint_override``, always) and an agent can never decide it (``AGENT_CANNOT_DECIDE``
on the approval routes). The operator's own call, or the operator's approval of an agent's, writes
one ``dw_endpoint_overrides`` row; exactly one run matching it then goes through, once
(``services/endpoint_data_guard``).

The server works the card's facts out itself (the role's host and locality now, each input's
marking, the request digest) and binds the approval to them: if the role points elsewhere by the
time the operator approves, the approval fails ``OVERRIDE_STALE`` instead of granting something
the operator did not see.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from ....core.agent_origin import Actor, get_actor, requires_approval_when_agent, resolve_who
from ....core.config import get_settings
from ....core.database import get_db
from ....core.endpoint_locality import host_of, locality_of
from ....core.errors import AppError, ConflictError
from ....core.ids import new_id
from ....models.approval import Approval
from ....models.endpoint_override import EndpointOverride
from ....schemas.endpoint_overrides import EndpointOverrideOut, EndpointOverrideRequest
from ....services import endpoint_data_guard as guard
from ....services.endpoint_resolver import RoleUnconfigured, resolve_async

router = APIRouter(prefix="/api/v1/endpoint-overrides", tags=["endpoint-overrides"])

#: miServer's own reads: their protocols (``detector_sets/probe_protocol``, ``feature_protocol``).
MISERVER_ROLES = {"probe": "millm_probe_score", "features": "millm_sae_features"}


async def _endpoint(db: AsyncSession, role: str) -> tuple[str, str]:
    """``(base_url, protocol)`` the role calls now."""
    if role in MISERVER_ROLES:
        base = get_settings().millm_base_url
        if not base:
            raise ConflictError(
                f"miServer's address is not set, so the {role} read sends nothing to override.",
                code="OVERRIDE_NOT_NEEDED",
            )
        return base, MISERVER_ROLES[role]
    try:
        resolved = await resolve_async(
            db,
            role,
            data=guard.NO_ROW_DATA(
                "the override card reads where the role points now; it sends nothing"
            ),
        )
    except RoleUnconfigured as exc:
        raise ConflictError(
            f"The {role} role is not configured, so there is nothing to override: {exc.message}",
            code="OVERRIDE_NOT_NEEDED",
        ) from None
    return resolved.base_url, resolved.protocol


async def facts(db: AsyncSession, body: EndpointOverrideRequest) -> dict[str, Any]:
    """The card: where the role points now, each input's marking, and the run's digest. Refused
    ``OVERRIDE_NOT_NEEDED`` when the run would not be refused (a local endpoint, nothing marked),
    so the operator is never asked to approve nothing."""
    base_url, protocol = await _endpoint(db, body.role)
    answer = locality_of(base_url, protocol)
    host = host_of(base_url) or ""
    data = guard.RowsOf(
        body.entry,
        tuple(body.version_ids),
        tuple(body.source_ids),
        tuple((k, v) for k, v in body.declared),
        request=body.request,
    )

    def read() -> list[dict[str, Any]]:
        with guard._own_session() as session:
            return guard.markings(session, data)[0]

    marked = await run_in_threadpool(read)
    if answer.locality == "local" or not marked:
        why = (
            f"the {body.role} endpoint at {host} is local ({answer.basis})"
            if answer.locality == "local"
            else "none of its inputs is marked private_only or sensitive"
        )
        raise ConflictError(
            f"This run would not be refused: {why}. Nothing to override.",
            code="OVERRIDE_NOT_NEEDED",
            details={"role": body.role, "host": host, "locality": answer.locality},
        )
    return {
        "host": host,
        "base_url": base_url,
        "locality": answer.locality,
        "locality_basis": answer.basis,
        "markings": marked,
        "reads": guard.ENTRIES[body.entry],
        "request_digest": guard.request_digest(
            body.entry,
            body.role,
            host,
            data.version_ids,
            data.source_ids,
            data.declared,
            body.request,
        ),
    }


async def _card(values: dict[str, Any], db: AsyncSession) -> dict[str, Any]:
    """The approval card's facts, digested with the request (the approval binds to them)."""
    return {"card": await facts(db, values["body"])}


def _summary(payload: dict[str, Any]) -> str:
    body, card = payload["body"], payload["card"]
    first = card["markings"][0]
    subject = (
        f"version {first['version_id']}"
        if "version_id" in first
        else f"source {first['source_id']}" if "source_id" in first else "the recipe's data"
    )
    return (
        f"Let ONE run, {card['reads']}, send {subject} (marked {first['marking']}) to the "
        f"{body['role']} endpoint at {card['host']}, which is external; once. "
        f"Reason: {body['reason']}"
    )


@router.post(
    "",
    response_model=EndpointOverrideOut,
    status_code=201,
    responses={
        202: {"description": "Waiting for the operator's approval"},
        409: {"description": "OVERRIDE_NOT_NEEDED or OVERRIDE_STALE"},
    },
)
@requires_approval_when_agent("external_endpoint_override", enrich=_card, summary=_summary)
async def request_endpoint_override(
    body: EndpointOverrideRequest,
    db: AsyncSession = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> Any:
    now = await facts(db, body)
    if actor.approval_id is not None:
        approval = await db.get(Approval, actor.approval_id)
        if approval is None or not approval.decided_by:
            raise AppError(
                "The approval behind this override names no operator.",
                code="approval_mismatch",
                status_code=409,
            )
        seen = (approval.payload or {}).get("card") or {}
        if seen.get("request_digest") != now["request_digest"] or seen.get("host") != now["host"]:
            raise ConflictError(
                f"The {body.role} role points at {now['host']} now, not {seen.get('host')} as the "
                "approved card said. Nothing was granted; ask again for the endpoint it uses now.",
                code="OVERRIDE_STALE",
                details={"approved_host": seen.get("host"), "host_now": now["host"]},
            )
        approved_by, requested_by = str(approval.decided_by), str(actor.agent)
    else:
        who = await resolve_who(actor, db)
        approved_by = requested_by = who.who
    row = EndpointOverride(
        id=new_id("eo"),
        status="granted",
        entry=body.entry,
        role=body.role,
        host=now["host"],
        base_url=now["base_url"],
        locality_basis=now["locality_basis"],
        version_ids=list(dict.fromkeys(body.version_ids)),
        source_ids=list(dict.fromkeys(body.source_ids)),
        markings=now["markings"],
        request=dict(body.request),
        request_digest=now["request_digest"],
        reason=body.reason,
        requested_by=requested_by,
        approved_by=approved_by,
        approval_id=actor.approval_id,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    out = EndpointOverrideOut.model_validate(row)
    return JSONResponse(status_code=201, content=out.model_dump(mode="json"))

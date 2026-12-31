"""005 mutation round (2026-10-17), survivor A10, as ENH-014 D1b (2026-11-30) changed it.

Until D1b an agent's secret writes other than the HF import token (an endpoint role's API key and
the ``hf_token`` setting) waited for ``secret_write`` with the secret held only encrypted. Since D1b
REST refuses them (``403 agent_forbidden``) before anything is filed: the secret reaches no row,
no log and no answer. An approval filed before the rule still holds its secret only encrypted;
approving it ends ``failed`` (the route body refuses the replay) and clears the encrypted secret,
and the key is never applied."""

from __future__ import annotations

import json

import httpx
import pytest
from sqlalchemy import func, select

from src.api.v1.endpoints import endpoint_roles, settings
from src.core.database import async_session_factory, sync_session_factory
from src.models.approval import Approval
from src.services.approval_service import ApprovalService
from src.services.endpoint_data_guard import NO_ROW_DATA

AGENT = {"X-Dataworks-Agent": "agent:mcp"}
SECRET = "sk-agent-supplied-key-6f1e9a"

CASES = [
    (
        "/api/v1/endpoint-roles/judge",
        {
            "protocol": "openai_chat",
            "base_url": "http://judge.test/v1",
            "model_id": "j",
            "api_key": SECRET,
        },
        "api_key",
    ),
    ("/api/v1/settings/hf_token", {"value": SECRET}, "value"),
]


def _approvals() -> int:
    with sync_session_factory()() as db:
        return int(db.execute(select(func.count()).select_from(Approval)).scalar_one())


@pytest.mark.parametrize(("path", "payload", "field"), CASES, ids=["endpoint_role", "hf_token"])
async def test_an_agent_secret_write_is_refused_and_held_nowhere(
    client: httpx.AsyncClient,
    operator_name: str,
    caplog: pytest.LogCaptureFixture,
    path: str,
    payload: dict,
    field: str,
) -> None:
    response = await client.put(path, json=payload, headers=AGENT)
    assert response.status_code == 403, response.text
    assert response.json()["error"]["code"] == "agent_forbidden"
    assert _approvals() == 0
    assert SECRET not in caplog.text and SECRET not in response.text


async def _filed_before_d1b(executor_key: str, payload: dict, field: str) -> str:
    async with async_session_factory()() as db:
        row = await ApprovalService.create_pending(
            db,
            action="secret_write",
            executor_key=executor_key,
            payload=payload,
            secret_fields=(f"body.{field}",),
            requested_by="agent:mcp",
            summary="filed before ENH-014 D1b",
        )
        await db.commit()
        return row.id


_OLD = [
    (
        endpoint_roles.put_role.__dw_executor_key__,
        {
            "role": "judge",
            "body": {
                **CASES[0][1],
                "inherit_from_judge": False,
                "use_mode": "own",
                "price_per_call_usd": None,
                "clear_price": False,
            },
        },
        "api_key",
    ),
    (
        settings.put_setting.__dw_executor_key__,
        {"key": "hf_token", "body": {"value": SECRET, "reason": None}},
        "value",
    ),
]


@pytest.mark.parametrize(
    ("executor_key", "payload", "field"), _OLD, ids=["endpoint_role", "hf_token"]
)
async def test_an_old_approval_holds_the_secret_encrypted_and_ends_failed(
    client: httpx.AsyncClient,
    operator_name: str,
    caplog: pytest.LogCaptureFixture,
    executor_key: str,
    payload: dict,
    field: str,
) -> None:
    approval_id = await _filed_before_d1b(executor_key, payload, field)
    with sync_session_factory()() as db:
        row = db.execute(select(Approval).where(Approval.id == approval_id)).scalar_one()
        assert SECRET not in json.dumps(row.payload) and SECRET not in row.summary
        assert row.payload["body"][field].startswith("hmac-sha256:")
        assert row.secret_payload and SECRET not in row.secret_payload
    approved = await client.post(f"/api/v1/approvals/{approval_id}/approve")
    assert approved.status_code == 200 and approved.json()["status"] == "failed", approved.text
    with sync_session_factory()() as db:
        row = db.execute(select(Approval).where(Approval.id == approval_id)).scalar_one()
        assert row.secret_payload is None
    assert SECRET not in caplog.text and SECRET not in approved.text


async def test_an_old_endpoint_key_approval_never_applies_the_key(
    client: httpx.AsyncClient, operator_name: str
) -> None:
    executor_key, payload, field = _OLD[0]
    approval_id = await _filed_before_d1b(executor_key, payload, field)
    await client.post(f"/api/v1/approvals/{approval_id}/approve")
    from src.services.endpoint_resolver import resolve

    with sync_session_factory()() as db:
        try:
            resolved = resolve("judge", db, data=NO_ROW_DATA("a test reads the resolved key"))
        except Exception:  # noqa: BLE001 - an unconfigured role is also "not applied"
            resolved = None
        assert resolved is None or resolved.api_key != SECRET

"""An agent-supplied Hugging Face token (001 FTASKS 10.6, 10.7; FR-001.35, P-11; ENH-014 D1b).

Since ENH-014 D1b (2026-11-30) an agent's own token is REFUSED in code (``422
agent_token_not_accepted``): nothing is enqueued, nothing is put in the ephemeral store, and no
approval is filed. Until then it waited for ``secret_write``. An approval filed before the rule
can still be pending: rejecting or expiring it deletes its encrypted token (below), and approving
it ends ``failed`` (``test_pw2_secret_refusals.py``). An agent without a token, and an operator
with one, are not gated.
"""

from __future__ import annotations

import json
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import select, update

from src.api.v1.endpoints import sources
from src.core import ephemeral_secrets
from src.core.clock import utc_now
from src.core.database import async_session_factory, sync_session_factory
from src.models.approval import Approval
from src.services.approval_service import ApprovalService, expire_due
from tests.support.hf_mock import COLBERT
from tests.support.source_fixtures import HfEnv, hf_env

__all__ = ["hf_env"]
AGENT = {"X-Dataworks-Agent": "agent:mcp"}
TOKEN = "hf_agent_supplied_token_9"


def approval(approval_id: str) -> Approval:
    with sync_session_factory()() as db:
        row = db.execute(select(Approval).where(Approval.id == approval_id)).scalar_one()
        db.expunge(row)
        return row


def eph_keys() -> list[bytes]:
    return list(ephemeral_secrets.redis_client().scan_iter(match=ephemeral_secrets.PREFIX + "*"))


@pytest.fixture
def empty_ephemeral_store() -> None:
    for key in eph_keys():
        ephemeral_secrets.redis_client().delete(key)


async def _filed_before_d1b() -> str:
    """A pending ``secret_write`` import approval as the gate filed it before ENH-014 D1b."""
    async with async_session_factory()() as db:
        row = await ApprovalService.create_pending(
            db,
            action="secret_write",
            executor_key=sources.import_hf.__dw_executor_key__,
            payload={"body": {"repo_id": COLBERT, "access_token": TOKEN}},
            secret_fields=("body.access_token",),
            requested_by="agent:mcp",
            summary="secret_write",
        )
        await db.commit()
        return row.id


@pytest.mark.parametrize("path", ["/api/v1/sources/hf", "/api/v1/sources/hf/preview"])
async def test_an_agent_token_is_refused_and_held_nowhere(
    client: httpx.AsyncClient,
    hf_env: HfEnv,
    operator_name: str,
    empty_ephemeral_store: None,
    caplog: pytest.LogCaptureFixture,
    path: str,
) -> None:
    response = await client.post(
        path, json={"repo_id": COLBERT, "access_token": TOKEN}, headers=AGENT
    )
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "agent_token_not_accepted"
    assert hf_env.sent == [] and eph_keys() == []
    with sync_session_factory()() as db:
        assert db.execute(select(Approval)).first() is None
    assert TOKEN not in caplog.text and TOKEN not in response.text


async def test_an_old_pending_token_is_held_only_encrypted(
    client: httpx.AsyncClient, hf_env: HfEnv, operator_name: str
) -> None:
    row = approval(await _filed_before_d1b())
    assert TOKEN not in json.dumps(row.payload) and TOKEN not in row.summary
    assert row.payload["body"]["access_token"].startswith("hmac-sha256:")
    assert row.secret_payload and TOKEN not in row.secret_payload


async def test_reject_deletes_the_encrypted_token(
    client: httpx.AsyncClient, hf_env: HfEnv, operator_name: str
) -> None:
    approval_id = await _filed_before_d1b()
    rejected = await client.post(
        f"/api/v1/approvals/{approval_id}/reject", json={"reason": "not this repository"}
    )
    assert rejected.status_code == 200
    assert approval(approval_id).secret_payload is None and hf_env.sent == []


async def test_expiry_deletes_the_encrypted_token(
    client: httpx.AsyncClient, hf_env: HfEnv, operator_name: str
) -> None:
    approval_id = await _filed_before_d1b()
    row = approval(approval_id)
    assert timedelta(hours=23) < row.expires_at - utc_now() <= timedelta(hours=24)
    with sync_session_factory()() as db:
        db.execute(
            update(Approval)
            .where(Approval.id == approval_id)
            .values(expires_at=utc_now() - timedelta(seconds=1))
        )
        db.commit()
        assert expire_due(db) == 1
    expired = approval(approval_id)
    assert expired.status == "expired" and expired.secret_payload is None


async def test_an_agent_without_a_token_is_not_gated(
    client: httpx.AsyncClient, hf_env: HfEnv, operator_name: str
) -> None:
    response = await client.post("/api/v1/sources/hf", json={"repo_id": COLBERT}, headers=AGENT)
    assert response.status_code == 202 and "job_id" in response.json()
    assert hf_env.sent and hf_env.sent[0][0] == "midataworks.sources.import_source"


async def test_an_operator_with_a_token_is_not_gated(
    client: httpx.AsyncClient, hf_env: HfEnv, operator_name: str
) -> None:
    response = await client.post(
        "/api/v1/sources/hf", json={"repo_id": COLBERT, "access_token": TOKEN}
    )
    assert response.status_code == 202 and "job_id" in response.json()
    with sync_session_factory()() as db:
        assert db.execute(select(Approval)).first() is None


def test_both_token_routes_declare_secret_write_in_openapi() -> None:
    from src.main import fastapi_app

    paths = fastapi_app.openapi()["paths"]
    for path in ("/api/v1/sources/hf", "/api/v1/sources/hf/preview"):
        assert paths[path]["post"].get("x-approval-action") == "secret_write", path
    assert paths["/api/v1/sources/{source_id}/annotations"]["post"]["x-approval-action"] == (
        "source_annotate"
    )

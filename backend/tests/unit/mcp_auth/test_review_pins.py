"""Pins for mutations that survived the 2026-12-01 review (R-4): each test names its mutation.

M09: introspection ignores a revoked CLIENT whose tokens were not themselves revoked.
M10: refresh ignores a revoked client.  M11: refresh on another origin.
M14: the operator's approve after the connection request's 10 minutes.
M25: the internal secret on /internal/mcp-auth/* not checked.
"""

from __future__ import annotations

import httpx
import pytest
from sqlalchemy import text

from src.core.database import async_session_factory, get_sync_engine
from src.mcp_server.origins import Origin
from src.services.mcp_auth import service
from tests.unit.mcp_auth import helpers as h


def _sql(statement: str, **params: object) -> None:
    with get_sync_engine().begin() as conn:
        conn.execute(text(statement), params)


async def _refresh(client_id: str, refresh: str, origin: Origin = h.ORIGIN) -> dict:
    async with async_session_factory()() as db:
        return await service.token(
            db,
            {
                "grant_type": ["refresh_token"],
                "client_id": [client_id],
                "refresh_token": [refresh],
            },
            origin=origin,
        )


async def test_a_revoked_client_ends_its_live_tokens_at_introspect_and_refresh(
    client: httpx.AsyncClient, operator_name: str
) -> None:
    """M09, M10: the client row alone says revoked (tokens untouched): nothing is honoured."""
    registered, pair = await h.connected(client)
    _sql("UPDATE dw_mcp_clients SET revoked_at = now() WHERE id = :i", i=registered.id)
    assert await h.check(pair["access_token"]) is False
    with pytest.raises(service.OAuthError) as refused:
        await _refresh(registered.id, pair["refresh_token"])
    assert refused.value.body()["error"] == "invalid_grant"


async def test_a_refresh_token_works_only_on_its_own_origin(
    client: httpx.AsyncClient, operator_name: str
) -> None:
    """M11."""
    registered, pair = await h.connected(client)
    with pytest.raises(service.OAuthError) as refused:
        await _refresh(registered.id, pair["refresh_token"], Origin("https://other.example"))
    assert refused.value.body()["error"] == "invalid_grant"
    assert "access_token" in await _refresh(registered.id, pair["refresh_token"])


async def test_an_approve_after_the_request_expired_connects_nothing(
    client: httpx.AsyncClient, operator_name: str
) -> None:
    """M14: the authorization's own 10 minutes bind the executor too."""
    registered = await h.register()
    filed = await h.file(registered.id, h.verifier())
    _sql(
        "UPDATE dw_mcp_authorizations SET expires_at = now() - interval '1 minute' WHERE id = :i",
        i=filed.authorization.id,
    )
    response = await client.post(f"/api/v1/approvals/{filed.approval.id}/approve")
    assert response.json().get("status") != "executed", response.text
    assert h.rows("dw_mcp_authorizations")[0]["status"] == "pending"
    assert h.rows("dw_mcp_clients")[0]["approved_at"] is None
    redirect = await h.continue_(filed.handle)
    assert "error=access_denied" in redirect and "code=" not in redirect
    assert h.rows("dw_mcp_authorizations")[0]["code_hash"] is None


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("POST", "/internal/mcp-auth/introspect", {"token": "mdw_at_" + "A" * 43}),
        ("POST", "/internal/mcp-auth/legacy-uses", {"uses": []}),
        ("GET", "/internal/mcp-auth/legacy", None),
    ],
)
@pytest.mark.parametrize("header", [None, "wrong-secret"])
async def test_the_internal_token_check_routes_refuse_without_the_secret(
    client: httpx.AsyncClient, method: str, path: str, body: dict | None, header: str | None
) -> None:
    """M25."""
    headers = {"X-Internal-Token": header} if header else {}
    response = await client.request(method, path, json=body, headers=headers)
    assert response.status_code == 403, response.text

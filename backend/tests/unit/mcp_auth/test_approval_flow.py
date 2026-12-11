"""The client-connection approval in miDataworks' own queue (ENH-015 FR-6 to FR-9; 025 FTDD §2, §3.4).

What the conformance cases do not reach, because it is this app's: the executor's registration,
the Settings PIN (ENH014-PIN-BYPASS), "Approve all", the agent's view of the queue, and the payload
held to an exact field set.

Critical control (FPRD FR-8): removing ``_refuse_agent(actor)`` from the approve route turns
``test_an_agent_cannot_approve_a_client_connection`` red, and the request must stay pending.
"""

from __future__ import annotations

from datetime import timedelta

import httpx
import pytest

from src.core.agent_origin import APPROVAL_ACTIONS, EXECUTORS
from src.core.database import async_session_factory
from src.services.mcp_auth import credentials, service
from src.services.mcp_auth.approval import EXECUTOR_KEY
from tests.unit.mcp_auth import helpers as h

PAYLOAD_FIELDS = {
    "authorization_id",
    "client_id",
    "client_name",
    "redirect_uri",
    "redirect_is_loopback",
    "warnings",
    "source_address",
    "user_agent",
    "scope",
    "resource",
    "issuer",
}


async def test_filing_files_exactly_one_pending_approval_with_d10_fields(clean_db: None) -> None:
    client = await h.register()
    filed = await h.file(client.id, h.verifier())
    approvals = h.rows("dw_approvals")
    assert len(approvals) == 1
    row = approvals[0]
    assert row["action"] == "mcp_client_connect" == service.ACTION
    assert row["status"] == "pending"
    assert row["target"] == EXECUTOR_KEY
    assert row["requested_by"] == f"client:{client.id}"
    assert set(row["payload"]) == PAYLOAD_FIELDS  # no challenge, no state, nothing secret
    assert row["payload"]["client_name"] == "Claude Code"
    assert row["payload"]["redirect_is_loopback"] is True
    assert row["payload"]["warnings"] == []
    assert row["payload"]["source_address"] == "192.0.2.10"
    assert row["expires_at"] - row["created_at"] == timedelta(seconds=600)  # D10, not 24 h
    assert filed.authorization is not None and filed.authorization.approval_id == row["id"]
    assert "Claude Code on 192.0.2.10 wants to use miDataworks's tools." in row["summary"]


def test_the_action_is_registered() -> None:
    # The app registers the executor (create_app); import it here so this test does not depend on
    # another file having imported it first (review 2026-12-01, R-3: red when the file ran alone).
    import src.main  # noqa: F401

    assert "mcp_client_connect" in APPROVAL_ACTIONS
    assert EXECUTORS[EXECUTOR_KEY].action == "mcp_client_connect"


def test_the_executor_is_registered_by_the_app_itself() -> None:
    """Wiring: a process that imports only the app holds the executor (``main.create_app``).
    Control: the ``register()`` line in ``create_app`` removed → red (approve would answer
    ``APPROVAL_EXECUTOR_MISSING``)."""
    import subprocess
    import sys

    code = (
        "from src.main import fastapi_app\n"
        "from src.core.agent_origin import EXECUTORS\n"
        f"print({EXECUTOR_KEY!r} in EXECUTORS)\n"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True, timeout=120
    )
    assert out.stdout.strip().splitlines()[-1] == "True", out.stderr[-2000:]


async def test_an_agent_cannot_approve_a_client_connection(
    client: httpx.AsyncClient, operator_name: str
) -> None:
    """THE critical control (FR-8): a removed refusal must let no client through."""
    registered = await h.register()
    filed = await h.file(registered.id, h.verifier())
    response = await client.post(f"/api/v1/approvals/{filed.approval.id}/approve", headers=h.AGENT)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "AGENT_CANNOT_DECIDE"
    assert h.rows("dw_approvals")[0]["status"] == "pending"
    assert h.rows("dw_mcp_authorizations")[0]["status"] == "pending"
    assert await h.status(filed.handle) == "pending"
    with pytest.raises(service.OAuthError):
        await h.continue_(filed.handle)  # no code while it waits
    assert h.rows("dw_mcp_authorizations")[0]["code_hash"] is None


async def test_an_agent_cannot_reject_or_batch_approve_it(
    client: httpx.AsyncClient, operator_name: str
) -> None:
    registered = await h.register()
    filed = await h.file(registered.id, h.verifier())
    rejected = await client.post(
        f"/api/v1/approvals/{filed.approval.id}/reject", json={"reason": "x"}, headers=h.AGENT
    )
    assert rejected.status_code == 403
    for kind in ("settings", "code_rules"):
        batch = await client.post(
            "/api/v1/approvals/approve-batch",
            json={"kind": kind, "approval_ids": [filed.approval.id]},
            headers=h.AGENT,
        )
        assert batch.status_code == 403
    assert h.rows("dw_approvals")[0]["status"] == "pending"


async def test_approve_all_never_takes_a_client_connection(
    client: httpx.AsyncClient, operator_name: str
) -> None:
    """Neither batch kind is eligible: "Approve all" cannot connect a client."""
    registered = await h.register()
    filed = await h.file(registered.id, h.verifier())
    for kind in ("settings", "code_rules"):
        batch = await client.post(
            "/api/v1/approvals/approve-batch",
            json={"kind": kind, "approval_ids": [filed.approval.id]},
        )
        assert batch.status_code == 409, batch.text
        assert batch.json()["error"]["code"] == "APPROVAL_BATCH_REFUSED"
    assert h.rows("dw_approvals")[0]["status"] == "pending"


async def test_an_agent_neither_lists_nor_reads_client_connections(
    client: httpx.AsyncClient, operator_name: str
) -> None:
    """FR-8, BR-10: no MCP tool lists client connections. The agent's list leaves them out and
    its read is a 404; the operator's list shows them, with the contract's view.
    Controls: ``_hidden_from`` returning nothing → red (the list); the read's check removed → red.
    """
    registered = await h.register()
    filed = await h.file(registered.id, h.verifier())
    agent_list = await client.get("/api/v1/approvals", headers=h.AGENT)
    assert agent_list.status_code == 200
    assert filed.approval.id not in {a["id"] for a in agent_list.json()["approvals"]}
    paged = await client.get("/api/v1/approvals?page=1", headers=h.AGENT)
    assert paged.json()["total"] == 0
    assert (
        await client.get(f"/api/v1/approvals/{filed.approval.id}", headers=h.AGENT)
    ).status_code == 404
    mine = await client.get("/api/v1/approvals")
    listed = {a["id"]: a for a in mine.json()["approvals"]}
    view = listed[filed.approval.id]["client_connection"]
    assert view["client_id"] == registered.id and view["status"] == "pending"
    assert "code_challenge" not in view and "state" not in view


async def test_client_connect_approve_needs_no_pin_and_the_pin_actions_are_unchanged(
    client: httpx.AsyncClient, operator_name: str
) -> None:
    """ENH014-PIN-BYPASS (025 FTDD §2): the PIN is per action, not generic. A client connection is
    approved without a PIN session (not blocked), and a code-rule save still needs it (not
    weakened)."""
    from src.api.v1.endpoints.approvals import PIN_ACTIONS
    from src.core.settings_pin import SETTINGS_ACTIONS

    assert PIN_ACTIONS == SETTINGS_ACTIONS | {"code_rule_save"}
    assert "mcp_client_connect" not in PIN_ACTIONS
    assert (await client.put("/api/v1/settings/pin", json={"pin": "4711"})).status_code == 200
    registered = await h.register()
    filed = await h.file(registered.id, h.verifier())
    approved = await client.post(f"/api/v1/approvals/{filed.approval.id}/approve")
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "executed"


async def test_the_operator_approves_and_the_approval_names_the_client(
    client: httpx.AsyncClient, operator_name: str
) -> None:
    registered = await h.register()
    filed = await h.file(registered.id, h.verifier(), state="xyz")
    response = await client.post(f"/api/v1/approvals/{filed.approval.id}/approve")
    body = response.json()
    assert body["status"] == "executed" and body["decided_by"] == "Test Operator"
    assert body["result_id"] == registered.id
    assert body["client_connection"]["status"] == "approved"
    assert await h.status(filed.handle) == "approved"
    redirect = await h.continue_(filed.handle)
    assert redirect.startswith(h.REDIRECT + "?code=mdw_ac_")
    assert "state=xyz" in redirect and "iss=https%3A%2F%2Fmcp-dataworks.hitsai.net" in redirect
    client_row = h.rows("dw_mcp_clients")[0]
    assert client_row["approved_by"] == "Test Operator"
    assert client_row["resource"] == h.RESOURCE


async def test_a_revoked_client_is_refused_and_cannot_be_reconnected(
    client: httpx.AsyncClient, operator_name: str
) -> None:
    """ENH015-REVOKED-REFUSE (operator 2026-12-02; review R-6): revocation is final for a
    client_id, as in miForge. Was ``test_a_new_approve_reconnects_a_revoked_client``, which pinned
    the opposite. A request filed BEFORE the revoke cannot be approved into a reconnect, and a new
    ``/authorize`` redirects ``access_denied`` and files nothing.
    Controls: the ``/authorize`` revoked check removed → red; the executor's revoked refusal
    removed → red."""
    registered, pair = await h.connected(client)
    v = h.verifier()
    early = await h.file(registered.id, v)  # filed while the client was still active
    revoked = await client.post(f"/api/v1/mcp-clients/{registered.id}/revoke")
    assert revoked.status_code == 200 and revoked.json()["revoked_reason"] == "operator"
    assert await h.check(pair["access_token"]) is False
    approved = await client.post(f"/api/v1/approvals/{early.approval.id}/approve")
    assert approved.json().get("status") != "executed", approved.text
    (row,) = [c for c in h.rows("dw_mcp_clients") if c["id"] == registered.id]
    assert row["revoked_at"] is not None and row["revoked_reason"] == "operator"
    redirect = await h.continue_(early.handle)
    assert "error=access_denied" in redirect and "code=" not in redirect
    approvals_before = len(h.rows("dw_approvals"))
    async with async_session_factory()() as db:
        outcome = await service.authorize(
            db,
            {
                "client_id": [registered.id],
                "redirect_uri": [h.REDIRECT],
                "response_type": ["code"],
                "code_challenge": [credentials.s256(h.verifier())],
                "code_challenge_method": ["S256"],
                "state": ["st-2"],
            },
            origin=h.ORIGIN,
            source="192.0.2.10",
            user_agent="Mozilla/5.0 test",
        )
    assert outcome.approval is None and outcome.redirect is not None
    assert "error=access_denied" in outcome.redirect and "state=st-2" in outcome.redirect
    assert len(h.rows("dw_approvals")) == approvals_before


async def test_an_agent_can_neither_archive_nor_unarchive_a_client_connection(
    client: httpx.AsyncClient, operator_name: str
) -> None:
    """Review 2026-12-01 (R-2): the archive answer carried the client's name, address and browser
    to an agent (``dataworks_archive_approval``), and let it hide a denied request from the
    operator's default list. An agent gets the read's 404; the operator still archives.
    Control: the ``_refuse_hidden`` call removed from archive → red."""
    registered = await h.register()
    filed = await h.file(registered.id, h.verifier())
    denied = await client.post(
        f"/api/v1/approvals/{filed.approval.id}/reject", json={"reason": "no"}
    )
    assert denied.status_code == 200, denied.text
    for verb in ("archive", "unarchive"):
        refused = await client.post(
            f"/api/v1/approvals/{filed.approval.id}/{verb}", json={}, headers=h.AGENT
        )
        assert refused.status_code == 404, (verb, refused.text)
        assert "Claude Code" not in refused.text and "192.0.2.10" not in refused.text
    assert h.rows("dw_approvals")[0]["archived_at"] is None
    mine = await client.post(f"/api/v1/approvals/{filed.approval.id}/archive", json={})
    assert mine.status_code == 200, mine.text
    assert h.rows("dw_approvals")[0]["archived_at"] is not None

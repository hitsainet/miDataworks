"""ENH-011 DW-2 (2.5; AC-5): the operator's one-run override (Q2b, locked 2026-11-15).

(a) a refused run files ``external_endpoint_override`` and its pending answer has the suite's
approval shape; (b) after the OPERATOR approves through the real approval route, exactly that run
proceeds, once, with its reason recorded on the run; (c) a second identical run is refused again;
(d) an agent's decision is ``403 AGENT_CANNOT_DECIDE``; (e) the action is in the live
``APPROVAL_ACTIONS``, its route carries ``x-approval-action`` in the live OpenAPI, and the howto
and the MCP gated-tool map name it.

Controls: C9 (the gate dropped: an agent's filing grants at once), C10 (the override not spent: a
second run passes), C11 (the router's registration removed: (e) goes red). Recorded in
``0xcc/reviews/ENH-011_DW-2_controls_2026-11-26.md``.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select

from src.core.config import get_settings
from src.core.database import sync_session_factory
from src.models.approval import Approval
from src.models.endpoint_override import EndpointOverride
from src.models.label_run import LabelRun
from tests.integration.endpoint_locality.helpers import error_of, make_version
from tests.integration.labeling.helpers import jev_template_id, start_body
from tests.support.labeling_fixtures import Labeling, set_operator, set_role
from tests.support.result_language import validate

AGENT = {"X-Dataworks-Agent": "agent:claude"}
CODE = "SENSITIVE_DATA_EXTERNAL_ENDPOINT"
REASON = "operator-approved second opinion on these six rows"
SECRET = "only-inside-row"


def _overrides() -> list[EndpointOverride]:
    with sync_session_factory()() as db:
        rows = list(db.execute(select(EndpointOverride)).scalars())
        for r in rows:
            db.expunge(r)
        return rows


def _runs() -> int:
    with sync_session_factory()() as db:
        return int(db.execute(select(func.count()).select_from(LabelRun)).scalar_one())


async def _refused_start(
    client: httpx.AsyncClient, labeling: Labeling, headers: dict[str, str] | None = None
) -> tuple[dict[str, Any], dict[str, Any]]:
    set_operator()
    set_role("classifier")
    version_id = make_version(
        labeling.data_dir, [f"{SECRET} {i}" for i in range(6)], floor="private_only"
    )
    body = start_body(version_id, await jev_template_id(client))
    refused = await client.post("/api/v1/label-runs", json=body, headers=headers or {})
    assert refused.status_code == 409, refused.text
    return body, error_of(refused)


async def _file(
    client: httpx.AsyncClient, error: dict[str, Any], headers: dict[str, str]
) -> httpx.Response:
    nxt = error["details"]["next"]
    assert nxt["tool"] == "dataworks_request_endpoint_override"
    return await client.post(
        "/api/v1/endpoint-overrides", json={**nxt["args"], "reason": REASON}, headers=headers
    )


async def test_a_to_c_an_agents_override_lets_exactly_one_approved_run_through(
    client: httpx.AsyncClient, labeling: Labeling
) -> None:
    body, error = await _refused_start(client, labeling, AGENT)
    assert error["code"] == CODE and labeling.millm.requests == []
    # (a) the agent files; it waits for the operator, in the suite's approval shape
    filed = await _file(client, error, AGENT)
    assert filed.status_code == 202, filed.text
    pending = filed.json()
    assert pending["status"] == "pending" and pending["action"] == "external_endpoint_override"
    validate("approval", pending["approval"])
    assert pending["approval"]["status"] == "pending"
    assert _overrides() == []  # nothing granted yet
    with sync_session_factory()() as db:
        approval = db.get(Approval, pending["approval_id"])
        assert approval is not None
        card = approval.payload["card"]
        summary = approval.summary
    # the card names the version, its marking, the endpoint host and role, and the run
    assert card["markings"][0]["version_id"] == body["input_version_id"]
    assert card["markings"][0]["marking"] == "private_only"
    assert card["host"] == "millm.test" and card["locality"] == "external"
    assert card["request_digest"] == error["details"]["request_digest"]
    assert body["input_version_id"] in summary and "millm.test" in summary
    assert "classifier" in summary and "label run" in summary and REASON in summary
    assert SECRET not in json.dumps(approval.payload) and SECRET not in summary
    # still refused while it waits
    again = await client.post("/api/v1/label-runs", json=body, headers=AGENT)
    assert again.status_code == 409 and labeling.millm.requests == []

    # (b) the OPERATOR approves through the real approval route
    approved = await client.post(f"/api/v1/approvals/{pending['approval_id']}/approve")
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "executed", approved.json()
    [grant] = _overrides()
    assert grant.status == "granted" and grant.reason == REASON
    assert grant.approved_by == "Test Operator" and grant.requested_by == "agent:claude"
    assert grant.approval_id == pending["approval_id"]
    assert approved.json()["result_id"] == grant.id
    started = await client.post("/api/v1/label-runs", json=body, headers=AGENT)
    assert started.status_code == 201, started.text
    run_id = started.json()["id"]
    final = labeling.run_until_done(run_id)
    assert final.state == "completed", final.error
    calls = labeling.millm.calls("/v1/completions", "POST")
    assert len(calls) == 6 and all(SECRET in json.dumps(c.body) for c in calls)
    recorded = final.endpoint_snapshot["external_endpoint_override"]
    assert recorded["id"] == grant.id and recorded["reason"] == REASON
    assert recorded["approved_by"] == "Test Operator"
    [used] = _overrides()
    assert used.status == "used" and used.used_ref == f"label_run:{run_id}"

    # (c) a second identical run is refused again, before any call
    before = len(labeling.millm.requests)
    second = await client.post("/api/v1/label-runs", json=body, headers=AGENT)
    assert second.status_code == 409, second.text
    assert error_of(second)["code"] == CODE
    assert labeling.millm.requests[before:] == [] and _runs() == 1


async def test_d_an_agent_cannot_decide_it(client: httpx.AsyncClient, labeling: Labeling) -> None:
    _, error = await _refused_start(client, labeling, AGENT)
    pending = (await _file(client, error, AGENT)).json()
    for verb, payload in (("approve", None), ("reject", {"reason": "no"})):
        decided = await client.post(
            f"/api/v1/approvals/{pending['approval_id']}/{verb}", json=payload, headers=AGENT
        )
        assert decided.status_code == 403, decided.text
        assert error_of(decided)["code"] == "AGENT_CANNOT_DECIDE"
    with sync_session_factory()() as db:
        approval = db.get(Approval, pending["approval_id"])
        assert approval is not None and approval.status == "pending"
    assert _overrides() == []


async def test_the_operator_files_and_decides_in_one_call(
    client: httpx.AsyncClient, labeling: Labeling
) -> None:
    body, error = await _refused_start(client, labeling)
    filed = await _file(client, error, {})
    assert filed.status_code == 201, filed.text
    out = filed.json()
    assert out["status"] == "granted" and out["approval_id"] is None
    assert out["approved_by"] == out["requested_by"] == "Test Operator"
    assert out["request_digest"] == error["details"]["request_digest"]
    started = await client.post("/api/v1/label-runs", json=body)
    assert started.status_code == 201, started.text
    assert (await client.post("/api/v1/label-runs", json=body)).status_code == 409


async def test_nothing_to_override_is_refused_and_a_stale_card_grants_nothing(
    client: httpx.AsyncClient, labeling: Labeling, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, error = await _refused_start(client, labeling, AGENT)
    pending = (await _file(client, error, AGENT)).json()
    # the role moves before the operator decides: the approval fails, nothing is granted
    set_role("classifier", base_url="https://elsewhere.example.test/v1")
    approved = await client.post(f"/api/v1/approvals/{pending['approval_id']}/approve")
    assert approved.json()["status"] == "failed", approved.json()
    assert approved.json()["error"]["code"] == "OVERRIDE_STALE"
    assert _overrides() == []
    # an endpoint that is local now needs no override, and the operator is not asked
    set_role("classifier")
    monkeypatch.setattr(get_settings(), "local_endpoint_hosts", "millm.test")
    needless = await _file(client, error, AGENT)
    assert needless.status_code == 409 and error_of(needless)["code"] == "OVERRIDE_NOT_NEEDED"
    with sync_session_factory()() as db:
        assert db.execute(select(func.count()).select_from(Approval)).scalar_one() == 1


async def test_e_the_wiring_is_in_the_live_registries(client: httpx.AsyncClient) -> None:
    from src.core.agent_origin import APPROVAL_ACTIONS
    from src.mcp_server.context import GATED_TOOLS
    from src.mcp_server.tools.core import HOWTO, HOWTO_APPROVAL_ACTIONS

    assert "external_endpoint_override" in APPROVAL_ACTIONS
    actions = (await client.get("/api/v1/approvals/actions")).json()["actions"]
    assert "external_endpoint_override" in actions
    spec = (await client.get("/api/v1/openapi.json")).json()
    post = spec["paths"]["/api/v1/endpoint-overrides"]["post"]
    assert post["x-approval-action"] == "external_endpoint_override"
    assert post["x-approval-when"] == "always"
    assert "external_endpoint_override" in dict(HOWTO_APPROVAL_ACTIONS)
    assert "`external_endpoint_override`" in HOWTO["approvals"]
    assert GATED_TOOLS["dataworks_request_endpoint_override"] == "external_endpoint_override"

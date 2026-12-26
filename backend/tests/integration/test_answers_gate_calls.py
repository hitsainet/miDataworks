"""A real gated route answers the pending approval an agent gets, and its own answer to the
operator, each as its contract entry says (023 FR-023.8; FTASKS 5.3).

Checked explicitly with the validator's strict form, so this holds whatever mode the suite-wide
validator runs in; every other gated route is covered by its agent test in
``test_approval_coverage.GATED_ROUTES`` through the suite-wide validator.
"""

from __future__ import annotations

import httpx

from tests.support.answer_validator import answer_check

AGENT = {"X-Dataworks-Agent": "agent:dataworks-mcp"}
KEY = "PUT /api/v1/settings/{key}"


async def test_an_agent_call_answers_the_pending_202(
    client: httpx.AsyncClient, operator_name: str
) -> None:
    # A runtime setting (ENH-014 D1b: an agent's secret write is refused, not queued).
    response = await client.put(
        "/api/v1/settings/endpoint_http_timeout_seconds", json={"value": "90"}, headers=AGENT
    )
    assert response.status_code == 202, response.text
    assert answer_check().check(KEY, 202, response.json()) == []


async def test_the_operator_call_answers_its_own_entry(
    client: httpx.AsyncClient, operator_name: str
) -> None:
    response = await client.put("/api/v1/settings/hf_token", json={"value": "hf_operator_023"})
    assert response.status_code == 200, response.text
    assert answer_check().check(KEY, 200, response.json()) == []


async def test_a_pending_body_does_not_pass_as_an_own_answer(
    client: httpx.AsyncClient, operator_name: str
) -> None:
    pending = (
        await client.put(
            "/api/v1/settings/endpoint_http_timeout_seconds", json={"value": "90"}, headers=AGENT
        )
    ).json()
    assert "approval_id" in pending, pending
    assert answer_check().check(KEY, 200, pending), "the pending body validated as a 200"

"""ENH-014 FR-PW2.3 (Q-PW2-3 (a)): an operator's code-rule save asks for the Settings PIN.

Saving is the approval for an operator's save, so with a PIN set it needs a PIN session, as
Approve again does. Approving an agent's save on the Approvals card needs it too (operator decision
ENH014-PIN-BYPASS, 2026-11-30, amending ENH-006 D81): without it, anyone could send the save as an
"agent" and approve it themselves, and the save's PIN would protect nothing. The check is ``OPERATOR_PIN``, a route dependency that skips agent requests:
an agent's save of an unapproved hash still files ``code_rule_save``, and the approval executor
replays the route without route dependencies. ``OPERATOR_PIN`` is not ``SETTINGS_PIN``, so the
code-rule save never joins "Approve all settings changes" (``settings_change_targets``).
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from src.core.agent_origin import EXECUTORS
from src.core.settings_pin import SESSION_HEADER, settings_change_targets
from tests.support import code_rule_fixtures as fx
from tests.support.fake_runner import FakeRunner

from .conftest import CR, approve, count, save

pytestmark = pytest.mark.usefixtures("operator_name")

PIN = "4711"


async def _set_pin(client: httpx.AsyncClient) -> str:
    response = await client.put("/api/v1/settings/pin", json={"pin": PIN})
    assert response.status_code == 200, response.text
    return str(response.json()["token"])


async def test_with_a_pin_an_operator_save_needs_a_session(
    client: httpx.AsyncClient, fake: FakeRunner
) -> None:
    await _set_pin(client)
    body = fx.save_body("fixture-gamma")
    refused = await save(client, body)
    assert refused.status_code == 403, refused.text
    assert refused.json()["error"]["code"] == "PIN_REQUIRED"
    assert count("dw_code_rules") == 0 and count("dw_code_rule_approvals") == 0

    session = await client.post("/api/v1/settings/pin/session", json={"pin": PIN})
    token = session.json()["token"]
    saved = await client.post(CR, json=body, headers={SESSION_HEADER: token})
    assert saved.status_code == 201, saved.text
    assert saved.json()["approval_state"] == "approved"
    assert count("dw_code_rules") == 1


async def test_without_a_pin_the_operator_save_is_open(
    client: httpx.AsyncClient, fake: FakeRunner
) -> None:
    saved = await save(client, fx.save_body("fixture-gamma"))
    assert saved.status_code == 201, saved.text


async def test_an_agent_save_files_its_approval_and_approving_it_needs_the_pin(
    client: httpx.AsyncClient, fake: FakeRunner
) -> None:
    """ENH014-PIN-BYPASS: the agent's save still files ``code_rule_save`` (the route's own gate,
    no PIN asked of the agent). Approving it without a PIN session is refused ``PIN_REQUIRED`` and
    runs nothing; with a session it runs once."""
    await _set_pin(client)
    pending = await save(client, fx.save_body("fixture-gamma"), agent=True)
    assert pending.status_code == 202, pending.text
    assert pending.json()["action"] == "code_rule_save"
    approval_id = pending.json()["approval_id"]

    refused = await client.post(f"/api/v1/approvals/{approval_id}/approve")
    assert refused.status_code == 403, refused.text
    assert refused.json()["error"]["code"] == "PIN_REQUIRED"
    assert count("dw_code_rules") == 0 and count("dw_code_rule_approvals") == 0
    still = await client.get(f"/api/v1/approvals/{approval_id}")
    assert still.json()["status"] == "pending", still.text

    token = (await client.post("/api/v1/settings/pin/session", json={"pin": PIN})).json()["token"]
    decided = await client.post(
        f"/api/v1/approvals/{approval_id}/approve", headers={SESSION_HEADER: token}
    )
    assert decided.status_code == 200, decided.text
    assert decided.json()["status"] == "executed", decided.text
    assert count("dw_code_rules") == 1
    again = await client.post(
        f"/api/v1/approvals/{approval_id}/approve", headers={SESSION_HEADER: token}
    )
    assert again.status_code == 409, again.text
    assert count("dw_code_rules") == 1


async def test_without_a_pin_approving_an_agent_save_is_open(
    client: httpx.AsyncClient, fake: FakeRunner
) -> None:
    pending = await save(client, fx.save_body("fixture-gamma"), agent=True)
    assert pending.status_code == 202, pending.text
    decided: dict[str, Any] = await approve(client, pending.json()["approval_id"])
    assert decided["status"] == "executed", decided
    assert count("dw_code_rules") == 1


def test_the_code_rule_save_is_not_a_settings_change() -> None:
    from src.main import fastapi_app

    targets = settings_change_targets(fastapi_app.routes)
    save_key = next(k for k in EXECUTORS if k.endswith("code_rules.save_code_rule"))
    assert save_key not in targets

"""ENH-014 D1/D1b (FR-PW2.39, FR-PW2.40; Q-PW2-2 (a), Q-PW2-2b (a)): no agent hands miDataworks a
secret, or clears one, and nothing is queued.

- settings PUT and DELETE of a secret key, and an endpoint-role PUT carrying a real key, answer
  ``403 agent_forbidden``; a Hub preview or import carrying ``access_token`` from an agent answers
  ``422 agent_token_not_accepted``. No approval row, nothing stored, nothing sent to a worker.
- the operator's own writes still work (with the PIN when one is set).
- an agent's keyless or tokenless request is unchanged (``config_write``; anonymous Hub reads).
- an approval filed BEFORE this rule (a pending ``secret_write`` row) cannot write the secret: its
  replay is refused in the route body, and the approval ends ``failed`` (FTDD 024-D3).
- the gates' ``x-approval-action`` markers stay (024-D3, OQ-1), so the answers contract is unchanged.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from sqlalchemy import select, text

from src.api.v1.endpoints import endpoint_roles, settings, sources
from src.core.database import get_sync_engine, sync_session_factory
from src.models.approval import Approval
from tests.support.hf_mock import COLBERT
from tests.support.source_fixtures import HfEnv, hf_env

__all__ = ["hf_env"]
AGENT = {"X-Dataworks-Agent": "agent:dataworks-mcp"}
TOKEN = "hf_pw2_dummy_token_not_real"
KEY = "sk-pw2-dummy-key-not-real"


def approvals() -> list[Approval]:
    with sync_session_factory()() as db:
        rows = list(db.execute(select(Approval)).scalars())
        for r in rows:
            db.expunge(r)
        return rows


def stored_setting(key: str) -> str | None:
    with get_sync_engine().connect() as conn:
        return conn.execute(
            text("SELECT value FROM dw_app_settings WHERE key = :k"), {"k": key}
        ).scalar_one_or_none()


def judge_role_key() -> str | None:
    """The judge role's own key (its ciphertext on ``dw_endpoint_roles``); ``judge_key_rows`` counts
    only the keys kept for other servers."""
    with get_sync_engine().connect() as conn:
        return conn.execute(
            text("SELECT api_key_ciphertext FROM dw_endpoint_roles WHERE role = 'judge'")
        ).scalar_one_or_none()


def judge_key_rows() -> int:
    with get_sync_engine().connect() as conn:
        return int(
            conn.execute(
                text("SELECT count(*) FROM dw_endpoint_role_keys WHERE role = 'judge'")
            ).scalar_one()
        )


# --- settings -----------------------------------------------------------------------------------


async def test_an_agent_cannot_write_the_hf_token(
    client: httpx.AsyncClient, operator_name: str
) -> None:
    response = await client.put("/api/v1/settings/hf_token", json={"value": TOKEN}, headers=AGENT)
    assert response.status_code == 403, response.text
    assert response.json()["error"]["code"] == "agent_forbidden"
    assert approvals() == [] and stored_setting("hf_token") is None
    assert TOKEN not in response.text


async def test_an_agent_cannot_clear_the_hf_token(
    client: httpx.AsyncClient, operator_name: str
) -> None:
    put = await client.put("/api/v1/settings/hf_token", json={"value": TOKEN})
    assert put.status_code == 200, put.text
    before = stored_setting("hf_token")
    assert before is not None
    response = await client.delete("/api/v1/settings/hf_token", headers=AGENT)
    assert response.status_code == 403, response.text
    assert response.json()["error"]["code"] == "agent_forbidden"
    assert approvals() == [] and stored_setting("hf_token") == before


async def test_the_operator_clears_the_hf_token(
    client: httpx.AsyncClient, operator_name: str
) -> None:
    await client.put("/api/v1/settings/hf_token", json={"value": TOKEN})
    response = await client.delete("/api/v1/settings/hf_token")
    assert response.status_code == 204, response.text
    assert stored_setting("hf_token") is None


async def test_an_agent_runtime_setting_still_waits_for_config_write(
    client: httpx.AsyncClient, operator_name: str
) -> None:
    response = await client.put(
        "/api/v1/settings/endpoint_http_timeout_seconds", json={"value": "90"}, headers=AGENT
    )
    assert response.status_code == 202, response.text
    assert response.json()["action"] == "config_write"


# --- endpoint roles -----------------------------------------------------------------------------

_ROLE = {"protocol": "openai_chat", "base_url": "http://judge.test:8000", "model_id": "m"}


async def test_an_agent_cannot_set_an_endpoint_key(
    client: httpx.AsyncClient, operator_name: str
) -> None:
    keys = judge_key_rows()
    response = await client.put(
        "/api/v1/endpoint-roles/judge", json={**_ROLE, "api_key": KEY}, headers=AGENT
    )
    assert response.status_code == 403, response.text
    assert response.json()["error"]["code"] == "agent_forbidden"
    assert approvals() == [] and judge_key_rows() == keys
    assert KEY not in response.text


async def test_an_agent_cannot_clear_an_endpoint_key(
    client: httpx.AsyncClient, operator_name: str
) -> None:
    """Review of train PW2: ``api_key: ""`` clears the role's key for its server. Before the fix an
    agent's clear was a keyless ``config_write`` whose approval card read "Change the judge
    endpoint (server ..., model ...)", never naming the key it would delete. D1b refuses an agent's
    clear of the Hugging Face token (Q-PW2-2 (a)); an endpoint key is the same secret."""
    put = await client.put("/api/v1/endpoint-roles/judge", json={**_ROLE, "api_key": "sk-op"})
    assert put.status_code == 200, put.text
    before = judge_role_key()
    assert before is not None
    response = await client.put(
        "/api/v1/endpoint-roles/judge", json={**_ROLE, "api_key": ""}, headers=AGENT
    )
    assert response.status_code == 403, response.text
    assert response.json()["error"]["code"] == "agent_forbidden"
    assert approvals() == [] and judge_role_key() == before


async def test_an_agent_masked_key_still_files_config_write(
    client: httpx.AsyncClient, operator_name: str
) -> None:
    """A masked key leaves the stored key unchanged (the route's rule), so it is not a secret
    write: an agent may send back the masked value it read."""
    response = await client.put(
        "/api/v1/endpoint-roles/judge", json={**_ROLE, "api_key": "sk-...abcd"}, headers=AGENT
    )
    assert response.status_code == 202, response.text
    assert response.json()["action"] == "config_write"


async def test_an_agent_keyless_role_change_still_files_config_write(
    client: httpx.AsyncClient, operator_name: str
) -> None:
    response = await client.put("/api/v1/endpoint-roles/judge", json=_ROLE, headers=AGENT)
    assert response.status_code == 202, response.text
    assert response.json()["action"] == "config_write"


# --- the Hub ------------------------------------------------------------------------------------


@pytest.mark.parametrize("path", ["/api/v1/sources/hf/preview", "/api/v1/sources/hf"])
async def test_an_agent_own_hub_token_is_refused_and_nothing_is_queued(
    client: httpx.AsyncClient, hf_env: HfEnv, operator_name: str, path: str
) -> None:
    response = await client.post(
        path, json={"repo_id": COLBERT, "access_token": TOKEN}, headers=AGENT
    )
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "agent_token_not_accepted"
    assert hf_env.sent == [] and approvals() == []
    assert TOKEN not in response.text


# --- approvals filed before the rule ------------------------------------------------------------


def _executor_key(fn: Any) -> str:
    return str(fn.__dw_executor_key__)


_OLD_REQUESTS = [
    pytest.param(
        _executor_key(settings.put_setting),
        {"key": "hf_token", "body": {"value": TOKEN, "reason": None}},
        ("body.value",),
        id="settings-put",
    ),
    # Review of train PW2 (control K5 survived): an agent's CLEAR of the token, filed through the
    # retired ``dataworks_delete_setting`` before D1b, must not clear it on approval either.
    pytest.param(
        _executor_key(settings.delete_setting),
        {"key": "hf_token", "reason": None},
        (),
        id="settings-delete",
    ),
    pytest.param(
        _executor_key(endpoint_roles.put_role),
        {
            "role": "judge",
            "body": {
                **_ROLE,
                "api_key": KEY,
                "inherit_from_judge": False,
                "use_mode": "own",
                "price_per_call_usd": None,
                "clear_price": False,
            },
        },
        ("body.api_key",),
        id="endpoint-role-put",
    ),
    pytest.param(
        _executor_key(sources.preview_hf),
        {"body": {"repo_id": COLBERT, "access_token": TOKEN}},
        ("body.access_token",),
        id="hub-preview",
    ),
    pytest.param(
        _executor_key(sources.import_hf),
        {"body": {"repo_id": COLBERT, "access_token": TOKEN}},
        ("body.access_token",),
        id="hub-import",
    ),
]


@pytest.mark.parametrize(("executor_key", "payload", "secret_fields"), _OLD_REQUESTS)
async def test_a_pending_secret_write_filed_before_the_rule_ends_failed(
    client: httpx.AsyncClient,
    hf_env: HfEnv,
    operator_name: str,
    executor_key: str,
    payload: dict[str, Any],
    secret_fields: tuple[str, ...],
) -> None:
    from src.core.database import async_session_factory
    from src.services.approval_service import ApprovalService

    # The operator's own token and judge key are stored first: the old request must change neither.
    stored = await client.put("/api/v1/settings/hf_token", json={"value": "hf_operator_before"})
    assert stored.status_code == 200, stored.text
    role = await client.put("/api/v1/endpoint-roles/judge", json={**_ROLE, "api_key": "sk-op"})
    assert role.status_code == 200, role.text
    token_before, role_key_before = stored_setting("hf_token"), judge_role_key()
    assert token_before is not None and role_key_before is not None
    keys = judge_key_rows()
    async with async_session_factory()() as db:
        row = await ApprovalService.create_pending(
            db,
            action="secret_write",
            executor_key=executor_key,
            payload=payload,
            secret_fields=secret_fields,
            requested_by="agent:dataworks-mcp",
            summary="filed before ENH-014 D1b",
        )
        await db.commit()
        approval_id = row.id
    decided = await client.post(f"/api/v1/approvals/{approval_id}/approve")
    assert decided.status_code == 200, decided.text
    assert decided.json()["status"] == "failed", decided.text
    # Refused by D1b's rule, not failed for some other reason.
    code = decided.json()["error"]["code"]
    assert code in {"agent_forbidden", "agent_token_not_accepted"}, decided.text
    assert stored_setting("hf_token") == token_before
    assert judge_role_key() == role_key_before and judge_key_rows() == keys
    assert hf_env.sent == []
    assert TOKEN not in decided.text and KEY not in decided.text
    (row,) = [a for a in approvals() if a.id == approval_id]
    assert row.secret_payload is None, "the encrypted secret outlived its refused approval"


def test_the_markers_stay_for_the_answers_contract() -> None:
    """FTDD 024-D3: the contract keeps its approval entries until OQ-1 is answered."""
    from src.main import fastapi_app

    paths = fastapi_app.openapi()["paths"]
    assert paths["/api/v1/settings/{key}"]["put"]["x-approval-action"] == "secret_write"
    assert paths["/api/v1/sources/hf/preview"]["post"]["x-approval-action"] == "secret_write"
    assert paths["/api/v1/sources/hf"]["post"]["x-approval-action"] == "secret_write"

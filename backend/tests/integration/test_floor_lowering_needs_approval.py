"""An agent removing a recipe's visibility floor waits for the operator (train D4, D4-Q1).

Operator decision 2026-11-29: lowering a ``visibility_floor`` is a privacy downgrade, so an agent
cannot do it alone, like ``sensitivity_declare``. ``recipe_service.revise`` is the authority: an
agent's revision that removes the floor is refused ``visibility_floor_lowering_needs_approval``
unless it runs under the operator's approval of exactly that change. The agent asks through
``POST /recipes/{id}/revisions/lower-floor`` (``dataworks_revise_recipe`` with
``lower_visibility_floor=true``), which files a ``sensitivity_declare`` approval; the operator's
approval saves the revision. Real routes, real database, the approval decided over REST.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from tests.support.stub_operators import StubRegistry, body, install_stubs

AGENT = {"X-Dataworks-Agent": "agent:dataworks-mcp"}
FLOORED = {**body(("stub_keep", {})), "visibility_floor": "private_only"}
PLAIN = body(("stub_keep", {}))


@pytest.fixture
def stubs(monkeypatch: pytest.MonkeyPatch) -> StubRegistry:
    return install_stubs(monkeypatch)


async def _floored(client: httpx.AsyncClient, name: str = "floored") -> str:
    made = await client.post("/api/v1/recipes", json={"name": name, "body": FLOORED})
    assert made.status_code == 201, made.text
    return str(made.json()["id"])


async def _numbers(client: httpx.AsyncClient, rid: str) -> list[tuple[int, Any]]:
    got = (await client.get(f"/api/v1/recipes/{rid}")).json()
    return [(r["revision_number"], r["body"].get("visibility_floor")) for r in got["revisions"]]


async def test_an_agents_revise_that_drops_the_floor_is_refused_and_saves_nothing(
    client: httpx.AsyncClient, stubs: StubRegistry, operator_name: str
) -> None:
    rid = await _floored(client)
    refused = await client.post(
        f"/api/v1/recipes/{rid}/revisions", json={"body": PLAIN}, headers=AGENT
    )
    assert refused.status_code == 409, refused.text
    error = refused.json()["error"]
    assert error["code"] == "visibility_floor_lowering_needs_approval"
    assert error["details"]["visibility_floor"] == "private_only"
    assert error["details"]["next"]["tool"] == "dataworks_revise_recipe"
    assert error["details"]["next"]["args"] == {"recipe_id": rid, "lower_visibility_floor": True}
    assert await _numbers(client, rid) == [(1, "private_only")]
    # Keeping the floor is an ordinary revise, for an agent too.
    kept = await client.post(
        f"/api/v1/recipes/{rid}/revisions", json={"body": FLOORED}, headers=AGENT
    )
    assert kept.status_code == 201, kept.text


async def test_the_operators_own_revise_may_drop_the_floor(
    client: httpx.AsyncClient, stubs: StubRegistry, operator_name: str
) -> None:
    rid = await _floored(client)
    dropped = await client.post(f"/api/v1/recipes/{rid}/revisions", json={"body": PLAIN})
    assert dropped.status_code == 201, dropped.text
    assert dropped.json()["dropped_declarations"] == ["visibility_floor"]


async def test_the_lower_floor_request_waits_and_the_operators_approval_saves_it(
    client: httpx.AsyncClient, stubs: StubRegistry, operator_name: str
) -> None:
    rid = await _floored(client)
    head = (await client.get(f"/api/v1/recipes/{rid}")).json()["head_revision_id"]
    pending = await client.post(
        f"/api/v1/recipes/{rid}/revisions/lower-floor", json={"body": PLAIN}, headers=AGENT
    )
    assert pending.status_code == 202, pending.text
    queued = pending.json()
    assert queued["action"] == "sensitivity_declare"
    assert queued["approval"]["then"] == "server_runs"
    assert await _numbers(client, rid) == [(1, "private_only")], "nothing saved yet"
    stored = (await client.get(f"/api/v1/approvals/{queued['approval_id']}")).json()
    assert stored["payload"]["expected_head_revision_id"] == head
    assert stored["payload"]["visibility_floor"] == "private_only"
    assert len(stored["payload"]["floor_digest"]) == 64
    assert "Remove the visibility floor (private_only) of recipe 'floored'" in stored["summary"]

    approved = await client.post(f"/api/v1/approvals/{queued['approval_id']}/approve")
    assert approved.json()["status"] == "executed", approved.text
    assert await _numbers(client, rid) == [(1, "private_only"), (2, None)]
    revision = (await client.get(f"/api/v1/recipes/{rid}")).json()["revisions"][1]
    assert revision["created_by"] == "agent:dataworks-mcp"
    assert revision["dropped_declarations"] == ["visibility_floor"]


async def test_a_head_revised_after_the_request_is_not_lowered_on_the_approval(
    client: httpx.AsyncClient, stubs: StubRegistry, operator_name: str
) -> None:
    rid = await _floored(client)
    queued = (
        await client.post(
            f"/api/v1/recipes/{rid}/revisions/lower-floor", json={"body": PLAIN}, headers=AGENT
        )
    ).json()
    moved = await client.post(f"/api/v1/recipes/{rid}/revisions", json={"body": FLOORED})
    assert moved.status_code == 201
    approved = await client.post(f"/api/v1/approvals/{queued['approval_id']}/approve")
    assert approved.json()["status"] == "failed", approved.text
    assert approved.json()["error"]["code"] == "recipe_head_moved"
    assert await _numbers(client, rid) == [(1, "private_only"), (2, "private_only")]


async def test_a_request_that_lowers_nothing_is_refused_before_it_is_queued(
    client: httpx.AsyncClient, stubs: StubRegistry, operator_name: str
) -> None:
    rid = await _floored(client)
    refused = await client.post(
        f"/api/v1/recipes/{rid}/revisions/lower-floor", json={"body": FLOORED}, headers=AGENT
    )
    assert refused.status_code == 409, refused.text
    assert refused.json()["error"]["code"] == "no_floor_lowering"
    approvals = (await client.get("/api/v1/approvals?status=pending")).json()
    assert approvals["approvals"] == []


async def test_another_approval_does_not_lower_the_floor(
    client: httpx.AsyncClient, stubs: StubRegistry, operator_name: str
) -> None:
    """Only the executing approval whose floor_digest is THIS change counts (``floor_approved``):
    an approval for another body, or for a build, never lowers a floor."""
    from src.core.agent_origin import Who
    from src.core.database import async_session_factory
    from src.core.errors import AppError
    from src.services import recipe_service

    rid = await _floored(client)
    other = (
        await client.post(
            f"/api/v1/recipes/{rid}/revisions/lower-floor",
            json={"body": body(("stub_keep", {}), ("stub_keep", {}))},
            headers=AGENT,
        )
    ).json()
    from sqlalchemy import update

    from src.models.approval import Approval

    async with async_session_factory()() as db:
        await db.execute(
            update(Approval).where(Approval.id == other["approval_id"]).values(status="executing")
        )
        await db.commit()
        with pytest.raises(AppError) as refused:
            await recipe_service.revise(
                db,
                Who("agent:dataworks-mcp", "agent"),
                rid,
                body=PLAIN,
                approval_id=other["approval_id"],
            )
    assert refused.value.code == "visibility_floor_lowering_needs_approval"
    assert await _numbers(client, rid) == [(1, "private_only")]


async def test_the_right_approval_counts_only_while_it_executes(
    client: httpx.AsyncClient, stubs: StubRegistry, operator_name: str
) -> None:
    """The approval for THIS change, still pending (or already executed), lowers nothing: only
    the operator's approval being carried out does."""
    from src.core.agent_origin import Who
    from src.core.database import async_session_factory
    from src.core.errors import AppError
    from src.services import recipe_service

    rid = await _floored(client)
    queued = (
        await client.post(
            f"/api/v1/recipes/{rid}/revisions/lower-floor", json={"body": PLAIN}, headers=AGENT
        )
    ).json()
    async with async_session_factory()() as db:
        with pytest.raises(AppError) as refused:
            await recipe_service.revise(
                db,
                Who("agent:dataworks-mcp", "agent"),
                rid,
                body=PLAIN,
                approval_id=queued["approval_id"],
            )
    assert refused.value.code == "visibility_floor_lowering_needs_approval"
    assert await _numbers(client, rid) == [(1, "private_only")]


# -- review of trains CL, D-4 and D-5 (2026-11-29): the survivors G1, G3, G4 and finding R-1 --------


async def test_the_operators_own_lower_floor_call_saves_at_once(
    client: httpx.AsyncClient, stubs: StubRegistry, operator_name: str
) -> None:
    """The route's head check applies only while an approval executes: the operator's own call
    (no approval, no approved head) saves the revision at once, as the docstring says (G3)."""
    rid = await _floored(client)
    saved = await client.post(f"/api/v1/recipes/{rid}/revisions/lower-floor", json={"body": PLAIN})
    assert saved.status_code == 201, saved.text
    assert saved.json()["revision_number"] == 2
    assert await _numbers(client, rid) == [(1, "private_only"), (2, None)]
    assert (await client.get("/api/v1/approvals?status=pending")).json()["approvals"] == []


async def _executing(approval_id: str, **values: Any) -> None:
    from sqlalchemy import update

    from src.core.database import async_session_factory
    from src.models.approval import Approval

    async with async_session_factory()() as db:
        await db.execute(
            update(Approval).where(Approval.id == approval_id).values(status="executing", **values)
        )
        await db.commit()


async def _agent_revise(rid: str, approval_id: str) -> str:
    from src.core.agent_origin import Who
    from src.core.database import async_session_factory
    from src.core.errors import AppError
    from src.services import recipe_service

    async with async_session_factory()() as db:
        with pytest.raises(AppError) as refused:
            await recipe_service.revise(
                db, Who("agent:dataworks-mcp", "agent"), rid, body=PLAIN, approval_id=approval_id
            )
    return str(refused.value.code)


async def test_an_approval_bound_to_an_older_head_lowers_nothing_at_the_service(
    client: httpx.AsyncClient, stubs: StubRegistry, operator_name: str
) -> None:
    """``floor_digest`` binds the head it lowers, so ``revise`` (THE authority) refuses an executing
    approval filed against an older head even when the body is the same; the route's own
    ``recipe_head_moved`` check is not the only thing that holds it (G4)."""
    rid = await _floored(client)
    queued = (
        await client.post(
            f"/api/v1/recipes/{rid}/revisions/lower-floor", json={"body": PLAIN}, headers=AGENT
        )
    ).json()
    moved = await client.post(f"/api/v1/recipes/{rid}/revisions", json={"body": FLOORED})
    assert moved.status_code == 201, moved.text
    await _executing(queued["approval_id"])
    assert (
        await _agent_revise(rid, queued["approval_id"])
        == "visibility_floor_lowering_needs_approval"
    )
    assert await _numbers(client, rid) == [(1, "private_only"), (2, "private_only")]


async def test_an_executing_approval_of_another_action_lowers_nothing(
    client: httpx.AsyncClient, stubs: StubRegistry, operator_name: str
) -> None:
    """Only a ``sensitivity_declare`` approval lowers a floor: the same payload (its
    ``floor_digest`` this exact change) under another action counts for nothing (G1)."""
    rid = await _floored(client)
    queued = (
        await client.post(
            f"/api/v1/recipes/{rid}/revisions/lower-floor", json={"body": PLAIN}, headers=AGENT
        )
    ).json()
    await _executing(queued["approval_id"], action="hub_push")
    assert (
        await _agent_revise(rid, queued["approval_id"])
        == "visibility_floor_lowering_needs_approval"
    )
    assert await _numbers(client, rid) == [(1, "private_only")]


async def _plain_file_named(client: httpx.AsyncClient, name: str) -> bytes:
    """An exported recipe file whose body has no floor, renamed to ``name`` (the hash covers the
    body only, so the file imports as a new revision of the recipe called ``name``)."""
    import json

    made = (
        await client.post("/api/v1/recipes", json={"name": f"{name}-plain", "body": PLAIN})
    ).json()
    exported = (
        await client.get(
            f"/api/v1/recipes/{made['id']}/revisions/{made['head_revision_id']}/export"
        )
    ).content
    document = json.loads(exported)
    document["name"] = name
    return json.dumps(document).encode()


async def test_an_agents_import_cannot_drop_a_recipes_floor(
    client: httpx.AsyncClient, stubs: StubRegistry, operator_name: str
) -> None:
    """Review finding R-1: ``POST /recipes/import`` adds a revision to the recipe of the file's name
    without ``revise``, so an agent's file without the floor became the head of a floored recipe.
    It is refused as a revise is, and nothing is saved; the operator's import is theirs."""
    rid = await _floored(client)
    document = await _plain_file_named(client, "floored")
    refused = await client.post(
        "/api/v1/recipes/import", files={"file": ("r.json", document)}, headers=AGENT
    )
    assert refused.status_code == 409, refused.text
    assert refused.json()["error"]["code"] == "visibility_floor_lowering_needs_approval"
    assert await _numbers(client, rid) == [(1, "private_only")]
    imported = await client.post("/api/v1/recipes/import", files={"file": ("r.json", document)})
    assert imported.status_code == 200, imported.text
    assert imported.json()["outcome"] == "created"
    assert await _numbers(client, rid) == [(1, "private_only"), (2, None)]

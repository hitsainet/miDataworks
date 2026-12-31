"""A guided-draft save keeps the recipe's declarations (train D4, 2026-11-29; ENH-011 DW-1 3.1).

Live check DW-1 3.1 failed on 2026-11-29 at 9:24 AM ET: recipe ``6bf65fb3`` revision 1 declared
``visibility_floor: private_only``; the operator edited its guided draft in a browser tab older
than the DW-1 fix, whose first edit wrote the draft's body without the floor (the ingress logged the
PUT's answer at 539 bytes: the body with a blank step added and no floor). ``POST
/recipe-drafts/{id}/save`` then saved revision 2 without the floor, and every read said
``dropped_declarations: []``. Nothing on the server stopped it, whatever the client.

These tests drive the real routes and the real database (no mocked save): the draft body is what
such a client sends, and the saved revision is read back through ``GET /recipes/{id}``, as
``dataworks_get_recipe`` reads it.
"""

from __future__ import annotations

import logging
from typing import Any

import httpx
import pytest

from src.schemas.recipes import RECIPE_LEVEL_KEYS, RecipeBody
from tests.support.stub_operators import StubRegistry, body, install_stubs

D = "/api/v1/recipe-drafts"
FLOORED = {
    **body(("stub_keep", {})),
    "visibility_floor": "private_only",
    "sensitivity": "sensitive",
}


@pytest.fixture
def stubs(monkeypatch: pytest.MonkeyPatch) -> StubRegistry:
    return install_stubs(monkeypatch)


async def _recipe(client: httpx.AsyncClient, name: str, recipe_body: dict[str, Any]) -> str:
    made = await client.post("/api/v1/recipes", json={"name": name, "body": recipe_body})
    assert made.status_code == 201, made.text
    return str(made.json()["id"])


async def _draft(client: httpx.AsyncClient, recipe_id: str, draft_body: dict[str, Any]) -> str:
    # As the suite agent prepared the live draft: agent-written, on the Curate step.
    made = await client.post(
        D,
        json={
            "recipe_id": recipe_id,
            "name": "guided",
            "body": FLOORED,
            "step_labels": ["Drop empty rows"],
            "flow_state": {"step": "curate", "choices": {}},
        },
        headers={"X-Dataworks-Agent": "agent:dataworks-mcp"},
    )
    assert made.status_code == 201, made.text
    draft = made.json()
    # Then the operator's client writes the body it holds (the PUT every edit sends).
    put = await client.put(
        f"{D}/{draft['id']}",
        json={
            "recipe_id": recipe_id,
            "dataset_id": None,
            "name": draft["name"],
            "body": draft_body,
            "step_labels": ["Keep empty rows"],
            "inputs": [],
            "flow_state": draft["flow_state"],
        },
    )
    assert put.status_code == 200, put.text
    return str(draft["id"])


async def _revisions(client: httpx.AsyncClient, recipe_id: str) -> list[dict[str, Any]]:
    got = await client.get(f"/api/v1/recipes/{recipe_id}")
    assert got.status_code == 200, got.text
    return list(got.json()["revisions"])


async def test_a_draft_that_lost_the_floor_is_saved_with_it_and_says_so(
    client: httpx.AsyncClient,
    stubs: StubRegistry,
    operator_name: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    rid = await _recipe(client, "floored-guided", FLOORED)
    # What the stale tab sent: the steps, no declarations.
    did = await _draft(client, rid, body(("stub_keep", {})))

    with caplog.at_level(logging.WARNING, logger="src.services.draft_service"):
        saved = await client.post(f"{D}/{did}/save", json={})
    assert saved.status_code == 201, saved.text
    answer = saved.json()
    carried_logs = [
        r.getMessage() for r in caplog.records if r.name == "src.services.draft_service"
    ]
    assert carried_logs == [
        f"draft {did} lacked ['visibility_floor', 'sensitivity'] declared by recipe {rid}'s head "
        "revision; the save kept them"
    ]
    assert answer["revision_number"] == 2
    assert answer["body"]["visibility_floor"] == "private_only"
    assert answer["body"]["sensitivity"] == "sensitive"
    assert answer["carried_declarations"] == ["visibility_floor", "sensitivity"]
    assert answer["dropped_declarations"] == []
    assert answer["step_labels"] == ["Keep empty rows"]  # the operator's edit is kept

    # Read back as dataworks_get_recipe reads it: one new revision, floored, nothing dropped.
    revisions = await _revisions(client, rid)
    assert [r["revision_number"] for r in revisions] == [1, 2]
    assert revisions[1]["id"] == answer["id"]
    assert revisions[1]["body"] == FLOORED
    assert revisions[1]["dropped_declarations"] == []
    # The draft keeps them too, so the flow re-reads a draft that declares the floor.
    draft = (await client.get(f"{D}/{did}")).json()
    assert draft["body"]["visibility_floor"] == "private_only"
    assert draft["body"]["sensitivity"] == "sensitive"


async def test_a_draft_that_kept_its_declarations_carries_nothing(
    client: httpx.AsyncClient, stubs: StubRegistry, operator_name: str
) -> None:
    rid = await _recipe(client, "floored-kept", FLOORED)
    did = await _draft(client, rid, FLOORED)
    answer = (await client.post(f"{D}/{did}/save", json={})).json()
    assert answer["body"]["visibility_floor"] == "private_only"
    assert answer["carried_declarations"] == []
    assert answer["dropped_declarations"] == []


async def test_a_value_the_draft_sets_is_the_drafts_and_an_absent_one_is_carried(
    client: httpx.AsyncClient, stubs: StubRegistry, operator_name: str
) -> None:
    """Only an absent (or null) declaration is carried; a different value is the draft's own."""
    rid = await _recipe(client, "floored-changed", FLOORED)
    did = await _draft(
        client,
        rid,
        {**body(("stub_keep", {})), "sensitivity": "not_sensitive", "visibility_floor": None},
    )
    answer = (await client.post(f"{D}/{did}/save", json={})).json()
    assert answer["body"]["sensitivity"] == "not_sensitive"
    assert answer["body"]["visibility_floor"] == "private_only"
    assert answer["carried_declarations"] == ["visibility_floor"]


async def test_a_recipe_without_declarations_gains_none(
    client: httpx.AsyncClient, stubs: StubRegistry, operator_name: str
) -> None:
    rid = await _recipe(client, "plain-guided", body(("stub_keep", {})))
    did = await _draft(client, rid, body(("stub_keep", {})))
    answer = (await client.post(f"{D}/{did}/save", json={})).json()
    assert not set(RECIPE_LEVEL_KEYS) & set(answer["body"])
    assert answer["carried_declarations"] == []


async def test_every_read_of_a_revision_names_what_it_dropped(
    client: httpx.AsyncClient,
    stubs: StubRegistry,
    operator_name: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The revise route may drop a declaration (a note, never a refusal: FR-021.30), whatever
    client sends it; every later read of that revision says so, not only the revise answer."""
    rid = await _recipe(client, "dropped-on-read", FLOORED)
    plain = body(("stub_keep", {}))
    with caplog.at_level(logging.WARNING, logger="src.services.recipe_service"):
        dropped = await client.post(f"/api/v1/recipes/{rid}/revisions", json={"body": plain})
    assert dropped.json()["dropped_declarations"] == ["visibility_floor", "sensitivity"]
    # Recorded in the server's log too, whatever client sent it.
    logged = [r.getMessage() for r in caplog.records if r.name == "src.services.recipe_service"]
    assert logged == [
        f"recipe {rid} revision {dropped.json()['id']} drops ['visibility_floor', 'sensitivity'], "
        f"declared by revision 1 (by {operator_name}, operator)"
    ]
    again = await client.post(f"/api/v1/recipes/{rid}/revisions", json={"body": FLOORED})
    assert again.json()["dropped_declarations"] == []
    revisions = await _revisions(client, rid)
    assert [r["dropped_declarations"] for r in revisions] == [
        [],
        ["visibility_floor", "sensitivity"],
        [],
    ]


def test_the_declarations_are_every_body_field_but_format_and_steps() -> None:
    """A declaration added to RecipeBody is carried, named and omitted without another edit."""
    assert set(RECIPE_LEVEL_KEYS) == set(RecipeBody.model_fields) - {"format", "steps"}
    assert set(RECIPE_LEVEL_KEYS) >= {"visibility_floor", "sensitivity"}


async def test_each_revision_names_the_drop_against_the_revision_just_before_it(
    client: httpx.AsyncClient, stubs: StubRegistry, operator_name: str
) -> None:
    """Review survivor C4: ``recipe_out`` reads each revision against the ONE BEFORE it, not the
    first. A floor declared in revision 1 and dropped in 2 is named on 2 only; a floor added in 4
    and dropped in 5 is named on 5."""
    plain = body(("stub_keep", {}))
    floored = {**plain, "visibility_floor": "private_only"}
    rid = await _recipe(client, "chain", floored)
    for body_ in (plain, plain, floored, plain):
        saved = await client.post(f"/api/v1/recipes/{rid}/revisions", json={"body": body_})
        assert saved.status_code == 201, saved.text
    revisions = (await client.get(f"/api/v1/recipes/{rid}")).json()["revisions"]
    assert [r["dropped_declarations"] for r in revisions] == [
        [],
        ["visibility_floor"],
        [],
        [],
        ["visibility_floor"],
    ]

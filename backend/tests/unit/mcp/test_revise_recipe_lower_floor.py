"""``dataworks_revise_recipe`` with ``lower_visibility_floor=true`` asks the operator (train D4).

The tool's documented call is the plain revise (the ledger); this pins the other one: the exact
route, the payload, one call, and that the default never reaches the gated route.
"""

from __future__ import annotations

from tests.support.mcp_harness import RecordingClient, build_harness, call_tool

PENDING = {
    "approval_id": "apr_" + "0" * 24,
    "status": "pending",
    "action": "sensitivity_declare",
    "request_digest": "sha256:" + "0" * 64,
    "expires_at": "2026-11-30T00:00:00+00:00",
    "hint": "Waiting for the operator to approve this in miDataworks.",
    "approval": {
        "id": "apr_" + "0" * 24,
        "status": "pending",
        "decide_in": "midataworks",
        "then": "server_runs",
        "summary": "Remove the visibility floor (private_only) of recipe 'floored'",
    },
}


def test_lower_floor_reaches_the_gated_route_with_the_revision() -> None:
    mcp, client = build_harness(client=RecordingClient(response=PENDING))
    result = call_tool(
        mcp,
        "dataworks_revise_recipe",
        {
            "recipe_id": "rcp_1",
            "body": {"steps": []},
            "step_labels": ["a"],
            "lower_visibility_floor": True,
        },
    )
    assert client.calls == [
        (
            "POST",
            "/recipes/rcp_1/revisions/lower-floor",
            {"json_body": {"body": {"steps": []}, "step_labels": ["a"]}},
        )
    ]
    assert result == PENDING


def test_the_default_is_the_plain_revise() -> None:
    mcp, client = build_harness()
    call_tool(mcp, "dataworks_revise_recipe", {"recipe_id": "rcp_1", "body": {"steps": []}})
    assert [c[:2] for c in client.calls] == [("POST", "/recipes/rcp_1/revisions")]

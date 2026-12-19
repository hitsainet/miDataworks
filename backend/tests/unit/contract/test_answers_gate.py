"""Every gated route declares the pending approval, and only gated routes do (023 FR-023.8, DT3;
FTASKS 5.3).

- The set of contract entries whose ``202`` is the pending approval (``ApprovalPending``, directly or
  as a branch of a ``PendingOr<Own>`` one-of) EQUALS the set of live operations ``mark_gated_routes``
  marks with ``x-approval-action``, and equals ``GATED_ROUTES`` of
  ``tests/integration/test_approval_coverage.py``, whose named test sends an agent call to each one
  (the suite-wide validator checks each of those ``202`` answers against this entry).
- In a one-of, the own branch never declares ``approval_id``, the field that tells them apart.
- The pending model is the gate's body, read from a real agent call (``test_answers_gate_calls.py``).
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from src.schemas.answers_contract import CONTRACT_PATH
from src.schemas.contract_tools import DEFS_REF, deref

PENDING = DEFS_REF + "ApprovalPending"


@pytest.fixture(scope="module")
def contract() -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
    return loaded


def _pending_branches(schema: Any, defs: dict[str, Any]) -> list[Any]:
    """The branches of a ``202`` schema: itself, or the members of the one-of it references."""
    resolved = deref(schema, defs)
    return list(resolved.get("oneOf", [])) if "oneOf" in resolved else [schema]


def _declares_pending(entry: dict[str, Any], defs: dict[str, Any]) -> bool:
    return {"$ref": PENDING} in _pending_branches(entry.get("202", {}), defs)


def _marked() -> set[str]:
    from src.main import fastapi_app

    fastapi_app.openapi_schema = None
    paths = fastapi_app.openapi()["paths"]
    return {
        f"{method.upper()} {path}"
        for path, operations in paths.items()
        for method, operation in operations.items()
        if isinstance(operation, dict) and operation.get("x-approval-action")
    }


def test_the_pending_202_set_equals_the_marked_set(contract: dict[str, Any]) -> None:
    defs = contract["$defs"]
    declared = {k for k, e in contract["responses"].items() if _declares_pending(e, defs)}
    marked = _marked()
    assert declared == marked, (
        f"marked without the pending 202: {sorted(marked - declared)}; "
        f"declared but not marked: {sorted(declared - marked)}"
    )
    assert len(marked) >= 21


def test_every_marked_route_has_an_agent_call_test() -> None:
    from tests.integration.test_approval_coverage import GATED_ROUTES

    assert {f"{m} {p}" for m, p in GATED_ROUTES} == _marked()


def test_the_own_branch_of_a_one_of_never_declares_approval_id(contract: dict[str, Any]) -> None:
    defs = contract["$defs"]
    one_ofs = [name for name in defs if name.startswith("PendingOr")]
    assert one_ofs, "no route answers both its own 202 and the pending one"
    for name in one_ofs:
        branches = defs[name]["oneOf"]
        assert {"$ref": PENDING} in branches, name
        for branch in branches:
            if branch == {"$ref": PENDING}:
                continue
            own = deref(branch, defs)
            assert "approval_id" not in (own.get("properties") or {}), (name, branch)


def test_the_pending_model_requires_what_the_gate_always_sends(contract: dict[str, Any]) -> None:
    pending = contract["$defs"]["ApprovalPending"]
    assert pending["required"] == sorted(
        ["approval_id", "status", "action", "request_digest", "expires_at", "hint", "approval"]
    )
    assert pending["properties"]["status"] == {
        "const": "pending",
        "title": "Status",
        "type": "string",
    }
    assert "next" in pending["properties"] and "next_steps" in pending["properties"]


def test_marking_again_keeps_the_committed_pending_answers() -> None:
    """``create_app()`` marks the module-level routers again each time it runs (tests build many
    apps). After three markings the pending definitions and every 202 entry are still the committed
    contract's: no one-of of the pending answer, and no one-of of a one-of (round 3, R3-1: the apps
    share the route objects, so comparing two apps with each other proved nothing)."""
    from fastapi.routing import iter_route_contexts

    from src.main import create_app
    from src.schemas.answers_contract import build

    create_app()
    create_app()
    app = create_app()
    live = build(app.openapi(), iter_route_contexts(app.routes))
    committed = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))

    def pending(doc: dict[str, Any]) -> dict[str, Any]:
        return {
            n: d for n, d in doc["$defs"].items() if n.startswith(("PendingOr", "ApprovalPending"))
        }

    def accepted(doc: dict[str, Any]) -> dict[str, Any]:
        return {k: e.get("202") for k, e in doc["responses"].items() if "202" in e}

    assert pending(live) == pending(committed)
    assert accepted(live) == accepted(committed)

"""Unions are declared, well formed, and told apart (023 FR-023.9, DW6; FTASKS 5.4, 5.5).

- No schema in the contract carries a ``$ref`` beside ``anyOf`` or ``oneOf`` (the malformed ``202``
  of ``POST /api/v1/versions`` on 2026-11-25).
- The by-status routes answer a ``200`` resource or a ``202`` acceptance; where the route is gated
  the ``202`` is also the gate's pending answer: ``oneOf`` [ApprovalPending, the acceptance].
- The union annotations publish one typed branch each.
- A pending body is not an acceptance and an acceptance is not a pending body: ``approval_id``
  tells them apart under the strict form.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from src.schemas import contract_tools as tools
from src.schemas.answers_contract import CONTRACT_PATH

BY_STATUS = {
    "POST /api/v1/versions": ("VersionOut", "BuildAccepted"),
    "POST /api/v1/recipes/{recipe_id}/build": ("VersionOut", "BuildAccepted"),
    "POST /api/v1/sources/hf": ("SourceOut", "ImportAccepted"),
    "POST /api/v1/sources/uploads": ("SourceOut", "ImportAccepted"),
    "POST /api/v1/sources/index": ("SourceOut", "ImportAccepted"),
}
UNION_ANNOTATIONS = [
    "POST /api/v1/recipes",
    "POST /api/v1/recipes/{recipe_id}/revisions",
    "GET /api/v1/rubrics",
    "GET /api/v1/decision-templates",
    "GET /api/v1/endpoint-roles",
]


@pytest.fixture(scope="module")
def contract() -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
    return loaded


def test_no_ref_beside_a_union(contract: dict[str, Any]) -> None:
    bad = [
        where
        for where, node in [*contract["responses"].items(), *contract["$defs"].items()]
        for s in tools.walk(node)
        if "$ref" in s and ("anyOf" in s or "oneOf" in s)
    ]
    assert not bad, bad


def _name(ref: dict[str, Any]) -> str:
    return ref["$ref"].rsplit("/", 1)[-1].rsplit("__", 1)[-1]


@pytest.mark.parametrize("key", sorted(BY_STATUS))
def test_a_by_status_route_answers_a_resource_or_an_acceptance(
    contract: dict[str, Any], key: str
) -> None:
    resource, acceptance = BY_STATUS[key]
    entry, defs = contract["responses"][key], contract["$defs"]
    assert sorted(s for s in entry if s[:1].isdigit()) == ["200", "202"]
    assert _name(entry["200"]) == resource
    accepted = tools.deref(entry["202"], defs)
    if "x-approval-action" in entry:  # gated: the acceptance or the pending approval
        branches = accepted["oneOf"]
        assert sorted(_name(b) for b in branches) == sorted(["ApprovalPending", acceptance])
    else:  # uploads and index are not gated
        assert _name(entry["202"]) == acceptance


@pytest.mark.parametrize("key", UNION_ANNOTATIONS)
def test_a_union_annotation_publishes_typed_branches(contract: dict[str, Any], key: str) -> None:
    entry, defs = contract["responses"][key], contract["$defs"]
    (status,) = [s for s in entry if s[:1].isdigit()]
    members = tools.members(entry[status], defs)
    assert len(members) >= 2 and all(tools.is_typed(m, defs) for m in members)


def test_a_pending_body_and_an_acceptance_are_told_apart() -> None:
    from tests.support.answer_validator import answer_check

    check = answer_check()
    key = "POST /api/v1/sources/hf"
    pending = {
        "approval_id": "apr_0123456789abcdef01234567",
        "status": "pending",
        "action": "source_annotate",
        "request_digest": "sha256:0",
        "expires_at": "2026-11-26T00:00:00+00:00",
        "hint": "Waiting for the operator to approve this in miDataworks.",
        "approval": {
            "id": "apr_0123456789abcdef01234567",
            "status": "pending",
            "decide_in": "midataworks",
            "then": "server_runs",
            "summary": "x",
        },
    }
    assert check.check(key, 202, pending) == []
    assert check.check(key, 202, {**pending, "job_id": "j1"}), "a pending body with a job id passed"

"""Document routes reference their published schema (023 FR-023.10, DW7; FTASKS 5.6, 5.8).

- Every external ``$ref`` in the contract is a ``docs/schemas`` file's ``$id``, listed in
  ``external`` with that file's path and the sha256 of its committed bytes.
- The handoff manifest and the rubric export answer the published document; a rule set's
  ``document`` field is the rule-set document.
- A changed byte in a referenced file is seen (the check, run on a copy).
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from src.schemas import contract_tools as tools
from src.schemas.answers_contract import CONTRACT_PATH, SCHEMAS_DIR

REPO = SCHEMAS_DIR.parents[1]
DOCUMENT_ROUTES = {
    "GET /api/v1/versions/{version_id}/handoff-manifest": "midataworks-dataset-version-v1.json",
    "GET /api/v1/rubrics/{rubric_id}/export": "midataworks-rubric-v1.json",
}


@pytest.fixture(scope="module")
def contract() -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
    return loaded


def stale_external(contract: dict[str, Any], root: Path) -> list[str]:
    """Each ``external`` row whose file's ``$id`` or sha256 does not match ``root``'s copy."""
    out = []
    for sid, row in contract["external"].items():
        raw = (root / row["file"]).read_bytes()
        if json.loads(raw).get("$id") != sid:
            out.append(f"{row['file']}: $id is not {sid}")
        if hashlib.sha256(raw).hexdigest() != row["sha256"]:
            out.append(f"{row['file']}: sha256 differs from the contract's")
    return out


def test_every_external_reference_is_listed_with_its_file(contract: dict[str, Any]) -> None:
    refs = {
        s["$ref"]
        for s in tools.walk([contract["responses"], contract["$defs"]])
        if str(s.get("$ref", "")).startswith("https://")
    }
    assert refs == set(contract["external"])
    assert stale_external(contract, REPO) == []


def test_a_changed_byte_in_a_referenced_file_is_seen(
    contract: dict[str, Any], tmp_path: Path
) -> None:
    copy = tmp_path / "docs" / "schemas"
    shutil.copytree(SCHEMAS_DIR, copy)
    path = copy / "midataworks-rule-set-v1.json"
    path.write_bytes(path.read_bytes().replace(b'"title"', b'"Title"', 1))
    assert any(
        "midataworks-rule-set-v1.json" in line for line in stale_external(contract, tmp_path)
    )


@pytest.mark.parametrize("key", sorted(DOCUMENT_ROUTES))
def test_a_document_route_answers_its_published_document(
    contract: dict[str, Any], key: str
) -> None:
    file = DOCUMENT_ROUTES[key]
    sid = json.loads((SCHEMAS_DIR / file).read_text(encoding="utf-8"))["$id"]
    assert contract["responses"][key]["200"] == {"$ref": sid}


def test_a_rule_sets_document_field_is_the_rule_set_document(contract: dict[str, Any]) -> None:
    sid = json.loads((SCHEMAS_DIR / "midataworks-rule-set-v1.json").read_text(encoding="utf-8"))[
        "$id"
    ]
    detail = contract["responses"]["GET /api/v1/rule-sets/{name}"]["200"]
    props = tools.deref(detail, contract["$defs"])["properties"]
    assert props["document"]["$ref"] == sid


@pytest.mark.parametrize("key", sorted(DOCUMENT_ROUTES))
def test_the_served_openapi_references_the_published_document(key: str) -> None:
    """R3-6, decided 2026-11-26 (operator): the served ``/openapi.json`` keeps the remote ``$ref`` to
    each published document (absolute ``$id``s, as for miForge), not an inlined copy."""
    from src.main import fastapi_app

    method, path = key.split(" ", 1)
    sid = json.loads((SCHEMAS_DIR / DOCUMENT_ROUTES[key]).read_text(encoding="utf-8"))["$id"]
    fastapi_app.openapi_schema = None
    schema = fastapi_app.openapi()["paths"][path][method.lower()]["responses"]["200"]["content"][
        "application/json"
    ]["schema"]
    assert schema.get("$ref") == sid, schema

"""The answer contract covers the live route table exactly (023 FR-023.3, .4, .17, .18; FTASKS 1.5).

- The keys of ``responses`` and ``excluded`` together EQUAL every included-in-schema operation of
  ``iter_route_contexts(fastapi_app.routes)``, and neither holds a key the other does.
- An ``excluded`` entry's media type is the route's own declaration, never ``application/json``,
  except a stored-file answer whose reason starts ``attachment:`` (FTDD §5; only the two named).
- Every ``responses`` entry is typed (FR-023.4).
- ``coverage`` equals a recount, made on the live app plus one route added here, so a hard-coded
  count cannot pass.
- ``$defs`` holds exactly what ``responses`` and ``errors`` reach.

The generated body is checked (a generator that drops a route goes red here), and so is the
committed file (what consumers vendor).
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.routing import APIRoute, iter_route_contexts
from pydantic import BaseModel

from src.schemas import answers_contract
from src.schemas import contract_tools as tools

JSON = "application/json"
#: The two stored-file answers that are JSON bytes (FTDD §5, DT4); declared in FTASKS 5.7.
ATTACHMENTS = {
    "GET /api/v1/versions/{version_id}/manifest",
    "GET /api/v1/recipes/{recipe_id}/revisions/{revision_id}/export",
}


@pytest.fixture(scope="module")
def generated() -> dict[str, Any]:
    return answers_contract.answers_contract()


@pytest.fixture(scope="module")
def committed() -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(answers_contract.CONTRACT_PATH.read_text(encoding="utf-8"))
    return loaded


def _live_operations() -> set[str]:
    from src.main import fastapi_app

    return {
        f"{method} {ctx.path_format}"
        for ctx in iter_route_contexts(fastapi_app.routes)
        if isinstance(ctx.original_route, APIRoute) and ctx.include_in_schema
        for method in ctx.methods or ()
    }


@pytest.mark.parametrize("which", ["generated", "committed"])
def test_responses_and_excluded_equal_the_live_table(which: str, request: Any) -> None:
    doc = request.getfixturevalue(which)
    live = _live_operations()
    listed = set(doc["responses"]) | set(doc["excluded"])
    assert not set(doc["responses"]) & set(doc["excluded"]), "a route is in both"
    missing, extra = sorted(live - listed), sorted(listed - live)
    assert not missing and not extra, f"missing from the contract: {missing}; not live: {extra}"
    assert len(live) >= 270, "the walk found fewer operations than the app served on 2026-11-25"


def test_each_exclusion_is_the_routes_own_media_type(generated: dict[str, Any]) -> None:
    from src.main import fastapi_app

    paths = fastapi_app.openapi()["paths"]
    for key, row in generated["excluded"].items():
        method, path = key.split(" ", 1)
        operation = paths[path][method.lower()]
        declared = {
            media
            for status, response in operation["responses"].items()
            if status.startswith("2")
            for media in (response.get("content") or {})
        }
        if row["media_type"] == JSON:
            assert row["reason"].startswith("attachment:"), f"{key}: a JSON route in excluded"
            assert key in ATTACHMENTS, f"{key}: not one of the named stored-file answers"
        elif row["media_type"] is None:
            assert row["reason"] == "no body" and not declared, f"{key}: {row} vs {declared}"
        else:
            assert row["media_type"] in declared, f"{key}: {row['media_type']} vs {declared}"
            assert JSON not in declared, f"{key} declares JSON yet is excluded"


def test_every_json_route_is_typed(committed: dict[str, Any]) -> None:
    untyped = answers_contract.untyped_routes(committed)
    assert not untyped, f"{len(untyped)} untyped JSON route(s): {untyped}"


def test_untyped_routes_are_counted(committed: dict[str, Any]) -> None:
    assert committed["coverage"]["untyped"] == len(answers_contract.untyped_routes(committed)) == 0


class _Probe(BaseModel):
    probe: int


def _recount(doc: dict[str, Any]) -> dict[str, int]:
    defs, ext = doc["$defs"], frozenset(doc["external"])
    entries = list(doc["responses"].values())
    bodies = [(s, b) for e in entries for s, b in e.items() if s[:1].isdigit()]
    typed = sum(
        all(tools.is_typed(b, defs, ext) for s, b in e.items() if s[:1].isdigit()) for e in entries
    )

    def external(entry: dict[str, Any]) -> bool:
        reached = tools.reachable_defs([entry], defs)
        return any(
            str(s.get("$ref", "")).startswith("https://") for s in tools.walk([entry, reached])
        )

    return {
        "typed": typed,
        "untyped": len(entries) - typed,
        "unions": sum(len(tools.members(b, defs)) > 1 for _, b in bodies),
        "external": sum(external(e) for e in entries),
        "excluded": len(doc["excluded"]),
    }


def test_coverage_equals_a_recount_on_a_grown_app() -> None:
    from src.main import create_app

    app = create_app()

    @app.get("/api/v1/__coverage_probe", response_model=_Probe)
    async def coverage_probe() -> dict[str, int]:  # pragma: no cover - never called
        return {"probe": 1}

    doc = answers_contract.build(app.openapi(), iter_route_contexts(app.routes))
    assert "GET /api/v1/__coverage_probe" in doc["responses"]
    assert doc["coverage"] == _recount(doc)


def test_the_committed_coverage_equals_a_recount(committed: dict[str, Any]) -> None:
    assert committed["coverage"] == _recount(committed)


@pytest.mark.parametrize("which", ["generated", "committed"])
def test_only_reachable_definitions_are_kept(which: str, request: Any) -> None:
    doc = request.getfixturevalue(which)
    reached = tools.reachable_defs([doc["responses"], doc["errors"]], doc["$defs"])
    unused = sorted(set(doc["$defs"]) - set(reached))
    assert not unused, f"{len(unused)} unreferenced definition(s): {unused[:20]}"

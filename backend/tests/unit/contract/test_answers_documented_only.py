"""The routes untyped on 2026-11-25 are typed in documentation only, with their run-time serializer
unchanged; the enforced ones stay enforced (023 FR-023.5, DW3 as amended 2026-11-26; FTASKS 4.11).

The sets are fixed history (``tests/fixtures/answer_route_sets_2026-11-25.json``, read at
``b10122e4``): ``t1`` is FTID Appendix A, ``enforced`` the 154 routes with a typed ``response_model``,
and ``t1_response_models`` each T1 route's response model then. Read from the LIVE route table:

- each T1 route keeps the response model it had (for most, the ``dict[str, Any]`` FastAPI inferred
  from its return annotation), so FastAPI serializes its answers exactly as before (F1 (a), operator
  2026-11-26), and declares its answer in ``responses``: a model, or content with a media type;
- five by-status T1 routes answer a ``JSONResponse`` on every path, so their former union
  annotation never serialized anything: they are ``response_model=None`` (``BY_STATUS_RESPONSES``);
- each enforced route still has its ``response_model``.

Five T1 routes keep an enforced union annotation that already types each branch (``ENFORCED_UNIONS``).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.routing import APIRoute, iter_route_contexts

SETS = json.loads(
    (
        Path(__file__).resolve().parents[2] / "fixtures" / "answer_route_sets_2026-11-25.json"
    ).read_text(encoding="utf-8")
)
#: T1 routes with an enforced UNION annotation that already types every branch (FTDD §6.4: "anyOf
#: kept"). They return model objects, so dropping ``response_model`` would change how their answers
#: serialize (BR-DS08): they stay enforced, and the test holds them to it.
ENFORCED_UNIONS: set[str] = {
    "POST /api/v1/recipes",
    "POST /api/v1/recipes/{recipe_id}/revisions",
    "GET /api/v1/rubrics",
    "GET /api/v1/decision-templates",
    "GET /api/v1/endpoint-roles",
}


def _routes() -> dict[str, APIRoute]:
    from src.main import fastapi_app

    return {
        f"{method} {ctx.path_format}": ctx.original_route
        for ctx in iter_route_contexts(fastapi_app.routes)
        if isinstance(ctx.original_route, APIRoute)
        for method in ctx.methods or ()
    }


ROUTES = _routes()


def _declares_an_answer(route: APIRoute) -> bool:
    if route.status_code == 204:
        return True  # no body: published in `excluded` as "no body"
    for status, response in (route.responses or {}).items():
        if str(status).startswith("2") and (response.get("model") or response.get("content")):
            return True
    return False


#: Every answer of these is a ``JSONResponse`` (``_builds.respond``, ``_start_upload_job``,
#: ``import_hf``): the union annotation they had served nothing, so none is kept.
BY_STATUS_RESPONSES: set[str] = {
    "POST /api/v1/versions",
    "POST /api/v1/recipes/{recipe_id}/build",
    "POST /api/v1/sources/hf",
    "POST /api/v1/sources/uploads",
    "POST /api/v1/sources/index",
}


def _t1_params() -> list[str]:
    return [key for key in SETS["t1"] if key not in ENFORCED_UNIONS]


@pytest.mark.parametrize("key", _t1_params())
def test_a_t1_route_keeps_its_serializer_and_declares_its_answer(key: str) -> None:
    route = ROUTES[key]
    if key in BY_STATUS_RESPONSES:
        assert route.response_model is None, f"{key} enforces {route.response_model!r} (DW3)"
    else:
        assert repr(route.response_model) == SETS["t1_response_models"][key], (
            f"{key} serves through {route.response_model!r}, not its former "
            f"{SETS['t1_response_models'][key]} (DW3 as amended 2026-11-26)"
        )
    assert _declares_an_answer(route), f"{key} declares no 2xx answer in `responses`"


def test_most_t1_routes_keep_the_inferred_dict() -> None:
    kept = [k for k in _t1_params() if repr(ROUTES[k].response_model) == "dict[str, typing.Any]"]
    assert len(kept) == 83, len(kept)


@pytest.mark.parametrize("key", sorted(ENFORCED_UNIONS))
def test_an_enforced_union_stays_enforced_and_typed(key: str) -> None:
    route = ROUTES[key]
    assert route.response_model is not None, f"{key} dropped its union annotation"


@pytest.mark.parametrize("key", SETS["enforced"])
def test_an_enforced_route_stays_enforced(key: str) -> None:
    assert ROUTES[key].response_model is not None, f"{key} lost its response_model"


def test_the_sets_are_the_recorded_ones() -> None:
    assert len(SETS["t1"]) == 116 and len(SETS["enforced"]) == 154
    assert not set(SETS["t1"]) & set(SETS["enforced"])
    assert set(SETS["t1"]) | set(SETS["enforced"]) <= set(ROUTES)
    assert ENFORCED_UNIONS <= set(SETS["t1"])


def test_no_inferred_serializer_sibling_is_published() -> None:  # round 3, R3-4
    """A documented-only route keeps its inferred ``dict[str, Any]`` (or ``Any``) model, which FastAPI
    merges beside the declared ``$ref`` or union; the generated contract drops those siblings
    (``answers_contract._documented``). Read from a fresh build of the live app, so regenerating
    with the step removed cannot hide it."""
    from fastapi.routing import iter_route_contexts

    from src.main import fastapi_app
    from src.schemas.answers_contract import build

    doc = build(fastapi_app.openapi(), iter_route_contexts(fastapi_app.routes))
    left = [
        (key, status, sorted(set(schema) & {"type", "additionalProperties", "title"}))
        for key in SETS["t1"]
        for status, schema in (doc["responses"].get(key) or {}).items()
        if status[:1].isdigit()
        and ({"$ref", "anyOf", "oneOf"} & set(schema))
        and {"type", "additionalProperties", "title"} & set(schema)
    ]
    assert not left, left[:5]

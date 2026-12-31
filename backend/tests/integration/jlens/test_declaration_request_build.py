"""The J-Lens declaration at ``request_build`` (feature 026, FR-026.9, FR-026.13; FTID I5, I8;
FTASKS 6.3, 6.4 (the request_build point)).

Every refusal is driven through the real route (``POST /api/v1/versions``) and through
``request_build`` itself, and leaves no job behind. R7: ``n`` 99 is refused with its count and the
floor; ``n`` 100 is accepted.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select

from src.core.database import sync_session_factory
from src.models import Job
from src.models.source import Source
from src.services.jlens.fit_corpus import JLENS_FIT_MIN_ROWS
from tests.support.stub_operators import body
from tests.support.version_fixtures import HUMOR_TEST, HUMOR_TRAIN, BuildDriver, driver, make_source

__all__ = ["driver"]

BASIS = {
    "source": "operator_entered",
    "reason": "measured on the 3090 at 2048 tokens",
    "reference": "operator note 2026-12-10",
    "tokenizer_revision": None,
    "upstream_max_chars": None,
}


def fit(n: int = 100, **params: Any) -> dict[str, Any]:
    return {
        "set_kind": "fit_corpus",
        "model_id": "meta-llama/Llama-3.1-8B",
        "params": {
            "n": n,
            "min_chars": 10,
            "max_chars": 2000,
            "seed": 1,
            "band_basis": BASIS,
            **params,
        },
    }


def jobs() -> int:
    with sync_session_factory()() as db:
        return int(db.execute(select(func.count()).select_from(Job)).scalar_one())


async def build(
    client: httpx.AsyncClient,
    data_dir: Path,
    jlens: dict[str, Any] | None,
    *,
    session: bool = False,
) -> httpx.Response:
    source = make_source(data_dir, {"train": HUMOR_TRAIN, "test": HUMOR_TEST})
    if session:
        with sync_session_factory()() as db:
            db.get(Source, source).session_data = True
            db.get(Source, source).session_data_basis = "operator"
            db.commit()
    recipe = body(("stub_keep", {}))
    if jlens is not None:
        recipe["jlens"] = jlens
    ds = await client.post("/api/v1/datasets", json={"name": "fit", "target_type": "untyped"})
    rec = await client.post("/api/v1/recipes", json={"name": "fit-r", "body": recipe})
    assert ds.status_code == 201 and rec.status_code == 201, (ds.text, rec.text)
    return await client.post(
        "/api/v1/versions",
        json={
            "dataset_id": ds.json()["id"],
            "recipe_revision_id": rec.json()["head_revision_id"],
            "inputs": [{"kind": "source", "source_id": source}],
        },
    )


def error(response: httpx.Response) -> dict[str, Any]:
    out: dict[str, Any] = response.json()["error"]
    return out


async def test_n_below_the_floor_is_refused_with_count_and_floor(
    client: httpx.AsyncClient, operator_name: str, driver: BuildDriver, data_dir: Path
) -> None:
    before = jobs()
    r = await build(client, data_dir, fit(JLENS_FIT_MIN_ROWS - 1))
    assert r.status_code == 422, r.text
    assert error(r)["code"] == "jlens_fit_corpus_too_small"
    assert error(r)["details"] == {"n": 99, "floor": 100}
    assert jobs() == before


async def test_n_at_the_floor_is_accepted(
    client: httpx.AsyncClient, operator_name: str, driver: BuildDriver, data_dir: Path
) -> None:
    before = jobs()
    r = await build(client, data_dir, fit(JLENS_FIT_MIN_ROWS))
    assert r.status_code in (200, 201, 202), r.text
    assert jobs() == before + 1


async def test_a_band_with_no_basis_is_refused_with_next(
    client: httpx.AsyncClient, operator_name: str, driver: BuildDriver, data_dir: Path
) -> None:
    decl = fit()
    del decl["params"]["band_basis"]
    r = await build(client, data_dir, decl)
    assert r.status_code == 422, r.text
    assert error(r)["code"] == "jlens_band_unmeasured"
    assert error(r)["details"]["next"]["tool"] == "dataworks_plan_fit_corpus"


async def test_an_inverted_band_is_unformable(
    client: httpx.AsyncClient, operator_name: str, driver: BuildDriver, data_dir: Path
) -> None:
    r = await build(client, data_dir, fit(min_chars=500, max_chars=100))
    assert r.status_code == 422 and error(r)["code"] == "jlens_set_unformable", r.text
    assert error(r)["details"]["problem"] == "band_inverted"


async def test_a_sensitive_input_is_refused_naming_ids_only(
    client: httpx.AsyncClient, operator_name: str, driver: BuildDriver, data_dir: Path
) -> None:
    before = jobs()
    r = await build(client, data_dir, fit(), session=True)
    assert r.status_code == 409, r.text
    err = error(r)
    assert err["code"] == "jlens_sensitive_fit_corpus"
    assert err["details"]["when"] == "request_build"
    (flagged,) = err["details"]["sensitive"]
    assert flagged["kind"] == "source" and set(flagged) == {"kind", "source_id"}
    for row in HUMOR_TRAIN + HUMOR_TEST:
        assert str(row["text"]) not in r.text
    assert jobs() == before


async def test_a_sensitive_input_is_allowed_for_another_kind(
    client: httpx.AsyncClient, operator_name: str, driver: BuildDriver, data_dir: Path
) -> None:
    other = {"set_kind": "control_vocabulary", "model_id": "m"}
    r = await build(client, data_dir, other, session=True)
    assert r.status_code in (200, 201, 202), r.text


async def test_a_recipe_without_a_declaration_builds_as_before(
    client: httpx.AsyncClient, operator_name: str, driver: BuildDriver, data_dir: Path
) -> None:
    r = await build(client, data_dir, None)
    assert r.status_code in (200, 201, 202), r.text


@pytest.mark.parametrize("n", [JLENS_FIT_MIN_ROWS - 1])
async def test_request_build_itself_refuses(
    client: httpx.AsyncClient, operator_name: str, driver: BuildDriver, data_dir: Path, n: int
) -> None:
    """The authority is ``request_build``, not the route: the minimal-pair chain and the
    candidate build reach it with no route in between."""
    from src.core.agent_origin import Actor, Who
    from src.core.database import async_session_factory
    from src.core.errors import AppError
    from src.schemas.versions import VersionBuildRequest
    from src.services import version_build_service

    source = make_source(data_dir, {"train": HUMOR_TRAIN})
    recipe = {**body(("stub_keep", {})), "jlens": fit(n)}
    ds = await client.post("/api/v1/datasets", json={"name": "fit2", "target_type": "untyped"})
    rec = await client.post("/api/v1/recipes", json={"name": "fit2-r", "body": recipe})
    req = VersionBuildRequest(
        dataset_id=ds.json()["id"],
        recipe_revision_id=rec.json()["head_revision_id"],
        inputs=[{"kind": "source", "source_id": source}],
        seed=5,
    )
    async with async_session_factory()() as db:
        with pytest.raises(AppError) as caught:
            await version_build_service.request_build(
                db, req, Who(who="op", origin="operator"), Actor(origin="operator")
            )
    assert caught.value.code == "jlens_fit_corpus_too_small"

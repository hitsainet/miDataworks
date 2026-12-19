"""Replication evaluation sets are marked, not built (feature 026, FR-026.18; D31, D52; PD-026-6;
FTASKS 8.7).

An imported evaluation set gets the mark through a declaration-only recipe: the one real step is
``empty_content`` (it drops the set's one blank row, and the drop log shows exactly that row), and
``jlens: {set_kind: "replication_eval", ...}``. Each written split carries the declared mark,
naming the source repository and its pinned revision; the shipped mark validates against the
contract model; the version is accepted as an overlap input; an unknown ``set_kind`` is refused by
the schema. Control M-REP (the ``replication_eval`` branch of ``finalize.check`` removed).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import TypeAdapter, ValidationError

from src.core.database import sync_session_factory
from src.models import Version
from src.schemas.jlens import JlensDeclaration
from src.services.jlens import marks, overlap
from tests.fixtures.humor_pool import with_system_columns
from tests.integration.test_directed_held_out import driver
from tests.integration.test_version_build import src
from tests.support.curation_fixtures import make_version
from tests.support.operator_build_driver import RealDriver
from tests.support.version_fixtures import make_source

__all__ = ["driver"]

EMPTY_CONTENT = {"operator": "empty_content", "version": "1.0.0", "params": {}}
DECL: dict[str, Any] = {
    "set_kind": "replication_eval",
    "model_id": "meta-llama/Llama-3.1-8B",
    "params": {"eval_set": "capitals"},
}
ROWS = [{"text": f"What is the capital of country {i}?"} for i in range(5)] + [{"text": "   "}]


async def replication_version(client: httpx.AsyncClient, driver: RealDriver, data_dir: Path) -> str:
    source = make_source(data_dir, {"test": ROWS}, repo_id="org/capitals", commit="a" * 40)
    out = await _build(client, driver, source)
    assert out["status"] == "completed", out
    return str(out["version_id"])


async def _build(client: httpx.AsyncClient, driver: RealDriver, source: str) -> dict[str, Any]:
    import tests.integration.test_directed_held_out as dh
    from tests.integration.test_version_build import request, setup

    ds, rev = await setup(
        client,
        {"format": "dw.recipe/v1", "steps": [EMPTY_CONTENT], "jlens": DECL},
        name="replication",
        target="untyped",
    )
    response = await request(client, ds, rev, [src(source)], seed=7, column_roles=dh.ROLES)
    assert response.status_code == 202, response.text
    return await _finish(driver, response.json()["job_id"])


async def _finish(driver: RealDriver, job_id: str) -> dict[str, Any]:
    from src.models import Job

    status = driver.run(job_id)
    with sync_session_factory()() as db:
        job = db.get(Job, job_id)
        assert job is not None and job.result is not None
        return {"status": status, **job.result}


async def test_a_declaration_only_recipe_marks_the_imported_set(
    client: httpx.AsyncClient, operator_name: str, driver: RealDriver, data_dir: Path
) -> None:
    version_id = await replication_version(client, driver, data_dir)
    with sync_session_factory()() as db:
        version = db.get(Version, version_id)
        assert version is not None
        (split,) = version.splits
        assert split["rows"] == 5
        assert split["jlens"] == {
            "set_kind": "replication_eval",
            "model_id": "meta-llama/Llama-3.1-8B",
            "subject_model": None,
            "eval_set": "capitals",
            "source_repo_id": "org/capitals",
            "source_revision": "a" * 40,
            "overlap_with": [],
        }
        from src.core.storage import resolve_under_data_dir

        shipped = marks.shipped_jlens(db, version, split, resolve_under_data_dir(split["path"]))
    assert shipped is not None and shipped["set_kind"] == "replication_eval"
    assert shipped["overlap"] is None and "overlap_with" not in shipped
    # the drop log shows the one blank row, dropped by empty_content
    log = (await client.get(f"/api/v1/versions/{version_id}/drop-log")).json()
    drops = [
        (s["operator"], r["kind"], r["reason_code"], r["count"])
        for s in log["steps"]
        for r in s["reasons"]
    ]
    assert drops == [("empty_content", "dropped", "empty_content", 1)], log


async def test_the_marked_set_is_accepted_as_an_overlap_input(
    client: httpx.AsyncClient, operator_name: str, driver: RealDriver, data_dir: Path
) -> None:
    ev = await replication_version(client, driver, data_dir)
    with sync_session_factory()() as db:
        fit = str(
            make_version(
                db,
                with_system_columns([{"text": "What is the capital of country 3?"}]),
                {"text": "content"},
            ).id
        )
        overlap.run(db, fit, [ev], started_by="t", origin="operator")
        version = db.get(Version, fit)
        block = overlap.read(db, version, [ev])
    assert block is not None and block["state"] == "checked"
    assert block["counts"]["exact"] == 1


def test_an_unknown_set_kind_is_refused_by_the_schema() -> None:
    adapter: TypeAdapter[Any] = TypeAdapter(JlensDeclaration)
    adapter.validate_python(DECL)
    with pytest.raises(ValidationError):
        adapter.validate_python({**DECL, "set_kind": "replication_evaluation"})

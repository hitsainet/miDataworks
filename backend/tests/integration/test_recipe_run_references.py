"""MCP gap W3-c (2026-11-26): a recipe step that names a run (or source) that is not there.

FU-7a's pass-2 draft cloned a recipe whose ``threshold_labeler`` step named ``label_run_id``
``lr_M1_PENDING``. ``dataworks_clone_recipe`` and ``dataworks_validate_recipe`` accepted it with no
word, and ``dataworks_plan_build`` said ``valid``, while the REAL build refuses the step. Now:

- ``dataworks_validate_recipe``: an id naming no run, source or calibration set is an ERROR under
  the code the build refuses with; a run that has not completed is a step WARNING;
- ``dataworks_plan_build``: both are errors, and the request's own bindings are resolved as
  ``POST /versions`` resolves them (``bindings_error``);
- ``dataworks_clone_recipe`` and ``dataworks_save_recipe`` never refuse a draft for it: the answer
  carries ``reference_warnings``.

Driven through the PRODUCTION MCP registry over the in-process app on a real PostgreSQL, with the
real build run beside the plan so the plan's answer is pinned to what the build does.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest

from src.core.database import sync_session_factory
from src.models import Job
from tests.integration.test_archive import _dataset_with_version, _generation_run, _label_run
from tests.integration.test_directed_held_out import driver
from tests.integration.test_version_build import request, setup, src
from tests.integration.test_wsp_heldout_generated_validation import failing, value, warned
from tests.support.mcp_live import call, production_mcp
from tests.support.operator_build_driver import RealDriver
from tests.support.version_fixtures import make_source

__all__ = ["driver"]

PENDING = "lr_M1_PENDING"
FORMAT = "dw.recipe/v1"


def threshold(run_id: str) -> dict[str, Any]:
    return {
        "operator": "threshold_labeler",
        "version": "1",
        "params": {"label_run_id": run_id, "threshold_positive": 0.7, "threshold_negative": 0.3},
    }


def body(*steps: dict[str, Any]) -> dict[str, Any]:
    return {"format": FORMAT, "steps": list(steps)}


#: One step per reference class in the live registry, each naming an id that does not exist, and
#: the code the build refuses that step with.
MISSING: list[tuple[str, dict[str, Any], str]] = [
    ("label_run", threshold(PENDING), "binding_not_found"),
    (
        "generation_run",
        {
            "operator": "dw_generated_rows",
            "version": "1",
            "params": {"generation_run_id": "gr_missing", "target_type": "detector"},
        },
        "binding_not_found",
    ),
    (
        "judge_label_run",
        {
            "operator": "dw_judge_filter",
            "version": "1",
            "params": {"label_run_id": "lr_missing_judge"},
        },
        "binding_not_found",
    ),
    (
        "benchmark_source",
        {
            "operator": "contamination_check",
            "version": "1.0.0",
            "params": {"benchmark_source_id": "src_missing", "benchmark_revision": "a" * 40},
        },
        "benchmark_not_found",
    ),
    (
        "calibration_set",
        {
            "operator": "calibration_labels",
            "version": "1.0.0",
            "params": {"calibration_set_id": "cs_missing", "output_column": "human_label"},
        },
        "calibration_set_not_found",
    ),
    (
        "benchmark_version",  # 026p2 review: decontaminate@1.1.0's version pin
        {
            "operator": "decontaminate",
            "version": "1.1.0",
            "params": {
                "benchmark_version_id": "00000000-0000-4000-8000-000000000026",
                "benchmark_logical_digest": "d" * 64,
            },
        },
        "version_not_found",
    ),
]


@pytest.mark.parametrize(("what", "step", "code"), MISSING, ids=[m[0] for m in MISSING])
async def test_validate_refuses_a_step_naming_nothing(
    client: httpx.AsyncClient,
    driver: RealDriver,
    operator_name: str,
    monkeypatch: pytest.MonkeyPatch,
    what: str,
    step: dict[str, Any],
    code: str,
) -> None:
    mcp, _ = production_mcp(monkeypatch)
    answer = value(await call(mcp, "dataworks_validate_recipe", {"body": body(step)}))
    assert answer["valid"] is False
    assert failing(answer) == {1: [code]}, answer
    message = answer["steps"][0]["errors"][0]["message"]
    assert "dataworks_plan_build and the build refuse" in message
    assert next(iter(step["params"].values())) in message


async def test_an_existing_run_passes_and_an_unfinished_one_warns(
    client: httpx.AsyncClient,
    driver: RealDriver,
    operator_name: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, version = _dataset_with_version()
    done = _label_run(version, state="completed")
    running = _label_run(version, state="running")
    generating = _generation_run(version, state="running")
    mcp, _ = production_mcp(monkeypatch)
    ok = value(await call(mcp, "dataworks_validate_recipe", {"body": body(threshold(done))}))
    assert ok["valid"] is True and failing(ok) == {} and warned(ok) == {}
    pending = value(
        await call(mcp, "dataworks_validate_recipe", {"body": body(threshold(running))})
    )
    assert pending["valid"] is True and failing(pending) == {}
    assert warned(pending) == {1: ["binding_incomplete"]}
    generated = {
        "operator": "dw_generated_rows",
        "version": "1",
        "params": {"generation_run_id": generating, "target_type": "detector"},
    }
    gen_answer = value(await call(mcp, "dataworks_validate_recipe", {"body": body(generated)}))
    assert warned(gen_answer) == {1: ["binding_incomplete"]} and gen_answer["valid"] is True


def built(job_id: str, driver: RealDriver) -> dict[str, Any]:
    status = driver.run(job_id)
    with sync_session_factory()() as db:
        job = db.get(Job, job_id)
        assert job is not None
        return {"status": status, "error": job.error, "result": job.result}


async def test_plan_build_refuses_what_the_build_refuses(
    client: httpx.AsyncClient,
    driver: RealDriver,
    data_dir: Path,
    operator_name: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = make_source(
        data_dir, {"train": [{"text": f"row {i}"} for i in range(6)]}, repo_id="t/w3c"
    )
    inputs = [src(source)]
    mcp, _ = production_mcp(monkeypatch)
    ds, rev = await setup(client, body(threshold(PENDING)), name="w3c-missing", target="detector")
    planned = value(
        await call(
            mcp,
            "dataworks_plan_build",
            {"dataset_id": ds, "recipe_revision_id": rev, "inputs": inputs},
        )
    )
    assert planned["valid"] is False
    assert failing(planned["validation"]) == {1: ["binding_not_found"]}
    # The real build of the same request is refused at that step.
    response = await request(client, ds, rev, inputs, seed=3)
    assert response.status_code == 202, response.text
    outcome = built(response.json()["job_id"], driver)
    assert outcome["status"] == "failed", outcome
    assert "label_run_not_published" in str(outcome), outcome

    # An unfinished run: the plan refuses it (a warning only in validate).
    _, version = _dataset_with_version()
    running = _label_run(version, state="running")
    _, rev2 = await setup(client, body(threshold(running)), name="w3c-running", target="detector")
    planned2 = value(
        await call(
            mcp,
            "dataworks_plan_build",
            {"dataset_id": ds, "recipe_revision_id": rev2, "inputs": inputs},
        )
    )
    assert planned2["valid"] is False
    assert failing(planned2["validation"]) == {1: ["binding_incomplete"]}


async def test_plan_build_resolves_the_requests_bindings_as_the_build_does(
    client: httpx.AsyncClient,
    driver: RealDriver,
    data_dir: Path,
    operator_name: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Latent (W3-c): the plan never resolved ``bindings``, and its MCP tool always sent [], so a
    plan read valid for a request ``POST /versions`` refuses with ``binding_not_found``."""
    _, version = _dataset_with_version()
    done = _label_run(version, state="completed")
    source = make_source(data_dir, {"train": [{"text": "row a"}]}, repo_id="t/w3c-bind")
    inputs = [src(source)]
    ds, rev = await setup(client, body(threshold(done)), name="w3c-bind", target="detector")
    mcp, tool_client = production_mcp(monkeypatch)
    posts: list[tuple[str, Any]] = []
    original = tool_client.post

    async def recorded(path: str, *args: Any, **kwargs: Any) -> Any:
        posts.append((path, kwargs.get("json_body")))
        return await original(path, *args, **kwargs)

    monkeypatch.setattr(tool_client, "post", recorded)
    bad = [{"kind": "label_run", "id": "lr_not_there"}]
    planned = value(
        await call(
            mcp,
            "dataworks_plan_build",
            {"dataset_id": ds, "recipe_revision_id": rev, "inputs": inputs, "bindings": bad},
        )
    )
    assert posts == [
        (
            "/versions/plan",
            {
                "dataset_id": ds,
                "recipe_revision_id": rev,
                "inputs": inputs,
                "seed": None,
                "bindings": bad,
                "column_roles": {},
            },
        )
    ]
    assert planned["valid"] is False
    assert planned["bindings_error"]["code"] == "binding_not_found"
    refused = await request(client, ds, rev, inputs, bindings=bad)
    assert refused.status_code == 404, refused.text
    assert refused.json()["error"]["code"] == "binding_not_found"
    # The same plan binding the completed run is valid, and so is the build request.
    good = [{"kind": "label_run", "id": done}]
    planned_ok = value(
        await call(
            mcp,
            "dataworks_plan_build",
            {"dataset_id": ds, "recipe_revision_id": rev, "inputs": inputs, "bindings": good},
        )
    )
    assert planned_ok["valid"] is True and "bindings_error" not in planned_ok


async def test_clone_and_save_keep_the_draft_and_say_what_is_missing(
    client: httpx.AsyncClient,
    driver: RealDriver,
    operator_name: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, version = _dataset_with_version()
    done = _label_run(version, state="completed")
    mcp, _ = production_mcp(monkeypatch)
    saved = value(
        await call(
            mcp, "dataworks_save_recipe", {"name": "w3c-base", "body": body(threshold(done))}
        )
    )
    assert saved["reference_warnings"] == []
    recipe_id = saved["recipe_id"]
    cloned = value(
        await call(
            mcp,
            "dataworks_clone_recipe",
            {
                "recipe_id": recipe_id,
                "name": "w3c-pass2-draft",
                "substitutions": [{"pointer": "/steps/0/params/label_run_id", "value": PENDING}],
            },
        )
    )
    assert cloned["name"] == "w3c-pass2-draft"  # made, not refused
    (note,) = cloned["reference_warnings"]
    assert note == {
        "step": 1,
        "param": "label_run_id",
        "kind": "label_run",
        "id": PENDING,
        "code": "binding_not_found",
        "message": note["message"],
    }
    assert "dataworks_plan_build and the build refuse" in note["message"]
    # A save of the dangling body directly, and a revision of the good recipe, say the same.
    direct = value(
        await call(
            mcp, "dataworks_save_recipe", {"name": "w3c-direct", "body": body(threshold(PENDING))}
        )
    )
    assert [n["code"] for n in direct["reference_warnings"]] == ["binding_not_found"]
    revised = await client.post(
        f"/api/v1/recipes/{recipe_id}/revisions", json={"body": body(threshold(PENDING))}
    )
    assert revised.status_code == 201, revised.text
    assert [n["id"] for n in revised.json()["reference_warnings"]] == [PENDING]
    # An ordinary read carries none: the notes belong to the save or clone answer.
    read = await client.get(f"/api/v1/recipes/{cloned['id']}")
    assert read.json()["reference_warnings"] == []


def test_every_id_parameter_in_the_live_registry_is_classified() -> None:
    """Derived from the LIVE registry: every ``*_id`` step parameter is a reference this check
    reads, and every run reference is of a kind the operator binds (``binding_kinds``). A new
    operator with an id parameter fails here until it is classified."""
    from src.operators.registry import current
    from src.services import run_references

    seen: set[str] = set()
    for entry, _state in current().entries():
        if entry.manifest is None:
            continue
        properties = (entry.manifest.params_schema or {}).get("properties") or {}
        refs = run_references.reference_params(entry.name, entry.version)
        for param in properties:
            if not str(param).endswith("_id"):
                continue
            assert param in refs, f"{entry.ref}: {param} is not classified"
            seen.add(refs[param])
            if refs[param] in ("label_run", "generation_run"):
                assert refs[param] in entry.manifest.binding_kinds, (entry.ref, param)
        for kind in entry.manifest.binding_kinds:
            assert kind in refs.values(), f"{entry.ref} binds {kind} but names no such run"
    assert seen == {"label_run", "generation_run", "source", "calibration_set", "version"}


def test_a_benchmark_id_that_is_not_a_uuid_is_not_found_not_a_database_error(
    clean_db: None,
) -> None:
    """Latent (W3-c): ``load_benchmark`` sent any id to a UUID column, so a step naming
    ``src_missing`` failed with a database error instead of its own ``benchmark_not_found``."""
    from src.services.curation import contamination_service as cs
    from src.services.curation.errors import CurationError

    with sync_session_factory()() as session, pytest.raises(CurationError) as refused:
        cs.load_benchmark(session, "src_missing", 13, "a" * 40)
    assert refused.value.code == "benchmark_not_found"


async def test_the_report_itself_fails_validation(
    client: httpx.AsyncClient, driver: RealDriver, operator_name: str
) -> None:
    """Both routes recompute ``valid`` after the designer check, so this pins the report's own
    verdict: a caller without that recomputation must not read ``valid: true`` for a step naming
    no run (control C6). An unfinished run in validate mode is a warning and leaves it valid."""
    from src.core.database import async_session_factory
    from src.services import recipe_service

    _, version = _dataset_with_version()
    running = _label_run(version, state="running")
    async with async_session_factory()() as db:
        raw = body(threshold(PENDING))
        result, _ = recipe_service.validate_body(raw, None, None)
        assert result.valid is True  # the shape alone is valid: the gap
        got = await recipe_service.report_run_references(db, result, raw, incomplete_is_error=False)
        assert got.valid is False and [e.code for e in got.steps[0].errors] == ["binding_not_found"]
        raw2 = body(threshold(running))
        result2, _ = recipe_service.validate_body(raw2, None, None)
        got2 = await recipe_service.report_run_references(
            db, result2, raw2, incomplete_is_error=False
        )
        assert got2.valid is True and [w.code for w in got2.steps[0].warnings] == [
            "binding_incomplete"
        ]

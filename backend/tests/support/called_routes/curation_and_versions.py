"""Called-route cases: curation_and_versions (023 FTASKS 6.x). See ``tests/support/called_routes/__init__.py``.

Datasets, recipes, versions and their reads, feature 004's curation reports and warning levels,
exports and review queues. A version is either BUILT for real (002's orchestrator over the stub
operators, as ``tests/integration/test_version_build.py`` does) when the route reads what a build
records (steps, events, lineage, the manifest), or written as files and a row
(``curation_fixtures.make_version``, ``gap_fixtures.split_version``) when it reads only the files.
Celery is replaced by a recorder in every case that starts a job, so nothing reaches a broker.
"""

from __future__ import annotations

from typing import Any

from tests.support.called_routes import Call, Case, Ctx

D, R, V = "/api/v1/datasets", "/api/v1/recipes", "/api/v1/versions"

# --- shared setup -------------------------------------------------------------------------------


def _sent(ctx: Ctx) -> list[tuple[str, list[Any]]]:
    """Record every task a route hands the broker instead of sending it (once per case)."""
    if "sent" not in ctx.scratch:
        from src.core.celery_app import celery_app

        sent: list[tuple[str, list[Any]]] = []

        def record(name: str, args: list[Any] | None = None, **_: Any) -> None:
            sent.append((name, list(args or [])))

        ctx.monkeypatch.setattr(celery_app, "send_task", record)
        ctx.scratch["sent"] = sent
    out: list[tuple[str, list[Any]]] = ctx.scratch["sent"]
    return out


def _driver(ctx: Ctx) -> Any:
    """``tests/support/version_fixtures.driver``'s body: the real build task over the stubs."""
    if "driver" not in ctx.scratch:
        from src.core.celery_app import celery_app
        from src.workers import version_build_tasks
        from tests.support.stub_operators import install_stubs
        from tests.support.version_fixtures import BuildDriver

        drv = BuildDriver(install_stubs(ctx.monkeypatch))
        ctx.monkeypatch.setattr(celery_app, "send_task", drv.send_task)
        ctx.monkeypatch.setattr(version_build_tasks, "_send_task", drv.send_task)
        ctx.monkeypatch.setattr(version_build_tasks, "emit", drv.emit)
        ctx.scratch["driver"] = drv
    return ctx.scratch["driver"]


async def _dataset(ctx: Ctx, name: str = "humor") -> str:
    made = await ctx.http.post(D, json={"name": name, "target_type": "detector"})
    assert made.status_code == 201, made.text
    return str(made.json()["id"])


async def _recipe(
    ctx: Ctx, name: str = "humor-recipe", body: Any = None, *, stubs: bool = True
) -> dict[str, Any]:
    """A saved recipe; ``stubs`` installs the stub registry its steps run on (``_driver``)."""
    from tests.support.stub_operators import body as recipe_body

    if stubs:
        _driver(ctx)

    made = await ctx.http.post(
        R, json={"name": name, "body": body or recipe_body(("stub_keep", {}))}
    )
    assert made.status_code == 201, made.text
    out: dict[str, Any] = made.json()
    return out


async def _built(ctx: Ctx, *, key: str = "built", seed: int = 20261005) -> dict[str, Any]:
    """A completed version of a real build: a drop step (events, a drop log) and a held-out split."""
    if key in ctx.scratch:
        out: dict[str, Any] = ctx.scratch[key]
        return out
    from src.core.database import sync_session_factory
    from src.models import Job
    from tests.support.stub_operators import body
    from tests.support.version_fixtures import HUMOR_TEST, HUMOR_TRAIN, make_source

    driver = _driver(ctx)
    if "build_inputs" not in ctx.scratch:
        source_id = make_source(ctx.data_dir, {"train": HUMOR_TRAIN, "test": HUMOR_TEST})
        dataset_id = await _dataset(ctx)
        recipe = await _recipe(
            ctx,
            body=body(
                ("stub_drop_short", {"min_len": 8}),
                ("stub_split", {"held_out": "test", "count": 3}),
            ),
        )
        ctx.scratch["build_inputs"] = (source_id, dataset_id, recipe["head_revision_id"])
    source_id, dataset_id, revision_id = ctx.scratch["build_inputs"]
    response = await ctx.http.post(
        V,
        json={
            "dataset_id": dataset_id,
            "recipe_revision_id": revision_id,
            "inputs": [{"kind": "source", "source_id": source_id}],
            "seed": seed,
        },
    )
    assert response.status_code == 202, response.text
    job_id = response.json()["job_id"]
    assert driver.run(job_id) == "completed"
    with sync_session_factory()() as db:
        job = db.get(Job, job_id)
        assert job is not None and job.result is not None
        version_id = str(job.result["version_id"])
    got = await ctx.http.get(f"{V}/{version_id}")
    assert got.status_code == 200, got.text
    out = dict(got.json())
    out["source_id"], out["revision_id"] = source_id, revision_id
    ctx.scratch[key] = out
    return out


def _pool_version(ctx: Ctx, *, labelled: bool = False, held_out: bool = False) -> str:
    """Feature 004's humor pool written as a version (``curation_fixtures.make_version``)."""
    import pyarrow as pa

    from src.core.database import sync_session_factory
    from tests.fixtures import humor_pool as hp
    from tests.support.curation_fixtures import StepFixture, make_version

    table = hp.candidates()
    split_roles = None
    if held_out:
        table = table.slice(0, 300)
        splits = ["test" if i % 10 == 0 else "train" for i in range(table.num_rows)]
        table = table.set_column(
            table.schema.get_field_index("_dw_split"), "_dw_split", pa.array(splits)
        )
        split_roles = {"test": True}
    steps = [StepFixture("threshold_labeler")] if labelled else None
    with sync_session_factory()() as db:
        version = make_version(db, table, hp.ROLES, steps=steps, split_roles=split_roles)
        return str(version.id)


def _stub_labeler(ctx: Ctx) -> None:
    """``test_curation_routes.stub_labeler``: the audit's label column comes from a labeler step."""
    from src.services.curation import label_columns
    from tests.support.curation_fixtures import StubRegistry, labeler_info

    reg = StubRegistry(
        {
            "threshold_labeler": labeler_info(
                "threshold_labeler", {"label": "metadata", "label_probability": "metadata"}
            )
        }
    )
    ctx.monkeypatch.setattr(label_columns, "_registry", lambda: reg)


async def _audited(ctx: Ctx) -> str:
    _stub_labeler(ctx)
    version_id = _pool_version(ctx, labelled=True)
    run = await ctx.http.post(f"{V}/{version_id}/shortcut-audit", json={})
    assert run.status_code == 200, run.text
    return version_id


def _leaky_version(ctx: Ctx) -> str:
    """Two splits sharing three texts, so the leakage report has exact pairs to page."""
    from tests.support.gap_fixtures import split_version

    shared = [{"text": f"a pun is its own reword, take {i}", "label": "yes"} for i in range(3)]
    train = shared + [{"text": f"practice line {i} about pumps", "label": "no"} for i in range(12)]
    test = shared + [{"text": f"held-out line {i} about valves", "label": "no"} for i in range(5)]
    return split_version(ctx.data_dir, {"train": train, "test": test})


async def _reported(
    ctx: Ctx, kind: str, body: dict[str, Any], version_id: str | None = None
) -> str:
    version_id = version_id or _pool_version(ctx, held_out=True)
    run = await ctx.http.post(f"{V}/{version_id}/{kind}", json=body)
    assert run.status_code == 200, run.text
    return version_id


def _benchmark(ctx: Ctx) -> str:
    """A ready source a detector set names as its benchmark (017 TD-017.30)."""
    from src.core.database import sync_session_factory
    from src.core.ids import new_id
    from src.models.detector_set import DetectorSet
    from tests.support.version_fixtures import make_source

    source_id = make_source(
        ctx.data_dir,
        {"test": [{"text": "a pun is its own reword and a benchmark item"}]},
        repo_id="org/benchmark",
        commit="a" * 40,
    )
    with sync_session_factory()() as db:
        db.add(
            DetectorSet(
                id=new_id("dset"),
                name="bench-set",
                benchmark_source_ids=[source_id],
                created_by="Test Operator",
                created_by_origin="operator",
            )
        )
        db.commit()
    return source_id


async def _labelled_queue(ctx: Ctx) -> dict[str, Any]:
    """A label-review queue over a scored run (``review/test_decisions_and_resolver.py``)."""
    from tests.support.calibration_fixtures import make_run, make_version, row_key

    rows = [{"text": f"row {i}", "grade": float(i % 4)} for i in range(30)]
    version = make_version(ctx.data_dir, rows)
    run = make_run(version, {row_key(r["text"]): (i % 10) / 10 + 0.05 for i, r in enumerate(rows)})
    made = await ctx.http.post(
        "/api/v1/review-queues",
        json={"kind": "label_review", "label_run_id": run.id, "size": 5, "seed": 1},
    )
    assert made.status_code == 201, made.text
    queue: dict[str, Any] = made.json()
    items = await ctx.http.get(f"/api/v1/review-queues/{queue['id']}/items")
    assert items.status_code == 200, items.text
    queue["item_ids"] = [i["id"] for i in items.json()["items"]]
    return queue


async def _decided(ctx: Ctx) -> str:
    queue = await _labelled_queue(ctx)
    item_id = str(queue["item_ids"][0])
    made = await ctx.http.post(
        f"/api/v1/review-items/{item_id}/decisions", json={"decision": "accept"}
    )
    assert made.status_code == 201, made.text
    return item_id


def _publisher(ctx: Ctx) -> Any:
    """``tests/support/publish_fixtures.publisher``'s body over this case's build driver."""
    if "publisher" not in ctx.scratch:
        from src.core.celery_app import celery_app
        from src.workers import publish_tasks
        from tests.support.fake_hub import FakeHub
        from tests.support.publish_fixtures import TOKEN, PublishDriver

        driver = _driver(ctx)
        hub = FakeHub()
        hub.add_token(TOKEN)
        drv = PublishDriver(hub, driver)

        def send(name: str, args: list[Any] | None = None, **kwargs: Any) -> Any:
            if name.startswith("midataworks.publish."):
                return drv.send_task(name, args, **kwargs)
            return driver.send_task(name, args, **kwargs)

        ctx.monkeypatch.setattr(celery_app, "send_task", send)
        ctx.monkeypatch.setattr(publish_tasks, "emit", drv.emit)
        ctx.monkeypatch.setattr(publish_tasks, "HUB_API_FACTORY", hub.api)
        ctx.monkeypatch.setattr(publish_tasks, "_next_jobs", lambda: None)
        ctx.scratch["publisher"] = drv
    return ctx.scratch["publisher"]


CORPUS = {"target": "miforge_set", "miforge_set_kind": "corpus"}


async def _exported(ctx: Ctx) -> str:
    """A completed miForge corpus export of a built version."""
    publisher = _publisher(ctx)
    version = await _built(ctx)
    started = await ctx.http.post("/api/v1/exports", json={**CORPUS, "version_id": version["id"]})
    assert started.status_code == 202, started.text
    publisher.run_publish_tasks()
    export_id = str(started.json()["export_id"])
    got = await ctx.http.get(f"/api/v1/exports/{export_id}")
    assert got.json()["status"] == "completed", got.json()
    return export_id


# --- datasets -----------------------------------------------------------------------------------


async def _datasets_meta(ctx: Ctx) -> Call:
    return Call("GET", f"{D}/meta")


async def _datasets_list(ctx: Ctx) -> Call:
    await _built(ctx)
    return Call("GET", D)


async def _dataset_create(ctx: Ctx) -> Call:
    return Call("POST", D, json={"name": "humor", "target_type": "detector", "description": "d"})


async def _dataset_get(ctx: Ctx) -> Call:
    version = await _built(ctx)
    return Call("GET", f"{D}/{version['dataset_id']}")


async def _dataset_patch(ctx: Ctx) -> Call:
    dataset_id = await _dataset(ctx)
    return Call("PATCH", f"{D}/{dataset_id}", json={"description": "jokes and not jokes"})


async def _dataset_archive(ctx: Ctx) -> Call:
    dataset_id = await _dataset(ctx)
    return Call("POST", f"{D}/{dataset_id}/archive", json={})


async def _dataset_unarchive(ctx: Ctx) -> Call:
    dataset_id = await _dataset(ctx)
    archived = await ctx.http.post(f"{D}/{dataset_id}/archive", json={})
    assert archived.status_code == 200, archived.text
    return Call("POST", f"{D}/{dataset_id}/unarchive", json={})


# --- warning levels -----------------------------------------------------------------------------


async def _dataset_level_get(ctx: Ctx) -> Call:
    dataset_id = await _dataset(ctx)
    put = await ctx.http.put(
        f"{D}/{dataset_id}/shortcut-level", json={"margin_pp": 25, "reason": "format is the target"}
    )
    assert put.status_code == 201, put.text
    return Call("GET", f"{D}/{dataset_id}/shortcut-level")


async def _dataset_level_put(ctx: Ctx) -> Call:
    dataset_id = await _dataset(ctx)
    return Call(
        "PUT",
        f"{D}/{dataset_id}/shortcut-level",
        json={"margin_pp": 25, "reason": "format is the target here"},
    )


async def _dataset_level_delete(ctx: Ctx) -> Call:
    dataset_id = await _dataset(ctx)
    put = await ctx.http.put(
        f"{D}/{dataset_id}/shortcut-level", json={"margin_pp": 25, "reason": "format is the target"}
    )
    assert put.status_code == 201, put.text
    return Call("DELETE", f"{D}/{dataset_id}/shortcut-level", json={"reason": "done"})


async def _global_level_get(ctx: Ctx) -> Call:
    put = await ctx.http.put(
        "/api/v1/settings/shortcut-level", json={"margin_pp": 12, "reason": "stricter"}
    )
    assert put.status_code == 201, put.text
    return Call("GET", "/api/v1/settings/shortcut-level")


async def _global_level_put(ctx: Ctx) -> Call:
    return Call("PUT", "/api/v1/settings/shortcut-level", json={"margin_pp": 12, "reason": "x"})


async def _families_get(ctx: Ctx) -> Call:
    put = await ctx.http.put(
        "/api/v1/settings/model-families/my-finetune",
        json={"family": "llama-3.1", "reason": "a Llama 3.1 fine-tune"},
    )
    assert put.status_code == 201, put.text
    return Call("GET", "/api/v1/settings/model-families")


async def _families_put(ctx: Ctx) -> Call:
    return Call(
        "PUT",
        "/api/v1/settings/model-families/my-finetune",
        json={"family": "llama-3.1", "reason": "a Llama 3.1 fine-tune"},
    )


async def _families_delete(ctx: Ctx) -> Call:
    put = await ctx.http.put(
        "/api/v1/settings/model-families/my-finetune",
        json={"family": "llama-3.1", "reason": "a Llama 3.1 fine-tune"},
    )
    assert put.status_code == 201, put.text
    return Call("DELETE", "/api/v1/settings/model-families/my-finetune", json={"reason": "done"})


# --- recipes ------------------------------------------------------------------------------------


async def _recipes_list(ctx: Ctx) -> Call:
    await _recipe(ctx)
    return Call("GET", R)


async def _recipe_create(ctx: Ctx) -> Call:
    from tests.support.stub_operators import body

    _driver(ctx)
    return Call(
        "POST", R, json={"name": "humor-recipe", "body": body(("stub_drop_short", {"min_len": 8}))}
    )


def _native_registry(ctx: Ctx) -> Any:
    """The plan and validation routes read the NATIVE registry (``test_build_plan.py``)."""
    from src.operators import registry as registry_module
    from src.operators.registry import OperatorRegistry
    from src.services import operator_port

    native = OperatorRegistry.build(catalogues=(), entry_points=())
    ctx.monkeypatch.setattr(registry_module, "current", lambda: native)
    ctx.monkeypatch.setattr(operator_port, "_registry", native)
    return native


def _native_body(ctx: Ctx) -> dict[str, Any]:
    native = _native_registry(ctx)
    return {
        "format": "dw.recipe/v1",
        "steps": [
            {
                "operator": "cell_balancer",
                "version": native.current_version("cell_balancer"),
                "params": {"column": "label", "label_column": "label"},
            }
        ],
    }


async def _recipe_validate(ctx: Ctx) -> Call:
    return Call("POST", f"{R}/validate", json={"body": _native_body(ctx)})


async def _recipe_get(ctx: Ctx) -> Call:
    recipe = await _recipe(ctx)
    return Call("GET", f"{R}/{recipe['id']}")


async def _recipe_revise(ctx: Ctx) -> Call:
    from tests.support.stub_operators import body

    recipe = await _recipe(ctx)
    return Call(
        "POST",
        f"{R}/{recipe['id']}/revisions",
        json={"body": body(("stub_drop_short", {"min_len": 4}))},
    )


async def _recipe_clone(ctx: Ctx) -> Call:
    recipe = await _recipe(ctx)
    return Call(
        "POST", f"{R}/{recipe['id']}/clone", json={"name": "c", "description": "own purpose"}
    )


async def _recipe_archive(ctx: Ctx) -> Call:
    recipe = await _recipe(ctx)
    return Call("POST", f"{R}/{recipe['id']}/archive", json={})


# --- versions -----------------------------------------------------------------------------------


async def _version_build(ctx: Ctx) -> Call:
    from tests.support.version_fixtures import HUMOR_TRAIN, make_source

    _driver(ctx)
    source_id = make_source(ctx.data_dir, {"train": HUMOR_TRAIN})
    dataset_id = await _dataset(ctx)
    recipe = await _recipe(ctx)
    return Call(
        "POST",
        V,
        json={
            "dataset_id": dataset_id,
            "recipe_revision_id": recipe["head_revision_id"],
            "inputs": [{"kind": "source", "source_id": source_id}],
            "seed": 3,
        },
    )


async def _version_plan(ctx: Ctx) -> Call:
    from tests.support.version_fixtures import make_source

    rows = [
        {"text": f"a line of text number {i}", "label": "yes" if i % 2 else "no"} for i in range(40)
    ]
    source_id = make_source(ctx.data_dir, {"train": rows})
    dataset_id = await _dataset(ctx)
    recipe = await _recipe(ctx, name="native-recipe", body=_native_body(ctx), stubs=False)
    return Call(
        "POST",
        f"{V}/plan",
        json={
            "dataset_id": dataset_id,
            "recipe_revision_id": recipe["head_revision_id"],
            "inputs": [{"kind": "source", "source_id": source_id}],
        },
    )


async def _versions_list(ctx: Ctx) -> Call:
    await _built(ctx)
    return Call("GET", V)


def _on_built(suffix: str, **extra: Any) -> Any:
    async def build(ctx: Ctx) -> Call:
        version = await _built(ctx)
        return Call("GET", f"{V}/{version['id']}{suffix}", **extra)

    return build


async def _version_compare(ctx: Ctx) -> Call:
    first = await _built(ctx)
    second = await _built(ctx, key="built_again", seed=11)
    return Call("GET", f"{V}/{second['id']}/compare", params={"with": first["id"]})


async def _version_crosstab(ctx: Ctx) -> Call:
    from tests.support.gap_fixtures import split_version

    rows = [
        {"text": f"row {i}", "label": "yes" if i % 3 else "no", "kind": f"k{i % 2}"}
        for i in range(30)
    ]
    version_id = split_version(ctx.data_dir, {"train": rows[:20], "test": rows[20:]})
    return Call("GET", f"{V}/{version_id}/crosstab", params={"columns": ["label", "kind"]})


async def _version_wsp_partitions(ctx: Ctx) -> Call:
    """021's ``wsp-alpha`` built for real (``test_wsp_versions.alpha``): practice and held-out marks."""
    from src.core.celery_app import celery_app
    from src.operators import executor
    from src.operators import registry as registry_module
    from src.operators.native.fixtures import FIXTURE_OPERATORS
    from src.operators.native.registrations import PRODUCT_OPERATORS
    from src.operators.registry import OperatorRegistry
    from src.services import operator_port
    from src.workers import version_build_tasks
    from tests.integration.test_wsp_versions import alpha
    from tests.support.operator_build_driver import RealDriver

    reg = OperatorRegistry.build(
        native=(*PRODUCT_OPERATORS, *FIXTURE_OPERATORS), catalogues=(), entry_points=()
    )
    ctx.monkeypatch.setattr(operator_port, "_registry", reg)
    ctx.monkeypatch.setattr(registry_module, "_process", reg)
    drv = RealDriver(reg)
    ctx.monkeypatch.setattr(executor, "send_task", drv.record_step)
    ctx.monkeypatch.setattr(celery_app, "send_task", drv.send_task)
    ctx.monkeypatch.setattr(version_build_tasks, "_send_task", drv.send_task)
    ctx.monkeypatch.setattr(version_build_tasks, "emit", drv.emit)
    version_id = await alpha(ctx.http, drv, ctx.data_dir, "parts")
    return Call("GET", f"{V}/{version_id}/wsp-partitions")


async def _version_download_url(ctx: Ctx) -> Call:
    version = await _built(ctx)
    return Call(
        "POST",
        f"{V}/{version['id']}/splits/train/download-url",
        json={"columns": ["text"], "format": "jsonl"},
    )


async def _version_verify(ctx: Ctx) -> Call:
    version = await _built(ctx)
    return Call("POST", f"{V}/{version['id']}/verify-rebuild")


async def _version_delete(ctx: Ctx) -> Call:
    version = await _built(ctx)
    return Call("DELETE", f"{V}/{version['id']}", json={"reason": "superseded"})


async def _version_check(ctx: Ctx) -> Call:
    from tests.support.gap_fixtures import split_version

    _sent(ctx)
    roles = {"generation_run_id": "metadata", "genre": "metadata", "carrier_id": "metadata"}
    rows = [
        {
            "text": f"carrier text {i}",
            "carrier_id": f"c{i}",
            "generation_run_id": "gr_a",
            "genre": "g1",
        }
        for i in range(12)
    ]
    version_id = split_version(ctx.data_dir, {"train": rows}, roles=roles)
    return Call("POST", f"{V}/{version_id}/checks", json={"name": "check_carrier_ids"})


# --- curation reports ---------------------------------------------------------------------------


async def _audit_run(ctx: Ctx) -> Call:
    _stub_labeler(ctx)
    version_id = _pool_version(ctx, labelled=True)
    return Call("POST", f"{V}/{version_id}/shortcut-audit", json={})


async def _audit_read(ctx: Ctx) -> Call:
    version_id = await _audited(ctx)
    return Call("GET", f"{V}/{version_id}/shortcut-audit")


async def _audit_cells(ctx: Ctx) -> Call:
    version_id = await _audited(ctx)
    return Call(
        "GET",
        f"{V}/{version_id}/shortcut-audit/cells",
        params={"column": "format", "value": "joke", "label": "humorous"},
    )


async def _profile_run(ctx: Ctx) -> Call:
    version_id = _pool_version(ctx, held_out=True)
    return Call("POST", f"{V}/{version_id}/profile", json={"sample_size": 100})


async def _profile_read(ctx: Ctx) -> Call:
    version_id = await _reported(ctx, "profile", {"sample_size": 100})
    return Call("GET", f"{V}/{version_id}/profile")


async def _leakage_run(ctx: Ctx) -> Call:
    version_id = _leaky_version(ctx)
    return Call("POST", f"{V}/{version_id}/leakage", json={})


async def _leakage_read(ctx: Ctx) -> Call:
    version_id = await _reported(ctx, "leakage", {}, _leaky_version(ctx))
    return Call("GET", f"{V}/{version_id}/leakage")


async def _leakage_pairs(ctx: Ctx) -> Call:
    version_id = await _reported(ctx, "leakage", {}, _leaky_version(ctx))
    return Call("GET", f"{V}/{version_id}/leakage/pairs", params={"limit": 10})


async def _contamination_run(ctx: Ctx) -> Call:
    bench = _benchmark(ctx)
    version_id = _pool_version(ctx, held_out=True)
    return Call("POST", f"{V}/{version_id}/contamination", json={"benchmark_source_ids": [bench]})


async def _contamination_read(ctx: Ctx) -> Call:
    bench = _benchmark(ctx)
    version_id = await _reported(ctx, "contamination", {"benchmark_source_ids": [bench]})
    return Call("GET", f"{V}/{version_id}/contamination")


async def _trl_validation(ctx: Ctx) -> Call:
    version_id = _pool_version(ctx, held_out=True)
    return Call("POST", f"{V}/{version_id}/trl-validation", json={"target_type": "sft"})


async def _benchmarks(ctx: Ctx) -> Call:
    _benchmark(ctx)
    return Call("GET", "/api/v1/curation/benchmarks")


# --- exports ------------------------------------------------------------------------------------


async def _export_create(ctx: Ctx) -> Call:
    _publisher(ctx)
    version = await _built(ctx)
    return Call("POST", "/api/v1/exports", json={**CORPUS, "version_id": version["id"]})


async def _exports_list(ctx: Ctx) -> Call:
    await _exported(ctx)
    return Call("GET", "/api/v1/exports")


async def _export_get(ctx: Ctx) -> Call:
    export_id = await _exported(ctx)
    return Call("GET", f"/api/v1/exports/{export_id}")


# --- review queues ------------------------------------------------------------------------------


def _quiet_review(ctx: Ctx) -> None:
    from src.api.v1.endpoints import review as review_routes

    async def emit(room: str, event: str, payload: dict[str, Any]) -> None:
        return None

    ctx.monkeypatch.setattr(review_routes, "emit_to_room", emit)


async def _queue_create(ctx: Ctx) -> Call:
    from tests.support.calibration_fixtures import make_run, make_version, row_key

    rows = [{"text": f"row {i}", "grade": float(i % 4)} for i in range(30)]
    version = make_version(ctx.data_dir, rows)
    run = make_run(version, {row_key(r["text"]): (i % 10) / 10 + 0.05 for i, r in enumerate(rows)})
    return Call(
        "POST",
        "/api/v1/review-queues",
        json={"kind": "label_review", "label_run_id": run.id, "size": 5, "seed": 1},
    )


async def _queues_list(ctx: Ctx) -> Call:
    await _labelled_queue(ctx)
    return Call("GET", "/api/v1/review-queues")


async def _queue_get(ctx: Ctx) -> Call:
    queue = await _labelled_queue(ctx)
    return Call("GET", f"/api/v1/review-queues/{queue['id']}")


async def _queue_items(ctx: Ctx) -> Call:
    queue = await _labelled_queue(ctx)
    await ctx.http.post(
        f"/api/v1/review-items/{queue['item_ids'][0]}/decisions", json={"decision": "accept"}
    )
    return Call("GET", f"/api/v1/review-queues/{queue['id']}/items")


async def _queue_close(ctx: Ctx) -> Call:
    _quiet_review(ctx)
    queue = await _labelled_queue(ctx)
    return Call(
        "POST", f"/api/v1/review-queues/{queue['id']}/close", json={"reason": "measurement done"}
    )


async def _decision_create(ctx: Ctx) -> Call:
    queue = await _labelled_queue(ctx)
    return Call(
        "POST",
        f"/api/v1/review-items/{queue['item_ids'][0]}/decisions",
        json={"decision": "override", "override_label": "not_humorous", "reason": "flat"},
    )


async def _decisions_list(ctx: Ctx) -> Call:
    item_id = await _decided(ctx)
    return Call("GET", f"/api/v1/review-items/{item_id}/decisions")


CASES: list[Case] = [
    # datasets
    Case("GET /api/v1/datasets/meta", _datasets_meta),
    Case("GET /api/v1/datasets", _datasets_list),
    Case("POST /api/v1/datasets", _dataset_create),
    Case("GET /api/v1/datasets/{dataset_id}", _dataset_get),
    Case("PATCH /api/v1/datasets/{dataset_id}", _dataset_patch),
    Case("POST /api/v1/datasets/{dataset_id}/archive", _dataset_archive),
    Case("POST /api/v1/datasets/{dataset_id}/unarchive", _dataset_unarchive),
    # warning levels
    Case("GET /api/v1/datasets/{dataset_id}/shortcut-level", _dataset_level_get),
    Case("PUT /api/v1/datasets/{dataset_id}/shortcut-level", _dataset_level_put),
    Case("DELETE /api/v1/datasets/{dataset_id}/shortcut-level", _dataset_level_delete),
    Case("GET /api/v1/settings/shortcut-level", _global_level_get),
    Case("PUT /api/v1/settings/shortcut-level", _global_level_put),
    # model-family aliases (TD-027-1)
    Case("GET /api/v1/settings/model-families", _families_get),
    Case("PUT /api/v1/settings/model-families/{key}", _families_put),
    Case("DELETE /api/v1/settings/model-families/{key}", _families_delete),
    # recipes
    Case("GET /api/v1/recipes", _recipes_list),
    Case("POST /api/v1/recipes", _recipe_create),
    Case("POST /api/v1/recipes/validate", _recipe_validate),
    Case("GET /api/v1/recipes/{recipe_id}", _recipe_get),
    Case("POST /api/v1/recipes/{recipe_id}/revisions", _recipe_revise),
    Case("POST /api/v1/recipes/{recipe_id}/clone", _recipe_clone),
    Case("POST /api/v1/recipes/{recipe_id}/archive", _recipe_archive),
    # versions
    Case("POST /api/v1/versions", _version_build, statuses=(202,)),
    Case("POST /api/v1/versions/plan", _version_plan),
    Case("GET /api/v1/versions", _versions_list),
    Case("GET /api/v1/versions/{version_id}", _on_built("")),
    Case("GET /api/v1/versions/{version_id}/manifest", _on_built("/manifest")),
    Case("GET /api/v1/versions/{version_id}/rows", _on_built("/rows", params={"split": "train"})),
    Case(
        "GET /api/v1/versions/{version_id}/rows/history",
        _on_built("/rows/history", params={"q": "chicken"}),
    ),
    Case("GET /api/v1/versions/{version_id}/drop-log", _on_built("/drop-log")),
    Case("GET /api/v1/versions/{version_id}/events", _on_built("/events")),
    Case("GET /api/v1/versions/{version_id}/lineage", _on_built("/lineage")),
    Case("GET /api/v1/versions/{version_id}/compare", _version_compare),
    Case("GET /api/v1/versions/{version_id}/crosstab", _version_crosstab),
    Case("GET /api/v1/versions/{version_id}/wsp-partitions", _version_wsp_partitions),
    Case("POST /api/v1/versions/{version_id}/splits/{split}/download-url", _version_download_url),
    Case("POST /api/v1/versions/{version_id}/verify-rebuild", _version_verify, statuses=(202,)),
    Case("DELETE /api/v1/versions/{version_id}", _version_delete, statuses=(200,)),
    Case("POST /api/v1/versions/{version_id}/checks", _version_check, statuses=(202,)),
    # curation reports
    Case("POST /api/v1/versions/{version_id}/shortcut-audit", _audit_run),
    Case("GET /api/v1/versions/{version_id}/shortcut-audit", _audit_read),
    Case("GET /api/v1/versions/{version_id}/shortcut-audit/cells", _audit_cells),
    Case("POST /api/v1/versions/{version_id}/profile", _profile_run),
    Case("GET /api/v1/versions/{version_id}/profile", _profile_read),
    Case("POST /api/v1/versions/{version_id}/leakage", _leakage_run),
    Case("GET /api/v1/versions/{version_id}/leakage", _leakage_read),
    Case("GET /api/v1/versions/{version_id}/leakage/pairs", _leakage_pairs),
    Case("POST /api/v1/versions/{version_id}/contamination", _contamination_run),
    Case("GET /api/v1/versions/{version_id}/contamination", _contamination_read),
    Case("POST /api/v1/versions/{version_id}/trl-validation", _trl_validation),
    Case("GET /api/v1/curation/benchmarks", _benchmarks),
    # exports
    Case("POST /api/v1/exports", _export_create, statuses=(202,)),
    Case("GET /api/v1/exports", _exports_list),
    Case("GET /api/v1/exports/{export_id}", _export_get),
    # review queues
    Case("POST /api/v1/review-queues", _queue_create, statuses=(201,)),
    Case("GET /api/v1/review-queues", _queues_list),
    Case("GET /api/v1/review-queues/{queue_id}", _queue_get),
    Case("GET /api/v1/review-queues/{queue_id}/items", _queue_items),
    Case("POST /api/v1/review-queues/{queue_id}/close", _queue_close),
    Case("POST /api/v1/review-items/{item_id}/decisions", _decision_create, statuses=(201,)),
    Case("GET /api/v1/review-items/{item_id}/decisions", _decisions_list),
]

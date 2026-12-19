"""Called-route cases: sources_and_rules (023 FTASKS 6.x). See ``tests/support/called_routes/__init__.py``.

Sources, the licence table, calibration, code rules, operators, publishing, rule sets and validators.
Each builder reuses the setup the route's own tests use (named beside each helper).
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from src.core.database import sync_session_factory
from tests.support import db_factories
from tests.support.called_routes import Call, Case, Ctx
from tests.support.hf_mock import COLBERT, FakeLoader, HfMock, client_factory
from tests.support.source_fixtures import HfEnv
from tests.support.version_fixtures import HUMOR_TEST, HUMOR_TRAIN, BuildDriver, make_source

# --------------------------------------------------------------------------------------------
# Sources (tests/integration/test_routes_reachable_001.py, test_preview_route.py,
# test_hf_search_and_source_profile.py, test_agent_annotation_approval.py)
# --------------------------------------------------------------------------------------------


def _hf(ctx: Ctx) -> HfEnv:
    """``tests/support/source_fixtures.hf_env``: recorded Hub answers, Celery sends captured, a
    sent preview or search run in-process with the real task code."""
    from src.core.celery_app import celery_app
    from src.workers import source_tasks

    env = HfEnv(HfMock(), FakeLoader())
    ctx.monkeypatch.setattr(celery_app, "send_task", env.send_task)
    ctx.monkeypatch.setattr(source_tasks, "_client", client_factory(env.mock))
    ctx.monkeypatch.setattr(source_tasks, "LOADER", env.loader)
    ctx.monkeypatch.setattr(source_tasks, "emit", env.emit, raising=False)
    return env


def _db_source() -> str:
    with sync_session_factory()() as db:
        row = db_factories.source(db)
        db.commit()
        return row.id


def _file_source(ctx: Ctx) -> str:
    return make_source(ctx.data_dir, {"train": HUMOR_TRAIN, "test": HUMOR_TEST})


async def _delete_source(ctx: Ctx) -> Call:
    return Call("DELETE", f"/api/v1/sources/{_db_source()}", json={"reason": "no longer needed"})


async def _list_sources(ctx: Ctx) -> Call:
    _file_source(ctx)
    return Call("GET", "/api/v1/sources")


async def _sources_meta(ctx: Ctx) -> Call:
    return Call("GET", "/api/v1/sources/meta")


async def _get_source(ctx: Ctx) -> Call:
    return Call("GET", f"/api/v1/sources/{_file_source(ctx)}")


async def _source_rows(ctx: Ctx) -> Call:
    return Call(
        "GET", f"/api/v1/sources/{_file_source(ctx)}/rows", params={"split": "train", "limit": 5}
    )


async def _import_hf(ctx: Ctx) -> Call:
    _hf(ctx)
    return Call("POST", "/api/v1/sources/hf", json={"repo_id": COLBERT})


async def _preview_hf(ctx: Ctx) -> Call:
    _hf(ctx)
    return Call("POST", "/api/v1/sources/hf/preview", json={"repo_id": COLBERT})


HUB_SEARCH = [
    {
        "id": "ai4privacy/pii-masking",
        "downloads": 900,
        "likes": 40,
        "lastModified": "2026-01-01T00:00:00.000Z",
        "gated": False,
        "private": False,
        "tags": ["license:apache-2.0", "size_categories:100K<n<1M", "language:en"],
    },
    {"id": "someone/pii-small", "downloads": 12, "tags": ["license:mit"], "gated": "auto"},
]


async def _search_hf(ctx: Ctx) -> Call:
    _hf(ctx).mock.overrides["/api/datasets?"] = (200, HUB_SEARCH)
    return Call("POST", "/api/v1/sources/hf/search", json={"query": "pii"})


async def _index_source(ctx: Ctx) -> Call:
    _hf(ctx)
    return Call("POST", "/api/v1/sources/index", json={"rows": 10, "column": "n", "start": 5})


async def _upload_source(ctx: Ctx) -> Call:
    _hf(ctx)
    manifest = {"files": [{"name": "a.jsonl", "split": "train"}]}
    return Call(
        "POST",
        "/api/v1/sources/uploads",
        files={"files": ("a.jsonl", b'{"text": "one"}\n{"text": "two"}\n')},
        data={"manifest": json.dumps(manifest)},
    )


async def _upload_url(ctx: Ctx) -> Call:
    # G-3's signed upload (main 44fda38e): minting the URL is the route an MCP tool calls; the PUT
    # to it is ledger-exempt (the agent sends the file with curl), tests/integration/test_signed_upload.py.
    return Call(
        "POST", "/api/v1/sources/upload-url", json={"filename": "a.jsonl", "expected_bytes": 32}
    )


async def _annotate_source(ctx: Ctx) -> Call:
    return Call(
        "POST",
        f"/api/v1/sources/{_db_source()}/annotations",
        json={"kind": "terms", "redistribution": "permits", "reason": "terms read on the Hub"},
    )


async def _profile_source(ctx: Ctx) -> Call:
    return Call(
        "POST", f"/api/v1/sources/{_file_source(ctx)}/profile", json={"value_columns": ["label"]}
    )


# --------------------------------------------------------------------------------------------
# Publishing (tests/support/publish_fixtures.py; tests/integration/publishing/test_publish_fake_hub.py,
# test_publish_builds_and_checks.py)
# --------------------------------------------------------------------------------------------


def _publisher(ctx: Ctx) -> Any:
    """``version_fixtures.driver`` and ``publish_fixtures.publisher``: a real version build over the
    stub operators, the publish worker's real task bodies against :class:`FakeHub`."""
    from src.core.celery_app import celery_app
    from src.workers import publish_tasks, version_build_tasks
    from tests.support.fake_hub import FakeHub
    from tests.support.publish_fixtures import TOKEN, PublishDriver
    from tests.support.stub_operators import install_stubs

    if "publisher" in ctx.scratch:
        return ctx.scratch["publisher"]
    builds = BuildDriver(install_stubs(ctx.monkeypatch))
    ctx.monkeypatch.setattr(version_build_tasks, "_send_task", builds.send_task)
    ctx.monkeypatch.setattr(version_build_tasks, "emit", builds.emit)
    hub = FakeHub()
    hub.add_token(TOKEN)
    drv = PublishDriver(hub, builds)

    def send(name: str, args: list[Any] | None = None, **kwargs: Any) -> Any:
        if name.startswith("midataworks.publish."):
            return drv.send_task(name, args, **kwargs)
        return builds.send_task(name, args, **kwargs)

    ctx.monkeypatch.setattr(celery_app, "send_task", send)
    ctx.monkeypatch.setattr(publish_tasks, "emit", drv.emit)
    ctx.monkeypatch.setattr(publish_tasks, "HUB_API_FACTORY", hub.api)
    ctx.monkeypatch.setattr(publish_tasks, "_next_jobs", lambda: None)
    ctx.scratch["publisher"] = drv
    return drv


async def _built_version(ctx: Ctx) -> str:
    from tests.support.publish_fixtures import built_version

    drv = _publisher(ctx)
    return await built_version(ctx.http, drv.builds, ctx.data_dir)


async def _completed_build(ctx: Ctx) -> tuple[str, dict[str, Any]]:
    from tests.support.publish_fixtures import completed_build

    version_id = await _built_version(ctx)
    return version_id, await completed_build(ctx.http, _publisher(ctx), version_id)


async def _published(ctx: Ctx) -> dict[str, Any]:
    from tests.support.publish_fixtures import publish_and_run, store_token

    await store_token(ctx.http)
    version_id, build = await _completed_build(ctx)
    pub = await publish_and_run(ctx.http, _publisher(ctx), version_id, build["id"])
    assert pub["status"] == "published", pub
    return pub


async def _licence_table(ctx: Ctx) -> Call:
    return Call("GET", "/api/v1/licence-table")


async def _math_fix_reruns(ctx: Ctx) -> Call:
    return Call("GET", "/api/v1/math-fixes/reruns")


async def _thresholds(ctx: Ctx) -> Call:
    return Call("GET", "/api/v1/thresholds")


async def _start_build(ctx: Ctx) -> Call:
    version_id = await _built_version(ctx)
    return Call(
        "POST", f"/api/v1/versions/{version_id}/publish-builds", json={"label_column": "label"}
    )


async def _get_build(ctx: Ctx) -> Call:
    _, build = await _completed_build(ctx)
    return Call("GET", f"/api/v1/publish-builds/{build['id']}")


async def _start_checks(ctx: Ctx) -> Call:
    version_id, build = await _completed_build(ctx)
    return Call(
        "POST",
        f"/api/v1/versions/{version_id}/publish-checks",
        json={"build_id": build["id"], "repo_id": "mistudio/humor-test", "visibility": "public"},
    )


async def _get_check_run(ctx: Ctx) -> Call:
    version_id, build = await _completed_build(ctx)
    started = await ctx.http.post(
        f"/api/v1/versions/{version_id}/publish-checks",
        json={"build_id": build["id"], "repo_id": "mistudio/humor-test", "visibility": "public"},
    )
    assert started.status_code == 202, started.text
    _publisher(ctx).run_publish_tasks()
    return Call("GET", f"/api/v1/publish-check-runs/{started.json()['check_run_id']}")


async def _card_draft(ctx: Ctx) -> Call:
    version_id, build = await _completed_build(ctx)
    return Call(
        "GET",
        f"/api/v1/versions/{version_id}/card-draft",
        params={"repo_id": "mistudio/humor-test", "build_id": build["id"]},
    )


async def _handoff_manifest(ctx: Ctx) -> Call:
    version_id, _ = await _completed_build(ctx)
    return Call("GET", f"/api/v1/versions/{version_id}/handoff-manifest")


async def _create_publish(ctx: Ctx) -> Call:
    from tests.support.publish_fixtures import REPO, store_token

    await store_token(ctx.http)
    version_id, build = await _completed_build(ctx)
    return Call(
        "POST",
        "/api/v1/publishes",
        json={
            "version_id": version_id,
            "build_id": build["id"],
            "repo_id": REPO,
            "card_prose": "# Humor\n\nShort texts.",
        },
    )


async def _list_publishes(ctx: Ctx) -> Call:
    await _published(ctx)
    return Call("GET", "/api/v1/publishes")


async def _get_publish(ctx: Ctx) -> Call:
    return Call("GET", f"/api/v1/publishes/{(await _published(ctx))['id']}")


async def _republish_card(ctx: Ctx) -> Call:
    pub = await _published(ctx)
    return Call(
        "POST",
        f"/api/v1/publishes/{pub['id']}/card",
        json={"card_prose": "# Humor\n\nBetter words."},
    )


async def _reverify(ctx: Ctx) -> Call:
    return Call("POST", f"/api/v1/publishes/{(await _published(ctx))['id']}/reverify")


# --------------------------------------------------------------------------------------------
# Rule sets and validators (tests/integration/rules/conftest.py, test_rule_set_purge_clone.py,
# tests/unit/rules/test_validator_routes.py)
# --------------------------------------------------------------------------------------------

RS = "/api/v1/rule-sets"
BEHAVIOURS = Path(__file__).resolve().parents[2] / "fixtures" / "behaviours"


def _rule_set_document(behaviour: str = "fixture-beta") -> dict[str, Any]:
    data: dict[str, Any] = json.loads((BEHAVIOURS / behaviour / "rule_set.json").read_text())
    return copy.deepcopy(data)


def _standalone(ctx: Ctx) -> None:
    """Both sibling URLs unset, as the 016 and 018 integration tests run."""
    from src.core.config import get_settings

    ctx.monkeypatch.setattr(get_settings(), "millm_base_url", None)
    ctx.monkeypatch.setattr(get_settings(), "mistudio_base_url", None)


async def _saved_rule_set(ctx: Ctx) -> dict[str, Any]:
    _standalone(ctx)
    response = await ctx.http.post(RS, json={"document": _rule_set_document()})
    assert response.status_code == 201, response.text
    out: dict[str, Any] = response.json()
    return out


async def _save_rule_set(ctx: Ctx) -> Call:
    _standalone(ctx)
    return Call("POST", RS, json={"document": _rule_set_document()})


async def _list_rule_sets(ctx: Ctx) -> Call:
    await _saved_rule_set(ctx)
    return Call("GET", RS)


async def _get_rule_set(ctx: Ctx) -> Call:
    return Call("GET", f"{RS}/{(await _saved_rule_set(ctx))['name']}")


CLONE = {
    "new_name": "beta-clone",
    "new_behaviour_key": "fixture-alpha",
    "substitutions": [{"pointer": "/description", "value": "A clone."}],
}


async def _clone_rule_set(ctx: Ctx) -> Call:
    return Call("POST", f"{RS}/{(await _saved_rule_set(ctx))['name']}/clone", json=CLONE)


async def _rule_set_difference(ctx: Ctx) -> Call:
    name = (await _saved_rule_set(ctx))["name"]
    cloned = await ctx.http.post(f"{RS}/{name}/clone", json=CLONE)
    assert cloned.status_code == 201, cloned.text
    return Call("GET", f"{RS}/difference", params={"a": f"{name}@1", "b": "beta-clone@1"})


async def _validate_rule_set(ctx: Ctx) -> Call:
    _standalone(ctx)
    return Call("POST", f"{RS}/validate", json={"document": _rule_set_document()})


async def _preview_rule_set(ctx: Ctx) -> Call:
    _standalone(ctx)
    return Call(
        "POST",
        f"{RS}/preview",
        json={"text": "zantimere and quorbish", "document": _rule_set_document()},
    )


async def _archive_rule_set(ctx: Ctx) -> Call:
    name = (await _saved_rule_set(ctx))["name"]
    return Call("POST", f"{RS}/{name}/archive", json={"reason": "superseded"})


async def _unarchive_rule_set(ctx: Ctx) -> Call:
    name = (await _saved_rule_set(ctx))["name"]
    archived = await ctx.http.post(f"{RS}/{name}/archive", json={"reason": "superseded"})
    assert archived.status_code == 200, archived.text
    return Call("POST", f"{RS}/{name}/unarchive", json={"reason": "needed again"})


async def _list_validators(ctx: Ctx) -> Call:
    return Call("GET", "/api/v1/validators")


async def _get_validator(ctx: Ctx) -> Call:
    return Call("GET", "/api/v1/validators/luhn/versions/1")


# --------------------------------------------------------------------------------------------
# Code rules (tests/integration/code_rules/conftest.py, test_list_get.py, test_dry_run.py)
# --------------------------------------------------------------------------------------------

CR = "/api/v1/code-rules"
CODE_RULE = "fixture-gamma"


def _code_rules_on(ctx: Ctx) -> None:
    """Standalone with code rules switched on, a Redis rate window of the case's own, and the
    recording fake runner behind the real clients (``fake_runner.installed``, restored by
    ``monkeypatch`` so it outlives the builder)."""
    import uuid

    import httpx

    from src.clients.runner_client import AsyncRunnerClient, RunnerClient
    from src.core.config import get_settings
    from src.services.code_rules import limiter, limits
    from tests.support import code_rule_fixtures as fx
    from tests.support.fake_runner import FakeRunner

    _standalone(ctx)
    ctx.monkeypatch.setattr(get_settings(), "code_rules_enabled", True)
    ctx.monkeypatch.setattr(limiter, "KEY", f"dw:test:{uuid.uuid4().hex}:{{minute}}")
    fake = FakeRunner(fx.twins_by_hash())

    async def no_wait(_: float) -> None:
        return None

    ctx.monkeypatch.setattr(
        limits,
        "_async_factory",
        lambda: AsyncRunnerClient(
            "http://fake-runner:8080",
            budget_s=0.2,
            transport=httpx.MockTransport(fake),
            sleep=no_wait,
        ),
    )
    ctx.monkeypatch.setattr(
        limits,
        "_sync_factory",
        lambda: RunnerClient(
            "http://fake-runner:8080",
            budget_s=0.2,
            transport=httpx.MockTransport(fake),
            sleep=lambda _s: None,
        ),
    )


async def _saved_code_rule(ctx: Ctx) -> dict[str, Any]:
    from tests.support import code_rule_fixtures as fx

    _code_rules_on(ctx)
    response = await ctx.http.post(CR, json=fx.save_body(CODE_RULE))
    assert response.status_code == 201, response.text
    out: dict[str, Any] = response.json()
    return out


async def _save_code_rule(ctx: Ctx) -> Call:
    from tests.support import code_rule_fixtures as fx

    _code_rules_on(ctx)
    return Call("POST", CR, json=fx.save_body(CODE_RULE))


async def _list_code_rules(ctx: Ctx) -> Call:
    await _saved_code_rule(ctx)
    return Call("GET", CR)


async def _get_code_rule(ctx: Ctx) -> Call:
    return Call("GET", f"{CR}/{(await _saved_code_rule(ctx))['name']}/versions/1")


async def _test_code_rule(ctx: Ctx) -> Call:
    from tests.support import code_rule_fixtures as fx

    _code_rules_on(ctx)
    f = fx.fixture(CODE_RULE)
    return Call(
        "POST",
        f"{CR}/test",
        json={
            "document": f["document"],
            "cases": f["cases"],
            "texts": ["12 and 3"],
            "params": {"sums": [3]},
        },
    )


async def _archive_code_rule(ctx: Ctx) -> Call:
    name = (await _saved_code_rule(ctx))["name"]
    return Call("POST", f"{CR}/{name}/archive", json={"reason": "done"})


async def _unarchive_code_rule(ctx: Ctx) -> Call:
    name = (await _saved_code_rule(ctx))["name"]
    archived = await ctx.http.post(f"{CR}/{name}/archive", json={"reason": "done"})
    assert archived.status_code == 200, archived.text
    return Call("POST", f"{CR}/{name}/unarchive", json={"reason": "needed again"})


# --------------------------------------------------------------------------------------------
# Operators: the production registry (tests/integration/operators/test_api_operators.py,
# test_preview_from_source.py run the real preview task body in-process)
# --------------------------------------------------------------------------------------------

OPS = "/api/v1/operators"
OPERATOR = "length_band"
OPERATOR_VERSION = "1.0.0"


def _inline_previews(ctx: Ctx) -> None:
    from src.api.v1.endpoints import operators as endpoint
    from src.operators import preview

    ctx.monkeypatch.setattr(endpoint, "send_preview", lambda req, entry: preview.run_request(req))


def _preview_body(ctx: Ctx) -> dict[str, Any]:
    _inline_previews(ctx)
    source = make_source(ctx.data_dir, {"train": HUMOR_TRAIN})
    return {"params": {"min_length": 20}, "input": {"source_id": source}, "seed": 4}


async def _list_operators(ctx: Ctx) -> Call:
    return Call("GET", OPS, params={"limit": 200})


async def _allowlist(ctx: Ctx) -> Call:
    return Call("GET", f"{OPS}/allowlist")


async def _operator_versions(ctx: Ctx) -> Call:
    return Call("GET", f"{OPS}/{OPERATOR}")


async def _operator(ctx: Ctx) -> Call:
    return Call("GET", f"{OPS}/{OPERATOR}/{OPERATOR_VERSION}")


async def _validate_operator(ctx: Ctx) -> Call:
    return Call(
        "POST",
        f"{OPS}/{OPERATOR}/{OPERATOR_VERSION}/validate",
        json={"params": {"min_length": 3, "unit": "words"}},
    )


async def _upgrade_plan(ctx: Ctx) -> Call:
    steps = [
        {"operator": OPERATOR, "version": "0.9.0", "params": {"min_length": 3}},
        {"operator": "ghost", "version": "1", "params": {}},
    ]
    return Call(
        "POST",
        f"{OPS}/upgrade-plan",
        json={"recipe_body": {"format": "dw.recipe/v1", "steps": steps}},
    )


async def _preview_operator(ctx: Ctx) -> Call:
    return Call("POST", f"{OPS}/{OPERATOR}/{OPERATOR_VERSION}/preview", json=_preview_body(ctx))


async def _operator_statistics(ctx: Ctx) -> Call:
    return Call("POST", f"{OPS}/{OPERATOR}/{OPERATOR_VERSION}/statistics", json=_preview_body(ctx))


async def _stored_preview(ctx: Ctx) -> Call:
    done = await ctx.http.post(
        f"{OPS}/{OPERATOR}/{OPERATOR_VERSION}/preview", json=_preview_body(ctx)
    )
    assert done.status_code == 200, done.text
    return Call("GET", f"{OPS}/previews/{done.json()['preview_id']}")


# --------------------------------------------------------------------------------------------
# Calibration (tests/support/calibration_fixtures.py; tests/integration/calibration/
# test_compute_job.py, test_set_import.py, test_set_from_review.py, test_status_and_targets.py,
# test_label_agreement.py)
# --------------------------------------------------------------------------------------------


def _calibration_runner(ctx: Ctx) -> Any:
    """``calibration_fixtures.runner``: the queued job runs in-process through the real task."""
    from src.services.calibration import record_service
    from src.workers import calibration_tasks
    from tests.support.calibration_fixtures import Runner

    r = Runner()
    ctx.monkeypatch.setattr(record_service, "_dispatch", lambda: [])
    ctx.monkeypatch.setattr(calibration_tasks, "emit", r.emit)
    ctx.monkeypatch.setattr(calibration_tasks, "_next_jobs", lambda: None)
    return r


def _humor_version(ctx: Ctx) -> tuple[str, list[dict[str, Any]]]:
    from tests.support.calibration_fixtures import humor_rows, make_version

    rows = humor_rows(160)
    return make_version(ctx.data_dir, rows), rows


def _set_body(version_id: str) -> dict[str, Any]:
    from tests.support.calibration_fixtures import LABELS, MAPPING, QUESTION

    return {"version_id": version_id, "question": QUESTION, "label_set": LABELS, "mapping": MAPPING}


async def _imported_set(ctx: Ctx, version_id: str) -> str:
    response = await ctx.http.post("/api/v1/calibration-sets/import", json=_set_body(version_id))
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


async def _record(ctx: Ctx) -> tuple[str, Any]:
    """A computed calibration record and its label run."""
    from tests.support.calibration_fixtures import humor_scores, make_run

    runner = _calibration_runner(ctx)
    version_id, rows = _humor_version(ctx)
    set_id = await _imported_set(ctx, version_id)
    run = make_run(version_id, humor_scores(rows))
    started = await ctx.http.post(
        "/api/v1/calibration-records", json={"label_run_id": run.id, "calibration_set_id": set_id}
    )
    assert started.status_code == 202, started.text
    result = runner.run(started.json()["job_id"])
    assert result["status"] == "completed", result
    return str(result["record_id"]), run


async def _preview_calibration_set(ctx: Ctx) -> Call:
    version_id, _ = _humor_version(ctx)
    return Call("POST", "/api/v1/calibration-sets/preview", json=_set_body(version_id))


async def _import_calibration_set(ctx: Ctx) -> Call:
    version_id, _ = _humor_version(ctx)
    return Call("POST", "/api/v1/calibration-sets/import", json=_set_body(version_id))


async def _calibration_set_from_review(ctx: Ctx) -> Call:
    from tests.support.calibration_fixtures import (
        LABELS,
        QUESTION,
        make_run,
        make_version,
        row_key,
    )

    rows = [{"text": f"t{i}"} for i in range(40)]
    version_id = make_version(ctx.data_dir, rows)
    run = make_run(version_id, {row_key(r["text"]): 0.5 for r in rows})
    queue = await ctx.http.post(
        "/api/v1/review-queues",
        json={
            "kind": "calibration_labeling",
            "version_id": version_id,
            "question": QUESTION,
            "label_set": LABELS,
            "size": 12,
            "seed": 4,
            "label_run_id": run.id,
        },
    )
    assert queue.status_code == 201, queue.text
    queue_id = queue.json()["id"]
    page = (await ctx.http.get(f"/api/v1/review-queues/{queue_id}/items")).json()["items"]
    for n, item in enumerate(page[:6]):
        decided = await ctx.http.post(
            f"/api/v1/review-items/{item['id']}/decisions",
            json={"decision": "override", "override_label": LABELS[n % 2]},
        )
        assert decided.status_code == 201, decided.text
    return Call("POST", "/api/v1/calibration-sets/from-review", json={"queue_id": queue_id})


async def _list_calibration_sets(ctx: Ctx) -> Call:
    version_id, _ = _humor_version(ctx)
    await _imported_set(ctx, version_id)
    return Call("GET", "/api/v1/calibration-sets", params={"version_id": version_id})


async def _get_calibration_set(ctx: Ctx) -> Call:
    version_id, _ = _humor_version(ctx)
    return Call("GET", f"/api/v1/calibration-sets/{await _imported_set(ctx, version_id)}")


async def _calibration_label_agreement(ctx: Ctx) -> Call:
    from tests.support.gap_fixtures import calibration_set, row_key, split_version

    rows: list[dict[str, Any]] = [
        {"text": f"row {i}", "deployed_truth": i % 2 == 0, "kind": "pos" if i % 3 else "neg"}
        for i in range(24)
    ]
    version_id = split_version(ctx.data_dir, {"train": rows[::2], "test": rows[1::2]})
    answers: dict[str, str | None] = {
        row_key(str(r["text"])): ("presented" if i % 4 else "not_presented")
        for i, r in enumerate(rows)
    }
    set_id = calibration_set(version_id, answers, label_set=("presented", "not_presented"))
    return Call(
        "POST",
        f"/api/v1/calibration-sets/{set_id}/label-agreement",
        json={
            "version_id": version_id,
            "label_column": "deployed_truth",
            "positive_value": "true",
            "by": ["kind"],
        },
    )


async def _compute_calibration_record(ctx: Ctx) -> Call:
    from tests.support.calibration_fixtures import humor_scores, make_run

    _calibration_runner(ctx)
    version_id, rows = _humor_version(ctx)
    set_id = await _imported_set(ctx, version_id)
    run = make_run(version_id, humor_scores(rows))
    return Call(
        "POST",
        "/api/v1/calibration-records",
        json={"label_run_id": run.id, "calibration_set_id": set_id},
    )


async def _list_calibration_records(ctx: Ctx) -> Call:
    await _record(ctx)
    return Call("GET", "/api/v1/calibration-records")


async def _get_calibration_record(ctx: Ctx) -> Call:
    record_id, _ = await _record(ctx)
    return Call("GET", f"/api/v1/calibration-records/{record_id}")


async def _calibration_status(ctx: Ctx) -> Call:
    _, run = await _record(ctx)
    return Call("GET", "/api/v1/calibration-status", params={"labeler": run.labeler_identity_hash})


async def _get_calibration_targets(ctx: Ctx) -> Call:
    from tests.support.calibration_fixtures import QUESTION

    put = await ctx.http.put(
        "/api/v1/calibration-targets", json={"question": QUESTION, "target": 0.6}
    )
    assert put.status_code == 201, put.text
    return Call("GET", "/api/v1/calibration-targets", params={"question": QUESTION})


async def _set_calibration_target(ctx: Ctx) -> Call:
    from tests.support.calibration_fixtures import QUESTION

    return Call("PUT", "/api/v1/calibration-targets", json={"question": QUESTION, "target": 0.6})


#: Each case's one answer: an operator call, so a gated route answers its success, never the pending
#: ``202`` (a gate firing for the operator turns the case red); a job route answers ``202`` accepted.
OK, CREATED, ACCEPTED = (200,), (201,), (202,)

CASES: list[Case] = [
    Case("DELETE /api/v1/sources/{source_id}", _delete_source, OK),
    Case("GET /api/v1/sources", _list_sources, OK),
    Case("GET /api/v1/sources/meta", _sources_meta, OK),
    Case("GET /api/v1/sources/{source_id}", _get_source, OK),
    Case("GET /api/v1/sources/{source_id}/rows", _source_rows, OK),
    Case("POST /api/v1/sources/hf", _import_hf, ACCEPTED),
    Case("POST /api/v1/sources/hf/preview", _preview_hf, OK),
    Case("POST /api/v1/sources/hf/search", _search_hf, OK),
    Case("POST /api/v1/sources/index", _index_source, ACCEPTED),
    Case("POST /api/v1/sources/uploads", _upload_source, ACCEPTED),
    Case("POST /api/v1/sources/upload-url", _upload_url, CREATED),
    Case("POST /api/v1/sources/{source_id}/annotations", _annotate_source, CREATED),
    Case("POST /api/v1/sources/{source_id}/profile", _profile_source, OK),
    Case("GET /api/v1/licence-table", _licence_table, OK),
    # 027 FR-027.24, .25
    Case("GET /api/v1/math-fixes/reruns", _math_fix_reruns, OK),
    Case("GET /api/v1/thresholds", _thresholds, OK),
    Case("POST /api/v1/versions/{version_id}/publish-builds", _start_build, ACCEPTED),
    Case("GET /api/v1/publish-builds/{build_id}", _get_build, OK),
    Case("POST /api/v1/versions/{version_id}/publish-checks", _start_checks, ACCEPTED),
    Case("GET /api/v1/publish-check-runs/{check_run_id}", _get_check_run, OK),
    Case("GET /api/v1/versions/{version_id}/card-draft", _card_draft, OK),
    Case("GET /api/v1/versions/{version_id}/handoff-manifest", _handoff_manifest, OK),
    Case("POST /api/v1/publishes", _create_publish, CREATED),
    Case("GET /api/v1/publishes", _list_publishes, OK),
    Case("GET /api/v1/publishes/{publish_id}", _get_publish, OK),
    Case("POST /api/v1/publishes/{publish_id}/card", _republish_card, CREATED),
    Case("POST /api/v1/publishes/{publish_id}/reverify", _reverify, ACCEPTED),
    Case("POST /api/v1/rule-sets", _save_rule_set, CREATED),
    Case("GET /api/v1/rule-sets", _list_rule_sets, OK),
    Case("GET /api/v1/rule-sets/{name}", _get_rule_set, OK),
    Case("POST /api/v1/rule-sets/{name}/clone", _clone_rule_set, CREATED),
    Case("GET /api/v1/rule-sets/difference", _rule_set_difference, OK),
    Case("POST /api/v1/rule-sets/validate", _validate_rule_set, OK),
    Case("POST /api/v1/rule-sets/preview", _preview_rule_set, OK),
    Case("POST /api/v1/rule-sets/{name}/archive", _archive_rule_set, OK),
    Case("POST /api/v1/rule-sets/{name}/unarchive", _unarchive_rule_set, OK),
    Case("GET /api/v1/validators", _list_validators, OK),
    Case("GET /api/v1/validators/{validator_id}/versions/{version}", _get_validator, OK),
    Case("POST /api/v1/code-rules", _save_code_rule, CREATED),
    Case("GET /api/v1/code-rules", _list_code_rules, OK),
    Case("GET /api/v1/code-rules/{name}/versions/{version}", _get_code_rule, OK),
    Case("POST /api/v1/code-rules/test", _test_code_rule, OK),
    Case("POST /api/v1/code-rules/{name}/archive", _archive_code_rule, OK),
    Case("POST /api/v1/code-rules/{name}/unarchive", _unarchive_code_rule, OK),
    Case("GET /api/v1/operators", _list_operators, OK),
    Case("GET /api/v1/operators/allowlist", _allowlist, OK),
    Case("GET /api/v1/operators/{name}", _operator_versions, OK),
    Case("GET /api/v1/operators/{name}/{version}", _operator, OK),
    Case("POST /api/v1/operators/{name}/{version}/validate", _validate_operator, OK),
    Case("POST /api/v1/operators/upgrade-plan", _upgrade_plan, OK),
    Case("POST /api/v1/operators/{name}/{version}/preview", _preview_operator, OK),
    Case("POST /api/v1/operators/{name}/{version}/statistics", _operator_statistics, OK),
    Case("GET /api/v1/operators/previews/{preview_id}", _stored_preview, OK),
    Case("POST /api/v1/calibration-sets/preview", _preview_calibration_set, OK),
    Case("POST /api/v1/calibration-sets/import", _import_calibration_set, CREATED),
    Case("POST /api/v1/calibration-sets/from-review", _calibration_set_from_review, CREATED),
    Case("GET /api/v1/calibration-sets", _list_calibration_sets, OK),
    Case("GET /api/v1/calibration-sets/{set_id}", _get_calibration_set, OK),
    Case(
        "POST /api/v1/calibration-sets/{set_id}/label-agreement",
        _calibration_label_agreement,
        OK,
    ),
    Case("POST /api/v1/calibration-records", _compute_calibration_record, ACCEPTED),
    Case("GET /api/v1/calibration-records", _list_calibration_records, OK),
    Case("GET /api/v1/calibration-records/{record_id}", _get_calibration_record, OK),
    Case("GET /api/v1/calibration-status", _calibration_status, OK),
    Case("GET /api/v1/calibration-targets", _get_calibration_targets, OK),
    Case("PUT /api/v1/calibration-targets", _set_calibration_target, CREATED),
]

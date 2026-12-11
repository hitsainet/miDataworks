"""Called-route cases of the J-Lens routes (feature 026; FTASKS 9.4, 9.5).

The fitting version carries a stored fit-corpus mark (``make_version(split_marks=...)``); the send
reads a publish (``publish_service.latest_published`` patched to a published row) and the fake
miWorkbench, so the route's own order and answer are exercised without a Hub round trip.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from tests.support.called_routes import Call, Case, Ctx

J = "/api/v1/jlens"
MODEL = "meta-llama/Llama-3.1-8B"


def _mark(overlap_with: list[str]) -> dict[str, Any]:
    return {
        "set_kind": "fit_corpus",
        "model_id": MODEL,
        "subject_model": None,
        "n": 3,
        "min_chars": 1,
        "max_chars": 200,
        "seed": 0,
        "unit": "characters",
        "origin_counts": {"baseline": 3, "concept": 0},
        "concept_share_cap": 0.1,
        "reference": True,
        "band_basis": None,
        "overlap_with": overlap_with,
    }


def _versions(ctx: Ctx) -> tuple[str, str]:
    if "jlens" in ctx.scratch:
        return ctx.scratch["jlens"]  # type: ignore[no-any-return]
    from src.core.database import sync_session_factory
    from tests.fixtures.humor_pool import with_system_columns
    from tests.support.curation_fixtures import make_version

    roles = {"text": "content"}
    with sync_session_factory()() as db:
        ev = str(
            make_version(
                db,
                with_system_columns(
                    [{"text": "fitting row number one"}, {"text": "an evaluation row"}]
                ),
                roles,
            ).id
        )
        rows = [{"text": t} for t in ("fitting row number one", "b c d", "e f")]
        fit = str(
            make_version(
                db,
                with_system_columns(rows, split="fit"),
                roles,
                split_marks={"fit": _mark([ev])},
            ).id
        )
    ctx.scratch["jlens"] = (fit, ev)
    return fit, ev


async def _overlap_run(ctx: Ctx) -> Call:
    fit, ev = _versions(ctx)
    return Call("POST", f"{J}/overlap", json={"fit_version_id": fit, "eval_version_ids": [ev]})


async def _overlap_read(ctx: Ctx) -> Call:
    fit, ev = _versions(ctx)
    await ctx.http.post(f"{J}/overlap", json={"fit_version_id": fit, "eval_version_ids": [ev]})
    return Call("GET", f"{J}/overlap", params={"fit_version_id": fit})


async def _sets(ctx: Ctx) -> Call:
    _versions(ctx)
    return Call("GET", f"{J}/sets", params={"model_id": MODEL, "page": 1, "limit": 50})


async def _set(ctx: Ctx) -> Call:
    fit, ev = _versions(ctx)
    await ctx.http.post(f"{J}/overlap", json={"fit_version_id": fit, "eval_version_ids": [ev]})
    return Call("GET", f"{J}/sets/{fit}")


async def _send(ctx: Ctx) -> Call:
    from src.clients import miworkbench_client
    from src.core.config import get_settings
    from src.services.publishing import publish_service
    from tests.support.fake_miworkbench import BASE, FakeMiWorkbench

    fit, _ = _versions(ctx)
    fake = FakeMiWorkbench(serves_revision=True)
    ctx.monkeypatch.setattr(miworkbench_client, "TRANSPORT", fake.transport())
    ctx.monkeypatch.setattr(get_settings(), "mistudio_base_url", BASE)
    ctx.monkeypatch.setattr(
        publish_service,
        "latest_published",
        lambda session, version_id: SimpleNamespace(repo_id="org/fit-corpus", commit="a" * 40),
    )
    return Call("POST", f"{J}/sets/{fit}/send")


def _native(ctx: Ctx) -> None:
    """The production native operators (the plan validates the seed's steps against them) and a
    broker that records instead of sending (the build is only started)."""
    from src.core.celery_app import celery_app
    from src.operators import registry as registry_module
    from src.operators.registry import OperatorRegistry
    from src.services import operator_port
    from src.workers import version_build_tasks

    reg = OperatorRegistry.build(catalogues=(), entry_points=())
    ctx.monkeypatch.setattr(registry_module, "_process", reg)
    ctx.monkeypatch.setattr(operator_port, "_registry", reg)
    ctx.monkeypatch.setattr(celery_app, "send_task", lambda *a, **k: None)
    ctx.monkeypatch.setattr(version_build_tasks, "_send_task", lambda *a, **k: None)


def _fit_inputs(ctx: Ctx) -> list[dict[str, Any]]:
    from tests.support.version_fixtures import make_source

    rows = [{"text": f"row {i} " + "fitting corpus text " * 25} for i in range(120)]
    return [{"kind": "source", "source_id": make_source(ctx.data_dir, {"train": rows})}]


async def _fit_plan(ctx: Ctx) -> Call:
    _native(ctx)
    return Call(
        "POST", f"{J}/fit-corpus/plan", json={"model_id": MODEL, "inputs": _fit_inputs(ctx)}
    )


async def _fit_build(ctx: Ctx) -> Call:
    _native(ctx)
    ds = await ctx.http.post("/api/v1/datasets", json={"name": "fit", "target_type": "untyped"})
    return Call(
        "POST",
        f"{J}/fit-corpus",
        json={
            "model_id": MODEL,
            "inputs": _fit_inputs(ctx),
            "n": 100,
            "dataset_id": ds.json()["id"],
        },
    )


CASES = [
    Case("POST /api/v1/jlens/overlap", _overlap_run),
    Case("GET /api/v1/jlens/overlap", _overlap_read),
    Case("GET /api/v1/jlens/sets", _sets),
    Case("GET /api/v1/jlens/sets/{version_id}", _set),
    Case("POST /api/v1/jlens/sets/{version_id}/send", _send),
    Case("POST /api/v1/jlens/fit-corpus/plan", _fit_plan),
    Case("POST /api/v1/jlens/fit-corpus", _fit_build),
]

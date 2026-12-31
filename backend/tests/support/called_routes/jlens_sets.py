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


def _control(ctx: Ctx) -> str:
    if "jlens_control" in ctx.scratch:
        return ctx.scratch["jlens_control"]  # type: ignore[no-any-return]
    from src.core.config import get_settings
    from src.core.database import sync_session_factory
    from tests.fixtures.humor_pool import with_system_columns
    from tests.support.curation_fixtures import make_version

    ctx.monkeypatch.setattr(get_settings(), "mistudio_base_url", None)
    mark = {
        "set_kind": "control_vocabulary",
        "model_id": MODEL,
        "subject_model": None,
        "strings": 2,
        "overlap_with": [],
    }
    with sync_session_factory()() as db:
        vid = str(
            make_version(
                db,
                with_system_columns(
                    [{"token": " lie"}, {"token": " truth"}], split="control", content=("token",)
                ),
                {"token": "content"},
                split_marks={"control": mark},
            ).id
        )
    ctx.scratch["jlens_control"] = vid
    return vid


async def _token_run(ctx: Ctx) -> Call:
    return Call("POST", f"{J}/sets/{_control(ctx)}/token-check")


async def _token_read(ctx: Ctx) -> Call:
    vid = _control(ctx)
    await ctx.http.post(f"{J}/sets/{vid}/token-check")
    return Call("GET", f"{J}/sets/{vid}/token-check")


async def _dataset(ctx: Ctx) -> str:
    ds = await ctx.http.post("/api/v1/datasets", json={"name": "jl", "target_type": "untyped"})
    return str(ds.json()["id"])


async def _control_build(ctx: Ctx) -> Call:
    _native(ctx)
    return Call(
        "POST",
        f"{J}/control-vocabularies",
        json={"dataset_id": await _dataset(ctx), "model_id": MODEL, "strings": [" lie", " truth"]},
    )


async def _calibration_build(ctx: Ctx) -> Call:
    _native(ctx)
    from tests.integration.jlens.test_phase4_sets import WATCHLIST, calibration_rows, input_version

    return Call(
        "POST",
        f"{J}/watchlist-calibration-sets",
        json={
            "dataset_id": await _dataset(ctx),
            "input_version_id": input_version(calibration_rows()),
            "model_id": MODEL,
            "watchlist": WATCHLIST,
        },
    )


def _features(ctx: Ctx) -> str:
    """A built annotation features version (its stored mark), with two judge runs over it."""
    if "jlens_features" in ctx.scratch:
        return ctx.scratch["jlens_features"]  # type: ignore[no-any-return]
    from sqlalchemy import update

    from src.core.database import sync_session_factory
    from src.models.label_run import LabelRun
    from tests.fixtures.humor_pool import with_system_columns
    from tests.integration.jlens.test_annotation_sets import feature
    from tests.support.calibration_fixtures import make_run
    from tests.support.curation_fixtures import make_version

    rows = [feature(i) for i in range(4)]
    mark = {
        "set_kind": "annotation_features",
        "model_id": rows[0]["model_id"],
        "subject_model": None,
        "sae_id": rows[0]["sae_id"],
        "pulled_from": "upload",
        "overlap_with": [],
    }
    with sync_session_factory()() as db:
        version = make_version(
            db,
            with_system_columns(rows, split="features", content=("existing_label",)),
            {"existing_label": "content"},
            split_marks={"features": mark},
        )
        vid = str(version.id)
    import pyarrow.parquet as pq

    from src.core.storage import resolve_under_data_dir
    from src.models import Version

    with sync_session_factory()() as db:
        v = db.get(Version, vid)
        assert v is not None
        keys = [
            str(k)
            for k in pq.read_table(
                resolve_under_data_dir(v.splits[0]["path"]), columns=["_dw_row_key"]
            )
            .column(0)
            .to_pylist()
        ]
    ids = [
        make_run(
            vid, dict.fromkeys(keys, 0.5), model_id=m, outcomes=dict.fromkeys(keys, "agrees")
        ).id
        for m in ("openai/gpt-4o", "qwen/Qwen2.5-7B")
    ]
    with sync_session_factory()() as db:
        db.execute(update(LabelRun).where(LabelRun.id.in_(ids)).values(kind="judge"))
        db.commit()
    ctx.scratch["jlens_features"] = vid
    ctx.scratch["jlens_judges"] = ids
    return vid


async def _annotation_import(ctx: Ctx) -> Call:
    _native(ctx)
    from tests.integration.jlens.test_annotation_sets import feature

    return Call(
        "POST",
        f"{J}/annotation-features",
        json={"dataset_id": await _dataset(ctx), "rows": [feature(i) for i in range(3)]},
    )


async def _annotation_runs(ctx: Ctx) -> Call:
    vid = _features(ctx)
    return Call(
        "POST",
        f"{J}/annotation-runs",
        json={
            "features_version_id": vid,
            "judge_label_run_ids": ctx.scratch["jlens_judges"],
            "families": ["openai", "qwen"],
        },
    )


async def _annotation_labels(ctx: Ctx) -> Call:
    _native(ctx)
    vid = _features(ctx)
    return Call(
        "POST",
        f"{J}/annotation-labels",
        json={
            "dataset_id": await _dataset(ctx),
            "features_version_id": vid,
            "judge_label_run_ids": ctx.scratch["jlens_judges"],
        },
    )


async def _annotation_queues(ctx: Ctx) -> Call:
    from src.core.database import sync_session_factory
    from tests.fixtures.humor_pool import with_system_columns
    from tests.support.curation_fixtures import make_version

    vid = _features(ctx)
    judges = ctx.scratch["jlens_judges"]
    import pyarrow.parquet as pq

    from src.core.storage import resolve_under_data_dir
    from src.models import Version

    with sync_session_factory()() as db:
        v = db.get(Version, vid)
        assert v is not None
        rows = pq.read_table(resolve_under_data_dir(v.splits[0]["path"])).to_pylist()
        labels = []
        for r in rows:
            item = {k: val for k, val in r.items() if not k.startswith("_dw_")}
            item.update(
                feature_row_key=r["_dw_row_key"],
                verdict_1="agrees",
                verdict_2="disagrees",
                verdict=None,
                effective_label=None,
            )
            labels.append(item)
        mark = {
            "set_kind": "annotation_labels",
            "model_id": rows[0]["model_id"],
            "subject_model": None,
            "sae_id": rows[0]["sae_id"],
            "judges": [],
            "gate_counts": {"go": len(rows)},
            "overlap_with": [],
        }
        lid = str(
            make_version(
                db,
                with_system_columns(labels, split="labels", content=("existing_label",)),
                {"existing_label": "content"},
                split_marks={"labels": mark},
            ).id
        )
    return Call(
        "POST",
        f"{J}/annotation-queues",
        json={"labels_version_id": lid, "label_run_id": judges[0], "sample": 1},
    )


CASES = [
    Case("POST /api/v1/jlens/overlap", _overlap_run),
    Case("GET /api/v1/jlens/overlap", _overlap_read),
    Case("GET /api/v1/jlens/sets", _sets),
    Case("GET /api/v1/jlens/sets/{version_id}", _set),
    Case("POST /api/v1/jlens/sets/{version_id}/send", _send),
    Case("POST /api/v1/jlens/fit-corpus/plan", _fit_plan),
    Case("POST /api/v1/jlens/fit-corpus", _fit_build),
    Case("POST /api/v1/jlens/sets/{version_id}/token-check", _token_run),
    Case("GET /api/v1/jlens/sets/{version_id}/token-check", _token_read),
    Case("POST /api/v1/jlens/control-vocabularies", _control_build),
    Case("POST /api/v1/jlens/watchlist-calibration-sets", _calibration_build),
    Case("POST /api/v1/jlens/annotation-features", _annotation_import),
    Case("POST /api/v1/jlens/annotation-runs", _annotation_runs),
    Case("POST /api/v1/jlens/annotation-labels", _annotation_labels),
    Case("POST /api/v1/jlens/annotation-queues", _annotation_queues),
]

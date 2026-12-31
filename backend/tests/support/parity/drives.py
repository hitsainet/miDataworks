"""The drives behind each ``COVERED`` exemption (ENH-014 PW0 Q-B2 (a), FR-14).

A drive builds the rows its two routes need (``monkeypatch`` installs what they read, such as the
stub operator registry), then returns two requests: the exempt route and its
twin. ``tests/unit/test_ui_mcp_parity_guard.py`` ``TestCoveredTwins`` replaces the named service
function with a recorder (which stops the request there, so nothing is written past it), sends
each request, and requires exactly one recorded call per request with the named arguments equal.

Every request is the operator's (no agent header): the twin's own side is what makes the exempt
route's side unnecessary, and the operator is who reaches both.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

from src.core.canonical_json import canonical_json
from src.core.database import sync_session_factory
from src.core.ids import new_id
from tests.support import db_factories

Request = Callable[[], Awaitable[httpx.Response]]
Drive = Callable[[httpx.AsyncClient, Any], Awaitable[tuple[Request, Request]]]

_BY = {"started_by": "Test Operator", "started_by_origin": "operator"}

TEI_BODY = {
    "kind": "tei_classification",
    "render": "{text}",
    "input_fields": ["text"],
    "label_set": ["benign", "injection"],
    "positive_class": "injection",
    "label_map": {"SAFE": "benign", "INJECTION": "injection"},
}
RUBRIC_BODY = {
    "style": "pointwise",
    "messages": [{"role": "user", "content": "Is {text} funny? End with VERDICT: yes or no."}],
    "input_fields": ["text"],
    "parser": "verdict_line_v1",
    "allowed_verdicts": ["yes", "no"],
}


def _version() -> str:
    with sync_session_factory()() as db:
        version = db_factories.version(db)
        db.commit()
        return str(version.id)


def _running_job(db: Any, kind: str, params: dict[str, Any]) -> str:
    from src.models.job import Job

    job = Job(id=new_id("job"), kind=kind, status="running", progress=0.0, params=params, **_BY)
    db.add(job)
    db.flush()
    return str(job.id)


async def send_cancel(client: httpx.AsyncClient, monkeypatch: Any) -> tuple[Request, Request]:
    from src.models import DetectorSend, DetectorSet

    with sync_session_factory()() as db:
        s = DetectorSet(
            id=new_id("dts"),
            name=f"s-{new_id('x')[-8:]}",
            created_by="T",
            created_by_origin="operator",
        )
        db.add(s)
        db.flush()
        job_id = _running_job(db, "detector_send", {})
        send_id = new_id("dsd")
        db.add(
            DetectorSend(
                id=send_id,
                set_id=s.id,
                job_id=job_id,
                job_ids=[job_id],
                snapshot={},
                snapshot_sha256="0" * 64,
                checks=[],
                plan={},
                mistudio_base_url="http://m",
                approval_digest="0" * 64,
                state="running",
                **_BY,
            )
        )
        db.commit()
    return (
        lambda: client.post(f"/api/v1/detector-sends/{send_id}/cancel"),
        lambda: client.post(f"/api/v1/jobs/{job_id}/cancel", json={"reason": "stop"}),
    )


async def label_cancel(client: httpx.AsyncClient, monkeypatch: Any) -> tuple[Request, Request]:
    from src.models.label_run import LabelRun, LabelRunJob

    version_id = _version()
    run_id = new_id("lr")
    with sync_session_factory()() as db:
        db.add(
            LabelRun(
                id=run_id,
                kind="classifier",
                state="running",
                input_version_id=version_id,
                field_map={"text": "text"},
                endpoint_snapshot={"role": "classifier"},
                sampling={},
                chunk_size=100,
                labeler_identity={"model_id": "m"},
                labeler_identity_hash="a" * 64,
                labeler_fingerprint="b" * 64,
                counts={},
                **_BY,
            )
        )
        db.flush()
        job_id = _running_job(db, "label_run", {"label_run_id": run_id})
        db.add(LabelRunJob(label_run_id=run_id, seq=1, job_id=job_id))
        db.commit()
    return (
        lambda: client.post(f"/api/v1/label-runs/{run_id}/cancel"),
        lambda: client.post(f"/api/v1/jobs/{job_id}/cancel", json={"reason": "stop"}),
    )


async def generation_cancel(client: httpx.AsyncClient, monkeypatch: Any) -> tuple[Request, Request]:
    from src.models.generation import GenerationRun, GenerationRunJob

    version_id = _version()
    run_id = new_id("gr")
    with sync_session_factory()() as db:
        db.add(
            GenerationRun(
                id=run_id,
                mode="standard",
                target_type="sft",
                input_version_id=version_id,
                held_out_origin_version_id=version_id,
                held_out_splits=["test"],
                prompt_column="text",
                seed_splits=["train"],
                sample_size=10,
                seed=1,
                n_responses=1,
                stages=["respond"],
                generation_endpoint={"role": "generator"},
                server_kind="generic",
                generator_identities=[],
                engine_path="native",
                steering_supported=False,
                state="running",
                warnings=[],
                counts={},
                **_BY,
            )
        )
        db.flush()
        job_id = _running_job(db, "generation_run", {"generation_run_id": run_id})
        db.add(GenerationRunJob(run_id=run_id, seq=1, job_id=job_id))
        db.commit()
    return (
        lambda: client.post(f"/api/v1/generation-runs/{run_id}/cancel"),
        lambda: client.post(f"/api/v1/jobs/{job_id}/cancel", json={"reason": "stop"}),
    )


async def recipe_import(client: httpx.AsyncClient, monkeypatch: Any) -> tuple[Request, Request]:
    from src.schemas.recipes import RECIPE_FILE_FORMAT
    from tests.support.stub_operators import install_stubs

    install_stubs(monkeypatch)  # the body's stub_keep must validate on both routes

    body = dict(db_factories.BODY)
    digest = hashlib.sha256(canonical_json(body)).hexdigest()
    document = {
        "format": RECIPE_FILE_FORMAT,
        "name": "parity-import",
        "body": body,
        "recipe_hash": digest,
        "step_labels": [],
    }
    raw = canonical_json(document)
    return (
        lambda: client.post(
            "/api/v1/recipes/import", files={"file": ("recipe.json", raw, "application/json")}
        ),
        lambda: client.post("/api/v1/recipes", json={"name": "parity-create", "body": body}),
    )


async def recipe_build(client: httpx.AsyncClient, monkeypatch: Any) -> tuple[Request, Request]:
    with sync_session_factory()() as db:
        ds = db_factories.dataset(db)
        rec, rev = db_factories.recipe(db)
        src = db_factories.source(db)
        db.commit()
        ids = (str(ds.id), str(rec.id), str(rev.id), str(src.id))
    dataset_id, recipe_id, revision_id, source_id = ids
    inputs = [{"kind": "source", "source_id": source_id}]
    return (
        lambda: client.post(
            f"/api/v1/recipes/{recipe_id}/build",
            json={"dataset_id": dataset_id, "inputs": inputs, "seed": 7},
        ),
        lambda: client.post(
            "/api/v1/versions",
            json={
                "dataset_id": dataset_id,
                "recipe_revision_id": revision_id,
                "inputs": inputs,
                "seed": 7,
            },
        ),
    )


async def rubric_import(client: httpx.AsyncClient, monkeypatch: Any) -> tuple[Request, Request]:
    document = {
        "format": "midataworks.rubric/v1",
        "name": "parity/judge",
        "version": 1,
        "body": RUBRIC_BODY,
    }
    return (
        lambda: client.post("/api/v1/rubrics/import", json=document),
        lambda: client.post("/api/v1/rubrics", json={"name": "parity/judge", "body": RUBRIC_BODY}),
    )


async def template_import(client: httpx.AsyncClient, monkeypatch: Any) -> tuple[Request, Request]:
    document = {
        "format": "midataworks.decision-template/v1",
        "name": "parity/tei",
        "version": 1,
        "body": TEI_BODY,
    }
    return (
        lambda: client.post("/api/v1/decision-templates/import", json=document),
        lambda: client.post(
            "/api/v1/decision-templates", json={"name": "parity/tei", "body": TEI_BODY}
        ),
    )


async def purge_one(client: httpx.AsyncClient, monkeypatch: Any) -> tuple[Request, Request]:
    return (
        lambda: client.post("/api/v1/purge/dataset/ds_parity", json={"reason": "gone"}),
        lambda: client.post(
            "/api/v1/purge",
            json={"items": [{"kind": "dataset", "id": "ds_parity"}], "reason": "gone"},
        ),
    )


async def lower_floor(client: httpx.AsyncClient, monkeypatch: Any) -> tuple[Request, Request]:
    with sync_session_factory()() as db:
        rec, _ = db_factories.recipe(db)
        db.commit()
        recipe_id = str(rec.id)
    body = {"body": json.loads(json.dumps(db_factories.BODY))}
    return (
        lambda: client.post(f"/api/v1/recipes/{recipe_id}/revisions/lower-floor", json=body),
        lambda: client.post(f"/api/v1/recipes/{recipe_id}/revisions", json=body),
    )


COVERED_DRIVES: dict[str, Drive] = {
    "send_cancel": send_cancel,
    "label_cancel": label_cancel,
    "generation_cancel": generation_cancel,
    "recipe_import": recipe_import,
    "recipe_build": recipe_build,
    "rubric_import": rubric_import,
    "template_import": template_import,
    "purge_one": purge_one,
    "lower_floor": lower_floor,
}

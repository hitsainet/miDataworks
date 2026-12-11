"""ENH-011 DW-2 (2.4; AC-1): no row of a marked version reaches an external endpoint from the
labeling entry points, and a local one proceeds (payload and call count asserted).

The fake miServer answers at ``http://millm.test``: EXTERNAL with the default empty allow-list,
LOCAL once ``LOCAL_ENDPOINT_HOSTS`` lists it. Controls: C5 (the label-run plan's check removed),
C8 (the preflight registration dropped); recorded in
``0xcc/reviews/ENH-011_DW-2_controls_2026-11-26.md``.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select, text

from src.core.config import get_settings
from src.core.database import sync_session_factory
from src.models.label_run import LabelRun
from tests.integration.endpoint_locality.helpers import error_of, make_version
from tests.integration.labeling.helpers import QUESTION, jev_template_id, start_body
from tests.support.labeling_fixtures import Labeling, set_operator, set_role

CODE = "SENSITIVE_DATA_EXTERNAL_ENDPOINT"
SECRET = "do-not-send"


def _rows(n: int) -> list[str]:
    return [f"{SECRET} row {i:04d}" for i in range(n)]


def _runs() -> int:
    with sync_session_factory()() as db:
        return int(db.execute(select(func.count()).select_from(LabelRun)).scalar_one())


def _jobs(kind: str) -> int:
    with sync_session_factory()() as db:
        return int(
            db.execute(
                text("SELECT count(*) FROM dw_jobs WHERE kind = :k"), {"k": kind}
            ).scalar_one()
        )


def _local(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "local_endpoint_hosts", "millm.test")


async def _marked(
    client: httpx.AsyncClient, labeling: Labeling, n: int = 6, **marking: Any
) -> tuple[str, str]:
    set_operator()
    set_role("classifier")
    version_id = make_version(labeling.data_dir, _rows(n), **(marking or {"floor": "private_only"}))
    return version_id, await jev_template_id(client)


def _assert_refused(response: httpx.Response, version_id: str) -> dict[str, Any]:
    assert response.status_code == 409, response.text
    error = error_of(response)
    assert error["code"] == CODE, error
    assert error["details"]["version_id"] == version_id
    assert error["details"]["host"] == "millm.test"
    assert SECRET not in response.text
    return error


# --- the label-run plan and start (C5) -----------------------------------------------------


async def test_a_label_run_plan_and_start_are_refused_before_any_call(
    client: httpx.AsyncClient, labeling: Labeling
) -> None:
    version_id, template_id = await _marked(client, labeling)
    body = start_body(version_id, template_id)
    plan = await client.get("/api/v1/label-runs/plan", params={"request": json.dumps(body)})
    error = _assert_refused(plan, version_id)
    assert error["details"]["entry"] == "label_run" and error["details"]["role"] == "classifier"
    started = await client.post("/api/v1/label-runs", json=body)
    _assert_refused(started, version_id)
    assert labeling.millm.requests == []  # nothing at all: not even the server probe
    assert _runs() == 0 and _jobs("label_run") == 0


async def test_a_sensitive_version_is_refused_the_same_way(
    client: httpx.AsyncClient, labeling: Labeling
) -> None:
    version_id, template_id = await _marked(client, labeling, sensitivity="sensitive")
    started = await client.post("/api/v1/label-runs", json=start_body(version_id, template_id))
    error = _assert_refused(started, version_id)
    assert error["details"]["marking"] == "sensitive"
    assert labeling.millm.requests == [] and _runs() == 0


async def test_a_local_endpoint_runs_a_marked_version(
    client: httpx.AsyncClient, labeling: Labeling, monkeypatch: pytest.MonkeyPatch
) -> None:
    _local(monkeypatch)
    version_id, template_id = await _marked(client, labeling, n=6)
    plan = await client.get(
        "/api/v1/label-runs/plan",
        params={"request": json.dumps(start_body(version_id, template_id))},
    )
    assert plan.status_code == 200, plan.text
    assert plan.json()["endpoint_locality"] == {
        "role": "classifier",
        "host": "millm.test",
        "locality": "local",
        "locality_basis": "allow_list:millm.test",
        "warnings": [],
        "override": None,
    }
    started = await client.post("/api/v1/label-runs", json=start_body(version_id, template_id))
    assert started.status_code == 201, started.text
    final = labeling.run_until_done(started.json()["id"])
    assert final.state == "completed", final.error
    calls = labeling.millm.calls("/v1/completions", "POST")
    assert len(calls) == 6
    sent = sorted(json.dumps(c.body) for c in calls)
    assert all(SECRET in s for s in sent)  # the rows' text went to the LOCAL endpoint
    assert "external_endpoint_override" not in final.endpoint_snapshot


async def test_an_undeclared_version_on_an_external_endpoint_is_planned_with_a_warning(
    client: httpx.AsyncClient, labeling: Labeling
) -> None:
    set_operator()
    set_role("classifier")
    version_id = make_version(labeling.data_dir, _rows(4))
    template_id = await jev_template_id(client)
    plan = await client.get(
        "/api/v1/label-runs/plan",
        params={"request": json.dumps(start_body(version_id, template_id))},
    )
    assert plan.status_code == 200, plan.text
    line = plan.json()["endpoint_locality"]
    assert line["locality"] == "external" and line["host"] == "millm.test"
    [warning] = line["warnings"]
    assert warning["code"] == "UNDECLARED_DATA_EXTERNAL_ENDPOINT"
    assert warning["version_id"] == version_id
    assert plan.json()["input_sensitivity"]["sensitivity"] is None


# --- execution: the run re-checks where it sends ---------------------------------------------


async def test_a_run_started_locally_stops_when_the_endpoint_becomes_external(
    client: httpx.AsyncClient, labeling: Labeling, monkeypatch: pytest.MonkeyPatch
) -> None:
    _local(monkeypatch)
    version_id, template_id = await _marked(client, labeling, n=5)
    started = await client.post("/api/v1/label-runs", json=start_body(version_id, template_id))
    assert started.status_code == 201, started.text
    monkeypatch.setattr(get_settings(), "local_endpoint_hosts", "")
    before = len(labeling.millm.requests)
    final = labeling.run_until_done(started.json()["id"])
    assert final.state == "failed"
    assert (final.error or {}).get("code") == CODE, final.error
    assert labeling.millm.requests[before:] == []  # not one row was scored


# --- "Try it on a sample" ------------------------------------------------------------------


def _sample_body(version_id: str, template_id: str, rows: int = 3) -> dict[str, Any]:
    return {
        "input_version_id": version_id,
        "role": "classifier",
        "template_id": template_id,
        "question": QUESTION,
        "field_map": {"text": "text"},
        "rows": rows,
        "threshold_positive": 0.5,
        "threshold_negative": 0.2,
    }


async def test_a_sample_is_refused_and_a_local_one_scores(
    client: httpx.AsyncClient, labeling: Labeling, monkeypatch: pytest.MonkeyPatch
) -> None:
    version_id, template_id = await _marked(client, labeling, n=8)
    refused = await client.post(
        "/api/v1/labeling/sample", json=_sample_body(version_id, template_id)
    )
    error = _assert_refused(refused, version_id)
    assert error["details"]["entry"] == "label_sample"
    assert labeling.millm.requests == []
    _local(monkeypatch)
    ok = await client.post("/api/v1/labeling/sample", json=_sample_body(version_id, template_id))
    assert ok.status_code == 200, ok.text
    calls = labeling.millm.calls("/v1/completions", "POST")
    assert len(calls) == 3 and len(ok.json()["rows"]) == 3


# --- the keep-share estimate ----------------------------------------------------------------


def _keep_body(version_id: str, template_id: str) -> dict[str, Any]:
    return {
        "input_version_id": version_id,
        "template_id": template_id,
        "question": QUESTION,
        "field_map": {"text": "text"},
        "threshold_positive": 0.5,
        "threshold_negative": 0.2,
        "seed": 3,
        "sample_rows": 5,
    }


async def test_a_keep_share_is_refused_before_its_job_exists(
    client: httpx.AsyncClient, labeling: Labeling
) -> None:
    version_id, template_id = await _marked(client, labeling, n=8)
    refused = await client.post(
        "/api/v1/labeling/keep-share", json=_keep_body(version_id, template_id)
    )
    _assert_refused(refused, version_id)
    assert _jobs("label_preview") == 0 and labeling.millm.requests == []
    assert [s for s in labeling.sent if s[0] == "midataworks.labeling.run_label_preview"] == []


async def test_a_keep_share_job_re_checks_where_it_sends(
    client: httpx.AsyncClient, labeling: Labeling, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.workers import label_run_tasks

    _local(monkeypatch)
    version_id, template_id = await _marked(client, labeling, n=8)
    accepted = await client.post(
        "/api/v1/labeling/keep-share", json=_keep_body(version_id, template_id)
    )
    assert accepted.status_code == 202, accepted.text
    job_id = accepted.json()["job_id"]
    # the endpoint becomes external before the worker runs: the job sends nothing
    monkeypatch.setattr(get_settings(), "local_endpoint_hosts", "")
    assert label_run_tasks.preview_job(job_id)["outcome"] == "failed"
    result = (await client.get(f"/api/v1/labeling/keep-share/{job_id}")).json()
    assert result["status"] == "failed" and CODE in json.dumps(labeling.job(job_id).result)
    assert labeling.millm.calls("/v1/completions") == []
    # ... and a local one scores its sample
    _local(monkeypatch)
    again = await client.post(
        "/api/v1/labeling/keep-share", json=_keep_body(version_id, template_id)
    )
    assert label_run_tasks.preview_job(again.json()["job_id"])["outcome"] == "completed"
    assert len(labeling.millm.calls("/v1/completions", "POST")) == 5


# --- the preflight registration (C8): a feature-tag plan has no resolver call ----------------


LLAMA = {
    "id": 3,
    "name": "Llama-3.1-8B-Instruct",
    "repo_id": "meta-llama/Llama-3.1-8B-Instruct",
    "revision": "0e9e39f249a16976918f6564b8830bc894c89659",
    "quantization": "FP16",
}


async def test_a_feature_tag_run_on_an_external_miserver_is_refused_by_the_preflight(
    client: httpx.AsyncClient, labeling: Labeling, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.support.fake_miserver import ORIGIN

    set_operator()
    labeling.millm.resident = dict(LLAMA)
    labeling.millm.attachments = [{"sae_id": "sae_l16", "layer": 16}]
    monkeypatch.setattr(get_settings(), "millm_base_url", ORIGIN)
    version_id = make_version(labeling.data_dir, _rows(4), floor="private_only")
    body = {
        "input_version_id": version_id,
        "role": "features",
        "features": {"top_k": 4, "positions": "last"},
        "field_map": {"text": "text"},
    }
    started = await client.post("/api/v1/label-runs", json=body)
    error = _assert_refused(started, version_id)
    assert error["details"]["role"] == "features"
    assert _runs() == 0 and _jobs("label_run") == 0
    # local: the same start runs
    _local(monkeypatch)
    ok = await client.post("/api/v1/label-runs", json=body)
    assert ok.status_code == 201, ok.text


# --- an operator override through the other deferred entry point (keep-share) -----------------


async def test_a_keep_share_override_lets_one_estimate_through_its_worker(
    client: httpx.AsyncClient, labeling: Labeling
) -> None:
    from src.workers import label_run_tasks

    version_id, template_id = await _marked(client, labeling, n=8)
    body = _keep_body(version_id, template_id)
    refused = await client.post("/api/v1/labeling/keep-share", json=body)
    nxt = _assert_refused(refused, version_id)["details"]["next"]
    granted = await client.post(
        "/api/v1/endpoint-overrides", json={**nxt["args"], "reason": "one estimate, operator"}
    )
    assert granted.status_code == 201, granted.text
    accepted = await client.post("/api/v1/labeling/keep-share", json=body)
    assert accepted.status_code == 202, accepted.text
    job_id = accepted.json()["job_id"]
    assert label_run_tasks.preview_job(job_id)["outcome"] == "completed"  # passes by its job
    assert len(labeling.millm.calls("/v1/completions", "POST")) == 5
    again = await client.post("/api/v1/labeling/keep-share", json=body)
    _assert_refused(again, version_id)

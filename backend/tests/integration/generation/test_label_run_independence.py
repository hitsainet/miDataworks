"""026 FR-026.33 (M-20, M-21, M-37): a label run's independence WARNINGS.

A judge whose model is the declared subject model is warned ``judge_is_subject``; a judge whose
model labelled the input rows is warned ``judge_is_labeler`` with a row count; neither refuses.
The checks are reached only through the live preflight registry.
"""

from __future__ import annotations

import httpx
import pyarrow as pa

from src.services import label_run_preflight
from src.services.jlens import independence
from tests.support.generation_fixtures import JUDGE_MODEL, Gen, make_version, version_table

from .test_independence_three_places import RUBRIC, judge_body


def _judge_resident(gen: Gen) -> None:
    gen.fake.resident = {**gen.fake.resident, "name": JUDGE_MODEL, "repo_id": f"x/{JUDGE_MODEL}"}


async def _judge_model(client: httpx.AsyncClient, version: str, rubric_id: str) -> str:
    response = await client.post("/api/v1/label-runs", json=judge_body(version, rubric_id))
    assert response.status_code == 201, response.text
    return str(response.json()["labeler_identity"]["model_id"])


async def test_a_judge_on_the_subject_model_is_warned_not_refused(
    client: httpx.AsyncClient, gen: Gen
) -> None:
    _judge_resident(gen)
    rubric = (await client.post("/api/v1/rubrics", json={"name": "j/subj", "body": RUBRIC})).json()
    version = make_version(version_table(["one", "two"]))
    model = await _judge_model(client, version, rubric["id"])
    body = {**judge_body(version, rubric["id"]), "subject_model": model.upper() + "-Instruct"}
    response = await client.post("/api/v1/label-runs", json=body)
    assert response.status_code == 201, response.text
    warnings = response.json()["independence_warnings"]
    assert [w["code"] for w in warnings] == ["judge_is_subject"]
    assert warnings[0]["run_id"] == response.json()["id"]
    got = await client.get(f"/api/v1/label-runs/{response.json()['id']}")
    assert got.json()["independence_warnings"] == warnings


async def test_a_judge_that_labelled_the_rows_is_warned_with_a_count(
    client: httpx.AsyncClient, gen: Gen
) -> None:
    _judge_resident(gen)
    rubric = (await client.post("/api/v1/rubrics", json={"name": "j/lab", "body": RUBRIC})).json()
    plain = make_version(version_table(["one", "two"]))
    model = await _judge_model(client, plain, rubric["id"])
    table = version_table(["a", "b", "c"])
    table = table.append_column(
        "existing_labeler",
        pa.array([model, model] + ["someone/else"] * (table.num_rows - 2), type=pa.string()),
    )
    version = make_version(table)
    response = await client.post("/api/v1/label-runs", json=judge_body(version, rubric["id"]))
    assert response.status_code == 201, response.text
    warnings = response.json()["independence_warnings"]
    assert [(w["code"], w["other"], w["rows"]) for w in warnings] == [
        ("judge_is_labeler", model, 2)
    ]


async def test_no_subject_and_no_labeler_column_means_no_warning(
    client: httpx.AsyncClient, gen: Gen
) -> None:
    _judge_resident(gen)
    rubric = (await client.post("/api/v1/rubrics", json={"name": "j/none", "body": RUBRIC})).json()
    version = make_version(version_table(["one"]))
    response = await client.post("/api/v1/label-runs", json=judge_body(version, rubric["id"]))
    assert response.json()["independence_warnings"] == []


def test_the_check_is_in_the_live_registry_once() -> None:
    """A fresh interpreter that imports only the preflight module reaches the check through the
    registrations list (nothing here imports the check's module for it)."""
    import subprocess
    import sys

    code = (
        "from src.services import label_run_preflight as p\n"
        "p.run_warnings(p.WarningContext('judge','m',None,'m','label_run','x',{}))\n"
        "print(sorted(c.__module__ for c in p.PREFLIGHT_WARNINGS))\n"
        "print(len(p.run_warnings(p.WarningContext('judge','m',None,'m','label_run','x',{}))))"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    ).stdout.split("\n")
    assert out[0].count("src.services.jlens.independence") == 1, out
    assert out[1] == "1", out
    assert label_run_preflight.PREFLIGHT_WARNINGS.count(independence.check_independence) <= 1


def test_matching_rules() -> None:
    assert independence.matches("org/Llama-3.1-8B-Instruct", "llama-3.1-8b")
    assert independence.matches("meta-llama-3.1-8b", "llama-3.1-8b-it")
    # changed on purpose (027 FR-027.6): matches() is the family rule; two sizes are one family
    assert independence.matches("llama-3.1-8b", "llama-3.1-80b")
    assert independence.matches("bartowski/Llama-3.1-8B-Instruct-GGUF", "meta-llama/Llama-3.1-70B")
    assert not independence.matches("meta-llama/Llama-3.1-8B-Instruct", "Qwen/Qwen2.5-7B-Instruct")
    assert not independence.matches("not reported", "not reported")
    ctx = {
        "role": "judge",
        "revision": None,
        "subject_model": "s",
        "run_kind": "label_run",
        "run_id": "r",
    }
    assert [w["code"] for w in independence.warnings_for(model_id=None, **ctx)] == [
        "judge_not_reported"
    ]

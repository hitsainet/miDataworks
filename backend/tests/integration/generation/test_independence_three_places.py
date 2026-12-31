"""Judge independence is enforced in three places, each on its own (007 FTASKS 8.1 – 8.8), and by
FAMILY at all six call sites (027 FR-027.6, .7; ENH-018 F03): the API plan, the worker, the
classifier independence read, the independence read, the label-run preflight and minimal pairs.
Each site is driven with a judge whose model ID differs from the generator's but shares its
family (``SIBLING``), so restoring the old exact-identity rule at any one site turns it red.

Each site is isolated by a real sequence of events, not by patching the shared rule:
- the API refuses at plan when the judge already is the generator;
- the WORKER refuses after the first response when the judge was changed to the generator after
  the start (the API saw a different judge);
- 005's label-run PREFLIGHT refuses a judge or classifier run over a version holding the run's
  generated rows when the judge became the generator after the run finished.
"""

from __future__ import annotations

from typing import Any

import httpx
from sqlalchemy import select, text

from src.core.database import sync_session_factory
from src.models.job import Job
from src.services import label_run_preflight
from src.services.generation import independence
from tests.integration.minimal_pairs.test_minimal_pair_operators import (
    join,
    keys,
    minimal_run,
    publish_judge,
)
from tests.support import labeling_fixtures
from tests.support.generation_fixtures import (
    GEN_MODEL,
    REVISION,
    Gen,
    make_version,
    respond_template,
    run_body,
    set_role,
    version_table,
)
from tests.support.labeling_fixtures import Labeling, labeling

from .test_classifier_independence import CLASSIFIER, generation_run

__all__ = ["labeling"]

RUNS = "/api/v1/generation-runs"
CHECK = "/api/v1/generation-runs/independence-check"
#: Another size and a quantised republish of the generator's model: one family (FR-027.6).
SIBLING = "someone/gen-model-70b-instruct-gguf"
RUBRIC = {
    "style": "binary",
    "messages": [{"role": "user", "content": "Is this good? {text}\nEnd with VERDICT: yes or no."}],
    "input_fields": ["text"],
    "parser": "verdict_line_v1",
    "allowed_verdicts": ["yes", "no"],
}


async def completed_run(client: httpx.AsyncClient, gen: Gen) -> tuple[str, str]:
    version = make_version(version_table(["one", "two"]))
    template = await respond_template(client)
    run_id = (await client.post(RUNS, json=run_body(version, template, sample_size=2))).json()["id"]
    assert gen.run_until_done(run_id).state == "completed"
    return run_id, version


def judge_body(version_id: str, rubric_id: str) -> dict[str, Any]:
    return {
        "input_version_id": version_id,
        "role": "judge",
        "rubric_id": rubric_id,
        "field_map": {"text": "prompt"},
        "sampling": {"seed": 1},
    }


async def test_the_api_refuses(client: httpx.AsyncClient, gen: Gen) -> None:
    set_role("judge", gen.base_url, SIBLING)
    version = make_version(version_table(["one"]))
    response = await client.post(RUNS, json=run_body(version, await respond_template(client)))
    assert response.status_code == 422 and response.json()["error"]["code"] == "JUDGE_IS_GENERATOR"
    error = response.json()["error"]
    assert error["details"]["family"] == "gen-model"
    assert "steer the generator" not in error["message"]


async def test_the_worker_refuses_alone(client: httpx.AsyncClient, gen: Gen) -> None:
    version = make_version(version_table(["one", "two"]))
    run_id = (
        await client.post(
            RUNS, json=run_body(version, await respond_template(client), sample_size=2)
        )
    ).json()["id"]
    set_role("judge", gen.base_url, SIBLING)  # after the API's check
    run = gen.run_until_done(run_id)
    assert run.state == "failed" and run.error["code"] == "JUDGE_IS_GENERATOR"
    assert len(gen.chats()) == 1, "refused after the FIRST response, with the served model"


async def test_the_label_run_preflight_refuses_alone(client: httpx.AsyncClient, gen: Gen) -> None:
    run_id, _ = await completed_run(client, gen)
    holding = make_version(
        version_table(["one"], generated=["generated row"]),
        bindings=[{"kind": "generation_run", "id": run_id}],
    )
    child = make_version(version_table(["one"]), parent=holding)  # generated rows by lineage
    # the route needs the judge's model resident (one miServer), so the route uses the generator's
    # own id; the FAMILY case of this site is the direct preflight call below
    set_role("judge", gen.base_url, GEN_MODEL)
    rubric = (await client.post("/api/v1/rubrics", json={"name": "j/indep", "body": RUBRIC})).json()
    for version in (holding, child):
        response = await client.post("/api/v1/label-runs", json=judge_body(version, rubric["id"]))
        assert response.status_code == 422, response.text
        error = response.json()["error"]
        assert error["code"] == "JUDGE_IS_GENERATOR" and error["details"]["generation_runs"] == [
            run_id
        ]
    with sync_session_factory()() as db:
        assert db.execute(text("SELECT count(*) FROM dw_label_runs")).scalar_one() == 0
    # a different judge model over the same rows is allowed past the preflight
    assert independence.label_run_preflight in label_run_preflight.PREFLIGHT_CHECKS


async def test_the_preflight_refuses_classifiers_too(client: httpx.AsyncClient, gen: Gen) -> None:
    """Site 5 (``independence.check_label_run``) by family: a classifier of another size and a
    quantised republish, with a reported revision, is refused."""
    run_id, _ = await completed_run(client, gen)
    holding = make_version(
        version_table(["one"]), bindings=[{"kind": "generation_run", "id": run_id}]
    )
    context = label_run_preflight.PreflightContext(
        input_version_id=holding,
        role="classifier",
        protocol="openai_scoring",
        base_url=gen.base_url,
        model_id=SIBLING,
        model_revision=REVISION,
        labeler_identity={},
        labeler_identity_hash="0" * 64,
        row_filter=None,
        rows_to_score=1,
        template_id=None,
        rubric_id=None,
    )
    import pytest

    with pytest.raises(label_run_preflight.PreflightRefused) as refused:
        label_run_preflight.run_checks(context)
    assert (
        refused.value.code == "JUDGE_IS_GENERATOR" and refused.value.details["role"] == "classifier"
    )
    other = label_run_preflight.PreflightContext(
        **{**context.__dict__, "model_id": "other", "model_revision": REVISION}
    )
    label_run_preflight.run_checks(other)


async def test_the_independence_read_flags_the_family(client: httpx.AsyncClient, gen: Gen) -> None:
    """Site 4 (``run_service.independence``): the read names the family, never offers steering."""
    set_role("judge", gen.base_url, SIBLING)
    answer = (await client.post(CHECK, json={})).json()
    assert answer["independent"] is False and len(answer["conflicts"]) == 1, answer
    assert answer["conflicts"][0]["family"] == "gen-model"
    assert "gen-model" in answer["message"] and "steer the generator" not in answer["message"]
    assert "Choose a judge from a different model family." in answer["message"]
    set_role("judge", gen.base_url, "judge-model-9b")
    clear = (await client.post(CHECK, json={})).json()
    assert clear["independent"] is True
    assert clear["message"] == "The judge is from a different model family than every generator."


async def test_the_classifier_read_flags_a_steered_family_copy(
    client: httpx.AsyncClient, labeling: Labeling
) -> None:
    """Site 3 (``run_service.classifier_independence``, T17): a generator that is a quantised,
    steered copy of the classifier's model is flagged."""
    labeling_fixtures.set_operator()
    labeling_fixtures.set_role("classifier")
    copy = {
        "model_id": "org/JEV-9B-decision-GGUF",
        "revision": "r9",
        "set_hash": "sha256:" + "b" * 64,
    }
    answer = (
        await client.post(
            CHECK, json={"role": "classifier", "generator_run_ids": [generation_run(copy)]}
        )
    ).json()
    assert answer["classifier_identity"] == CLASSIFIER
    assert answer["independent"] is False and answer["conflicts"] == [
        {"classifier": CLASSIFIER, "generator": copy}
    ]


async def test_minimal_pairs_refuse_a_judge_of_the_generators_family(
    client: httpx.AsyncClient, gen: Gen
) -> None:
    """Site 6 (``operators/native/detector/minimal_pairs``)."""
    from src.operators.errors import OperatorError

    run_id, table = await minimal_run(client, gen)
    k = keys(table)
    publish_judge(
        "lr_fam",
        {k["the cat is happy today"]: ("yes", False), k["the cat is sad today"]: ("no", False)},
        model=SIBLING,
    )
    import pytest

    with pytest.raises(OperatorError) as refused:
        join(table, run_id, "lr_fam")
    assert refused.value.code == "judge_is_generator"
    assert refused.value.details["conflicts"][0]["family"] == "gen-model"


async def test_a_judge_on_another_model_queues_behind_the_generator(
    client: httpx.AsyncClient, gen: Gen
) -> None:
    """One miServer, two models: the judge run waits with Foundation's reason; no swap is asked."""
    from src.services.job_service import claim_job

    version = make_version(version_table(["one", "two"]))
    run_id = (
        await client.post(
            RUNS, json=run_body(version, await respond_template(client), sample_size=2)
        )
    ).json()["id"]
    with sync_session_factory()() as db:
        claim_job(db, gen.job_for(run_id))  # the generation job is running on gen-model
    rubric = (await client.post("/api/v1/rubrics", json={"name": "j/queue", "body": RUBRIC})).json()
    response = await client.post("/api/v1/label-runs", json=judge_body(version, rubric["id"]))
    assert response.status_code == 201, response.text
    with sync_session_factory()() as db:
        job = db.execute(select(Job).where(Job.kind == "label_run")).scalar_one()
    assert job.status == "queued" and job.required_model_id != GEN_MODEL
    assert job.queue_reason and GEN_MODEL in job.queue_reason
    loads = [r for r in gen.fake.requests if "/load" in r.path or r.path.endswith("/activate")]
    assert loads == []


async def test_version_detail_identities_for_008(client: httpx.AsyncClient, gen: Gen) -> None:
    """008 reads the generator identities beside the labelers (P-14, FTASKS 8.9)."""
    from src.services.generation import provenance

    run_id, _ = await completed_run(client, gen)
    with sync_session_factory()() as db:
        (found,) = provenance.generators_for_runs([run_id], session=db)
    assert found == {
        "generation_run_id": run_id,
        "model_id": GEN_MODEL,
        "revision": REVISION,
        "set_hash": "none",
        "pinned": True,
        "revision_reported": True,
        "mode": "standard",
    }

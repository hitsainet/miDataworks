"""The operator's model-family alias table (TD-027-1, operator decision 2026-12-18; 027 OQ-3).

Two halves:
- the routes follow the shortcut warning-level pattern exactly: an operator's write applies at once
  with who; an agent's set or clear always waits (``family_alias_write``) and needs a reason; once
  approved it is recorded as the operator's, naming the agent and the approval;
- every family decision honours the STORED aliases, through its real call path: the API plan, the
  worker, the classifier and judge independence reads, the label-run preflight, minimal pairs, the
  J-Lens warnings of a label run and the corrections re-run list. The judge (``judge-model-9b``)
  and the generator (``gen-model-7b``) are of different families until the operator says both
  are ``house``; each refusal then names ``house``.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from sqlalchemy import text

from src.core.database import get_sync_engine, sync_session_factory
from src.services import label_run_preflight
from src.services.generation import family_aliases, independence
from src.services.generation import model_families as mf
from tests.integration.minimal_pairs.test_minimal_pair_operators import (
    join,
    keys,
    minimal_run,
    publish_judge,
)
from tests.support import labeling_fixtures
from tests.support.generation_fixtures import (
    GEN_MODEL,
    JUDGE_MODEL,
    REVISION,
    Gen,
    make_version,
    respond_template,
    run_body,
    version_table,
)
from tests.support.labeling_fixtures import Labeling, labeling

from .test_classifier_independence import CLASSIFIER, generation_run
from .test_independence_three_places import RUBRIC, completed_run, judge_body

__all__ = ["labeling"]

URL = "/api/v1/settings/model-families"
RUNS = "/api/v1/generation-runs"
CHECK = "/api/v1/generation-runs/independence-check"
AGENT = {"X-Dataworks-Agent": "agent:helper"}
HOUSE = "house"
WRITES = [
    ("PUT", f"{URL}/acme-support", {"family": "llama-3.1", "reason": "a Llama 3.1 fine-tune"}),
    ("DELETE", f"{URL}/acme-support", {"reason": "retired"}),
]


def _rows() -> int:
    with get_sync_engine().connect() as conn:
        return int(conn.execute(text("SELECT count(*) FROM dw_model_family_aliases")).scalar_one())


def _house(*models: str) -> None:
    """The operator's alias: every model's key is the family ``house`` (written as the service
    writes an operator's change; the routes are proved below)."""
    with sync_session_factory()() as db:
        for model in models:
            family_aliases.set_alias(
                db, key=mf.family_key(model), family=HOUSE, reason="one house", set_by="op"
            )


# --- the routes ---------------------------------------------------------------------------------


async def test_operator_writes_apply_with_who_and_clearing_is_history(
    client: httpx.AsyncClient, operator_name: str
) -> None:
    empty = (await client.get(URL)).json()
    assert empty == {"aliases": [], "history": [], "preview": None}
    put = await client.put(f"{URL}/Acme-Support", json={"family": "llama-3.1", "reason": "tuned"})
    assert put.status_code == 201, put.text
    (alias,) = put.json()["aliases"]
    assert (alias["key"], alias["family"], alias["set_by"], alias["origin"]) == (
        "acme-support",
        "llama-3.1",
        operator_name,
        "operator",
    )
    preview = (await client.get(URL, params={"model_id": "acme/Acme-Support-7B-GGUF"})).json()
    assert preview["preview"] == {
        "model_id": "acme/Acme-Support-7B-GGUF",
        "key": "acme-support",
        "family": "llama-3.1",
        "families": ["llama-3.1"],
    }
    cleared = await client.request("DELETE", f"{URL}/acme-support", json={"reason": "gone"})
    assert cleared.status_code == 201, cleared.text
    assert cleared.json()["aliases"] == []
    assert [(h["action"], h["family"]) for h in cleared.json()["history"]] == [
        ("clear", None),
        ("set", "llama-3.1"),
    ]
    again = await client.request("DELETE", f"{URL}/acme-support", json={"reason": "gone"})
    assert (again.status_code, again.json()["error"]["code"]) == (404, "family_alias_not_found")


async def test_an_operator_write_needs_a_reason_and_a_real_key(
    client: httpx.AsyncClient, operator_name: str
) -> None:
    for body, code in (
        ({"family": "llama-3.1", "reason": " "}, "override_reason_required"),
        ({"family": "acme-support", "reason": "r"}, "family_alias_self"),
        ({"family": "Not A Key!", "reason": "r"}, "family_alias_key_invalid"),
    ):
        response = await client.put(f"{URL}/acme-support", json=body)
        assert (response.status_code, response.json()["error"]["code"]) == (422, code), body
    assert _rows() == 0


@pytest.mark.parametrize(("method", "path", "body"), WRITES)
async def test_an_agent_alias_write_waits_and_writes_nothing(
    client: httpx.AsyncClient, operator_name: str, method: str, path: str, body: dict[str, Any]
) -> None:
    response = await client.request(method, path, json=body, headers=AGENT)
    assert response.status_code == 202, response.text
    assert response.json()["action"] == "family_alias_write"
    assert _rows() == 0
    refused = await client.request(method, path, json={**body, "reason": "  "}, headers=AGENT)
    assert (refused.status_code, refused.json()["error"]["code"]) == (
        422,
        "override_reason_required",
    )


async def test_an_approved_agent_alias_is_the_operators_change_naming_the_agent(
    client: httpx.AsyncClient, operator_name: str
) -> None:
    method, path, body = WRITES[0]
    queued = await client.request(method, path, json=body, headers=AGENT)
    approval_id = queued.json()["approval_id"]
    approved = await client.post(f"/api/v1/approvals/{approval_id}/approve")
    assert approved.status_code == 200 and approved.json()["status"] == "executed", approved.text
    (alias,) = (await client.get(URL, headers=AGENT)).json()["aliases"]
    assert alias["set_by"] == operator_name and alias["origin"] == "operator"
    assert alias["reason"] == (
        f"a Llama 3.1 fine-tune (requested by agent:helper, approval {approval_id})"
    )
    clear = await client.request("DELETE", path, json={"reason": "retired"}, headers=AGENT)
    approved = await client.post(f"/api/v1/approvals/{clear.json()['approval_id']}/approve")
    assert approved.json()["status"] == "executed", approved.text
    assert (await client.get(URL)).json()["aliases"] == []


# --- every family decision honours the stored table ---------------------------------------------


def test_the_two_models_differ_without_the_alias() -> None:
    assert not mf.same_family(JUDGE_MODEL, GEN_MODEL)
    aliases = {mf.family_key(JUDGE_MODEL): HOUSE, mf.family_key(GEN_MODEL): HOUSE}
    assert mf.same_family(JUDGE_MODEL, GEN_MODEL, aliases)


async def test_the_api_plan_refuses_through_a_stored_alias(
    client: httpx.AsyncClient, gen: Gen
) -> None:
    version = make_version(version_table(["one"]))
    template = await respond_template(client)
    _house(JUDGE_MODEL, GEN_MODEL)
    response = await client.post(RUNS, json=run_body(version, template))
    assert response.status_code == 422 and response.json()["error"]["code"] == "JUDGE_IS_GENERATOR"
    error = response.json()["error"]
    assert error["details"]["family"] == HOUSE and HOUSE in error["message"]


async def test_the_worker_reads_the_table_when_it_decides(
    client: httpx.AsyncClient, gen: Gen
) -> None:
    version = make_version(version_table(["one", "two"]))
    started = await client.post(
        RUNS, json=run_body(version, await respond_template(client), sample_size=2)
    )
    assert started.status_code == 202, started.text  # independent when the API checked
    _house(JUDGE_MODEL, GEN_MODEL)  # after the API's check
    run = gen.run_until_done(started.json()["id"])
    assert run.state == "failed" and run.error["code"] == "JUDGE_IS_GENERATOR"
    assert HOUSE in run.error["message"]


async def test_the_independence_read_names_the_aliased_family(
    client: httpx.AsyncClient, gen: Gen
) -> None:
    assert (await client.post(CHECK, json={})).json()["independent"] is True
    _house(JUDGE_MODEL, GEN_MODEL)
    answer = (await client.post(CHECK, json={})).json()
    assert answer["independent"] is False and answer["conflicts"][0]["family"] == HOUSE, answer


async def test_the_classifier_read_honours_the_alias(
    client: httpx.AsyncClient, labeling: Labeling
) -> None:
    labeling_fixtures.set_operator()
    labeling_fixtures.set_role("classifier")
    other = {"model_id": "acme/Other-Maker-7B", "revision": "r1", "set_hash": "none"}
    body = {"role": "classifier", "generator_run_ids": [generation_run(other)]}
    assert (await client.post(CHECK, json=body)).json()["independent"] is True
    _house(CLASSIFIER["model_id"], other["model_id"])
    answer = (await client.post(CHECK, json=body)).json()
    assert answer["independent"] is False, answer


async def test_the_label_run_preflight_honours_the_alias(
    client: httpx.AsyncClient, gen: Gen
) -> None:
    run_id, _ = await completed_run(client, gen)
    holding = make_version(
        version_table(["one"]), bindings=[{"kind": "generation_run", "id": run_id}]
    )
    context = label_run_preflight.PreflightContext(
        input_version_id=holding,
        role="judge",
        protocol="openai_chat",
        base_url=gen.base_url,
        model_id=JUDGE_MODEL,
        model_revision=REVISION,
        labeler_identity={},
        labeler_identity_hash="0" * 64,
        row_filter=None,
        rows_to_score=1,
        template_id=None,
        rubric_id=None,
    )
    label_run_preflight.run_checks(context)  # different families: passes
    _house(JUDGE_MODEL, GEN_MODEL)
    with pytest.raises(label_run_preflight.PreflightRefused) as refused:
        label_run_preflight.run_checks(context)
    assert refused.value.code == "JUDGE_IS_GENERATOR"
    assert refused.value.details["family"] == HOUSE
    assert independence.label_run_preflight in label_run_preflight.PREFLIGHT_CHECKS


async def test_minimal_pairs_honour_the_alias(client: httpx.AsyncClient, gen: Gen) -> None:
    from src.operators.errors import OperatorError

    run_id, table = await minimal_run(client, gen)
    k = keys(table)
    publish_judge(
        "lr_alias",
        {k["the cat is happy today"]: ("yes", False), k["the cat is sad today"]: ("no", False)},
        model=JUDGE_MODEL,
    )
    _house(JUDGE_MODEL, GEN_MODEL)
    with pytest.raises(OperatorError) as refused:
        join(table, run_id, "lr_alias")
    assert refused.value.code == "judge_is_generator"
    assert refused.value.details["conflicts"][0]["family"] == HOUSE


async def test_a_label_runs_jlens_warning_honours_the_alias(
    client: httpx.AsyncClient, gen: Gen
) -> None:
    """026 FR-026.33 through the live label-run route: a subject of another maker's name is
    ``judge_is_subject`` once the operator says the two are one family."""
    gen.fake.resident = {**gen.fake.resident, "name": JUDGE_MODEL, "repo_id": f"x/{JUDGE_MODEL}"}
    rubric = (await client.post("/api/v1/rubrics", json={"name": "j/al", "body": RUBRIC})).json()
    version = make_version(version_table(["one", "two"]))
    body = {**judge_body(version, rubric["id"]), "subject_model": "acme/Subject-Model-7B"}
    first = await client.post("/api/v1/label-runs", json=body)
    assert first.status_code == 201 and first.json()["independence_warnings"] == [], first.text
    model = str(first.json()["labeler_identity"]["model_id"])
    _house(model, "acme/Subject-Model-7B")
    second = await client.post("/api/v1/label-runs", json=body)
    assert second.status_code == 201, second.text
    assert [w["code"] for w in second.json()["independence_warnings"]] == ["judge_is_subject"]


async def test_the_corrections_list_honours_the_alias(client: httpx.AsyncClient, gen: Gen) -> None:
    """``math_fixes._same_family_runs``: a stored run a judge of the generator's (aliased) family
    graded is listed for a re-run."""
    from src.services import math_fixes

    run_id, _ = await completed_run(client, gen)

    def listed() -> list[str]:
        with sync_session_factory()() as db:
            return [item.id for item in math_fixes._same_family_runs(db)]

    assert run_id not in listed()
    _house(JUDGE_MODEL, GEN_MODEL)
    assert run_id in listed()


async def test_the_corrections_list_honours_the_alias_for_label_runs(
    client: httpx.AsyncClient, gen: Gen
) -> None:
    """The label-run half of ``_same_family_runs``: a completed classifier run over a version
    holding a generation run's rows is listed once its model's family is aliased to the
    generator's (the mutation control of 2026-12-18 found this pass-through unpinned)."""
    from src.services import math_fixes
    from tests.support.calibration_fixtures import make_run

    run_id, _ = await completed_run(client, gen)
    holding = make_version(
        version_table(["one"]), bindings=[{"kind": "generation_run", "id": run_id}]
    )
    label_run = make_run(holding, {}, model_id=JUDGE_MODEL)

    def listed() -> list[str]:
        with sync_session_factory()() as db:
            return [item.id for item in math_fixes._same_family_runs(db)]

    assert str(label_run.id) not in listed()
    _house(JUDGE_MODEL, GEN_MODEL)
    assert str(label_run.id) in listed()

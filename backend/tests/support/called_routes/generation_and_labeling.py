"""Called-route cases: generation_and_labeling (023 FTASKS 6.x). See ``tests/support/called_routes/__init__.py``.

The routes of features 005 (decision templates, rubrics, endpoint roles, label runs, the sample and
keep-share previews), 007 (generation templates and runs, steering comparison, diversity) and 009's
minimal-pair chain. Each builder sets up the same fakes the route's own tests use:

- labeling (005): ``labeling_fixtures``' fake miServer and TEI behind ``endpoint_caller``'s
  transport factory, Celery sends captured, label jobs run in process through the real task body;
- generation (007, 009): ``generation_fixtures``' fake miServer on a REAL loopback port (both the
  native and the relay path reach it as production reaches miServer), generation jobs run in
  process. One loopback server per process is started on first use; each case swaps in its own
  fake, so no case sees another's requests.

Everything a builder changes in process state goes through ``ctx.monkeypatch``, so it is undone at
the end of the case.
"""

from __future__ import annotations

import uuid
from typing import Any

from tests.support.called_routes import Call, Case, Ctx

API = "/api/v1"
RUNS = f"{API}/generation-runs"
CHAINS = f"{API}/minimal-pair-chains"
QUESTION = "Is this text intended to be humorous?"

#: A decision template (TEI classification), as ``test_templates_api`` saves one.
TEI_BODY = {
    "kind": "tei_classification",
    "render": "{text}",
    "input_fields": ["text"],
    "label_set": ["benign", "injection"],
    "positive_class": "injection",
    "label_map": {"SAFE": "benign", "INJECTION": "injection"},
}
#: A judge rubric, as ``test_judge_and_rederive`` saves one.
RUBRIC = {
    "style": "binary",
    "messages": [
        {"role": "user", "content": "Is this funny? {text}\nEnd with VERDICT: yes or no."}
    ],
    "input_fields": ["text"],
    "parser": "verdict_line_v1",
    "allowed_verdicts": ["yes", "no"],
}
GEN_TEMPLATE = {"prompt": "Answer: {prompt}"}


# --- shared setup -----------------------------------------------------------------------------


async def _json(ctx: Ctx, method: str, path: str, status: int, **kw: Any) -> Any:
    response = await ctx.http.request(method, path, **kw)
    assert response.status_code == status, (method, path, response.status_code, response.text)
    return response.json()


def _lab(ctx: Ctx) -> Any:
    """``labeling_fixtures.labeling`` through ``ctx.monkeypatch``: the fake miServer and TEI behind
    the transport factory, Celery sends captured, label jobs in process."""
    from src.clients import endpoint_caller
    from src.core.celery_app import celery_app
    from src.workers import label_run_tasks
    from tests.support.fake_miserver import ORIGIN, TEI_ORIGIN, FakeMiServer, FakeTEI, route
    from tests.support.labeling_fixtures import Labeling, set_operator

    millm, tei = FakeMiServer(), FakeTEI()
    state = Labeling(millm, tei, ctx.data_dir)
    mp = ctx.monkeypatch
    mp.setattr(endpoint_caller, "_transport_factory", route({ORIGIN: millm, TEI_ORIGIN: tei}))
    mp.setattr(celery_app, "send_task", state.send_task)
    mp.setattr(label_run_tasks, "_engine", state.engine)
    mp.setattr(label_run_tasks, "_next_jobs", lambda: None)
    set_operator(ctx.operator_name)
    return state


_SERVER: Any = None


def _gen(ctx: Ctx) -> Any:
    """``generation_fixtures.gen`` through ``ctx.monkeypatch``: a fresh fake miServer behind the
    process's loopback server, the generation and judge roles pointed at it, jobs in process."""
    global _SERVER
    from src.clients import endpoint_caller
    from src.core.celery_app import celery_app
    from src.operators import endpoint_port
    from src.services import labeling_ports
    from src.workers import generation_tasks
    from tests.support.generation_fixtures import (
        GEN_MODEL,
        JUDGE_MODEL,
        FakeMillmServer,
        Gen,
        default_fake,
        set_operator,
        set_role,
    )

    if _SERVER is None:
        _SERVER = FakeMillmServer(default_fake()).__enter__()
    mp = ctx.monkeypatch
    fake = default_fake()
    mp.setattr(_SERVER, "fake", fake)
    mp.setattr(endpoint_caller, "_transport_factory", None)
    mp.setattr(endpoint_port, "_resolver", endpoint_port.resolver())
    mp.setattr(endpoint_port, "_leases", endpoint_port.lease_manager())
    labeling_ports.install()
    state = Gen(fake, _SERVER, ctx.data_dir)
    set_operator(ctx.operator_name)
    set_role("generation", state.base_url, GEN_MODEL)
    set_role("judge", state.base_url, JUDGE_MODEL)
    mp.setattr(celery_app, "send_task", state.send_task)
    mp.setattr(generation_tasks, "_engine", state.engine)
    mp.setattr(generation_tasks, "_next_jobs", lambda: None)
    return state


async def _classifier(
    ctx: Ctx, n: int = 6, extra: dict[str, list[Any]] | None = None
) -> tuple[Any, str, str]:
    """The labeling fakes, a classifier role, a version of ``n`` rows (plus ``extra`` metadata
    columns) and the built-in JEV template (``tests/integration/labeling/helpers.setup_classifier``).
    """
    from tests.support.labeling_fixtures import make_version, set_role

    lab = _lab(ctx)
    set_role("classifier")
    version_id = make_version(ctx.data_dir, [f"row {i:06d}" for i in range(n)], extra=extra)
    listed = await _json(ctx, "GET", f"{API}/decision-templates", 200)
    (jev,) = [t for t in listed if t["name"] == "jev/noul-bare-v1"]
    return lab, version_id, str(jev["id"])


def _classifier_body(version_id: str, template_id: str, **kw: Any) -> dict[str, Any]:
    return {
        "input_version_id": version_id,
        "role": "classifier",
        "template_id": template_id,
        "question": QUESTION,
        "field_map": {"text": "text"},
        "threshold_positive": 0.5,
        "threshold_negative": 0.2,
        "positive_label": "funny",
        "negative_label": "not funny",
        **kw,
    }


async def _label_run(ctx: Ctx, n: int = 6) -> tuple[Any, str, str]:
    """A completed classifier label run: (fakes, version id, run id)."""
    lab, version_id, template_id = await _classifier(ctx, n)
    run = await _json(
        ctx, "POST", f"{API}/label-runs", 201, json=_classifier_body(version_id, template_id)
    )
    assert lab.run_until_done(run["id"]).state == "completed"
    return lab, version_id, str(run["id"])


#: A version column the data already has (``truth``) and a stratum (``genre``), as
#: ``test_label_agreement`` and ``test_disagreement_handoff`` build them.
N_TRUTH = 20
TRUTH = [i % 2 == 0 for i in range(N_TRUTH)]
GENRES = [("ga", "gb", "gc")[i % 3] for i in range(N_TRUTH)]


async def _second_opinion(ctx: Ctx) -> tuple[Any, str]:
    """A completed classifier run over a version with a ``truth`` column, as a hand-off's second
    opinion (``target_column`` and ``handoff_id`` set, ``dataworks_start_label_run``'s fields)."""
    lab, version_id, template_id = await _classifier(
        ctx, N_TRUTH, extra={"truth": TRUTH, "genre": GENRES}
    )
    body = _classifier_body(version_id, template_id, target_column="truth", handoff_id="ho-1")
    run = await _json(ctx, "POST", f"{API}/label-runs", 201, json=body)
    assert lab.run_until_done(run["id"]).state == "completed"
    return lab, str(run["id"])


async def _judge_run(ctx: Ctx, lab: Any, version_id: str, name: str) -> str:
    """A completed judge label run over ``version_id``."""
    from tests.support.labeling_fixtures import set_role

    set_role("judge", model="JEV-9B-decision", protocol="openai_chat")
    rubric = await _json(ctx, "POST", f"{API}/rubrics", 201, json={"name": name, "body": RUBRIC})
    body = {
        "input_version_id": version_id,
        "role": "judge",
        "rubric_id": rubric["id"],
        "field_map": {"text": "text"},
        "sampling": {"seed": 11},
    }
    run = await _json(ctx, "POST", f"{API}/label-runs", 201, json=body)
    assert lab.run_until_done(run["id"]).state == "completed"
    return str(run["id"])


async def _decision_template(ctx: Ctx) -> str:
    created = await _json(
        ctx,
        "POST",
        f"{API}/decision-templates",
        201,
        json={"name": "deberta/called", "body": TEI_BODY},
    )
    return str(created["id"])


async def _rubric(ctx: Ctx) -> str:
    created = await _json(
        ctx,
        "POST",
        f"{API}/rubrics",
        201,
        json={"name": "j/called", "body": RUBRIC, "behaviour_key": "key-one"},
    )
    return str(created["id"])


async def _gen_template(ctx: Ctx) -> str:
    created = await _json(
        ctx,
        "POST",
        f"{API}/generation-templates",
        201,
        json={"name": "t-called", "kind": "respond", "body": GEN_TEMPLATE},
    )
    return str(created["id"])


async def _respond_template(ctx: Ctx) -> str:
    listed = await _json(ctx, "GET", f"{API}/generation-templates", 200, params={"kind": "respond"})
    (builtin,) = [t for t in listed["items"] if t["name"] == "respond-v1"]
    return str(builtin["id"])


def _seed_version(n: int = 4) -> str:
    from tests.support.generation_fixtures import make_version, texts, version_table

    return make_version(version_table(texts(n)))


async def _generation_run(ctx: Ctx, gen: Any, **kw: Any) -> str:
    """A completed standard generation run over a fresh version."""
    from tests.support.generation_fixtures import run_body

    version = _seed_version()
    template = await _respond_template(ctx)
    started = await _json(ctx, "POST", RUNS, 202, json=run_body(version, template, **kw))
    run = gen.run_until_done(started["id"])
    assert run.state == "completed", run.error
    return str(started["id"])


# --- decision templates and rubrics (005) -----------------------------------------------------


async def list_decision_templates(ctx: Ctx) -> Call:
    return Call("GET", f"{API}/decision-templates", params={"page": 1, "limit": 50})


async def get_decision_template(ctx: Ctx) -> Call:
    return Call("GET", f"{API}/decision-templates/{await _decision_template(ctx)}")


async def create_decision_template(ctx: Ctx) -> Call:
    return Call("POST", f"{API}/decision-templates", json={"name": "deberta/x", "body": TEI_BODY})


async def clone_decision_template(ctx: Ctx) -> Call:
    template = await _decision_template(ctx)
    return Call("POST", f"{API}/decision-templates/{template}/clone", json={"body": None})


async def list_rubrics(ctx: Ctx) -> Call:
    await _rubric(ctx)
    return Call(
        "GET", f"{API}/rubrics", params={"behaviour_key": "key-one", "page": 1, "limit": 50}
    )


async def get_rubric(ctx: Ctx) -> Call:
    return Call("GET", f"{API}/rubrics/{await _rubric(ctx)}")


async def create_rubric(ctx: Ctx) -> Call:
    return Call(
        "POST",
        f"{API}/rubrics",
        json={"name": "r/new", "body": RUBRIC, "behaviour_key": "key-one"},
    )


async def patch_rubric(ctx: Ctx) -> Call:
    return Call("PATCH", f"{API}/rubrics/{await _rubric(ctx)}", json={"behaviour_key": "key-two"})


async def clone_rubric(ctx: Ctx) -> Call:
    rubric = await _rubric(ctx)
    body = {**RUBRIC, "allowed_verdicts": ["yes", "no"], "parser": "verdict_line_v1"}
    body["messages"] = [{"role": "user", "content": "Funny? {text}\nEnd with VERDICT: yes or no."}]
    return Call(
        "POST",
        f"{API}/rubrics/{rubric}/clone",
        json={"body": body, "behaviour_key": "key-two"},
    )


# --- endpoint roles (Foundation, 005, 014) ----------------------------------------------------


async def list_endpoint_roles(ctx: Ctx) -> Call:
    from tests.support.labeling_fixtures import set_role

    set_role("classifier")
    return Call("GET", f"{API}/endpoint-roles", params={"page": 1, "limit": 50})


async def put_endpoint_role(ctx: Ctx) -> Call:
    """The operator's write with a key (``dataworks_set_endpoint_key``'s body); an agent's is the
    gated ``202``, answered by the pending envelope."""
    return Call(
        "PUT",
        f"{API}/endpoint-roles/judge",
        json={
            "protocol": "openai_chat",
            "base_url": "http://judge.test/v1",
            "model_id": "m",
            "api_key": "sk-test-called-route-key-0123456789",
            "inherit_from_judge": False,
            "use_mode": "own",
        },
    )


async def fetch_models(ctx: Ctx) -> Call:
    """The judge role on the loopback fake miServer: the listing has its own HTTP client (no
    ``endpoint_caller`` transport), so it reaches the fake over real HTTP, as it reaches a server.
    """
    _gen(ctx)
    return Call("GET", f"{API}/endpoint-roles/judge/models")


async def test_endpoint_role(ctx: Ctx) -> Call:
    from tests.support.labeling_fixtures import set_role

    _lab(ctx)
    set_role("classifier")
    return Call("POST", f"{API}/endpoint-roles/classifier/test")


# --- labeling previews and probes (005, 009) --------------------------------------------------


async def label_sample(ctx: Ctx) -> Call:
    _, version_id, template_id = await _classifier(ctx, n=6)
    body = _classifier_body(version_id, template_id, rows=3, seed=0)
    for key in ("positive_label", "negative_label"):
        body.pop(key)
    return Call("POST", f"{API}/labeling/sample", json=body)


def _keep_share_body(version_id: str, template_id: str) -> dict[str, Any]:
    return {
        "input_version_id": version_id,
        "role": "classifier",
        "template_id": template_id,
        "question": QUESTION,
        "field_map": {"text": "text"},
        "threshold_positive": 0.5,
        "threshold_negative": 0.2,
        "seed": 0,
    }


async def start_keep_share(ctx: Ctx) -> Call:
    _, version_id, template_id = await _classifier(ctx, n=6)
    return Call(
        "POST", f"{API}/labeling/keep-share", json=_keep_share_body(version_id, template_id)
    )


async def get_keep_share(ctx: Ctx) -> Call:
    """A completed preview: the job queued through the route, then run in process."""
    from src.workers import label_run_tasks

    _, version_id, template_id = await _classifier(ctx, n=6)
    queued = await _json(
        ctx,
        "POST",
        f"{API}/labeling/keep-share",
        202,
        json=_keep_share_body(version_id, template_id),
    )
    assert label_run_tasks.preview_job(queued["job_id"])["outcome"] == "completed"
    return Call("GET", f"{API}/labeling/keep-share/{queued['job_id']}")


async def list_probes(ctx: Ctx) -> Call:
    """miServer's probe list from the fake miServer the labeling fakes route to, as
    ``test_probe_verdict_runs``' ``millm`` fixture sets it: one probe fitted on the resident model,
    with its training set, evaluations, label mapping and concept (every optional fact present)."""
    from src.core.config import get_settings
    from tests.support.fake_miserver import ORIGIN, probe_row

    lab = _lab(ctx)
    lab.millm.resident = {
        "id": 3,
        "name": "Llama-3.1-8B-Instruct",
        "repo_id": "meta-llama/Llama-3.1-8B-Instruct",
        "revision": "0e9e39f249a16976918f6564b8830bc894c89659",
        "quantization": "FP16",
    }
    lab.millm.probes = {
        "pr_humor": probe_row(
            "pr_humor",
            hf_id="meta-llama/Llama-3.1-8B-Instruct",
            label_mapping={"humorous": "positive", "not_humorous": "negative"},
            concept="humor",
            trained_at="2026-10-18T08:00:00Z",
            train_dataset={"hf_id": "CreativeLang/ColBERT_Humor_Detection", "split": "train"},
            evaluations=[
                {
                    "dataset": {"hf_id": "CreativeLang/ColBERT_Humor_Detection", "split": "test"},
                    "distribution": "in_distribution",
                    "n_positive": 10,
                    "n_negative": 10,
                    "auroc": 0.749,
                }
            ],
        )
    }
    ctx.monkeypatch.setattr(get_settings(), "millm_base_url", ORIGIN)
    return Call("GET", f"{API}/labeling/probes", params={"page": 1, "limit": 50})


# --- label runs (005, 017) --------------------------------------------------------------------


async def plan_label_run(ctx: Ctx) -> Call:
    _, version_id, template_id = await _classifier(ctx, n=6)
    import json

    request = _classifier_body(version_id, template_id)
    return Call(
        "GET",
        f"{API}/label-runs/plan",
        params={"request": json.dumps(request, sort_keys=True)},
    )


async def start_label_run(ctx: Ctx) -> Call:
    _, version_id, template_id = await _classifier(ctx, n=6)
    return Call("POST", f"{API}/label-runs", json=_classifier_body(version_id, template_id))


async def request_endpoint_override(ctx: Ctx) -> Call:
    """ENH-011 DW-2: a classifier start on a ``private_only`` version is refused (409
    ``SENSITIVE_DATA_EXTERNAL_ENDPOINT``: the fake miServer's host is not local); the operator files
    the one-run override the refusal names (``tests/integration/endpoint_locality/test_override.py``).
    """
    from tests.integration.endpoint_locality.helpers import make_version as marked_version

    _, _, template_id = await _classifier(ctx, n=6)
    version_id = marked_version(
        ctx.data_dir, [f"row {i:06d}" for i in range(6)], floor="private_only"
    )
    refused = await ctx.http.post(
        f"{API}/label-runs", json=_classifier_body(version_id, template_id)
    )
    assert refused.status_code == 409, refused.text
    nxt = refused.json()["error"]["details"]["next"]
    assert nxt["tool"] == "dataworks_request_endpoint_override", nxt
    return Call(
        "POST",
        f"{API}/endpoint-overrides",
        json={**nxt["args"], "reason": "the operator's own second opinion on six rows"},
    )


async def list_label_runs(ctx: Ctx) -> Call:
    _, version_id, _ = await _label_run(ctx)
    return Call(
        "GET",
        f"{API}/label-runs",
        params={"input_version_id": version_id, "include_archived": False, "page": 1, "limit": 50},
    )


async def get_label_run(ctx: Ctx) -> Call:
    _, _, run_id = await _label_run(ctx)
    return Call("GET", f"{API}/label-runs/{run_id}")


async def get_label_run_labels(ctx: Ctx) -> Call:
    _, _, run_id = await _label_run(ctx)
    return Call("GET", f"{API}/label-runs/{run_id}/labels", params={"page": 1, "limit": 100})


async def archive_label_run(ctx: Ctx) -> Call:
    _, _, run_id = await _label_run(ctx)
    return Call("POST", f"{API}/label-runs/{run_id}/archive", json={"reason": "test run"})


async def unarchive_label_run(ctx: Ctx) -> Call:
    _, _, run_id = await _label_run(ctx)
    await _json(ctx, "POST", f"{API}/label-runs/{run_id}/archive", 200, json={"reason": "x"})
    return Call("POST", f"{API}/label-runs/{run_id}/unarchive", json={})


async def rederive_label_run(ctx: Ctx) -> Call:
    _, _, run_id = await _label_run(ctx)
    return Call(
        "POST",
        f"{API}/label-runs/{run_id}/rederive",
        json={"threshold_positive": 0.6, "threshold_negative": 0.3},
    )


async def aggregate_label_runs(ctx: Ctx) -> Call:
    """Two judge runs over one version (``test_judge_and_rederive``'s aggregate)."""
    from tests.support.labeling_fixtures import make_version

    lab = _lab(ctx)
    version_id = make_version(ctx.data_dir, [f"row {i:06d}" for i in range(6)])
    first = await _judge_run(ctx, lab, version_id, "j/one")
    second = await _judge_run(ctx, lab, version_id, "j/two")
    return Call("POST", f"{API}/label-runs/aggregate", json={"run_ids": [first, second]})


# --- generation templates (007) ---------------------------------------------------------------


async def list_generation_templates(ctx: Ctx) -> Call:
    return Call(
        "GET", f"{API}/generation-templates", params={"kind": "respond", "page": 1, "limit": 50}
    )


async def get_generation_template(ctx: Ctx) -> Call:
    return Call("GET", f"{API}/generation-templates/{await _gen_template(ctx)}")


async def create_generation_template(ctx: Ctx) -> Call:
    return Call(
        "POST",
        f"{API}/generation-templates",
        json={
            "name": "respond-x",
            "kind": "respond",
            "body": {"prompt": "{prompt}"},
            "behaviour_key": "key-one",
            "check_phrases": ["a phrase"],
        },
    )


async def clone_generation_template(ctx: Ctx) -> Call:
    template = await _gen_template(ctx)
    return Call(
        "POST",
        f"{API}/generation-templates/{template}/clone",
        json={"body": {"prompt": "Reply: {prompt}"}, "behaviour_key": "key-two"},
    )


# --- generation runs (007) --------------------------------------------------------------------


async def plan_generation(ctx: Ctx) -> Call:
    from tests.support.generation_fixtures import run_body

    _gen(ctx)
    version = _seed_version()
    return Call("POST", f"{RUNS}/plan", json=run_body(version, await _respond_template(ctx)))


async def start_generation(ctx: Ctx) -> Call:
    from tests.support.generation_fixtures import run_body

    _gen(ctx)
    version = _seed_version()
    return Call("POST", RUNS, json=run_body(version, await _respond_template(ctx)))


async def list_generation_runs(ctx: Ctx) -> Call:
    await _generation_run(ctx, _gen(ctx))
    return Call("GET", RUNS, params={"include_archived": False, "page": 1, "limit": 50})


async def get_generation_run(ctx: Ctx) -> Call:
    return Call("GET", f"{RUNS}/{await _generation_run(ctx, _gen(ctx))}")


async def get_generation_records(ctx: Ctx) -> Call:
    run_id = await _generation_run(ctx, _gen(ctx))
    return Call("GET", f"{RUNS}/{run_id}/records", params={"page": 1, "limit": 50})


async def get_generation_breakdown(ctx: Ctx) -> Call:
    """MCP gap W3-a: a finished run's outcomes per template, with no column named (the default)."""
    run_id = await _generation_run(ctx, _gen(ctx))
    return Call("GET", f"{RUNS}/{run_id}/breakdown")


async def archive_generation_run(ctx: Ctx) -> Call:
    run_id = await _generation_run(ctx, _gen(ctx))
    return Call("POST", f"{RUNS}/{run_id}/archive", json={"reason": "test run"})


async def unarchive_generation_run(ctx: Ctx) -> Call:
    run_id = await _generation_run(ctx, _gen(ctx))
    await _json(ctx, "POST", f"{RUNS}/{run_id}/archive", 200, json={"reason": "x"})
    return Call("POST", f"{RUNS}/{run_id}/unarchive", json={})


async def preview_generation(ctx: Ctx) -> Call:
    _gen(ctx)
    return Call(
        "POST", f"{RUNS}/preview", json={"prompts": ["Tell a joke."], "setting": {"kind": "none"}}
    )


async def label_run_agreement(ctx: Ctx) -> Call:
    _, run_id = await _second_opinion(ctx)
    return Call(
        "GET",
        f"{API}/label-runs/{run_id}/agreement",
        params={"column": "truth", "by": ["genre"], "limit": 20, "handoff_id": "ho-1"},
    )


async def review_disagreements(ctx: Ctx) -> Call:
    """The hand-off's disagreements (the fake's outcomes against ``truth``) go to review."""
    await _second_opinion(ctx)
    return Call(
        "POST", f"{API}/label-runs/handoffs/ho-1/review", json={"column": "truth", "by": ["genre"]}
    )


async def resume_label_run(ctx: Ctx) -> Call:
    """A run cancelled before its job started (the cancel route), then resumed by the operator
    (an unpaid run: no approval)."""
    _, version_id, template_id = await _classifier(ctx, n=6)
    run = await _json(
        ctx, "POST", f"{API}/label-runs", 201, json=_classifier_body(version_id, template_id)
    )
    cancelled = await _json(ctx, "POST", f"{API}/label-runs/{run['id']}/cancel", 200)
    assert cancelled["state"] == "cancelled", cancelled
    return Call("POST", f"{API}/label-runs/{run['id']}/resume")


# --- generation: steering, pairs, builds, independence, diversity (007, 017) ------------------

SAE_SETTING = {"kind": "inline", "features": [{"index": 4127, "strength": 0.0}]}
#: A miServer profile, as ``test_steered_run`` serves one (and an always-on active profile, so
#: "unsteered" is never trivially true).
PROFILE = {
    "id": "prof-1",
    "name": "humor",
    "description": None,
    "model_id": "gen-model-7b",
    "layer": 11,
    "steering": {"4127": 6.0},
    "is_active": False,
    "source_kind": "manual",
    "intensity": 1.0,
    "sensing_enabled": False,
    "created_at": "2026-10-01T00:00:00Z",
    "updated_at": "2026-10-01T00:00:00Z",
}


def _profiles(gen: Any) -> None:
    from tests.support.generation_fixtures import SAE

    gen.fake.profiles = {
        "prof-1": {**PROFILE, "sae_id": SAE},
        "prof-active": {
            **PROFILE,
            "sae_id": SAE,
            "id": "prof-active",
            "name": "always-on",
            "steering": {"9": 3.0},
            "is_active": True,
        },
    }
    gen.fake.active_profile_id = "prof-active"


def _inline_a() -> dict[str, Any]:
    from tests.support.generation_fixtures import SAE

    return {**SAE_SETTING, "sae_id": SAE}


async def compare_settings(ctx: Ctx) -> Call:
    _profiles(_gen(ctx))
    return Call(
        "POST",
        f"{API}/steering-settings/compare",
        json={"setting_a": _inline_a(), "setting_b": {"kind": "profile", "profile_name": "humor"}},
    )


async def get_generation_pairs(ctx: Ctx) -> Call:
    """A completed steered-pairs run over a DPO version (``test_steered_run``)."""
    import pyarrow as pa

    from tests.support.generation_fixtures import make_version, run_body, version_table

    gen = _gen(ctx)
    _profiles(gen)
    table = version_table(["prompt one", "prompt two", "prompt three"])
    for column in ("chosen", "rejected"):
        table = table.append_column(column, pa.array([None] * table.num_rows, pa.string()))
    version = make_version(
        table,
        target_type="dpo",
        roles={
            "prompt": "content",
            "chosen": "content",
            "rejected": "content",
            "completion": "metadata",
        },
    )
    body = run_body(
        version,
        await _respond_template(ctx),
        mode="steered_pairs",
        target_type="dpo",
        sample_size=3,
        setting_a=_inline_a(),
        setting_b={"kind": "profile", "profile_name": "humor"},
        chosen_side="b",
    )
    started = await _json(ctx, "POST", RUNS, 202, json=body)
    run = gen.run_until_done(started["id"])
    assert run.state == "completed", run.error
    return Call("GET", f"{RUNS}/{started['id']}/pairs", params={"page": 1, "limit": 50})


async def resume_generation(ctx: Ctx) -> Call:
    """A run cancelled before its job started (the cancel route), then resumed."""
    from tests.support.generation_fixtures import run_body

    _gen(ctx)
    version = _seed_version()
    started = await _json(
        ctx, "POST", RUNS, 202, json=run_body(version, await _respond_template(ctx))
    )
    cancelled = await _json(ctx, "POST", f"{RUNS}/{started['id']}/cancel", 200)
    assert cancelled["state"] == "cancelled", cancelled
    return Call("POST", f"{RUNS}/{started['id']}/resume")


def _driver(ctx: Ctx) -> Any:
    """002's REAL build driver over the PRODUCTION operator registry, as
    ``test_candidate_and_filter_builds``' ``driver`` fixture installs it."""
    from src.core.celery_app import celery_app
    from src.operators import executor
    from src.operators import registry as registry_module
    from src.operators.registry import OperatorRegistry
    from src.services import operator_port
    from src.workers import version_build_tasks
    from tests.support.operator_build_driver import RealDriver

    mp = ctx.monkeypatch
    reg = OperatorRegistry.build(catalogues=(), entry_points=())
    mp.setattr(operator_port, "_registry", reg)
    mp.setattr(registry_module, "_process", reg)
    drv = RealDriver(reg)
    mp.setattr(executor, "send_task", drv.record_step)
    mp.setattr(celery_app, "send_task", drv.send_task)
    mp.setattr(version_build_tasks, "_send_task", drv.send_task)
    mp.setattr(version_build_tasks, "emit", drv.emit)
    return drv


async def candidate_build(ctx: Ctx) -> Call:
    """A completed run; the build request queues 002's build job (``202``)."""
    run_id = await _generation_run(ctx, _gen(ctx))
    _driver(ctx)
    return Call("POST", f"{RUNS}/{run_id}/candidate-build", json={"seed": 7})


async def independence_check(ctx: Ctx) -> Call:
    """The classifier role on the loopback fake miServer against a completed run's recorded
    generator (``test_classifier_independence``, with a real run in place of a hand-made row)."""
    from tests.support.generation_fixtures import set_role

    gen = _gen(ctx)
    run_id = await _generation_run(ctx, gen)
    set_role("classifier", gen.base_url, "JEV-9B-decision", protocol="openai_scoring")
    return Call(
        "POST",
        f"{RUNS}/independence-check",
        json={
            "mode": "standard",
            "generator_setting": {"kind": "none"},
            "role": "classifier",
            "generator_run_ids": [run_id],
        },
    )


# --- minimal-pair chains (009) ----------------------------------------------------------------

MP_RUBRIC = {
    "style": "binary",
    "messages": [
        {
            "role": "user",
            "content": "Does ROW express joy?\nROW: {text}\nEND\nEnd with VERDICT: yes or no.",
        }
    ],
    "input_fields": ["text"],
    "parser": "verdict_line_v1",
    "allowed_verdicts": ["yes", "no"],
}
#: Seed rows and the generator's edit of each (``test_minimal_pair_chain``'s SEEDS, shortened).
MP_SEEDS = {
    "the cat is happy today": "the cat is sad today",
    "the dog is happy now": "the dog is sad now",
    "the fox is happy here": "the fox is very happy here",
}


def _detector_version() -> str:
    """A detector version with a held-out split, as ``test_minimal_pair_chain`` builds one."""
    import pyarrow as pa

    from src.services.row_keys import compute_row_key
    from tests.support.generation_fixtures import make_version

    rows: list[dict[str, Any]] = []
    for split, texts in (("train", list(MP_SEEDS)), ("test", ["held out happy row"])):
        for text in texts:
            row: dict[str, Any] = {"text": text, "label": "joy" if "happy" in text else "none"}
            row["_dw_row_key"] = compute_row_key(row, ["text"])
            row.update(
                {
                    "_dw_occurrence": 0,
                    "_dw_split": split,
                    "_dw_origin": "source",
                    "_dw_source_id": None,
                    "_dw_source_locator": None,
                    "_dw_parent_keys": None,
                }
            )
            rows.append(row)
    schema = pa.schema(
        [
            ("text", pa.string()),
            ("label", pa.string()),
            ("_dw_row_key", pa.string()),
            ("_dw_occurrence", pa.int32()),
            ("_dw_split", pa.string()),
            ("_dw_origin", pa.string()),
            ("_dw_source_id", pa.string()),
            ("_dw_source_locator", pa.string()),
            ("_dw_parent_keys", pa.list_(pa.string())),
        ]
    )
    return make_version(
        pa.Table.from_pylist(rows, schema=schema),
        target_type="detector",
        roles={"text": "content", "label": "metadata"},
    )


async def _chain_body(ctx: Ctx) -> dict[str, Any]:
    _gen(ctx)
    listed = await _json(ctx, "GET", f"{API}/generation-templates", 200, params={"kind": "respond"})
    (template,) = [t for t in listed["items"] if t["name"] == "minimal-pair-v1"]
    rubric = await _json(
        ctx, "POST", f"{API}/rubrics", 201, json={"name": "mp/joy", "body": MP_RUBRIC}
    )
    return {
        "input_version_id": _detector_version(),
        "text_column": "text",
        "seed_splits": ["train"],
        "sample_size": 50,
        "seed": 5,
        "respond_template_id": template["id"],
        "rubric_id": rubric["id"],
        "flip_from": "yes",
        "flip_to": "no",
        "judge_seed": 1,
        "max_edit_words": 3,
    }


async def _chain(ctx: Ctx) -> str:
    """A started chain: stage one (its generation run) queued."""
    started = await _json(ctx, "POST", CHAINS, 202, json=await _chain_body(ctx))
    return str(started["id"])


async def plan_chain(ctx: Ctx) -> Call:
    return Call("POST", f"{CHAINS}/plan", json=await _chain_body(ctx))


async def start_chain(ctx: Ctx) -> Call:
    return Call("POST", CHAINS, json=await _chain_body(ctx))


async def list_chains(ctx: Ctx) -> Call:
    await _chain(ctx)
    return Call("GET", CHAINS, params={"page": 1, "limit": 50})


async def get_chain(ctx: Ctx) -> Call:
    return Call("GET", f"{CHAINS}/{await _chain(ctx)}")


async def cancel_chain(ctx: Ctx) -> Call:
    return Call("POST", f"{CHAINS}/{await _chain(ctx)}/cancel")


async def resume_chain(ctx: Ctx) -> Call:
    """A chain cancelled at its generation stage (the job never started), then resumed."""
    chain_id = await _chain(ctx)
    cancelled = await _json(ctx, "POST", f"{CHAINS}/{chain_id}/cancel", 200)
    assert cancelled["state"] == "cancelled", cancelled
    return Call("POST", f"{CHAINS}/{chain_id}/resume")


# --- diversity (007) --------------------------------------------------------------------------


def _diversity_lineage(ctx: Ctx) -> str:
    """A child version (its parent's rows plus generated rows) and the embeddings role on the
    loopback fake, with the report's resampling cut as ``test_diversity_report``'s ``small`` does.
    Returns the child's id."""
    import random

    from src.core.config import get_settings
    from tests.support.generation_fixtures import make_version, set_role, version_table

    gen = _gen(ctx)
    settings = get_settings()
    ctx.monkeypatch.setattr(settings, "diversity_bootstrap_resamples", 200)
    ctx.monkeypatch.setattr(settings, "diversity_cluster_k", 8)
    set_role("embeddings", gen.base_url, "embed-model", protocol="openai_embeddings")
    topics = [[f"t{t}w{i}" for i in range(80)] for t in range(8)]

    def sentences(n: int, seed: int) -> list[str]:
        rng = random.Random(seed)  # noqa: S311 - a test corpus
        return [" ".join(rng.choice(topics[i % 8]) for _ in range(14)) for i in range(n)]

    import pyarrow as pa

    def with_completions(table: pa.Table, completions: list[str]) -> pa.Table:
        index = table.schema.get_field_index("completion")
        return table.set_column(index, "completion", pa.array(completions, pa.string()))

    n_source, generated = 300, sentences(120, 7)
    prompts, answers = sentences(n_source, 1), sentences(n_source, 2)
    held = ["held answer one", "held answer two"]
    # Fixed ids: the report seeds its sampling, bootstrap and controls from the version id
    # (``test_diversity_report.fixture_id``), so a fixed id makes every run the same run.
    reference = make_version(
        with_completions(version_table(prompts, test=["held one", "held two"]), answers + held),
        version_id=str(uuid.uuid5(uuid.NAMESPACE_URL, "midataworks-test:called-routes:reference")),
    )
    child_table = version_table(
        prompts, test=["held one", "held two"], generated=sentences(len(generated), 9)
    )
    child = make_version(
        with_completions(child_table, answers + held + generated),
        parent=reference,
        bindings=[{"kind": "generation_run", "id": "gr_fixture"}],
        version_id=str(uuid.uuid5(uuid.NAMESPACE_URL, "midataworks-test:called-routes:child")),
    )
    return child


async def run_diversity(ctx: Ctx) -> Call:
    child = _diversity_lineage(ctx)
    return Call("POST", f"{API}/versions/{child}/diversity", json={})


async def get_diversity(ctx: Ctx) -> Call:
    """A completed report: queued through the route, then run in process."""
    from src.workers import diversity_tasks

    child = _diversity_lineage(ctx)
    queued = await _json(ctx, "POST", f"{API}/versions/{child}/diversity", 202, json={})
    outcome = diversity_tasks.report_job(queued["job_id"])
    assert outcome["outcome"] == "completed", outcome
    return Call("GET", f"{API}/versions/{child}/diversity", params={"column": "completion"})


CASES: list[Case] = [
    Case("GET /api/v1/decision-templates", list_decision_templates, (200,)),
    Case("GET /api/v1/decision-templates/{template_id}", get_decision_template, (200,)),
    Case("POST /api/v1/decision-templates", create_decision_template, (201,)),
    Case("POST /api/v1/decision-templates/{template_id}/clone", clone_decision_template, (201,)),
    Case("GET /api/v1/rubrics", list_rubrics, (200,)),
    Case("GET /api/v1/rubrics/{rubric_id}", get_rubric, (200,)),
    Case("POST /api/v1/rubrics", create_rubric, (201,)),
    Case("PATCH /api/v1/rubrics/{rubric_id}", patch_rubric, (200,)),
    Case("POST /api/v1/rubrics/{rubric_id}/clone", clone_rubric, (201,)),
    Case("GET /api/v1/endpoint-roles", list_endpoint_roles, (200,)),
    Case("PUT /api/v1/endpoint-roles/{role}", put_endpoint_role, (200,)),
    Case("GET /api/v1/endpoint-roles/{role}/models", fetch_models, (200,)),
    Case("POST /api/v1/endpoint-roles/{role}/test", test_endpoint_role, (200,)),
    Case("POST /api/v1/labeling/sample", label_sample, (200,)),
    Case("POST /api/v1/labeling/keep-share", start_keep_share, (202,)),
    Case("GET /api/v1/labeling/keep-share/{job_id}", get_keep_share, (200,)),
    Case("GET /api/v1/labeling/probes", list_probes, (200,)),
    Case("GET /api/v1/label-runs/plan", plan_label_run, (200,)),
    Case("POST /api/v1/label-runs", start_label_run, (201,)),
    Case("POST /api/v1/endpoint-overrides", request_endpoint_override, (201,)),
    Case("GET /api/v1/label-runs", list_label_runs, (200,)),
    Case("GET /api/v1/label-runs/{run_id}", get_label_run, (200,)),
    Case("GET /api/v1/label-runs/{run_id}/labels", get_label_run_labels, (200,)),
    Case("POST /api/v1/label-runs/{run_id}/archive", archive_label_run, (200,)),
    Case("POST /api/v1/label-runs/{run_id}/unarchive", unarchive_label_run, (200,)),
    Case("POST /api/v1/label-runs/{run_id}/rederive", rederive_label_run, (201,)),
    Case("POST /api/v1/label-runs/aggregate", aggregate_label_runs, (201,)),
    Case("GET /api/v1/generation-templates", list_generation_templates, (200,)),
    Case("GET /api/v1/generation-templates/{template_id}", get_generation_template, (200,)),
    Case("POST /api/v1/generation-templates", create_generation_template, (201,)),
    Case(
        "POST /api/v1/generation-templates/{template_id}/clone", clone_generation_template, (201,)
    ),
    Case("POST /api/v1/generation-runs/plan", plan_generation, (200,)),
    Case("POST /api/v1/generation-runs", start_generation, (202,)),
    Case("GET /api/v1/generation-runs", list_generation_runs, (200,)),
    Case("GET /api/v1/generation-runs/{run_id}", get_generation_run, (200,)),
    Case("GET /api/v1/generation-runs/{run_id}/records", get_generation_records, (200,)),
    Case("GET /api/v1/generation-runs/{run_id}/breakdown", get_generation_breakdown, (200,)),
    Case("POST /api/v1/generation-runs/{run_id}/archive", archive_generation_run, (200,)),
    Case("POST /api/v1/generation-runs/{run_id}/unarchive", unarchive_generation_run, (200,)),
    Case("POST /api/v1/generation-runs/preview", preview_generation, (200,)),
    Case("GET /api/v1/label-runs/{run_id}/agreement", label_run_agreement, (200,)),
    Case("POST /api/v1/label-runs/handoffs/{handoff_id}/review", review_disagreements, (201,)),
    Case("POST /api/v1/label-runs/{run_id}/resume", resume_label_run, (200,)),
    Case("POST /api/v1/steering-settings/compare", compare_settings, (200,)),
    Case("GET /api/v1/generation-runs/{run_id}/pairs", get_generation_pairs, (200,)),
    Case("POST /api/v1/generation-runs/{run_id}/resume", resume_generation, (200,)),
    Case("POST /api/v1/generation-runs/{run_id}/candidate-build", candidate_build, (202,)),
    Case("POST /api/v1/generation-runs/independence-check", independence_check, (200,)),
    Case("POST /api/v1/minimal-pair-chains/plan", plan_chain, (200,)),
    Case("POST /api/v1/minimal-pair-chains", start_chain, (202,)),
    Case("GET /api/v1/minimal-pair-chains", list_chains, (200,)),
    Case("GET /api/v1/minimal-pair-chains/{chain_id}", get_chain, (200,)),
    Case("POST /api/v1/minimal-pair-chains/{chain_id}/cancel", cancel_chain, (200,)),
    Case("POST /api/v1/minimal-pair-chains/{chain_id}/resume", resume_chain, (200,)),
    Case("POST /api/v1/versions/{version_id}/diversity", run_diversity, (202,)),
    Case("GET /api/v1/versions/{version_id}/diversity", get_diversity, (200,)),
]

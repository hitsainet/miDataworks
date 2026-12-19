"""Called-route cases: detector_sets_and_core (023 FTASKS 6.x). See ``tests/support/called_routes/__init__.py``.

Detector sets, sends, results, reward marks, agreement reports and reproduction links (feature
009), plus the core routes: health, settings, approvals, jobs, configuration versions, model terms,
the runner contract, behaviours, result tables, differences, rule derivations and audits.

The send cases drive 008's REAL publish worker against ``tests/support/fake_hub`` and 009's REAL
send worker against ``tests/support/fake_miworkbench``, set up exactly as the ``driver``,
``publisher`` and ``sender`` fixtures set them up (:func:`_sender`), since a case's ``build`` gets
``monkeypatch`` rather than pytest fixtures.
"""

from __future__ import annotations

from typing import Any

from tests.support.called_routes import AGENT, Call, Case, Ctx

API = "/api/v1"
S = f"{API}/detector-sets"
KEY = "fixture-beta"


# --- shared setup ---------------------------------------------------------------------------------


def _sender(ctx: Ctx) -> Any:
    """The ``driver`` + ``publisher`` + ``sender`` fixtures, on the case's ``monkeypatch``."""
    from src.clients import miworkbench_client
    from src.core.celery_app import celery_app
    from src.core.config import get_settings
    from src.services.detector_sets import capabilities
    from src.workers import detector_send_tasks, publish_tasks, version_build_tasks
    from tests.support.fake_hub import FakeHub
    from tests.support.fake_miworkbench import BASE, FakeMiWorkbench
    from tests.support.publish_fixtures import TOKEN, PublishDriver
    from tests.support.send_fixtures import SendDriver
    from tests.support.stub_operators import install_stubs
    from tests.support.version_fixtures import BuildDriver

    mp = ctx.monkeypatch
    builds = BuildDriver(install_stubs(mp))
    mp.setattr(version_build_tasks, "_send_task", builds.send_task)
    mp.setattr(version_build_tasks, "emit", builds.emit)
    hub = FakeHub()
    hub.add_token(TOKEN)
    publisher = PublishDriver(hub, builds)

    def send(name: str, args: list[Any] | None = None, **kwargs: Any) -> Any:
        if name.startswith("midataworks.publish."):
            return publisher.send_task(name, args, **kwargs)
        return builds.send_task(name, args, **kwargs)

    mp.setattr(celery_app, "send_task", send)
    mp.setattr(publish_tasks, "emit", publisher.emit)
    mp.setattr(publish_tasks, "HUB_API_FACTORY", hub.api)
    mp.setattr(publish_tasks, "_next_jobs", lambda: None)
    fake = FakeMiWorkbench()
    drv = SendDriver(publisher, fake)
    mp.setattr(miworkbench_client, "TRANSPORT", fake.transport())
    mp.setattr(get_settings(), "mistudio_base_url", BASE)
    mp.setattr(detector_send_tasks, "SLEEP", lambda s: None)
    mp.setattr(detector_send_tasks, "emit", drv.emit)
    mp.setattr(detector_send_tasks, "_next_jobs", lambda: None)
    capabilities.clear_cache()
    return drv


def _quiet_celery(ctx: Ctx) -> list[tuple[str, list[Any]]]:
    """Celery's place for a route that only queues: the tasks it sent, recorded, none run."""
    from src.core.celery_app import celery_app

    sent: list[tuple[str, list[Any]]] = []

    def send(name: str, args: list[Any] | None = None, **_: Any) -> None:
        sent.append((name, list(args or [])))

    ctx.monkeypatch.setattr(celery_app, "send_task", send)
    return sent


def _catalogue(ctx: Ctx) -> Any:
    """miWorkbench's behaviour catalogue, holding ``KEY`` (``test_definition_reread``'s fixture)."""
    from src.clients import miworkbench_client
    from src.core.config import get_settings
    from tests.support.fake_miworkbench import BASE, FakeMiWorkbench, catalogue_head

    fake = FakeMiWorkbench()
    fake.behaviours[KEY] = catalogue_head(KEY, version=2, positive_meaning="the text is funny")
    ctx.monkeypatch.setattr(miworkbench_client, "TRANSPORT", fake.transport())
    ctx.monkeypatch.setattr(get_settings(), "mistudio_base_url", BASE)
    return fake


async def _created_set(ctx: Ctx, **over: Any) -> str:
    """A humor detector set over real versions on disk (``detector_fixtures``)."""
    from tests.support.detector_fixtures import humor_versions, set_body

    created = await ctx.http.post(S, json=set_body(humor_versions(), **over))
    assert created.status_code == 201, created.text
    set_id: str = created.json()["id"]
    return set_id


async def _ready_set(ctx: Ctx) -> str:
    """A set whose versions have completed 008 builds, ready to send (``send_fixtures``)."""
    from tests.support.send_fixtures import ready_set

    set_id, _, _ = await ready_set(ctx.http, _sender(ctx))
    return set_id


async def _sent_set(ctx: Ctx) -> tuple[str, dict[str, Any]]:
    """A completed send, with miWorkbench serving run C's report for it
    (``test_results_and_marks``)."""
    from tests.integration.detector_sets.test_results_and_marks import serve_run_c
    from tests.support.send_fixtures import ready_set, start_send

    sender = _sender(ctx)
    set_id, _, _ = await ready_set(ctx.http, sender)
    started = await start_send(ctx.http, set_id)
    assert sender.run(started["job_id"])["status"] == "completed"
    send = (await ctx.http.get(f"{API}/detector-sends/{started['send_id']}")).json()
    serve_run_c(sender, send)
    return set_id, send


async def _send_id(ctx: Ctx) -> str:
    _, send = await _sent_set(ctx)
    send_id: str = send["id"]
    return send_id


async def _refreshed_set(ctx: Ctx) -> str:
    set_id, _ = await _sent_set(ctx)
    refreshed = await ctx.http.post(f"{S}/{set_id}/results/refresh")
    assert refreshed.status_code == 200, refreshed.text
    return set_id


async def _pending_approval(ctx: Ctx) -> str:
    """An agent's runtime-setting write: a real pending ``config_write`` approval. (Until ENH-014
    D1b this was an agent's ``secret_write``, which REST now refuses in code.)"""
    pending = await ctx.http.put(
        f"{API}/settings/endpoint_http_timeout_seconds", json={"value": "90"}, headers=AGENT
    )
    assert pending.status_code == 202, pending.text
    approval_id: str = pending.json()["approval_id"]
    return approval_id


async def _rejected_approval(ctx: Ctx) -> str:
    approval_id = await _pending_approval(ctx)
    rejected = await ctx.http.post(
        f"{API}/approvals/{approval_id}/reject", json={"reason": "not this one"}
    )
    assert rejected.status_code == 200, rejected.text
    return approval_id


def _job(status: str = "completed") -> str:
    from src.core.database import sync_session_factory
    from tests.support import db_factories

    with sync_session_factory()() as db:
        job = db_factories.job(db, status=status)
        db.commit()
        return job.id


async def _config_version(ctx: Ctx) -> str:
    made = await ctx.http.post(f"{API}/config-versions", json=_CONFIG)
    assert made.status_code == 201, made.text
    config_id: str = made.json()["id"]
    return config_id


_CONFIG = {
    "kind": "grader",
    "name": "reference-grader",
    "body": {
        "plugin": "reference_match",
        "params": {"reference_version_id": "v1", "match": "exact"},
    },
}


def _scored_run(ctx: Ctx, n: int = 60) -> tuple[str, str]:
    """A completed version and a label run over every row (``calibration_fixtures``)."""
    from tests.support.calibration_fixtures import make_run, make_version, row_key

    rows = [{"text": f"scored row {i}", "human": "yes" if i % 2 else "no"} for i in range(n)]
    version = make_version(ctx.data_dir, rows)
    run = make_run(version, {row_key(r["text"]): 0.1 + (i % 9) / 10 for i, r in enumerate(rows)})
    return version, run.id


def _agreement_runs(ctx: Ctx) -> dict[str, Any]:
    """A probe run and a judge run on the same rows (``test_agreement_review``'s fixture)."""
    from tests.support.calibration_fixtures import make_run, make_version, row_key

    n = 70
    rows = [{"text": f"agreement row {i}", "human": "yes" if i % 2 else "no"} for i in range(n)]
    version = make_version(ctx.data_dir, rows)
    keys = [row_key(r["text"]) for r in rows]
    probe_out = {k: ("positive" if i % 2 else "negative") for i, k in enumerate(keys)}
    judge_out = {
        k: (("negative" if v == "positive" else "positive") if i % 7 == 0 else v)
        for i, (k, v) in enumerate(probe_out.items())
    }
    probe = make_run(
        version,
        {k: (0.9 if v == "positive" else 0.1) for k, v in probe_out.items()},
        outcomes=probe_out,
        model_id="probe-model",
    )
    judge = make_run(
        version,
        {k: (0.85 if v == "positive" else 0.15) for k, v in judge_out.items()},
        outcomes=judge_out,
        model_id="judge-model",
    )
    return {
        "version_id": version,
        "split": "train",
        "probe_label_run_id": probe.id,
        "judge_label_run_id": judge.id,
        "reference": {
            "kind": "label_column",
            "column": "human",
            "positive_values": ["yes"],
            "negative_values": ["no"],
        },
    }


def _studio(ctx: Ctx) -> Any:
    """miWorkbench serving the evaluations captured on 2026-10-07 (``test_reproduction_links``)."""
    from src.clients import miworkbench_client
    from src.core.config import get_settings
    from tests.integration.detector_sets.test_reproduction_links import real_mistudio
    from tests.support.fake_miworkbench import BASE

    fake = real_mistudio()
    ctx.monkeypatch.setattr(miworkbench_client, "TRANSPORT", fake.transport())
    ctx.monkeypatch.setattr(get_settings(), "mistudio_base_url", BASE)
    return fake


def _link_body(ctx: Ctx) -> dict[str, Any]:
    from tests.integration.detector_sets.test_reproduction_links import (
        gate_texts,
        labelled_version,
        link_body,
    )

    _studio(ctx)
    body: dict[str, Any] = link_body(labelled_version(ctx.data_dir, gate_texts()))
    return body


async def _link_id(ctx: Ctx) -> str:
    made = await ctx.http.post(f"{API}/reproduction-links", json=_link_body(ctx))
    assert made.status_code == 201, made.text
    link_id: str = made.json()["id"]
    return link_id


async def _marked(ctx: Ctx) -> None:
    _studio(ctx)
    marked = await ctx.http.post(
        f"{API}/reward-marks", json={"mistudio_probe_id": "pm_935fc9088482", "reason": "reward"}
    )
    assert marked.status_code == 201, marked.text


def _derivation_body(ctx: Ctx) -> dict[str, Any]:
    """A labelled version with a held-out split, and a small held-out minimum (as
    ``test_rule_derivation`` sets it)."""
    from src.core.config import get_settings
    from tests.support.detector_fixtures import labelled_rows, version

    ctx.monkeypatch.setattr(get_settings(), "rule_derivation_min_held_out_per_class", 5)
    version_id = version(
        {
            "train": labelled_rows(160, seed=1, tag="tr"),
            "test": labelled_rows(60, seed=2, tag="te"),
        },
        held_out={"test": True},
    )
    return {
        "source_version_id": version_id,
        "text_column": "text",
        "label_column": "label",
        "positive_values": ["humorous"],
        "behaviour_key": KEY,
        "group_column": "pair_id",
        "min_support": 5,
        "seed": 3,
    }


async def _derivation_id(ctx: Ctx) -> str:
    from src.core.database import sync_session_factory
    from src.models import Job
    from src.workers import rule_tasks

    _quiet_celery(ctx)
    started = await ctx.http.post(f"{API}/rule-derivations", json=_derivation_body(ctx))
    assert started.status_code == 202, started.text
    with sync_session_factory()() as db:
        jobs = [
            j.id
            for j in db.query(Job).filter(Job.kind == "rule_derivation", Job.status == "queued")
        ]
    for job_id in jobs:
        rule_tasks.derive_job(job_id)
    derivation_id: str = started.json()["derivation_id"]
    return derivation_id


async def _recipe_and_clone(ctx: Ctx) -> tuple[str, str]:
    """A recipe over 002's stub operators and its clone with one parameter changed (the read-only
    routes test's fixture, plus a difference to list)."""
    from tests.support.stub_operators import body as recipe_body
    from tests.support.stub_operators import install_stubs

    install_stubs(ctx.monkeypatch)
    body = recipe_body(("stub_drop_short", {"min_len": 8}))
    made = await ctx.http.post(f"{API}/recipes", json={"name": "humor-r", "body": body})
    assert made.status_code == 201, made.text
    recipe_id: str = made.json()["id"]
    clone = await ctx.http.post(f"{API}/recipes/{recipe_id}/clone", json={"name": "humor-clone"})
    assert clone.status_code in (200, 201), clone.text
    clone_id = str(clone.json()["id"])
    changed = recipe_body(("stub_drop_short", {"min_len": 12}))
    revised = await ctx.http.post(f"{API}/recipes/{clone_id}/revisions", json={"body": changed})
    assert revised.status_code == 201, revised.text
    return recipe_id, clone_id


# --- builders ---------------------------------------------------------------------------------------


async def health(ctx: Ctx) -> Call:
    return Call("GET", "/api/health")


async def list_settings(ctx: Ctx) -> Call:
    return Call("GET", f"{API}/settings")


async def environment(ctx: Ctx) -> Call:
    return Call("GET", f"{API}/settings/environment")


async def put_setting(ctx: Ctx) -> Call:
    return Call("PUT", f"{API}/settings/import_confirm_bytes", json={"value": "12345"})


async def delete_setting(ctx: Ctx) -> Call:
    from tests.support.publish_fixtures import store_token

    await store_token(ctx.http)
    return Call("DELETE", f"{API}/settings/hf_token")


async def list_approvals(ctx: Ctx) -> Call:
    await _pending_approval(ctx)
    return Call("GET", f"{API}/approvals")


async def get_approval(ctx: Ctx) -> Call:
    return Call("GET", f"{API}/approvals/{await _pending_approval(ctx)}")


async def archive_approval(ctx: Ctx) -> Call:
    approval_id = await _rejected_approval(ctx)
    return Call("POST", f"{API}/approvals/{approval_id}/archive", json={"reason": "done"})


async def unarchive_approval(ctx: Ctx) -> Call:
    approval_id = await _rejected_approval(ctx)
    archived = await ctx.http.post(f"{API}/approvals/{approval_id}/archive")
    assert archived.status_code == 200, archived.text
    return Call("POST", f"{API}/approvals/{approval_id}/unarchive")


async def list_jobs(ctx: Ctx) -> Call:
    _job()
    return Call("GET", f"{API}/jobs")


async def get_job(ctx: Ctx) -> Call:
    return Call("GET", f"{API}/jobs/{_job()}")


async def dismiss_job(ctx: Ctx) -> Call:
    return Call("POST", f"{API}/jobs/{_job('failed')}/dismiss")


async def dismiss_failed_jobs(ctx: Ctx) -> Call:
    _job("failed")
    return Call("POST", f"{API}/jobs/failed/dismiss-all", {"kind": "selftest"})


async def start_selftest(ctx: Ctx) -> Call:
    from src.core.celery_app import celery_app

    ctx.monkeypatch.setattr(celery_app, "send_task", lambda *a, **k: None)
    return Call("POST", f"{API}/jobs/selftest", json={"duration_seconds": 30, "rows": 5000})


async def cancel_job(ctx: Ctx) -> Call:
    return Call("POST", f"{API}/jobs/{_job('running')}/cancel", json={"reason": "stop"})


async def create_config_version(ctx: Ctx) -> Call:
    return Call("POST", f"{API}/config-versions", json=_CONFIG)


async def list_config_versions(ctx: Ctx) -> Call:
    await _config_version(ctx)
    return Call("GET", f"{API}/config-versions")


async def get_config_version(ctx: Ctx) -> Call:
    return Call("GET", f"{API}/config-versions/{await _config_version(ctx)}")


async def model_terms(ctx: Ctx) -> Call:
    model_id = "org/some-model"
    noted = await ctx.http.post(
        f"{API}/model-terms/{model_id}/notes",
        json={"training_on_outputs": "permits", "text": "The licence permits training."},
    )
    assert noted.status_code == 201, noted.text
    return Call("GET", f"{API}/model-terms/{model_id}")


async def runner_contract(ctx: Ctx) -> Call:
    return Call("GET", f"{API}/runner/contract")


async def resolve_behaviour(ctx: Ctx) -> Call:
    _catalogue(ctx)
    return Call("GET", f"{API}/behaviours/{KEY}/resolve")


async def behaviour_status(ctx: Ctx) -> Call:
    _catalogue(ctx)
    await _created_set(ctx, behaviour_key=KEY)
    return Call("GET", f"{API}/behaviours/{KEY}/status")


async def result_page(ctx: Ctx) -> Call:
    _, run_id = _scored_run(ctx)
    return Call("GET", f"{API}/results/labels/{run_id}", params={"limit": 5})


async def result_download_url(ctx: Ctx) -> Call:
    _, run_id = _scored_run(ctx)
    return Call("POST", f"{API}/results/labels/{run_id}/download-url", json={})


async def differences(ctx: Ctx) -> Call:
    a, b = await _recipe_and_clone(ctx)
    return Call("POST", f"{API}/differences", json={"kind": "recipe", "a": a, "b": b})


async def start_derivation(ctx: Ctx) -> Call:
    _quiet_celery(ctx)
    return Call("POST", f"{API}/rule-derivations", json=_derivation_body(ctx))


async def get_derivation(ctx: Ctx) -> Call:
    return Call("GET", f"{API}/rule-derivations/{await _derivation_id(ctx)}")


async def draw_audit(ctx: Ctx) -> Call:
    version, run_id = _scored_run(ctx)
    return Call(
        "POST",
        f"{API}/versions/{version}/audit",
        json={"size": 50, "seed": 3, "label_run_id": run_id},
    )


async def audit_status(ctx: Ctx) -> Call:
    version, run_id = _scored_run(ctx)
    drawn = await ctx.http.post(
        f"{API}/versions/{version}/audit", json={"size": 50, "seed": 3, "label_run_id": run_id}
    )
    assert drawn.status_code == 201, drawn.text
    return Call("GET", f"{API}/versions/{version}/audit")


# detector sets


async def create_set(ctx: Ctx) -> Call:
    from tests.support.detector_fixtures import humor_versions, set_body

    _catalogue(ctx)
    return Call("POST", S, json=set_body(humor_versions(), behaviour_key=KEY))


async def list_sets(ctx: Ctx) -> Call:
    await _created_set(ctx)
    return Call("GET", S)


async def get_set(ctx: Ctx) -> Call:
    return Call("GET", f"{S}/{await _created_set(ctx)}")


async def update_set(ctx: Ctx) -> Call:
    set_id = await _created_set(ctx)
    return Call("PATCH", f"{S}/{set_id}", json={"description": "Humor in short headlines"})


async def archive_set(ctx: Ctx) -> Call:
    return Call("POST", f"{S}/{await _created_set(ctx)}/archive")


async def unarchive_set(ctx: Ctx) -> Call:
    set_id = await _created_set(ctx)
    archived = await ctx.http.post(f"{S}/{set_id}/archive")
    assert archived.status_code == 200, archived.text
    return Call("POST", f"{S}/{set_id}/unarchive")


async def reread_definition(ctx: Ctx) -> Call:
    from tests.support.fake_miworkbench import catalogue_head

    catalogue = _catalogue(ctx)
    set_id = await _created_set(ctx, behaviour_key=KEY)
    catalogue.behaviours[KEY] = catalogue_head(KEY, version=3, positive_meaning="v3 meaning")
    return Call("POST", f"{S}/{set_id}/behaviour-definition/reread")


async def check_set(ctx: Ctx) -> Call:
    return Call("POST", f"{S}/{await _created_set(ctx)}/checks")


async def leakage_plan(ctx: Ctx) -> Call:
    """A set whose OOD evaluation shares 20 rows with the training split
    (``test_leakage_repair``'s shape), so the plan names one repair."""
    import copy

    from tests.support.detector_fixtures import headline_negatives, labelled_rows, set_body, version

    train_rows = labelled_rows(200, seed=1, tag="tr")
    train = version(
        {"train": train_rows, "test": labelled_rows(60, seed=2, tag="te")},
        dataset_name="humor-balanced",
        held_out={"test": True},
    )
    ood_rows = labelled_rows(120, seed=3, tag="ood", pairs=True)
    for i in range(20):
        ood_rows[i] = {**copy.deepcopy(train_rows[i]), "pair_id": ood_rows[i]["pair_id"]}
    ood = version({"test": ood_rows}, dataset_name="humicroedit")
    cal = version({"train": headline_negatives(150, seed=5)}, dataset_name="headline-negatives")
    created = await ctx.http.post(S, json=set_body({"train": train, "ood": ood, "cal": cal}))
    assert created.status_code == 201, created.text
    return Call("POST", f"{S}/{created.json()['id']}/leakage-repair/plan")


async def send_set(ctx: Ctx) -> Call:
    set_id = await _ready_set(ctx)
    return Call("POST", f"{S}/{set_id}/send", json={"namespace": "mistudio"})


async def send_sets(ctx: Ctx) -> Call:
    set_id = await _ready_set(ctx)
    return Call("POST", f"{S}/send", json={"set_ids": [set_id], "namespace": "mistudio"})


async def list_set_sends(ctx: Ctx) -> Call:
    set_id, _ = await _sent_set(ctx)
    return Call("GET", f"{S}/{set_id}/sends")


async def list_sends(ctx: Ctx) -> Call:
    await _sent_set(ctx)
    return Call("GET", f"{API}/detector-sends")


async def get_send(ctx: Ctx) -> Call:
    return Call("GET", f"{API}/detector-sends/{await _send_id(ctx)}")


async def resume_send(ctx: Ctx) -> Call:
    """A send cancelled before its job ran: resume starts a new job for it."""
    from tests.support.send_fixtures import start_send

    set_id = await _ready_set(ctx)
    started = await start_send(ctx.http, set_id)
    cancelled = await ctx.http.post(f"{API}/detector-sends/{started['send_id']}/cancel")
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "cancelled", cancelled.json()
    return Call("POST", f"{API}/detector-sends/{started['send_id']}/resume")


async def refresh_results(ctx: Ctx) -> Call:
    set_id, _ = await _sent_set(ctx)
    return Call("POST", f"{S}/{set_id}/results/refresh")


async def get_results(ctx: Ctx) -> Call:
    return Call("GET", f"{S}/{await _refreshed_set(ctx)}/results")


async def mark_reward(ctx: Ctx) -> Call:
    _studio(ctx)
    return Call(
        "POST",
        f"{API}/reward-marks",
        json={"mistudio_probe_id": "pm_935fc9088482", "reason": "miForge reward"},
    )


async def list_reward_marks(ctx: Ctx) -> Call:
    await _marked(ctx)
    return Call("GET", f"{API}/reward-marks")


async def create_agreement(ctx: Ctx) -> Call:
    return Call(
        "POST",
        f"{API}/agreement-reports",
        json={**_agreement_runs(ctx), "send_disagreements_to_review": True},
    )


async def get_agreement(ctx: Ctx) -> Call:
    made = await ctx.http.post(f"{API}/agreement-reports", json=_agreement_runs(ctx))
    assert made.status_code == 201, made.text
    return Call("GET", f"{API}/agreement-reports/{made.json()['id']}")


async def create_link(ctx: Ctx) -> Call:
    return Call("POST", f"{API}/reproduction-links", json=_link_body(ctx))


async def list_links(ctx: Ctx) -> Call:
    await _link_id(ctx)
    return Call("GET", f"{API}/reproduction-links")


async def get_link(ctx: Ctx) -> Call:
    return Call("GET", f"{API}/reproduction-links/{await _link_id(ctx)}")


async def delete_link(ctx: Ctx) -> Call:
    return Call(
        "DELETE",
        f"{API}/reproduction-links/{await _link_id(ctx)}",
        params={"acknowledge_permanent": "true"},
        headers=AGENT,
    )


CASES: list[Case] = [
    # core
    Case("GET /api/health", health),
    Case("GET /api/v1/settings", list_settings),
    Case("GET /api/v1/settings/environment", environment),
    Case("PUT /api/v1/settings/{key}", put_setting),
    Case("DELETE /api/v1/settings/{key}", delete_setting, statuses=(204,)),
    Case("GET /api/v1/approvals", list_approvals),
    Case("GET /api/v1/approvals/{approval_id}", get_approval),
    Case("POST /api/v1/approvals/{approval_id}/archive", archive_approval),
    Case("POST /api/v1/approvals/{approval_id}/unarchive", unarchive_approval),
    Case("GET /api/v1/jobs", list_jobs),
    Case("GET /api/v1/jobs/{job_id}", get_job),
    Case("POST /api/v1/jobs/{job_id}/cancel", cancel_job, statuses=(202,)),
    Case("POST /api/v1/jobs/{job_id}/dismiss", dismiss_job),
    Case("POST /api/v1/jobs/failed/dismiss-all", dismiss_failed_jobs),
    Case("POST /api/v1/jobs/selftest", start_selftest, statuses=(201,)),
    Case("POST /api/v1/config-versions", create_config_version, statuses=(201,)),
    Case("GET /api/v1/config-versions", list_config_versions),
    Case("GET /api/v1/config-versions/{config_id}", get_config_version),
    Case("GET /api/v1/model-terms/{model_id}", model_terms),
    Case("GET /api/v1/runner/contract", runner_contract),
    Case("GET /api/v1/behaviours/{key}/resolve", resolve_behaviour),
    Case("GET /api/v1/behaviours/{key}/status", behaviour_status),
    Case("GET /api/v1/results/{kind}/{object_id}", result_page),
    Case("POST /api/v1/results/{kind}/{object_id}/download-url", result_download_url),
    Case("POST /api/v1/differences", differences),
    Case("POST /api/v1/rule-derivations", start_derivation, statuses=(202,)),
    Case("GET /api/v1/rule-derivations/{derivation_id}", get_derivation),
    Case("POST /api/v1/versions/{version_id}/audit", draw_audit, statuses=(201,)),
    Case("GET /api/v1/versions/{version_id}/audit", audit_status),
    # detector sets
    Case("POST /api/v1/detector-sets", create_set, statuses=(201,)),
    Case("GET /api/v1/detector-sets", list_sets),
    Case("GET /api/v1/detector-sets/{set_id}", get_set),
    Case("PATCH /api/v1/detector-sets/{set_id}", update_set),
    Case("POST /api/v1/detector-sets/{set_id}/archive", archive_set),
    Case("POST /api/v1/detector-sets/{set_id}/unarchive", unarchive_set),
    Case("POST /api/v1/detector-sets/{set_id}/behaviour-definition/reread", reread_definition),
    Case("POST /api/v1/detector-sets/{set_id}/checks", check_set),
    Case("POST /api/v1/detector-sets/{set_id}/leakage-repair/plan", leakage_plan),
    Case("POST /api/v1/detector-sets/{set_id}/send", send_set, statuses=(202,)),
    Case("POST /api/v1/detector-sets/send", send_sets, statuses=(202,)),
    Case("GET /api/v1/detector-sets/{set_id}/sends", list_set_sends),
    Case("GET /api/v1/detector-sends", list_sends),
    Case("GET /api/v1/detector-sends/{send_id}", get_send),
    Case("POST /api/v1/detector-sends/{send_id}/resume", resume_send, statuses=(202,)),
    Case("POST /api/v1/detector-sets/{set_id}/results/refresh", refresh_results),
    Case("GET /api/v1/detector-sets/{set_id}/results", get_results),
    Case("POST /api/v1/reward-marks", mark_reward, statuses=(201,)),
    Case("GET /api/v1/reward-marks", list_reward_marks),
    Case("POST /api/v1/agreement-reports", create_agreement, statuses=(201,)),
    Case("GET /api/v1/agreement-reports/{report_id}", get_agreement),
    Case("POST /api/v1/reproduction-links", create_link, statuses=(201,)),
    Case("GET /api/v1/reproduction-links", list_links),
    Case("GET /api/v1/reproduction-links/{link_id}", get_link),
    Case("DELETE /api/v1/reproduction-links/{link_id}", delete_link, statuses=(204,)),
]

"""The phase 2 J-Lens routes (feature 026, FTDD §5.1; FTASKS 9.4, 9.8; FR-026.16, .17, .36, .37).

Real builds, the real report runner and the fake miWorkbench. The send route's order is asserted
by what reached the fake: refused for no miWorkbench, a sensitive set (control M-31) or an
unpublished set with ZERO requests; a published set makes exactly one download naming the
repository, the split and the publish commit.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from src.clients import miworkbench_client as mc
from src.core.config import get_settings
from src.core.database import sync_session_factory
from src.models import Version
from src.services import sensitivity
from src.services.curation import contamination_service as cs
from src.services.publishing import manifest_builder as mb
from tests.fixtures.humor_pool import with_system_columns
from tests.integration.jlens.test_overlap_publish import overlapping_set
from tests.integration.jlens.test_shipped_marks import fit_version
from tests.integration.publishing.test_generated_held_out_caveat import publisher
from tests.support.curation_fixtures import make_version
from tests.support.fake_miworkbench import BASE, FakeMiWorkbench
from tests.support.publish_fixtures import (
    REPO,
    PublishDriver,
    completed_build,
    publish_and_run,
    store_token,
)
from tests.support.version_fixtures import BuildDriver, driver

__all__ = ["driver", "publisher"]

MODEL = "meta-llama/Llama-3.1-8B"
ROUTES = {
    ("POST", "/api/v1/jlens/overlap"),
    ("GET", "/api/v1/jlens/overlap"),
    ("GET", "/api/v1/jlens/sets"),
    ("GET", "/api/v1/jlens/sets/{version_id}"),
    ("POST", "/api/v1/jlens/sets/{version_id}/send"),
    ("POST", "/api/v1/jlens/fit-corpus/plan"),
    ("POST", "/api/v1/jlens/fit-corpus"),
}


def test_the_routes_are_in_the_live_app() -> None:
    """M-34: the router include removed from ``api/v1/router.py`` → red."""
    from tests.unit.test_reachability import live_routes

    assert ROUTES <= live_routes()


@pytest.fixture
def workbench(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeMiWorkbench]:
    fake = FakeMiWorkbench()
    monkeypatch.setattr(mc, "TRANSPORT", fake.transport())
    monkeypatch.setattr(get_settings(), "mistudio_base_url", BASE)
    yield fake


def _downloads(fake: FakeMiWorkbench) -> list[Any]:
    return [r for r in fake.requests if r.path == "/api/v1/datasets/download"]


async def test_overlap_runs_and_reads_through_the_routes(
    client: httpx.AsyncClient, operator_name: str, driver: BuildDriver, data_dir: Path
) -> None:
    with sync_session_factory()() as db:
        ev = str(
            make_version(
                db,
                with_system_columns(
                    [{"text": "fitting row number 0003"}, {"text": "an unrelated evaluation row"}]
                ),
                {"text": "content"},
            ).id
        )
    fit = await fit_version(client, driver, data_dir, overlap_with=[ev])
    before = await client.get("/api/v1/jlens/overlap", params={"fit_version_id": fit})
    assert before.status_code == 200
    assert before.json()["overlap"]["state"] == "not_checked"
    ran = await client.post(
        "/api/v1/jlens/overlap", json={"fit_version_id": fit, "eval_version_ids": [ev]}
    )
    assert ran.status_code == 200, ran.text
    body = ran.json()
    assert body["leakage"]["outcome"] == "inline"
    assert body["contamination"][ev]["outcome"] == "inline"
    assert body["overlap"]["state"] == "checked" and body["overlap"]["counts"]["exact"] == 1
    read = await client.get("/api/v1/jlens/overlap", params={"fit_version_id": fit})
    assert read.json()["overlap"] == body["overlap"]
    named = await client.get(
        "/api/v1/jlens/overlap", params={"fit_version_id": fit, "eval_version_ids": [ev]}
    )
    assert named.json()["overlap"] == body["overlap"]
    sixteen = await client.post(
        "/api/v1/jlens/overlap",
        json={"fit_version_id": fit, "eval_version_ids": [f"v{i}" for i in range(16)]},
    )
    assert sixteen.status_code == 422


async def test_the_shelf_lists_filters_and_names_the_decontaminate_step(
    client: httpx.AsyncClient, operator_name: str, driver: BuildDriver, data_dir: Path
) -> None:
    fit, ev = await overlapping_set(client, driver, data_dir)
    every = (await client.get("/api/v1/jlens/sets")).json()["items"]
    assert [i["version_id"] for i in every] == [fit]  # the evaluation version carries no mark
    assert every[0]["set_kind"] == "fit_corpus" and every[0]["model_id"] == MODEL
    assert every[0]["splits"] == ["fit"]
    for params, n in [
        ({"model_id": MODEL}, 1),
        ({"model_id": "other/model"}, 0),
        ({"set_kind": "fit_corpus"}, 1),
        ({"set_kind": "minimal_pairs"}, 0),
        ({"model_id": MODEL, "set_kind": "fit_corpus"}, 1),
    ]:
        got = (await client.get("/api/v1/jlens/sets", params=params)).json()["items"]
        assert len(got) == n, params
    detail = await client.get(f"/api/v1/jlens/sets/{fit}")
    assert detail.status_code == 200, detail.text
    d = detail.json()
    assert d["overlap"]["state"] == "checked" and d["overlap"]["counts"]["exact"] == 1
    assert "overlap_with" not in d["splits"][0]["mark"]
    assert d["splits"][0]["mark"]["n"] == 100
    assert [c["code"] for c in d["caveats"]] == ["jlens_overlap_found"]
    (step,) = d["next_steps"]
    assert step["tool"] == "dataworks_revise_recipe" and step["args"]["recipe_id"]
    with sync_session_factory()() as db:
        digest = cs.version_logical_digest(db.get(Version, ev))
    assert d["decontaminate_steps"] == [
        {
            "operator": "decontaminate",
            "version": "1.1.0",
            "params": {"benchmark_version_id": ev, "benchmark_logical_digest": digest},
        }
    ]
    missing = await client.get(f"/api/v1/jlens/sets/{ev}")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "jlens_set_not_found"


async def test_send_refuses_without_miworkbench(
    client: httpx.AsyncClient,
    operator_name: str,
    driver: BuildDriver,
    data_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """FR-026.36 (9.8): standalone, the integration action refuses by name."""
    monkeypatch.setattr(get_settings(), "mistudio_base_url", None)
    fit = await fit_version(client, driver, data_dir)
    answer = await client.post(f"/api/v1/jlens/sets/{fit}/send")
    assert answer.status_code == 409
    err = answer.json()["error"]
    assert err["code"] == "mistudio_not_configured"
    assert err["details"]["sibling"] == "miWorkbench"


async def test_send_refuses_an_unpublished_set_and_calls_nothing(
    client: httpx.AsyncClient,
    operator_name: str,
    driver: BuildDriver,
    data_dir: Path,
    workbench: FakeMiWorkbench,
) -> None:
    fit = await fit_version(client, driver, data_dir)
    answer = await client.post(f"/api/v1/jlens/sets/{fit}/send")
    assert answer.status_code == 409
    assert answer.json()["error"]["code"] == "jlens_set_not_published"
    assert _downloads(workbench) == []


async def test_send_refuses_a_sensitive_fitting_corpus_and_calls_nothing(
    client: httpx.AsyncClient,
    operator_name: str,
    driver: BuildDriver,
    data_dir: Path,
    workbench: FakeMiWorkbench,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """M-31: the send route's refusal removed → red (here and the AST pin)."""
    fit = await fit_version(client, driver, data_dir)
    monkeypatch.setattr(
        sensitivity, "effective", lambda session, version: ("sensitive", {"raised_by": []})
    )
    answer = await client.post(f"/api/v1/jlens/sets/{fit}/send")
    assert answer.status_code == 409
    err = answer.json()["error"]
    assert err["code"] == "jlens_sensitive_fit_corpus" and err["details"]["when"] == "send"
    assert _downloads(workbench) == []


@pytest.mark.parametrize("serves_revision", [True, False])
async def test_send_downloads_the_published_commit_once(
    serves_revision: bool,
    client: httpx.AsyncClient,
    operator_name: str,
    driver: BuildDriver,
    publisher: PublishDriver,
    data_dir: Path,
    workbench: FakeMiWorkbench,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(mb, "EMIT_JLENS", True)
    workbench.serves_revision = serves_revision
    await store_token(client)
    fit = await fit_version(client, driver, data_dir)
    build = await completed_build(client, publisher, fit, label_column=None)
    pub = await publish_and_run(client, publisher, fit, build["id"])
    assert pub["status"] == "published", pub["error"]
    answer = await client.post(f"/api/v1/jlens/sets/{fit}/send")
    assert answer.status_code == 200, answer.text
    (call,) = _downloads(workbench)
    expected = {"repo_id": REPO, "config": None, "split": "fit"}
    if serves_revision:  # pinned when served; an older miWorkbench must never see the key
        expected["revision"] = pub["commit"]
    assert call.method == "POST" and call.body == expected
    assert answer.json()["request"] == expected


async def test_send_refuses_a_publish_with_no_commit_and_calls_nothing(
    client: httpx.AsyncClient,
    operator_name: str,
    driver: BuildDriver,
    data_dir: Path,
    workbench: FakeMiWorkbench,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """026p2 review, control R-P5 (survived before): a publish row without a commit is never sent, so
    miWorkbench is never asked to download the revision ``None``. (The ``dw_publishes`` guard keeps a
    published row from changing, so the row is handed in by the lookup the send makes.)"""
    from types import SimpleNamespace

    from src.services.publishing import publish_service

    fit = await fit_version(client, driver, data_dir)
    monkeypatch.setattr(
        publish_service,
        "latest_published",
        lambda session, version_id: SimpleNamespace(repo_id=REPO, commit=None),
    )
    answer = await client.post(f"/api/v1/jlens/sets/{fit}/send")
    assert answer.status_code == 409
    assert answer.json()["error"]["code"] == "jlens_set_not_published"
    assert _downloads(workbench) == []

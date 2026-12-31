"""ENH-011 DW-2 (2.4; AC-1): a generation run, its preview and its execution never send a marked
version's rows to an external endpoint; a local one proceeds.

The fake miServer is reached at ``http://gen.test`` through the caller's transport: EXTERNAL with
the default empty allow-list, LOCAL once ``LOCAL_ENDPOINT_HOSTS`` lists it. Control C6 (the check
at the generation start removed) turns ``test_a_generation_plan_and_start_are_refused`` red.
"""

from __future__ import annotations

import json
from collections.abc import Iterator

import httpx
import pytest
from sqlalchemy import text

from src.clients import endpoint_caller
from src.core.config import get_settings
from src.core.database import sync_session_factory
from tests.integration.endpoint_locality.helpers import error_of
from tests.support.fake_miserver import route
from tests.support.generation_fixtures import (
    GEN_MODEL,
    JUDGE_MODEL,
    Gen,
    make_version,
    respond_template,
    run_body,
    set_role,
    texts,
    version_table,
)

RUNS = "/api/v1/generation-runs"
HOST = "gen.test"
CODE = "SENSITIVE_DATA_EXTERNAL_ENDPOINT"
SECRET = "seed-not-for-export"


@pytest.fixture
def ext(gen: Gen) -> Iterator[Gen]:
    previous = endpoint_caller.install_transport(route({f"http://{HOST}": gen.fake}))
    set_role("generation", f"http://{HOST}/v1", GEN_MODEL)
    set_role("judge", f"http://{HOST}/v1", JUDGE_MODEL)
    yield gen
    endpoint_caller.install_transport(previous)


def _counts() -> tuple[int, int]:
    with sync_session_factory()() as db:
        return (
            int(db.execute(text("SELECT count(*) FROM dw_generation_runs")).scalar_one()),
            int(
                db.execute(
                    text("SELECT count(*) FROM dw_jobs WHERE kind = 'generation_run'")
                ).scalar_one()
            ),
        )


def _marked(**fields: str) -> str:
    return make_version(
        version_table(texts(6, prefix=SECRET)), **(fields or {"visibility_floor": "private_only"})
    )


async def test_a_generation_plan_and_start_are_refused(client: httpx.AsyncClient, ext: Gen) -> None:
    version = _marked()
    body = run_body(version, await respond_template(client))
    for path in (f"{RUNS}/plan", RUNS):
        response = await client.post(path, json=body)
        assert response.status_code == 409, (path, response.text)
        error = error_of(response)
        assert error["code"] == CODE and error["details"]["version_id"] == version
        assert error["details"]["role"] == "generation" and error["details"]["host"] == HOST
        assert error["details"]["entry"] == "generation_run"
        assert SECRET not in response.text
    assert ext.fake.requests == []  # nothing called, not even the server probe
    assert _counts() == (0, 0)


async def test_a_sensitive_version_is_refused_and_a_local_endpoint_runs_it(
    client: httpx.AsyncClient, ext: Gen, monkeypatch: pytest.MonkeyPatch
) -> None:
    version = _marked(sensitivity="sensitive")
    template = await respond_template(client)
    refused = await client.post(RUNS, json=run_body(version, template))
    assert refused.status_code == 409 and error_of(refused)["details"]["marking"] == "sensitive"
    assert ext.fake.requests == []
    monkeypatch.setattr(get_settings(), "local_endpoint_hosts", HOST)
    started = await client.post(RUNS, json=run_body(version, template))
    assert started.status_code == 202, started.text
    run = ext.run_until_done(started.json()["id"])
    assert run.state == "completed", run.error
    chats = ext.chats()
    assert len(chats) == 4  # sample_size 4, one response each
    assert all(SECRET in json.dumps(c.body["messages"]) for c in chats)
    assert "external_endpoint_override" not in run.generation_endpoint


async def test_a_run_started_locally_stops_before_sending_when_the_endpoint_turns_external(
    client: httpx.AsyncClient, ext: Gen, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "local_endpoint_hosts", HOST)
    version = _marked()
    started = await client.post(RUNS, json=run_body(version, await respond_template(client)))
    assert started.status_code == 202, started.text
    monkeypatch.setattr(get_settings(), "local_endpoint_hosts", "")
    before = len(ext.chats())
    run = ext.run_until_done(started.json()["id"])
    assert run.state == "failed" and (run.error or {}).get("code") == CODE, run.error
    assert ext.chats()[before:] == []


async def test_a_generation_preview_from_seed_rows_is_refused(
    client: httpx.AsyncClient, ext: Gen
) -> None:
    version = _marked()
    body = {
        "input_version_id": version,
        "prompt_column": "prompt",
        "seed_splits": ["train"],
        "respond_template_id": await respond_template(client),
        "setting": {"kind": "none"},
    }
    response = await client.post(f"{RUNS}/preview", json=body)
    assert response.status_code == 409, response.text
    assert error_of(response)["details"]["entry"] == "generation_preview"
    assert ext.fake.requests == []


async def test_an_override_lets_one_generation_run_through_and_records_its_reason(
    client: httpx.AsyncClient, ext: Gen
) -> None:
    version = _marked()
    body = run_body(version, await respond_template(client))
    refused = await client.post(RUNS, json=body)
    nxt = error_of(refused)["details"]["next"]
    granted = await client.post(
        "/api/v1/endpoint-overrides", json={**nxt["args"], "reason": "one generation, operator"}
    )
    assert granted.status_code == 201, granted.text
    started = await client.post(RUNS, json=body)
    assert started.status_code == 202, started.text
    run = ext.run_until_done(started.json()["id"])
    assert run.state == "completed", run.error
    assert (
        run.generation_endpoint["external_endpoint_override"]["reason"]
        == "one generation, operator"
    )
    assert len(ext.chats()) == 4
    assert (await client.post(RUNS, json=body)).status_code == 409


async def test_an_endpoint_that_turns_external_mid_run_stops_the_relay_before_it_sends(
    client: httpx.AsyncClient, ext: Gen, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Train D1 review control D21: the run's own check at execution passes (local), then the
    endpoint turns external before the relay stage resolves the role again: the relay's check (its
    ``row_data``) refuses, and nothing reaches the endpoint."""
    from src.operators import endpoint_port
    from src.services import labeling_ports
    from src.services.generation import run_engine

    old = endpoint_port.resolver(), endpoint_port.lease_manager()
    labeling_ports.install()  # the relay stage resolves through 005's real port
    monkeypatch.setattr(get_settings(), "generation_engine_path", "relay")
    monkeypatch.setattr(get_settings(), "local_endpoint_hosts", HOST)
    version = _marked()
    started = await client.post(RUNS, json=run_body(version, await respond_template(client)))
    assert started.status_code == 202, started.text
    real = run_engine.resolve
    seen: list[str] = []

    def resolve_then_turn_external(role: str, *args: object, **kwargs: object) -> object:
        resolved = real(role, *args, **kwargs)  # type: ignore[arg-type]
        seen.append(role)
        if role == "generation":
            monkeypatch.setattr(get_settings(), "local_endpoint_hosts", "")
        return resolved

    monkeypatch.setattr(run_engine, "resolve", resolve_then_turn_external)
    before = len(ext.chats())
    try:
        run = ext.run_until_done(started.json()["id"])
    finally:
        endpoint_port.install_resolver(old[0])
        endpoint_port.install_lease_manager(old[1])
    assert "generation" in seen  # the run's own check ran, and passed, before the turn
    assert run.state == "failed", run.error
    assert CODE in json.dumps(run.error), run.error
    assert ext.chats()[before:] == []

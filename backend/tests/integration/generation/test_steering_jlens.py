"""026 FR-026.42 (FTASKS 12.4; FTID I18): the ``jlens`` steering kind against the fake miServer.

A generation side names a J-Lens profile ACTIVE in miServer (048). miDataworks reads it (GET only),
sends no steering field for it, and keeps a response only when ``X-miLLM-Steering`` reports exactly
that profile. The unsteered side keeps its explicit empty set; that it reads ``none`` while the
profile is active is miServer's PD-048-7, and a server that does not honour it is caught.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from sqlalchemy import select

from src.core.database import sync_session_factory
from src.models.generation import GenerationRecord, SteeringSnapshot
from tests.support.generation_fixtures import (
    Gen,
    make_version,
    respond_template,
    run_body,
    version_table,
)

RUNS = "/api/v1/generation-runs"
JP = "jp_0123456789ab"
PROFILE = {
    "id": JP,
    "name": "capital-swap",
    "lens_id": "lens-1",
    "lens_sha256": "a" * 64,
    "primitive": "additive",
    "layers": [10, 11],
    "lens_gate": "go",
    "active": True,
}


@pytest.fixture
def jlens(gen: Gen) -> Gen:
    gen.fake.jlens_profiles = {JP: dict(PROFILE)}
    return gen


def _records(run_id: str) -> list[GenerationRecord]:
    with sync_session_factory()() as db:
        rows = list(
            db.execute(
                select(GenerationRecord)
                .where(GenerationRecord.run_id == run_id)
                .order_by(GenerationRecord.record_index)
            ).scalars()
        )
        for r in rows:
            db.expunge(r)
        return rows


async def _start(client: httpx.AsyncClient, setting: dict[str, Any], n: int = 2) -> httpx.Response:
    version = make_version(version_table([f"prompt {i}" for i in range(n)]))
    template = await respond_template(client)
    return await client.post(
        RUNS, json=run_body(version, template, sample_size=n, generator_setting=setting)
    )


async def test_a_jlens_side_matches_on_the_profile_id_and_sends_no_steering_field(
    client: httpx.AsyncClient, jlens: Gen
) -> None:
    response = await _start(client, {"kind": "jlens", "profile_id": JP})
    assert response.status_code == 202, response.text
    run_id = response.json()["id"]
    with sync_session_factory()() as db:
        (snap,) = db.execute(
            select(SteeringSnapshot).where(SteeringSnapshot.run_id == run_id)
        ).scalars()
        assert (snap.kind, snap.profile_id, snap.set_hash, snap.body_overrides) == (
            "jlens",
            JP,
            None,
            {},
        )
    reads = jlens.fake.calls(f"/api/jlens/profiles/{JP}")
    assert reads and {c.method for c in reads} == {"GET"}
    run = jlens.run_until_done(run_id)
    assert run.state == "completed", run.error
    rows = _records(run_id)
    assert len(rows) == 2 and all(r.outcome != "discarded" for r in rows)
    assert all(r.reported_steering.startswith(f'jlens;id="{JP}"') for r in rows)
    chats = jlens.chats()
    assert len(chats) == 2
    assert all("steering" not in c.body and "profile" not in c.body for c in chats)
    # GET only: no J-Lens or profile state was written to miServer
    touched = [r for r in jlens.fake.requests if r.path.startswith(("/api/jlens", "/api/profiles"))]
    assert touched and all(r.method == "GET" for r in touched)


async def test_another_id_or_changed_is_a_steering_mismatch(
    client: httpx.AsyncClient, jlens: Gen
) -> None:
    response = await _start(client, {"kind": "jlens", "profile_id": JP})
    run_id = response.json()["id"]
    # miServer's active profile is another one by the time the replies are made
    other = {**PROFILE, "id": "jp_ffffffffffff"}

    def swap(body: dict[str, Any]) -> None:
        jlens.fake.jlens_profiles = {other["id"]: other, JP: {**PROFILE, "active": False}}

    jlens.fake.on_chat = swap
    jlens.fake.header_mode = lambda body: "changed" if jlens.fake.chat_calls == 2 else "real"
    jlens.run_until_done(run_id)
    rows = _records(run_id)
    assert [r.outcome for r in rows] == ["discarded", "discarded"]
    assert {r.reason_code for r in rows} == {"steering_mismatch"}
    assert "id" in rows[0].check_reasons
    assert "changed" in rows[1].check_reasons


async def test_an_inactive_profile_is_refused_at_plan(
    client: httpx.AsyncClient, jlens: Gen
) -> None:
    jlens.fake.jlens_profiles[JP]["active"] = False
    response = await _start(client, {"kind": "jlens", "profile_id": JP})
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "JLENS_PROFILE_NOT_ACTIVE"


async def test_a_missing_profile_is_refused_at_plan(client: httpx.AsyncClient, jlens: Gen) -> None:
    response = await _start(client, {"kind": "jlens", "profile_id": "jp_000000000000"})
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "JLENS_PROFILE_NOT_FOUND"


async def test_a_server_without_the_route_is_unreadable_and_reads_no_profile(
    client: httpx.AsyncClient, jlens: Gen
) -> None:
    jlens.fake.serves_jlens_profiles = False
    response = await _start(client, {"kind": "jlens", "profile_id": JP})
    assert response.status_code == 502, response.text
    assert response.json()["error"]["code"] == "JLENS_PROFILES_UNREADABLE"
    assert not jlens.fake.calls(f"/api/jlens/profiles/{JP}")


async def test_the_unsteered_side_under_an_active_profile_relies_on_pd_048_7(
    client: httpx.AsyncClient, jlens: Gen
) -> None:
    """Honoured: the explicit empty set reads ``none`` and the row is kept. Not honoured (the
    negative control): the reply reports the J-Lens member and the row is discarded."""
    response = await _start(client, {"kind": "none"}, n=1)
    run_id = response.json()["id"]
    jlens.run_until_done(run_id)
    (row,) = _records(run_id)
    assert row.outcome != "discarded" and row.reported_steering == "none"
    assert jlens.chats()[-1].body["steering"] == {"features": []}

    jlens.fake.honours_unsteered_under_jlens = False
    response = await _start(client, {"kind": "none"}, n=1)
    run_id = response.json()["id"]
    jlens.run_until_done(run_id)
    (row,) = _records(run_id)
    assert row.outcome == "discarded" and row.reason_code == "steering_mismatch"
    assert row.reported_steering.startswith("jlens;")


async def test_a_profile_deactivated_between_chunks_stops_the_run(
    client: httpx.AsyncClient, jlens: Gen, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.core.config import get_settings

    monkeypatch.setattr(get_settings(), "generation_chunk_size", 1)
    response = await _start(client, {"kind": "jlens", "profile_id": JP}, n=3)
    run_id = response.json()["id"]

    def deactivate(body: dict[str, Any]) -> None:
        if jlens.fake.chat_calls == 1:
            jlens.fake.jlens_profiles[JP]["active"] = False

    jlens.fake.on_chat = deactivate
    run = jlens.run_until_done(run_id)
    assert run.state == "failed" and run.error["code"] == "JLENS_PROFILE_NOT_ACTIVE"
    assert len(_records(run_id)) == 1

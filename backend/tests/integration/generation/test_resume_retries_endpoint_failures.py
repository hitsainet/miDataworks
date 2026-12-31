"""Gap W3-d (2026-11-26): a resume sends again the requests the ENDPOINT failed, not the row.

Run ``gr_66ab6b7f5b4ad98e1077a34d`` lost its model mid-run (miServer restarted at 16:24 ET). Three
in-flight requests were recorded ``respond:skipped`` / ``reason:row_error`` with empty text, and
``dataworks_resume_generation`` never sent them again: a resume sent only units with no record, so
three plan rows were lost for good on a failure that was the server's.

Now the failure is classified by the typed error the endpoint caller raised (never its message):
the endpoint's (unreachable, a 5xx after the retries, the model not resident ...) is skipped as
``endpoint_unavailable`` and sent again on resume, its result taking the record's place with the
skipped attempt kept in ``history``; a row's own failure (a 4xx) stays ``row_error`` and is not
sent again. Driven against the fake miServer on both engine paths, the resume through the REST
route the MCP tool calls, every request counted and its seed compared.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from src.core.database import sync_session_factory
from src.models.generation import GenerationRecord
from src.services.generation.rules import RETRY_STRIDE
from tests.integration.generation.test_steered_run import profiles
from tests.support.generation_fixtures import (
    Gen,
    make_version,
    respond_template,
    run_body,
    version_table,
)

__all__ = ["profiles"]  # the fixture, for the steered case

RUNS = "/api/v1/generation-runs"
SEEDS = 6


def all_records(run_id: str) -> list[GenerationRecord]:
    with sync_session_factory()() as db:
        rows = list(
            db.execute(
                select(GenerationRecord)
                .where(GenerationRecord.run_id == run_id)
                .order_by(GenerationRecord.record_index)
            ).scalars()
        )
        for row in rows:
            db.expunge(row)
    return rows


def records(run_id: str) -> dict[int, GenerationRecord]:
    """Each seed position's LATEST record (a retry has the higher index)."""
    return {int(r.seed_position): r for r in all_records(run_id)}


def script(gen: Gen, monkeypatch: pytest.MonkeyPatch, fail_status: int) -> dict[str, Any]:
    """The first two requests answer; the next two (by seed) fail with ``fail_status`` on every
    attempt; the request after them finds the model gone (409 model_not_resident), which stops
    the run, as miServer's restart did."""
    state: dict[str, Any] = {"ok": set(), "failing": set(), "stopped": False, "on": True}
    original = gen.fake._gate  # noqa: SLF001 - the fake's own gate, wrapped

    def gate(request: httpx.Request, model: str | None) -> httpx.Response | None:
        refused = original(request, model)
        if refused is not None or not state["on"]:
            return refused
        seed = json.loads(request.content).get("seed")
        if seed in state["failing"]:
            return gen.fake._openai_error(
                fail_status, "scripted", "scripted failure"
            )  # noqa: SLF001
        if seed in state["ok"]:
            return None
        if len(state["ok"]) < 2:
            state["ok"].add(seed)
            return None
        if len(state["failing"]) < 2:
            state["failing"].add(seed)
            return gen.fake._openai_error(
                fail_status, "scripted", "scripted failure"
            )  # noqa: SLF001
        state["stopped"] = True
        return gen.fake._openai_error(
            409, "model_not_resident", "the model is gone"
        )  # noqa: SLF001

    monkeypatch.setattr(gen.fake, "_gate", gate)
    return state


async def run_to_the_stop(
    client: httpx.AsyncClient, gen: Gen, monkeypatch: pytest.MonkeyPatch, path: str, status: int
) -> tuple[str, dict[str, Any]]:
    from src.core.config import get_settings

    monkeypatch.setattr(get_settings(), "generation_engine_path", path)
    monkeypatch.setattr(get_settings(), "generation_chunk_size", 2)
    state = script(gen, monkeypatch, status)
    version = make_version(version_table([f"plan row {i}" for i in range(SEEDS)]))
    template = await respond_template(client)
    response = await client.post(RUNS, json=run_body(version, template, sample_size=SEEDS))
    assert response.status_code == 202, response.text
    run_id = str(response.json()["id"])
    run = gen.run_until_done(run_id)
    assert run.state == "failed" and run.error["code"] == "MODEL_NOT_LOADED", run.error
    assert state["stopped"] and len(state["failing"]) == 2
    return run_id, state


async def resume(client: httpx.AsyncClient, gen: Gen, run_id: str, state: dict[str, Any]) -> Any:
    state["on"] = False  # the model is back: every request answers
    before = len(gen.chats())
    response = await client.post(f"{RUNS}/{run_id}/resume")
    assert response.status_code == 200, response.text
    gen.run_job(gen.job_for(run_id))
    run = gen.run(run_id)
    assert run.state == "completed", run.error
    return run, [c.body.get("seed") for c in gen.chats()[before:]]


@pytest.mark.parametrize("path", ["native", "relay"])
async def test_a_request_the_endpoint_failed_is_sent_again_on_resume(
    client: httpx.AsyncClient, gen: Gen, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    run_id, state = await run_to_the_stop(client, gen, monkeypatch, path, 502)
    stopped = records(run_id)
    skipped = {p: r for p, r in stopped.items() if r.outcome == "skipped"}
    assert len(skipped) == 2
    assert {r.reason_code for r in skipped.values()} == {"endpoint_unavailable"}
    assert {r.seed_sent for r in skipped.values()} == state["failing"]

    run, resent = await resume(client, gen, run_id, state)
    after = records(run_id)
    # Every plan row has its answer: the two skipped ones and the never-sent ones.
    assert len(after) == SEEDS and {r.outcome for r in after.values()} == {"generated"}
    # Sent again exactly once each: the two retried requests (same seed) and the unsent ones.
    never_sent = SEEDS - len(stopped)
    assert len(resent) == 2 + never_sent, resent
    assert state["failing"] <= set(resent)
    # The skipped attempt is kept (records are append-only); the retry is a new record above it.
    every = all_records(run_id)
    assert len(every) == SEEDS + 2
    by_index = {int(r.record_index): r for r in every}
    for position, old in skipped.items():
        retry = after[position]
        assert retry.record_index == old.record_index + RETRY_STRIDE
        kept = by_index[int(old.record_index)]
        assert (kept.outcome, kept.reason_code, kept.chunk_index) == (
            "skipped",
            "endpoint_unavailable",
            old.chunk_index,
        )
        assert retry.seed_sent == old.seed_sent and retry.chunk_index != old.chunk_index
    assert all(r.record_index < RETRY_STRIDE for p, r in after.items() if p not in skipped)
    # The counts are what the records say: no skip left, every row generated.
    assert run.counts["respond:generated"] == SEEDS
    assert not run.counts.get("respond:skipped") and not run.counts.get(
        "reason:endpoint_unavailable"
    )
    assert run.counts["respond:generated"] == sum(1 for r in every if r.outcome == "generated")
    # The records read names each attempt, and the run's breakdown counts each request once.
    detail = await client.get(f"{RUNS}/{run_id}/records", params={"limit": 50})
    items = {i["record_index"]: i for i in detail.json()["items"]}
    for old in skipped.values():
        first, second = items[old.record_index], items[old.record_index + RETRY_STRIDE]
        assert (first["attempt"], first["retry_of"], first["superseded_by"]) == (
            0,
            None,
            old.record_index + RETRY_STRIDE,
        )
        assert (second["attempt"], second["retry_of"], second["superseded_by"]) == (
            1,
            old.record_index,
            None,
        )
    breakdown = (await client.get(f"{RUNS}/{run_id}/breakdown")).json()
    (row,) = breakdown["by_template"]
    assert (row["records"], row["generated"], row["skipped"]) == (SEEDS, SEEDS, 0)


@pytest.mark.parametrize("path", ["native", "relay"])
async def test_a_request_the_row_failed_stays_skipped_on_resume(
    client: httpx.AsyncClient, gen: Gen, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    """The control: a 422 is the row's failure (``RowError``). It stays ``row_error``, keeps no
    history and is never sent again; only the never-sent rows are."""
    run_id, state = await run_to_the_stop(client, gen, monkeypatch, path, 422)
    stopped = records(run_id)
    skipped = {p: r for p, r in stopped.items() if r.outcome == "skipped"}
    assert {r.reason_code for r in skipped.values()} == {"row_error"} and len(skipped) == 2

    run, resent = await resume(client, gen, run_id, state)
    after = records(run_id)
    assert len(resent) == SEEDS - len(stopped), resent
    assert not (state["failing"] & set(resent)), "a row's own failure is not sent again"
    for position, old in skipped.items():
        assert (after[position].outcome, after[position].reason_code) == ("skipped", "row_error")
        assert after[position].record_index == old.record_index < RETRY_STRIDE
    assert len(all_records(run_id)) == SEEDS
    assert run.counts["reason:row_error"] == 2


def test_the_classification_reads_the_typed_error_not_its_message() -> None:
    """Every typed error is classified by its class's code; a message that names an endpoint
    failure on a row error is still the row's."""
    from src.clients import endpoint_errors as e
    from src.services.generation.generation_call import (
        GenerationResult,
        is_run_level,
        relay_error_code,
    )
    from src.services.generation.run_engine import decide

    run_level = {
        e.EndpointUnreachable.code,
        e.TransientError.code,
        e.Backpressure.code,
        e.ModelNotResident.code,
        e.LeaseLost.code,
        e.EndpointUnauthorized.code,
    }
    row_level = {
        e.RowError.code,
        e.EndpointNotJson.code,
        e.ProtocolUnsupported.code,
        e.EndpointCallError.code,
    }
    assert all(is_run_level(c) for c in run_level)
    assert not any(is_run_level(c) for c in row_level | {None})

    def result(code: str | None, message: str) -> GenerationResult:
        return GenerationResult(0, None, None, None, None, None, 1, "error", message, code)

    assert (
        decide(
            result("ROW_ERROR", "TRANSIENT_ERROR: unreachable"), None, accept_unreported=True
        ).reason_code
        == "row_error"
    )
    assert (
        decide(result("TRANSIENT_ERROR", "row 3 failed"), None, accept_unreported=True).reason_code
        == "endpoint_unavailable"
    )
    assert (relay_error_code(502, "unreachable"), relay_error_code(500, "http_500")) == (
        "ENDPOINT_UNREACHABLE",
        "TRANSIENT_ERROR",
    )
    assert (relay_error_code(503, "http_503"), relay_error_code(401, "http_401")) == (
        "BACKPRESSURE",
        "ENDPOINT_UNAUTHORIZED",
    )
    assert relay_error_code(422, "http_422") == "ROW_ERROR"


def test_only_an_endpoint_failure_skip_can_be_retried(gen: Gen) -> None:
    """A retry supersedes only an endpoint-failure skip (or the steered partner it voided): a
    retry of a generated record, or of a row's own failure, refuses the commit and nothing of
    the chunk is written. The superseded record is never changed."""
    from dataclasses import replace

    from src.services.generation import record_store
    from src.services.generation.record_store import GenRecord
    from tests.integration.test_archive import _dataset_with_version, _generation_run, _job

    def rec(index: int, position: int, outcome: str, reason: str | None) -> GenRecord:
        return GenRecord(
            index,
            "respond",
            position,
            None,
            "k" * 64,
            f"{position:064d}",
            0,
            None,
            None,
            "m",
            None,
            None,
            None,
            "not_applicable",
            (),
            None,
            None,
            1,
            None,
            outcome,
            reason,
            None,
            None,
        )

    _, version = _dataset_with_version()
    run_id = _generation_run(version, state="failed")
    job = _job("completed", kind="generation_run")
    first = [
        rec(0, 0, "generated", None),
        rec(1, 1, "skipped", "row_error"),
        rec(2, 2, "skipped", "endpoint_unavailable"),
    ]
    with sync_session_factory()() as db:
        path, sha = record_store.stage_chunk(run_id, "respond", 0, first)
        assert record_store.commit_chunk(db, run_id, "respond", 0, job, path, sha, first, None)
        for n, index in enumerate((0, 1), start=1):
            retry = [
                replace(
                    first[index],
                    record_index=index + RETRY_STRIDE,
                    outcome="generated",
                    reason_code=None,
                )
            ]
            path, sha = record_store.stage_chunk(run_id, "respond", n, retry)
            with pytest.raises(RuntimeError, match="only a request skipped for the endpoint"):
                record_store.commit_chunk(db, run_id, "respond", n, job, path, sha, retry, None)
            db.rollback()
        good = [
            replace(first[2], record_index=2 + RETRY_STRIDE, outcome="generated", reason_code=None)
        ]
        path, sha = record_store.stage_chunk(run_id, "respond", 3, good)
        superseded: list[tuple[str, str | None]] = []
        assert record_store.commit_chunk(
            db, run_id, "respond", 3, job, path, sha, good, None, superseded=superseded
        )
        assert superseded == [("skipped", "endpoint_unavailable")]
        assert record_store.committed(db, run_id) == {("respond", 0), ("respond", 3)}
    kept = {int(r.record_index): (r.outcome, r.reason_code) for r in all_records(run_id)}
    assert kept == {
        0: ("generated", None),
        1: ("skipped", "row_error"),
        2: ("skipped", "endpoint_unavailable"),
        2 + RETRY_STRIDE: ("generated", None),
    }


async def test_a_steered_pair_whose_side_the_endpoint_failed_is_sent_again_whole(
    client: httpx.AsyncClient, profiles: Gen, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Side B of one prompt fails for the endpoint (502), so side A is voided
    (``pair_partner_discarded``); the next prompt finds the model gone. On resume BOTH sides of
    that prompt are sent again as new records and the pair forms; every prompt has its pair."""
    from src.core.config import get_settings
    from src.models.generation import GenerationPair
    from tests.integration.generation.test_steered_run import dpo_version, steered_body

    monkeypatch.setattr(get_settings(), "generation_chunk_size", 2)
    gen = profiles
    state: dict[str, Any] = {"ok": set(), "failing": None, "stopped": False, "on": True}
    original = gen.fake._gate  # noqa: SLF001

    def gate(request: httpx.Request, model: str | None) -> httpx.Response | None:
        refused = original(request, model)
        if refused is not None or not state["on"]:
            return refused
        body = json.loads(request.content)
        seed, side_b = body.get("seed"), "profile" in body
        if seed in state["ok"] or (seed == state["failing"] and not side_b):
            return None
        if seed == state["failing"]:
            return gen.fake._openai_error(502, "scripted", "scripted failure")  # noqa: SLF001
        if len(state["ok"]) < 1:
            state["ok"].add(seed)
            return None
        if state["failing"] is None:
            state["failing"] = seed
            return None if not side_b else gen.fake._openai_error(502, "x", "x")  # noqa: SLF001
        state["stopped"] = True
        return gen.fake._openai_error(409, "model_not_resident", "gone")  # noqa: SLF001

    monkeypatch.setattr(gen.fake, "_gate", gate)
    version = dpo_version([f"prompt {i}" for i in range(4)])
    template = await respond_template(client)
    response = await client.post(RUNS, json=steered_body(version, template, sample_size=4))
    assert response.status_code == 202, response.text
    run_id = response.json()["id"]
    run = gen.run_until_done(run_id)
    assert run.state == "failed" and run.error["code"] == "MODEL_NOT_LOADED", run.error
    voided = {(r.side, r.reason_code) for r in all_records(run_id) if r.outcome != "generated"}
    assert voided == {("b", "endpoint_unavailable"), ("a", "pair_partner_discarded")}

    run, resent = await resume(client, gen, run_id, state)
    every = all_records(run_id)
    retries = [r for r in every if r.record_index >= RETRY_STRIDE]
    assert sorted(r.side for r in retries) == ["a", "b"]
    assert {r.outcome for r in retries} == {"generated"}
    assert all(r.seed_sent == state["failing"] for r in retries)
    with sync_session_factory()() as db:
        pairs = list(
            db.execute(select(GenerationPair).where(GenerationPair.run_id == run_id)).scalars()
        )
    assert len(pairs) == 4 and run.counts["pairs"] == 4
    assert run.counts["respond:generated"] == 8 and not run.counts.get("respond:discarded")


async def test_a_retry_the_endpoint_fails_again_is_sent_again_on_the_next_resume(
    client: httpx.AsyncClient, gen: Gen, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two resumes. On the first the endpoint still fails those two requests (each retry is itself
    an endpoint-failure skip, attempt 1) and the model is gone again for the rest, so the run stops
    again; the second sends attempt 2. Each request is counted once, by its latest attempt, and
    every attempt is kept."""
    run_id, state = await run_to_the_stop(client, gen, monkeypatch, "native", 502)
    failing = set(state["failing"])

    def still_failing(request: httpx.Request, model: str | None) -> httpx.Response | None:
        if json.loads(request.content).get("seed") in failing:
            return gen.fake._openai_error(502, "scripted", "still failing")  # noqa: SLF001
        return gen.fake._openai_error(409, "model_not_resident", "gone again")  # noqa: SLF001

    scripted = gen.fake._gate  # noqa: SLF001
    monkeypatch.setattr(gen.fake, "_gate", still_failing)
    response = await client.post(f"{RUNS}/{run_id}/resume")
    assert response.status_code == 200, response.text
    gen.run_job(gen.job_for(run_id))
    again = gen.run(run_id)
    assert again.state == "failed" and again.error["code"] == "MODEL_NOT_LOADED", again.error
    assert again.counts["reason:endpoint_unavailable"] == 2 and again.counts["respond:skipped"] == 2

    monkeypatch.setattr(gen.fake, "_gate", scripted)
    run, resent = await resume(client, gen, run_id, state)
    assert failing <= set(resent) and len(resent) == len(set(resent))
    every = all_records(run_id)
    assert len(every) == SEEDS + 4
    attempts = sorted(r.record_index // RETRY_STRIDE for r in every if r.seed_sent in failing)
    assert attempts == [0, 0, 1, 1, 2, 2]
    assert run.counts["respond:generated"] == SEEDS and not run.counts.get("respond:skipped")


async def test_a_request_retried_once_is_not_sent_again_by_a_later_resume(
    client: httpx.AsyncClient, gen: Gen, monkeypatch: pytest.MonkeyPatch
) -> None:
    """First resume: the two retries answer, then the model is gone again before the rest. The
    second resume sends only the rows never answered: a superseded skip is no longer a target
    (control D12). The run's published counts never count a superseded skip, at any chunk
    boundary (control D10)."""
    from src.models.generation import GenerationRun

    run_id, state = await run_to_the_stop(client, gen, monkeypatch, "native", 502)
    failing = set(state["failing"])
    scripted = gen.fake._gate  # noqa: SLF001

    def retries_answer(request: httpx.Request, model: str | None) -> httpx.Response | None:
        if json.loads(request.content).get("seed") in failing:
            return None
        return gen.fake._openai_error(409, "model_not_resident", "gone again")  # noqa: SLF001

    published: list[dict[str, Any]] = []

    def snapshot(_position: int) -> None:
        with sync_session_factory()() as db:
            row = db.get(GenerationRun, run_id)
            assert row is not None
            published.append(dict(row.counts or {}))

    gen.deps_overrides["on_unit"] = snapshot
    monkeypatch.setattr(gen.fake, "_gate", retries_answer)
    assert (await client.post(f"{RUNS}/{run_id}/resume")).status_code == 200
    gen.run_job(gen.job_for(run_id))
    again = gen.run(run_id)
    assert again.state == "failed" and again.error["code"] == "MODEL_NOT_LOADED", again.error
    assert again.counts["respond:generated"] == 4 and not again.counts.get("respond:skipped")
    # After the retry chunk committed, the published counts held no superseded skip.
    assert published and published[-1].get("respond:skipped", 0) == 0, published
    assert all(
        c.get("respond:generated", 0) + c.get("respond:skipped", 0) <= SEEDS for c in published
    )

    monkeypatch.setattr(gen.fake, "_gate", scripted)
    run, resent = await resume(client, gen, run_id, state)
    assert not (failing & set(resent)), "an answered retry is not sent a third time"
    assert len(resent) == SEEDS - 4
    every = all_records(run_id)
    assert len(every) == SEEDS + 2
    assert run.counts["respond:generated"] == SEEDS and not run.counts.get("respond:skipped")

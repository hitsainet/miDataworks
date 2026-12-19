"""ENH-011 DW-2 review (train D1, 2026-11-28): a diversity report embeds BOTH versions' rows, so a
marked reference is refused on an external embeddings endpoint although the version itself is not
marked. Review control D25 (the reference left out of the report's ``RowsOf``) survived the DW-2
suite, which had no diversity case; this pins it."""

from __future__ import annotations

import json
from collections.abc import Iterator

import httpx
import pytest
from sqlalchemy import text

from src.clients import endpoint_caller
from src.core.config import get_settings
from src.core.database import sync_session_factory
from src.models.job import Job
from src.workers import diversity_tasks
from tests.integration.generation import test_diversity_report as div
from tests.support.fake_miserver import route
from tests.support.generation_fixtures import Gen, set_role


@pytest.fixture
def small(monkeypatch: pytest.MonkeyPatch, gen: Gen) -> Iterator[Gen]:
    """The fake miServer reached at ``http://embed.test``: EXTERNAL (the default allow-list)."""
    settings = get_settings()
    monkeypatch.setattr(settings, "diversity_bootstrap_resamples", 200)
    monkeypatch.setattr(settings, "diversity_cluster_k", 8)
    previous = endpoint_caller.install_transport(route({"http://embed.test": gen.fake}))
    set_role("embeddings", "http://embed.test/v1", "embed-model", protocol="openai_embeddings")
    yield gen
    endpoint_caller.install_transport(previous)


async def test_a_marked_reference_is_never_embedded_externally(
    client: httpx.AsyncClient, small: Gen
) -> None:
    # div.lineage, with the reference made private_only (versions are immutable once written)
    real = div.make_version

    def marking_the_reference(table: object, **fields: object) -> str:
        if "parent" not in fields:
            fields["visibility_floor"] = "private_only"
        return real(table, **fields)  # type: ignore[arg-type]

    div.make_version = marking_the_reference  # type: ignore[assignment]
    try:
        reference, child = div.lineage(div.like_reference(300, 3))
    finally:
        div.make_version = real  # type: ignore[assignment]
    with sync_session_factory()() as db:
        floors = dict(
            db.execute(
                text("SELECT id, visibility_floor FROM dw_versions WHERE id IN (:r, :c)"),
                {"r": reference, "c": child},
            ).all()
        )
    assert {str(k): v for k, v in floors.items()} == {reference: "private_only", child: None}
    response = await client.post(f"/api/v1/versions/{child}/diversity", json={})
    assert response.status_code == 202, response.text
    job_id = response.json()["job_id"]
    outcome = diversity_tasks.report_job(job_id)
    assert outcome["outcome"] == "failed", outcome
    with sync_session_factory()() as db:
        job = db.get(Job, job_id)
        assert job is not None
        error = json.dumps(job.error)
    assert reference in error and "marked private_only" in error and "external" in error, error
    assert small.fake.embedding_calls == 0

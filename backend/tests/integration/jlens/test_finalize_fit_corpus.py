"""Finalize's fitting-corpus checks, through a real build (feature 026, FR-026.12 - .14; FTID I6;
FTASKS 7.1, 7.4).

The declaration passes ``request_build`` in every case here (``n`` is 100): the problems are in
the ROWS the build wrote, which only finalize sees, as on the minimal-pair chain path that reaches
``request_build`` with a declaration it cannot check. Controls: M-07 (the finalize re-check
skipped), M-08 (the row-count comparison deleted), M-09 (the strip comparison deleted), M-38 (the
floor comparison deleted), M-39 (``<`` turned into ``<=``).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select

from src.core.database import sync_session_factory
from src.models import Job, Version
from tests.support.stub_operators import body
from tests.support.version_fixtures import BuildDriver, driver, make_source

__all__ = ["driver"]

BASIS = {
    "source": "operator_entered",
    "reason": "measured",
    "reference": "note",
    "tokenizer_revision": None,
    "upstream_max_chars": None,
}


def decl(n: int = 100, **params: Any) -> dict[str, Any]:
    return {
        "set_kind": "fit_corpus",
        "model_id": "meta-llama/Llama-3.1-8B",
        "params": {
            "n": n,
            "min_chars": 5,
            "max_chars": 60,
            "seed": 3,
            "band_basis": BASIS,
            **params,
        },
    }


def rows(count: int, *, text=lambda i: f"fitting row number {i:04d}", **extra: Any) -> list[dict]:
    return [{"text": text(i), **{k: v(i) for k, v in extra.items()}} for i in range(count)]


async def run(
    client: httpx.AsyncClient,
    driver: BuildDriver,
    data_dir: Path,
    source_rows: dict[str, list[dict]],
    declaration: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    source = make_source(data_dir, source_rows)
    recipe = {**body(("stub_keep", {})), "jlens": declaration}
    ds = await client.post("/api/v1/datasets", json={"name": "fit", "target_type": "untyped"})
    rec = await client.post("/api/v1/recipes", json={"name": "fit-r", "body": recipe})
    r = await client.post(
        "/api/v1/versions",
        json={
            "dataset_id": ds.json()["id"],
            "recipe_revision_id": rec.json()["head_revision_id"],
            "inputs": [{"kind": "source", "source_id": source}],
        },
    )
    assert r.status_code == 202, r.text
    status = driver.run(r.json()["job_id"])
    with sync_session_factory()() as db:
        job = db.get(Job, r.json()["job_id"])
        assert job is not None
        return status, dict(job.result or {})


def versions() -> int:
    with sync_session_factory()() as db:
        return int(db.execute(select(func.count()).select_from(Version)).scalar_one())


async def test_exactly_n_rows_build_and_carry_the_declared_mark(
    client: httpx.AsyncClient, operator_name: str, driver: BuildDriver, data_dir: Path
) -> None:
    status, result = await run(client, driver, data_dir, {"fit": rows(100)}, decl())
    assert status == "completed", result
    with sync_session_factory()() as db:
        version = db.get(Version, result["version_id"])
        assert version is not None
        (split,) = version.splits
    mark = split["jlens"]
    assert mark["set_kind"] == "fit_corpus" and mark["n"] == 100
    assert mark["origin_counts"] == {"baseline": 100, "concept": 0}
    assert mark["reference"] is True
    assert mark["band_basis"] == BASIS
    assert mark["unit"] == "characters"


async def test_99_rows_are_too_small_at_finalize(
    client: httpx.AsyncClient, operator_name: str, driver: BuildDriver, data_dir: Path
) -> None:
    """R7, M-07, M-38: the declaration passed, the rows did not; never shipped short."""
    status, result = await run(client, driver, data_dir, {"fit": rows(99)}, decl())
    assert status == "failed"
    assert result["error"]["code"] == "jlens_fit_corpus_too_small"
    assert result["error"]["details"] == {"rows": 99, "floor": 100}
    assert versions() == 0


async def test_a_short_input_above_the_floor_is_unformable(
    client: httpx.AsyncClient, operator_name: str, driver: BuildDriver, data_dir: Path
) -> None:
    """M-08: 120 declared, 110 present: refused by count, never shipped short."""
    status, result = await run(client, driver, data_dir, {"fit": rows(110)}, decl(120))
    assert status == "failed"
    assert result["error"]["code"] == "jlens_set_unformable"
    assert result["error"]["details"] == {"problem": "row_count", "rows": 110, "n": 120}


async def test_an_unstripped_row_is_unformable_naming_keys_not_text(
    client: httpx.AsyncClient, operator_name: str, driver: BuildDriver, data_dir: Path
) -> None:
    """M-09."""
    src = rows(100, text=lambda i: f"fitting row number {i:04d}" + (" " if i < 3 else ""))
    status, result = await run(client, driver, data_dir, {"fit": src}, decl())
    assert status == "failed"
    err = result["error"]
    assert err["code"] == "jlens_set_unformable" and err["details"]["problem"] == "not_stripped"
    assert err["details"]["count"] == 3 and len(err["details"]["row_keys"]) == 3
    assert "fitting row number" not in str(err)


async def test_an_out_of_band_row_is_unformable(
    client: httpx.AsyncClient, operator_name: str, driver: BuildDriver, data_dir: Path
) -> None:
    src = rows(100, text=lambda i: "x" * 61 if i == 7 else f"fitting row number {i:04d}")
    status, result = await run(client, driver, data_dir, {"fit": src}, decl())
    assert status == "failed"
    details = result["error"]["details"]
    assert details["problem"] == "length_out_of_band" and details["count"] == 1


async def test_two_splits_are_unformable(
    client: httpx.AsyncClient, operator_name: str, driver: BuildDriver, data_dir: Path
) -> None:
    status, result = await run(
        client, driver, data_dir, {"fit": rows(100), "other": rows(3)}, decl()
    )
    assert status == "failed"
    assert result["error"]["details"]["problem"] == "splits"


async def test_concept_share_over_the_cap_is_refused(
    client: httpx.AsyncClient, operator_name: str, driver: BuildDriver, data_dir: Path
) -> None:
    src = rows(100, origin=lambda i: "concept" if i < 11 else "baseline")
    status, result = await run(client, driver, data_dir, {"fit": src}, decl())
    assert status == "failed"
    assert result["error"]["code"] == "jlens_concept_share_exceeded"
    assert result["error"]["details"] == {"concept": 11, "rows": 100, "cap": 0.10}


async def test_concept_rows_at_the_cap_build_as_a_variant(
    client: httpx.AsyncClient, operator_name: str, driver: BuildDriver, data_dir: Path
) -> None:
    """7.4: origin counts in the mark; ``reference`` false for an enriched corpus."""
    src = rows(100, origin=lambda i: "concept" if i < 10 else "baseline")
    status, result = await run(client, driver, data_dir, {"fit": src}, decl())
    assert status == "completed", result
    with sync_session_factory()() as db:
        version = db.get(Version, result["version_id"])
        assert version is not None
        mark = version.splits[0]["jlens"]
    assert mark["origin_counts"] == {"baseline": 90, "concept": 10}
    assert mark["reference"] is False


@pytest.mark.parametrize("session", [True])
async def test_a_lineage_turned_sensitive_is_refused_at_finalize(
    client: httpx.AsyncClient,
    operator_name: str,
    driver: BuildDriver,
    data_dir: Path,
    session: bool,
) -> None:
    """FR-026.13: the source is flagged after the request, before finalize."""
    from src.models.source import Source

    source = make_source(data_dir, {"fit": rows(100)})
    recipe = {**body(("stub_keep", {})), "jlens": decl()}
    ds = await client.post("/api/v1/datasets", json={"name": "fit", "target_type": "untyped"})
    rec = await client.post("/api/v1/recipes", json={"name": "fit-r", "body": recipe})
    r = await client.post(
        "/api/v1/versions",
        json={
            "dataset_id": ds.json()["id"],
            "recipe_revision_id": rec.json()["head_revision_id"],
            "inputs": [{"kind": "source", "source_id": source}],
        },
    )
    assert r.status_code == 202, r.text
    with sync_session_factory()() as db:
        db.get(Source, source).session_data = session
        db.get(Source, source).session_data_basis = "operator"
        db.commit()
    assert driver.run(r.json()["job_id"]) == "failed"
    with sync_session_factory()() as db:
        job = db.get(Job, r.json()["job_id"])
        assert job is not None and job.result is not None
        assert job.result["error"]["code"] == "jlens_sensitive_fit_corpus"
        assert job.result["error"]["details"]["when"] == "finalize"

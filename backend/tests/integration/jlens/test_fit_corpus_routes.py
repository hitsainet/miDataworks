"""The fitting corpus's plan and build (feature 026, FR-026.11; FTID I17; FTASKS 9.3, 9.4, 9.8).

Real builds through 003's real operators (``real_driver``) and the fake miWorkbench. The band read
is asserted by what reached the fake: the Llama recipe's fit default needs no read (zero calls); a
Gemma plan reads ONE served band; a route absent from miWorkbench's OpenAPI falls back to the
operator's entry; a served read with no row for the model refuses ``jlens_band_unmeasured`` naming
miWorkbench's measuring tool; an entry that differs from the served band refuses
``jlens_band_conflict``; and a verify-rebuild of a built corpus calls miWorkbench zero times.
Controls: M-41 (the served read skipped), M-42 (the conflict comparison dropped), M-TRUNC (the
``truncate_chars`` step removed from the seed), M-FITR (the router include of the plan route).
"""

from __future__ import annotations

import json
import random
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pyarrow.parquet as pq
import pytest
from sqlalchemy import select

from src.clients import miworkbench_client as mc
from src.core.config import get_settings
from src.core.database import sync_session_factory
from src.core.storage import resolve_under_data_dir
from src.models import Version
from src.services.jlens import fit_corpus
from tests.support.fake_miworkbench import BASE, FakeMiWorkbench
from tests.support.operator_build_driver import RealDriver, real_driver
from tests.support.version_fixtures import make_source

__all__ = ["real_driver"]

J = "/api/v1/jlens"
LLAMA = "meta-llama/Llama-3.1-8B"
GEMMA = "google/gemma-2-2b"
ENTRY = {"min_chars": 300, "max_chars": 500, "reason": "measured on a card", "reference": "op-1"}


def band_row(model: str, band: list[int], *, row_id: str = "jcb_1", at: str = "2026-12-01") -> dict:
    return {
        "id": row_id,
        "reference_model": LLAMA,
        "reference_revision": "r0",
        "reference_band": [400, 550],
        "target_model": model,
        "target_revision": "g-rev-1",
        "target_band": band,
        "source": "measured",
        "n_texts": 500,
        "ratio_reference": 1.0,
        "ratio_target": 1.1,
        "created_at": at,
    }


@pytest.fixture
def workbench(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeMiWorkbench]:
    fake = FakeMiWorkbench()
    monkeypatch.setattr(mc, "TRANSPORT", fake.transport())
    monkeypatch.setattr(get_settings(), "mistudio_base_url", BASE)
    yield fake


@pytest.fixture(autouse=True)
def _operators(real_driver: RealDriver, monkeypatch: pytest.MonkeyPatch) -> RealDriver:
    """003's real registry with the production native operators, for every test: the plan
    validates the seed's steps against it and the builds run them."""
    from src.operators import registry as registry_module
    from src.operators.registry import OperatorRegistry
    from src.services import operator_port

    reg = OperatorRegistry.build(catalogues=(), entry_points=())
    monkeypatch.setattr(operator_port, "_registry", reg)
    monkeypatch.setattr(registry_module, "_process", reg)
    real_driver.registry = reg
    return real_driver


@pytest.fixture
def standalone(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "mistudio_base_url", None)


def wikitext(count: int, *, low: int = 600, high: int = 900, seed: int = 7) -> list[dict]:
    """Rows longer than the Llama band's 550, with whitespace edges and a few blanks."""
    rng = random.Random(seed)
    words = "the of and lens corpus fitting layer token model river stone".split()
    rows: list[dict] = [{"text": "   "}, {"text": ""}]
    for _ in range(count):
        text = ""
        target = rng.randint(low, high)
        while len(text) < target:
            text += rng.choice(words) + " "
        rows.append({"text": "  " + text + "\n"})
    return rows


def inputs(data_dir: Path, rows: list[dict]) -> list[dict[str, Any]]:
    return [{"kind": "source", "source_id": make_source(data_dir, {"train": rows})}]


async def dataset(client: httpx.AsyncClient) -> str:
    r = await client.post("/api/v1/datasets", json={"name": "fit", "target_type": "untyped"})
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


def bands(fake: FakeMiWorkbench) -> int:
    return fake.count("GET", "/api/v1/jlens/corpus-bands")


# --- plan ---------------------------------------------------------------------------------------


async def test_llama_plan_uses_the_fit_default_with_no_read(
    client: httpx.AsyncClient, operator_name: str, data_dir: Path, workbench: FakeMiWorkbench
) -> None:
    workbench.corpus_bands = [band_row(LLAMA, [1, 2])]
    r = await client.post(
        f"{J}/fit-corpus/plan",
        json={"model_id": LLAMA, "inputs": inputs(data_dir, wikitext(130)), "n": 120},
    )
    assert r.status_code == 200, r.text
    plan = r.json()
    assert plan["band"]["min_chars"] == 400 and plan["band"]["max_chars"] == 550
    assert plan["band"]["band_basis"]["source"] == "miworkbench_fit_default"
    assert plan["band"]["band_basis"]["upstream_max_chars"] == 2000
    assert plan["band"]["miworkbench_read"] is None
    assert plan["rows_available"] == 130 and plan["floor"] == 100
    assert plan["buildable"] is True and plan["refusals"] == []
    assert workbench.requests == []


async def test_plan_reports_too_few_rows_inside_the_band(
    client: httpx.AsyncClient, operator_name: str, data_dir: Path, standalone: None
) -> None:
    r = await client.post(
        f"{J}/fit-corpus/plan",
        json={"model_id": LLAMA, "inputs": inputs(data_dir, wikitext(60)), "n": 100},
    )
    assert r.status_code == 200, r.text
    assert r.json()["buildable"] is False
    (refusal,) = r.json()["refusals"]
    assert refusal["code"] == "jlens_fit_corpus_too_small"
    assert refusal["details"] == {"rows_available": 60, "floor": 100}


async def test_plan_reports_a_declared_n_below_the_floor(
    client: httpx.AsyncClient, operator_name: str, data_dir: Path, standalone: None
) -> None:
    r = await client.post(
        f"{J}/fit-corpus/plan",
        json={"model_id": LLAMA, "inputs": inputs(data_dir, wikitext(130)), "n": 99},
    )
    codes = [x["code"] for x in r.json()["refusals"]]
    assert codes == ["jlens_fit_corpus_too_small"]
    assert r.json()["refusals"][0]["details"] == {"n": 99, "floor": 100}


async def test_gemma_plan_reads_the_served_band_once(
    client: httpx.AsyncClient, operator_name: str, data_dir: Path, workbench: FakeMiWorkbench
) -> None:
    """M-41: the served measurement is used, with its row id and tokenizer revision."""
    workbench.corpus_bands = [
        band_row(GEMMA, [350, 480], row_id="old", at="2026-11-01"),
        band_row(GEMMA, [360, 500], row_id="jcb_new", at="2026-12-01"),
        band_row(LLAMA, [400, 550], row_id="llama"),
    ]
    r = await client.post(
        f"{J}/fit-corpus/plan", json={"model_id": GEMMA, "inputs": inputs(data_dir, wikitext(130))}
    )
    assert r.status_code == 200, r.text
    band = r.json()["band"]
    assert (band["min_chars"], band["max_chars"]) == (360, 500)
    assert band["band_basis"] == {
        "source": "miworkbench_measurement",
        "reason": "measured by miWorkbench with the model's tokenizer (D33)",
        "reference": "jcb_new",
        "tokenizer_revision": "g-rev-1",
        "upstream_max_chars": None,
    }
    assert band["miworkbench_read"] == "served"
    assert bands(workbench) == 1


async def test_gemma_route_not_served_takes_the_operator_entry(
    client: httpx.AsyncClient, operator_name: str, data_dir: Path, workbench: FakeMiWorkbench
) -> None:
    r = await client.post(
        f"{J}/fit-corpus/plan",
        json={"model_id": GEMMA, "inputs": inputs(data_dir, wikitext(130)), "band": ENTRY},
    )
    assert r.status_code == 200, r.text
    band = r.json()["band"]
    assert (band["min_chars"], band["max_chars"]) == (300, 500)
    assert band["band_basis"]["source"] == "operator_entered"
    assert band["band_basis"]["reference"] == "op-1"
    assert band["miworkbench_read"] == "route_not_served"
    assert bands(workbench) == 0


async def test_gemma_served_without_a_row_is_unmeasured_with_next(
    client: httpx.AsyncClient, operator_name: str, data_dir: Path, workbench: FakeMiWorkbench
) -> None:
    workbench.corpus_bands = [band_row(LLAMA, [400, 550])]
    r = await client.post(
        f"{J}/fit-corpus/plan",
        json={"model_id": GEMMA, "inputs": inputs(data_dir, wikitext(130)), "band": ENTRY},
    )
    assert r.status_code == 422, r.text
    error = r.json()["error"]
    assert error["code"] == "jlens_band_unmeasured"
    assert error["details"]["next"]["tool"] == "measure_jlens_corpus_band"
    assert error["details"]["next"]["app"] == "miWorkbench"


async def test_gemma_entry_differing_from_the_served_band_conflicts(
    client: httpx.AsyncClient, operator_name: str, data_dir: Path, workbench: FakeMiWorkbench
) -> None:
    """M-42: PD-026-39; both bands named. An equal entry is accepted as the served band."""
    workbench.corpus_bands = [band_row(GEMMA, [360, 500])]
    source = inputs(data_dir, wikitext(130))
    r = await client.post(
        f"{J}/fit-corpus/plan", json={"model_id": GEMMA, "inputs": source, "band": ENTRY}
    )
    assert r.status_code == 409, r.text
    error = r.json()["error"]
    assert error["code"] == "jlens_band_conflict"
    assert error["details"]["entered"] == {"min_chars": 300, "max_chars": 500}
    assert error["details"]["served"] == {"min_chars": 360, "max_chars": 500, "reference": "jcb_1"}
    same = {**ENTRY, "min_chars": 360}
    ok = await client.post(
        f"{J}/fit-corpus/plan", json={"model_id": GEMMA, "inputs": source, "band": same}
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["band"]["band_basis"]["source"] == "miworkbench_measurement"


async def test_standalone_gemma_needs_the_operator_entry(
    client: httpx.AsyncClient, operator_name: str, data_dir: Path, standalone: None
) -> None:
    """9.8: no miWorkbench configured; the entry works, none refuses by name."""
    source = inputs(data_dir, wikitext(130))
    r = await client.post(f"{J}/fit-corpus/plan", json={"model_id": GEMMA, "inputs": source})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "jlens_band_unmeasured"
    assert r.json()["error"]["details"]["next"]["tool"] == "dataworks_plan_fit_corpus"
    ok = await client.post(
        f"{J}/fit-corpus/plan", json={"model_id": GEMMA, "inputs": source, "band": ENTRY}
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["band"]["miworkbench_read"] == "not_configured"


async def test_an_unknown_model_has_no_seed(
    client: httpx.AsyncClient, operator_name: str, data_dir: Path, standalone: None
) -> None:
    r = await client.post(
        f"{J}/fit-corpus/plan",
        json={"model_id": "org/other", "inputs": inputs(data_dir, wikitext(5))},
    )
    assert r.status_code == 422
    assert r.json()["error"]["details"]["problem"] == "no_seed_recipe"
    assert set(r.json()["error"]["details"]["models"]) == {LLAMA, GEMMA}


# --- build --------------------------------------------------------------------------------------


def split_rows(version_id: str) -> tuple[list[str], list[dict]]:
    with sync_session_factory()() as db:
        version = db.get(Version, version_id)
        assert version is not None
        names = [s["name"] for s in version.splits]
        table = pq.read_table(resolve_under_data_dir(version.splits[0]["path"]))
    return names, table.to_pylist()


async def test_llama_build_is_the_exact_corpus_and_idempotent(
    client: httpx.AsyncClient,
    operator_name: str,
    data_dir: Path,
    real_driver: RealDriver,
    standalone: None,
) -> None:
    """FR-026.11 acceptance: one split ``fit``, exactly ``n`` rows, each stripped and inside the
    band; rows longer than 550 were CUT and kept (M-TRUNC: without the step none survive). A
    second call with the same parameters saves no new recipe."""
    ds = await dataset(client)
    source = inputs(data_dir, wikitext(130))
    body = {"model_id": LLAMA, "inputs": source, "n": 110, "dataset_id": ds}
    r = await client.post(f"{J}/fit-corpus", json=body)
    assert r.status_code == 202, r.text
    first = r.json()
    assert first["build"] == "started" and first["job_id"]
    assert real_driver.run(first["job_id"]) == "completed"
    with sync_session_factory()() as db:
        from src.models import Job

        job = db.get(Job, first["job_id"])
        assert job is not None
        version_id = (job.result or {})["version_id"]
    names, rows = split_rows(version_id)
    assert names == ["fit"]
    assert len(rows) == 110
    assert all(400 <= len(row["text"]) <= 550 for row in rows)
    assert all(row["text"] == row["text"].strip() for row in rows)
    assert max(row["original_chars"] for row in rows) > 550
    again = await client.post(f"{J}/fit-corpus", json=body)
    assert again.status_code == 200, again.text
    assert again.json()["recipe_id"] == first["recipe_id"]
    assert again.json()["build"] == "existing" and again.json()["version_id"] == version_id


async def test_build_refuses_n_below_the_floor(
    client: httpx.AsyncClient, operator_name: str, data_dir: Path, standalone: None
) -> None:
    ds = await dataset(client)
    r = await client.post(
        f"{J}/fit-corpus",
        json={
            "model_id": LLAMA,
            "inputs": inputs(data_dir, wikitext(130)),
            "n": 99,
            "dataset_id": ds,
        },
    )
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "jlens_fit_corpus_too_small"


async def test_gemma_build_carries_the_served_band_and_rebuilds_without_miworkbench(
    client: httpx.AsyncClient,
    operator_name: str,
    data_dir: Path,
    real_driver: RealDriver,
    workbench: FakeMiWorkbench,
) -> None:
    workbench.corpus_bands = [band_row(GEMMA, [300, 450], row_id="jcb_g")]
    ds = await dataset(client)
    r = await client.post(
        f"{J}/fit-corpus",
        json={
            "model_id": GEMMA,
            "inputs": inputs(data_dir, wikitext(130)),
            "n": 100,
            "dataset_id": ds,
        },
    )
    assert r.status_code == 202, r.text
    assert bands(workbench) == 1
    assert real_driver.run(r.json()["job_id"]) == "completed"
    recipe = await client.get(f"/api/v1/recipes/{r.json()['recipe_id']}")
    saved = json.dumps(recipe.json())
    assert '"jcb_g"' in saved
    with sync_session_factory()() as db:
        version = db.execute(select(Version.id)).scalar_one()
    before = len(workbench.requests)
    verify = await client.post(f"/api/v1/versions/{version}/verify-rebuild")
    assert verify.status_code == 202, verify.text
    real_driver.run(verify.json()["job_id"])
    assert len(workbench.requests) == before


def test_no_model_id_is_written_in_the_jlens_code() -> None:
    """D11: the model ids live only in the seed files."""
    models = {s.model_id for s in fit_corpus.seeds()}
    assert models == {LLAMA, GEMMA}
    root = Path(fit_corpus.__file__).parent
    for path in root.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for model in models:
            assert model not in text, (path, model)
            assert model.split("/")[1] not in text, (path, model)


# --- the corpus' sensitivity (miWorkbench refuses a manifest that states none) -------------------


def _source(
    data_dir: Path, rows: list[dict], gated: str | None, session_data: bool = False
) -> list[dict[str, Any]]:
    sid = make_source(data_dir, {"train": rows}, gated=gated, session_data=session_data)
    return [{"kind": "source", "source_id": sid}]


@pytest.mark.parametrize(
    ("gated", "session_data", "value", "why"),
    [
        ("false", False, "not_sensitive", "public_hub_source"),
        (None, False, "sensitive", "gating_unrecorded"),
        ("auto", False, "sensitive", "gated"),
        ("false", True, "sensitive", "session_data"),
    ],
)
async def test_plan_derives_sensitivity_from_the_inputs(
    client: httpx.AsyncClient,
    operator_name: str,
    data_dir: Path,
    standalone: None,
    gated: str | None,
    session_data: bool,
    value: str,
    why: str,
) -> None:
    source = _source(data_dir, wikitext(130), gated, session_data)
    r = await client.post(
        f"{J}/fit-corpus/plan", json={"model_id": LLAMA, "inputs": source, "n": 110}
    )
    assert r.status_code == 200, r.text
    got = r.json()["sensitivity"]
    assert got["value"] == value
    assert got["inputs"] == [
        {
            "source_id": source[0]["source_id"],
            "version_id": None,
            "public": value == "not_sensitive",
            "why": why,
        }
    ]


async def test_build_of_a_public_corpus_states_not_sensitive_in_its_manifest(
    client: httpx.AsyncClient,
    operator_name: str,
    data_dir: Path,
    real_driver: RealDriver,
    standalone: None,
) -> None:
    """The built version's manifest STATES its sensitivity (miWorkbench reads absent as
    sensitive, ``jlens_sensitive_fit_corpus``): not_sensitive for a public Hub source,
    sensitive for one whose gating was never recorded."""
    ds = await dataset(client)
    public = _source(data_dir, wikitext(130), "false")
    r = await client.post(
        f"{J}/fit-corpus", json={"model_id": LLAMA, "inputs": public, "n": 110, "dataset_id": ds}
    )
    assert r.status_code == 202, r.text
    assert r.json()["sensitivity"]["value"] == "not_sensitive"
    assert real_driver.run(r.json()["job_id"]) == "completed"
    with sync_session_factory()() as db:
        from src.models import Job

        job = db.get(Job, r.json()["job_id"])
        assert job is not None
        version_id = (job.result or {})["version_id"]
    manifest = await client.get(f"/api/v1/versions/{version_id}")
    assert manifest.status_code == 200, manifest.text
    assert manifest.json()["sensitivity"] == "not_sensitive"

    unknown = inputs(data_dir, wikitext(130, seed=11))
    r2 = await client.post(
        f"{J}/fit-corpus", json={"model_id": LLAMA, "inputs": unknown, "n": 110, "dataset_id": ds}
    )
    assert r2.status_code == 202, r2.text
    assert r2.json()["sensitivity"]["value"] == "sensitive"

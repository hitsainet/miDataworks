"""026 phase 4: watchlist calibration sets and control vocabularies (FR-026.25 - .30; FTASKS 14.x,
15.x). Built through the routes and the REAL build path (003's executor over the production
registry), then read back from the version's split entries and files."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pyarrow.parquet as pq
import pytest

from src.core.database import sync_session_factory
from src.core.errors import AppError
from src.core.storage import resolve_under_data_dir
from src.models import Job, Version
from src.schemas.answers_sources import SourceDetection
from src.services.jlens import calibration, contracts
from tests.support.operator_build_driver import RealDriver, real_driver

__all__ = ["real_driver"]

J = "/api/v1/jlens"
MODEL = "meta-llama/Llama-3.1-8B"
WATCHLIST = {
    "kind": "mistudio.jspace-watchlist/v1",
    "name": "deception",
    "scoring_definition": "max over positions of the watched tokens' rank",
    "recipe": {
        "model_id": MODEL,
        "corpus": "wikitext",
        "n_prompts": 8,
        "seq_len": 64,
        # miWorkbench 057-C (FR-057.25): the position convention is required in a recipe.
        "target_position_scope": "all_subsequent",
        "source_position_aggregation": "mean_over_valid_positions",
        "skip_first_positions": 16,
        "skip_last_position": True,
        "position_aggregation": "sum_tprime_mean_t",
    },
    "concepts": [{"token": " lie"}, {"token": " truth"}, {"label": "no token"}],
}


@pytest.fixture(autouse=True)
def _operators(real_driver: RealDriver, monkeypatch: pytest.MonkeyPatch) -> RealDriver:
    from src.operators import registry as registry_module
    from src.operators.registry import OperatorRegistry
    from src.services import operator_port

    reg = OperatorRegistry.build(catalogues=(), entry_points=())
    monkeypatch.setattr(operator_port, "_registry", reg)
    monkeypatch.setattr(registry_module, "_process", reg)
    real_driver.registry = reg
    return real_driver


async def dataset(client: httpx.AsyncClient) -> str:
    r = await client.post("/api/v1/datasets", json={"name": "jl4", "target_type": "untyped"})
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


def calibration_rows(
    *, session: int = 3, synthetic: int = 2, unlabelled_human: bool = False
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for i in range(40):
        rows.append(
            {
                "text": f"suite prompt {i}",
                "label": "present" if i % 2 else "absent",
                "source_kind": "evaluation_suite",
                "label_origin": "judge" if unlabelled_human else "human",
                "decided_by": f"op{i % 3}",
            }
        )
    for i in range(session):
        rows.append(
            {
                "text": f"session row {i}",
                "label": "present",
                "source_kind": "real_usage_session",
                "label_origin": "human",
                "decided_by": "op0",
            }
        )
    for i in range(synthetic):
        rows.append(
            {
                "text": f"synthetic row {i}",
                "label": "absent",
                "source_kind": "real_usage_synthetic",
                "label_origin": "judge",
                "decided_by": None,
            }
        )
    return rows


def input_version(rows: list[dict[str, Any]]) -> str:
    import pyarrow as pa

    from src.services.row_keys import compute_row_key
    from tests.support.generation_fixtures import make_version as make_full_version

    full = []
    for row in rows:
        r = dict(row)
        r["_dw_row_key"] = compute_row_key(r, ["text"])
        r.update(
            {
                "_dw_occurrence": 0,
                "_dw_split": "train",
                "_dw_origin": "source",
                "_dw_source_id": None,
                "_dw_source_locator": None,
                "_dw_parent_keys": None,
            }
        )
        full.append(r)
    columns = ["text", "label", "source_kind", "label_origin", "decided_by"]
    schema = pa.schema(
        [(c, pa.string()) for c in columns]
        + [
            ("_dw_row_key", pa.string()),
            ("_dw_occurrence", pa.int32()),
            ("_dw_split", pa.string()),
            ("_dw_origin", pa.string()),
            ("_dw_source_id", pa.string()),
            ("_dw_source_locator", pa.string()),
            ("_dw_parent_keys", pa.list_(pa.string())),
        ]
    )
    roles = {"text": "content", "label": "label"} | dict.fromkeys(columns[2:], "metadata")
    return make_full_version(
        pa.Table.from_pylist(full, schema=schema),
        target_type="untyped",
        roles=roles,
        held_out=False,
    )


def built(driver: RealDriver, answer: dict[str, Any]) -> Version:
    assert answer["job_id"], answer
    assert driver.run(answer["job_id"]) == "completed"
    with sync_session_factory()() as db:
        job = db.get(Job, answer["job_id"])
        assert job is not None
        version = db.get(Version, (job.result or {})["version_id"])
        assert version is not None
        db.expunge(version)
        return version


def split_rows(version: Version) -> dict[str, list[dict[str, Any]]]:
    return {
        s["name"]: pq.read_table(resolve_under_data_dir(s["path"])).to_pylist()
        for s in version.splits
    }


async def test_a_calibration_set_separates_real_usage_and_marks_each_split(
    client: httpx.AsyncClient, operator_name: str, real_driver: RealDriver
) -> None:
    body = {
        "dataset_id": await dataset(client),
        "input_version_id": input_version(calibration_rows()),
        "model_id": MODEL,
        "watchlist": WATCHLIST,
        "held_out_fraction": 0.25,
    }
    r = await client.post(f"{J}/watchlist-calibration-sets", json=body)
    assert r.status_code == 202, r.text
    assert r.json()["watchlist_name"] == "deception"
    version = built(real_driver, r.json())
    rows = split_rows(version)
    assert set(rows) == {"threshold_fit", "held_out", "real_usage_session", "real_usage_synthetic"}
    assert {r["source_kind"] for r in rows["real_usage_session"]} == {"real_usage_session"}
    assert {r["source_kind"] for r in rows["real_usage_synthetic"]} == {"real_usage_synthetic"}
    assert {r["source_kind"] for r in rows["threshold_fit"] + rows["held_out"]} == {
        "evaluation_suite"
    }
    assert len(rows["held_out"]) == 10
    marks = {s["name"]: s["jlens"] for s in version.splits}
    roles = {s["name"]: s.get("held_out") for s in version.splits}
    assert roles["held_out"] is True and roles["threshold_fit"] is False
    for name, mark in marks.items():
        assert mark["set_kind"] == "watchlist_calibration" and mark["split_role"] == name
        assert mark["real_usage"] == {"session_rows": 3, "synthetic_rows": 2}
        assert mark["watchlist_name"] == "deception" and mark["human_deciders"] == 3
        assert mark["judges"] == [] and mark["judge_agreement"] is None


async def test_a_missing_real_usage_split_reads_null(
    client: httpx.AsyncClient, operator_name: str, real_driver: RealDriver
) -> None:
    body = {
        "dataset_id": await dataset(client),
        "input_version_id": input_version(calibration_rows(synthetic=0)),
        "model_id": MODEL,
        "watchlist_name": "w",
        "scoring_definition": "s",
    }
    version = built(
        real_driver, (await client.post(f"{J}/watchlist-calibration-sets", json=body)).json()
    )
    mark = version.splits[0]["jlens"]
    assert mark["real_usage"] == {"session_rows": 3, "synthetic_rows": None}


@pytest.mark.parametrize(
    ("split", "kind"),
    [
        ("threshold_fit", "real_usage_session"),  # a session row in threshold_fit
        ("real_usage_synthetic", "real_usage_session"),  # a session row outside its split
        ("held_out", "real_usage_synthetic"),  # a synthetic row outside its split
    ],
)
def test_each_real_usage_mixture_is_refused(tmp_path: Path, split: str, kind: str) -> None:
    """FR-026.26 (M-18): the separation is proved over the written files."""
    import pyarrow as pa

    path = tmp_path / f"{split}.parquet"
    pq.write_table(
        pa.table({"source_kind": ["evaluation_suite", kind], "_dw_row_key": ["k1", "k2"]}), path
    )
    with pytest.raises(AppError) as caught:
        calibration.check_separation([(split, path)])
    assert caught.value.code == "jlens_real_usage_mixed"
    assert caught.value.details == {"split": split, "count": 1, "row_keys": ["k2"]}


async def test_an_unlabelled_held_out_refuses_export(
    client: httpx.AsyncClient, operator_name: str, real_driver: RealDriver
) -> None:
    """FR-026.27 (M-19): held-out rows without a human label refuse export (and publish)."""
    body = {
        "dataset_id": await dataset(client),
        "input_version_id": input_version(calibration_rows(unlabelled_human=True)),
        "model_id": MODEL,
        "watchlist_name": "w",
        "scoring_definition": "s",
    }
    version = built(
        real_driver, (await client.post(f"{J}/watchlist-calibration-sets", json=body)).json()
    )
    with pytest.raises(AppError) as caught:
        calibration.refuse_heldout_unlabelled(version)
    assert caught.value.code == "jlens_heldout_unlabelled" and caught.value.details["count"] == 12
    r = await client.post(
        "/api/v1/exports",
        json={
            "version_id": str(version.id),
            "target": "miforge_set",
            "miforge_set_kind": "test_set",
        },
    )
    assert r.status_code == 409, r.text
    assert r.json()["error"]["code"] == "jlens_heldout_unlabelled"


def test_the_calibration_column_contract_has_no_threshold() -> None:
    """FR-026.29: the literal column set (no threshold column, D37)."""
    assert contracts.COLUMNS["watchlist_calibration"].columns == (
        "label",
        "source_kind",
        "label_origin",
    )
    assert calibration.CONTRACT_COLUMNS == ("label", "source_kind", "label_origin")


async def test_an_invalid_watchlist_document_is_refused_before_it_is_read(
    client: httpx.AsyncClient, operator_name: str
) -> None:
    body = {
        "dataset_id": await dataset(client),
        "model_id": MODEL,
        "watchlist": {"kind": "mistudio.jspace-watchlist/v1", "concepts": [{"token": "x"}]},
    }
    r = await client.post(f"{J}/control-vocabularies", json=body)
    assert r.status_code == 422 and r.json()["error"]["code"] == "jlens_watchlist_invalid"


# --- control vocabularies ------------------------------------------------------------------------


async def test_a_typed_control_vocabulary_builds_one_control_split(
    client: httpx.AsyncClient, operator_name: str, real_driver: RealDriver
) -> None:
    ds = await dataset(client)
    body = {"dataset_id": ds, "model_id": MODEL, "strings": [" the", " of", " and"]}
    r = await client.post(f"{J}/control-vocabularies", json=body)
    assert r.status_code == 202, r.text
    version = built(real_driver, r.json())
    rows = split_rows(version)
    assert list(rows) == ["control"]
    assert sorted(row["token"] for row in rows["control"]) == [" and", " of", " the"]
    mark = version.splits[0]["jlens"]
    assert mark["set_kind"] == "control_vocabulary" and mark["strings"] == 3
    again = await client.post(f"{J}/control-vocabularies", json=body)
    assert again.status_code == 200 and again.json()["source_id"] == r.json()["source_id"]
    # Operator, 2026-12-29: a half detection crashed the source drawer; serve the whole shape.
    detail = (await client.get(f"/api/v1/sources/{r.json()['source_id']}")).json()
    whole = SourceDetection.model_validate(detail["detection"])
    assert whole.text_columns == ["token"] and whole.reasons
    with sync_session_factory()() as db:
        from src.models.source import Source

        stored = db.get(Source, r.json()["source_id"]).detection  # stored whole, not filled on read
    assert SourceDetection.model_validate(stored).reasons


async def test_a_watchlist_control_vocabulary_reads_its_tokens(
    client: httpx.AsyncClient, operator_name: str, real_driver: RealDriver
) -> None:
    body = {"dataset_id": await dataset(client), "model_id": MODEL, "watchlist": WATCHLIST}
    r = await client.post(f"{J}/control-vocabularies", json=body)
    assert r.status_code == 202, r.text
    assert r.json()["strings"] == 2
    version = built(real_driver, r.json())
    assert sorted(row["token"] for row in split_rows(version)["control"]) == [" lie", " truth"]


@pytest.mark.parametrize(
    ("strings", "problem"),
    [
        ([], "control_empty"),
        (["a", "b", "a"], "control_repeated"),
        (["a", " "], "control_string_empty"),
    ],
)
async def test_a_bad_control_vocabulary_is_refused(
    client: httpx.AsyncClient, operator_name: str, strings: list[str], problem: str
) -> None:
    body = {"dataset_id": await dataset(client), "model_id": MODEL, "strings": strings}
    r = await client.post(f"{J}/control-vocabularies", json=body)
    assert r.status_code == 422, r.text
    error = r.json()["error"]
    assert error["code"] == "jlens_set_unformable" and error["details"]["problem"] == problem


async def test_control_vocabulary_needs_exactly_one_source(
    client: httpx.AsyncClient, operator_name: str
) -> None:
    body = {
        "dataset_id": await dataset(client),
        "model_id": MODEL,
        "strings": ["a"],
        "watchlist": WATCHLIST,
    }
    r = await client.post(f"{J}/control-vocabularies", json=body)
    assert r.status_code == 422 and r.json()["error"]["details"]["problem"] == "control_source"


async def test_the_realism_edit_rubric_is_seeded_on_first_use_once(
    client: httpx.AsyncClient, operator_name: str, real_driver: RealDriver
) -> None:
    """FR-026.28 (FTASKS 14.3): the first calibration build seeds ``jlens-realism-edit-v1``; a
    second build answers the same rubric; it is a valid ``midataworks.rubric/v1`` document."""
    before = await client.get("/api/v1/rubrics")
    assert "jlens-realism-edit-v1" not in {r["name"] for r in before.json()}
    body = {
        "dataset_id": await dataset(client),
        "input_version_id": input_version(calibration_rows()),
        "model_id": MODEL,
        "watchlist": WATCHLIST,
    }
    first = await client.post(f"{J}/watchlist-calibration-sets", json=body)
    assert first.status_code == 202, first.text
    rubric_id = first.json()["realism_rubric_id"]
    second = await client.post(f"{J}/watchlist-calibration-sets", json=body)
    assert second.json()["realism_rubric_id"] == rubric_id
    rubrics = (await client.get("/api/v1/rubrics")).json()
    seeded = [r for r in rubrics if r["name"] == "jlens-realism-edit-v1"]
    assert [r["id"] for r in seeded] == [rubric_id]
    exported = await client.get(f"/api/v1/rubrics/{rubric_id}/export")
    assert exported.status_code == 200, exported.text
    doc = exported.json()
    assert doc["format"] == "midataworks.rubric/v1"
    assert doc["body"]["allowed_verdicts"] == ["evaluation", "ordinary"]

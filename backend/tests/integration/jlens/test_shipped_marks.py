"""``marks.shipped_jlens`` at the two build sites and in the manifest (feature 026, FR-026.4,
FR-026.14; FTID I7; FTASKS 7.2).

Real builds, the publish worker's real task bodies against the fake Hub, and the real export. The
publish build's file entry and the export's manifest carry the FULL mark (the declared part plus
the measured parts); ``rows_content`` copies it; an unmarked version ships ``jlens: null``. While
``EMIT_JLENS`` is off (until 9.2) a fitting corpus's manifest cannot be written, so the manifest
tests turn it on. Controls: M-32 (the export call removed), M-32b (the publish-build call removed),
M-RC (``rows_content`` drops the key), M-SHORT (the shipped-row comparison deleted).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from src.core.database import sync_session_factory
from src.core.storage import export_dir
from src.models import Version
from src.services.publishing import feature_seams
from src.services.publishing import manifest_builder as mb
from tests.integration.jlens.test_finalize_fit_corpus import decl, rows, run
from tests.integration.publishing.test_generated_held_out_caveat import publisher
from tests.support.publish_fixtures import PublishDriver, completed_build, store_token
from tests.support.version_fixtures import BuildDriver, driver

__all__ = ["driver", "publisher"]

EVAL = "01JEVALVERSION0000000000000"


def expected_mark(against: list[str]) -> dict[str, Any]:
    return {
        "set_kind": "fit_corpus",
        "model_id": "meta-llama/Llama-3.1-8B",
        "subject_model": None,
        "independence_warnings": [],
        "overlap": (
            # 027-P2 (FR-027.14, emission on): ``method`` is written, null when nothing was read
            {
                "state": "not_checked",
                "against": against,
                "report_ids": [],
                "counts": None,
                "method": None,
            }
            if against
            else None
        ),
        "token_check": None,
        "n": 100,
        "min_chars": 5,
        "max_chars": 60,
        "seed": 3,
        "unit": "characters",
        "origin_counts": {"baseline": 100, "concept": 0},
        "concept_share_cap": 0.1,
        "reference": True,
        "band_basis": {
            "source": "operator_entered",
            "reason": "measured",
            "reference": "note",
            "tokenizer_revision": None,
            "upstream_max_chars": None,
        },
    }


async def fit_version(
    client: httpx.AsyncClient, driver: BuildDriver, data_dir: Path, **declared: Any
) -> str:
    declaration = {**decl(), **declared}
    status, result = await run(client, driver, data_dir, {"fit": rows(100)}, declaration)
    assert status == "completed", result
    return str(result["version_id"])


async def export_corpus(
    client: httpx.AsyncClient, publisher: PublishDriver, version_id: str
) -> dict[str, Any]:
    response = await client.post(
        "/api/v1/exports",
        json={"target": "miforge_set", "miforge_set_kind": "corpus", "version_id": version_id},
    )
    assert response.status_code == 202, response.text
    publisher.run_publish_tasks()
    row: dict[str, Any] = (
        await client.get(f"/api/v1/exports/{response.json()['export_id']}")
    ).json()
    return row


async def test_the_publish_build_and_rows_content_carry_the_full_mark(
    client: httpx.AsyncClient,
    operator_name: str,
    driver: BuildDriver,
    publisher: PublishDriver,
    data_dir: Path,
) -> None:
    """M-32b, M-RC: the build file has the full mark; ``rows_content`` emits it unchanged, and the
    stored-only ``overlap_with`` never ships."""
    await store_token(client)
    version_id = await fit_version(client, driver, data_dir, overlap_with=[EVAL])
    build = await completed_build(client, publisher, version_id, label_column=None)
    (entry,) = build["files"]
    assert entry["jlens"] == expected_mark([EVAL])
    content = mb.rows_content(
        build_files=build["files"],
        columns=[],
        label_column=None,
        omitted=build["omitted"],
        labelers=[],
        calibration=[],
    )
    assert [s["jlens"] for s in content["splits"]] == [expected_mark([EVAL])]


async def test_the_export_manifest_carries_the_full_mark(
    client: httpx.AsyncClient,
    operator_name: str,
    driver: BuildDriver,
    publisher: PublishDriver,
    data_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """M-32: the export's manifest split carries the mark (EMIT_JLENS on, as from 9.2)."""
    monkeypatch.setattr(mb, "EMIT_JLENS", True)
    version_id = await fit_version(client, driver, data_dir)
    row = await export_corpus(client, publisher, version_id)
    assert row["status"] == "completed", row
    manifest = json.loads((export_dir(row["id"]) / mb.MANIFEST_FILE).read_bytes())
    assert [s["jlens"] for s in manifest["content"]["splits"]] == [expected_mark([])]
    # FTASKS 7.3: the export's manifest states the overlap was not checked (M-13x)
    codes = [
        (c["code"], c["detail"]) for c in manifest["caveats"] if c["code"].startswith("jlens_")
    ]
    assert codes == [("jlens_overlap_not_checked", {"against": []})]


async def test_a_fitting_corpus_export_ships_its_mark_by_default(
    client: httpx.AsyncClient,
    operator_name: str,
    driver: BuildDriver,
    publisher: PublishDriver,
    data_dir: Path,
) -> None:
    """FTASKS 9.2 (replaces push 1's "the export fails loudly"): with the shipped switch (no
    monkeypatch) the export completes and its manifest split carries the full mark."""
    assert mb.EMIT_JLENS is True
    version_id = await fit_version(client, driver, data_dir)
    row = await export_corpus(client, publisher, version_id)
    assert row["status"] == "completed", row
    manifest = json.loads((export_dir(row["id"]) / mb.MANIFEST_FILE).read_bytes())
    assert [s["jlens"] for s in manifest["content"]["splits"]] == [expected_mark([])]


async def test_a_projection_that_omits_a_row_is_never_shipped_short(
    client: httpx.AsyncClient,
    operator_name: str,
    driver: BuildDriver,
    publisher: PublishDriver,
    data_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """M-SHORT: the shipped file holds 99 of 100 declared rows: the build fails by its code."""
    import pyarrow.parquet as pq

    from src.core.storage import resolve_under_data_dir

    await store_token(client)
    version_id = await fit_version(client, driver, data_dir)
    with sync_session_factory()() as db:
        version = db.get(Version, version_id)
        assert version is not None
        path = resolve_under_data_dir(version.splits[0]["path"])
    first = pq.read_table(path, columns=["_dw_row_key"]).column(0).to_pylist()[0]
    monkeypatch.setattr(feature_seams, "effective_labels_available", lambda: True)
    monkeypatch.setattr(feature_seams, "decisions_reach_column", lambda version, column: True)
    monkeypatch.setattr(
        feature_seams,
        "resolve_effective_labels",
        lambda version, question, run, keys: {
            first: {"state": "flagged_unresolved", "label": None, "decision_id": "d1"}
        },
    )
    response = await client.post(
        f"/api/v1/versions/{version_id}/publish-builds", json={"label_column": "text"}
    )
    assert response.status_code in (200, 202), response.text
    publisher.run_publish_tasks()
    got = (await client.get(f"/api/v1/publish-builds/{response.json()['build_id']}")).json()
    assert got["status"] == "failed", got
    assert got["error"]["code"] == "jlens_set_unformable"
    assert "declares 100 rows and its shipped file holds 99" in got["error"]["message"]

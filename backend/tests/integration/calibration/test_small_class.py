"""027 FR-027.12 (F09) and FR-027.9 on a computed record: the small-class flag and the
calibration figures, through the real job body."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import pytest

from src.services.calibration.constants import MIN_PER_CLASS_ROWS
from src.services.labeling_rules import wilson_interval
from tests.integration.calibration.test_compute_job import make_set, start
from tests.support.calibration_fixtures import (
    MAPPING,
    Runner,
    humor_rows,
    humor_scores,
    make_run,
    make_version,
)


@pytest.fixture
def humor(data_dir: Path) -> tuple[str, list[dict[str, Any]]]:
    rows = humor_rows(240)
    return make_version(data_dir, rows), rows


async def compute(
    client: httpx.AsyncClient,
    runner: Runner,
    version: str,
    rows: Any,
    mapping: Any,
    signal: float = 0.25,
    thresholds: tuple[float, float] = (0.8, 0.2),
) -> dict[str, Any]:
    set_id = await make_set(client, version, mapping)
    run = make_run(version, humor_scores(rows, signal=signal), thresholds=thresholds)
    result = runner.run((await start(client, run.id, set_id)).json()["job_id"])
    assert result["status"] == "completed", result
    return (await client.get(f"/api/v1/calibration-records/{result['record_id']}")).json()


async def test_few_negatives_set_the_flag_and_keep_the_verdict(
    client: httpx.AsyncClient, operator_name: str, runner: Runner, humor: Any
) -> None:
    version, rows = humor
    record = await compute(client, runner, version, rows, MAPPING)
    auroc = record["metrics"]["auroc"]
    assert min(auroc["n_pos"], auroc["n_neg"]) < MIN_PER_CLASS_ROWS
    assert record["metrics"]["small_class"] is True
    warning = next(w for w in record["warnings"] if w["kind"] == "small_class")
    assert (warning["n_pos"], warning["n_neg"]) == (auroc["n_pos"], auroc["n_neg"])
    assert "may be too narrow (coverage measured 0.78–0.88 at 3–5 positives)" in warning["message"]
    assert record["verdict"]["verdict"] in ("passes", "fails")  # flagged, never invalidated (Q5)


async def test_five_of_one_class_set_the_flag(
    client: httpx.AsyncClient, operator_name: str, runner: Runner, humor: Any
) -> None:
    """FR-027.12's NC: a cut at 3 rows would miss this 5-negative set."""
    version, rows = humor
    mapping = copy.deepcopy(MAPPING)
    mapping["human_label"]["negative_at_or_below"] = 0.6
    record = await compute(client, runner, version, rows, mapping)
    assert record["metrics"]["auroc"]["n_neg"] == 5
    assert record["metrics"]["small_class"] is True


async def test_ten_of_each_class_is_not_small(
    client: httpx.AsyncClient, operator_name: str, runner: Runner, humor: Any
) -> None:
    version, rows = humor
    mapping = copy.deepcopy(MAPPING)
    mapping["human_label"]["negative_at_or_below"] = 1.0
    record = await compute(client, runner, version, rows, mapping)
    auroc = record["metrics"]["auroc"]
    assert min(auroc["n_pos"], auroc["n_neg"]) >= MIN_PER_CLASS_ROWS
    assert record["metrics"]["small_class"] is False
    assert not any(w["kind"] == "small_class" for w in record["warnings"])


async def test_kept_positive_precision_is_over_the_rows_the_labeler_kept(
    client: httpx.AsyncClient, operator_name: str, runner: Runner, humor: Any
) -> None:
    """The kept set is the run's band (score >= 0.45 here), not the human positives: precision over
    human positives would be 1.0 by construction."""
    version, rows = humor
    mapping = copy.deepcopy(MAPPING)
    mapping["human_label"]["negative_at_or_below"] = 1.0
    record = await compute(
        client, runner, version, rows, mapping, signal=0.5, thresholds=(0.45, 0.2)
    )
    scores = humor_scores(rows, signal=0.5)
    from tests.support.calibration_fixtures import row_key

    pos, neg = 1.6, 1.0
    kept_hits = kept = 0
    for r in rows:
        grade = r["meanGrade"]
        if grade is None or neg < grade < pos:
            continue
        if scores[row_key(str(r["text"]))] >= 0.45:
            kept += 1
            kept_hits += grade >= pos
    cal = record["metrics"]["calibration"]
    value, low, high = wilson_interval(kept_hits, kept)
    assert cal["kept_positive_precision"] == {
        "value": value,
        "ci_low": low,
        "ci_high": high,
        "n": kept,
    }
    assert 0 < value < 1
    assert record["verdict"]["numbers"]["calibration_gate"]["verdict"] in ("passes", "fails")
    assert np.isfinite(cal["ece"])

"""Curation goldens recorded before any 027 change (027 FTASKS 1.3; FTID IC-1).

027 adds ``leakage_check@1.1.0`` and ``dedup_minhash@1.1.0`` and a new API reading
(``every_crossing_pair_exact/v2``). The old readings must stay exactly as they were, because a
recipe pinned to 1.0.0 rebuilds to the same rows and stored reports keep their identity:

- ``leakage_check@1.0.0`` as a recipe step: its report, whole.
- ``check_table`` under the pre-027 API params (``near_pairs: every_crossing_pair/v1``): summary
  and every pair, whole.
- ``dedup_minhash@1.0.0``: its drop events (row, kept row, statistic) and the operator's manifest
  hash (the recipe identity).

Recapture (only before 027 code): ``MIDATAWORKS_CAPTURE_GOLDEN_027=1``.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from src.services.curation import leakage_service
from tests.fixtures.humor_pool import with_system_columns
from tests.support.curation_fixtures import registry, run_operator

GOLDEN = Path(__file__).resolve().parent / "fixtures" / "golden_pre027"
CAPTURE = os.environ.get("MIDATAWORKS_CAPTURE_GOLDEN_027") == "1"
SEED = 1714
ROLES = {"text": "content", "label": "metadata"}

LONG = (
    "the applicant wrote her number on the second page of the form and then signed it before "
    "the clerk stamped every sheet in the folder with the date of arrival"
)


def _edit(text: str, position: int, word: str) -> str:
    words = text.split()
    words[position] = word
    return " ".join(words)


#: near pairs at several distances, a chain of one-word edits, exact copies and unrelated rows
ROWS: list[tuple[str, str]] = [
    (LONG, "train"),
    (_edit(LONG, 0, "zz0"), "fresh"),
    (_edit(LONG, 1, "applicants"), "fresh"),
    (_edit(_edit(LONG, 1, "applicants"), 5, "his"), "train"),
    (_edit(_edit(_edit(LONG, 1, "applicants"), 5, "his"), 9, "third"), "fresh"),
    (LONG + " today", "train"),
    (LONG, "fresh"),
    ("the weather on the coast stayed calm for the whole of the long weekend", "fresh"),
    ("a recipe for bread that needs no kneading and one night in the fridge", "train"),
    ("a recipe for bread that needs no kneading and two nights in the fridge", "fresh"),
]


def _table() -> pa.Table:
    table = with_system_columns([{"text": t, "label": "a"} for t, _ in ROWS])
    return table.set_column(
        table.schema.get_field_index("_dw_split"), "_dw_split", pa.array([s for _, s in ROWS])
    )


def _sided() -> pa.Table:
    table = _table()
    return table.append_column(leakage_service.SIDE, table.column("_dw_split"))


def _check(name: str, value: Any) -> None:
    content = json.dumps(value, sort_keys=True, indent=1, default=str).encode() + b"\n"
    path = GOLDEN / f"{name}.json"
    if CAPTURE:
        GOLDEN.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        pytest.skip("captured; rerun without the capture switch")
    assert content == path.read_bytes(), name


def test_leakage_recipe_step_1_0_0(data_dir: Path) -> None:
    sink: list[dict[str, Any]] = []
    run_operator("leakage_check", {}, _table(), ROLES, report_sink=sink, version="1.0.0", seed=SEED)
    _check("leakage_check_1_0_0_report", sink)


def test_leakage_api_reading_v1() -> None:
    params = leakage_service.leakage_params(None, None)
    params["near_pairs"] = "every_crossing_pair/v1"
    params["permutations"] = 128
    summary, pairs = leakage_service.check_table(_sided(), ["text"], params, SEED)
    _check("leakage_api_v1", {"summary": summary, "pairs": pairs})


@pytest.mark.parametrize("threshold", [0.6, 0.8])
@pytest.mark.parametrize("split", [False, True])
def test_dedup_minhash_1_0_0(data_dir: Path, threshold: float, split: bool) -> None:
    """One split (rows dropped) and two splits (cross-split groups reported, nothing dropped)."""
    table = _table() if split else with_system_columns([{"text": t} for t, _ in ROWS])
    sink: list[dict[str, Any]] = []
    ran = run_operator(
        "dedup_minhash",
        {"threshold": threshold, "size": 3},
        table,
        {"text": "content"},
        version="1.0.0",
        seed=SEED,
        report_sink=sink,
    )
    events = [
        {
            k: e.get(k)
            for k in (
                "row_key",
                "related_row_key",
                "statistic_name",
                "statistic_value",
                "reason_code",
            )
        }
        for e in ran.events.to_pylist()
    ]
    manifest_hash = str(registry().entry("dedup_minhash", "1.0.0").manifest_hash)
    _check(
        f"dedup_minhash_1_0_0_t{threshold}_{'splits' if split else 'one'}",
        {
            "events": events,
            "kept": ran.output.column("_dw_row_key").to_pylist(),
            "report": sink,
            "manifest": manifest_hash,
        },
    )

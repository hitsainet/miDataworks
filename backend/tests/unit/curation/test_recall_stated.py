"""Recall at the threshold is stated (027 FR-027.16; finding N06).

``recall_at_threshold`` is the chance that a pair exactly AT the threshold becomes a candidate under
the recorded band layout; with exact confirmation it is also the chance the pair is reported. It is
computed from the layout, never copied from the design target ``NEAR_RECALL`` (0.9).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from src.services.curation import leakage_service as ls
from src.services.curation import minhash as m
from tests.fixtures.humor_pool import with_system_columns
from tests.support.curation_fixtures import run_operator


def test_recall_at_threshold_is_the_layout_s_curve_at_the_threshold() -> None:
    layout = m.recall_layout(128, 0.8, 0.9)
    assert m.recall_at_threshold(layout, 0.8) == pytest.approx(m.candidate_chance(layout, 0.8))
    assert round(m.recall_at_threshold(layout, 0.8), 3) == 0.947


def test_a_leakage_result_at_0_8_with_128_permutations_reports_0_947() -> None:
    """FR-027.16 AC. NC: report ``NEAR_RECALL`` (0.9) instead and this goes red."""
    params = ls.leakage_params(None, 0.8)
    assert params["permutations"] == 128
    table = pa.table({"text": ["a b c", "x y z"], "_dw_row_key": ["k0", "k1"], ls.SIDE: ["a", "b"]})
    summary, _ = ls.check_table(table, ["text"], params, 1)
    assert round(summary["recall_at_threshold"], 3) == 0.947
    assert summary["recall_at_threshold"] != ls.NEAR_RECALL
    assert "0.95" in summary["recall_note"] and "0.80" in summary["recall_note"]


def test_dedup_1_1_0_reports_its_own_recall(data_dir: Path) -> None:
    sink: list[dict[str, Any]] = []
    table = with_system_columns([{"text": "a b c"}, {"text": "x y z"}])
    run_operator(
        "dedup_minhash",
        {"threshold": 0.7},
        table,
        {"text": "content"},
        report_sink=sink,
        version="1.1.0",
    )
    layout = m.recall_layout(128, 0.7, 0.9)
    assert sink[0]["band_layout"] == {"bands": layout.bands, "rows": layout.rows}
    assert sink[0]["recall_at_threshold"] == pytest.approx(m.candidate_chance(layout, 0.7))
    assert sink[0]["confirmed"] == "exact_jaccard"
    assert "0.70" in sink[0]["recall_note"]

"""The re-run registry and the threshold register (027 FR-027.24, .25; FTASKS 9.x)."""

from __future__ import annotations

import importlib

import pytest

from src.core.config import get_settings
from src.services import math_fixes, threshold_register
from tests.unit.test_mcp_parity import registered_tools

#: Every artifact kind FTDD 027 section 6 names; a kind dropped from FIXES goes silently unlisted.
EXPECTED_KINDS = {
    "calibration_record",
    "manifest_calibration_entry",
    "aggregate_label_run",
    "jlens_annotation_labels",
    "same_family_judge_run",
    "leakage_report",
    "old_operator_version",
    "contamination_report",
    "jlens_overlap_report",
    "wording_figure",
    "detector_agreement_report",
}


def test_every_kind_is_registered_once() -> None:
    assert sorted(math_fixes.kinds()) == sorted(EXPECTED_KINDS)


def test_every_action_names_a_live_tool_and_a_fix() -> None:
    live = registered_tools()
    for fix in math_fixes.FIXES:
        assert fix.mcp_tool in live, fix.kind
        assert fix.fix_ids and fix.ui_path, fix.kind


def test_both_list_tools_are_registered() -> None:
    assert {"dataworks_list_math_fix_reruns", "dataworks_get_thresholds"} <= registered_tools()


def _live(entry: threshold_register.Threshold) -> object:
    if entry.attribute is None:
        return entry.literal
    if entry.module == "core.config":
        return getattr(get_settings(), entry.attribute)
    return getattr(importlib.import_module("src." + entry.module), entry.attribute)


def test_register_values_are_read_live() -> None:
    rows = {r["name"]: r for r in threshold_register.thresholds()}
    for entry in threshold_register.REGISTER:
        assert rows[entry.name]["value"] == _live(entry), entry.name


def test_every_entry_has_a_source_and_literals_a_location() -> None:
    for entry in threshold_register.REGISTER:
        assert entry.source.kind in {"paper", "operator", "derived", "to_be_measured"}
        if entry.source.kind == "to_be_measured":
            assert entry.source.experiment, entry.name
        if entry.attribute is None:
            assert entry.location and entry.literal is not None, entry.name


def test_every_finding_row_is_covered() -> None:
    covered = {r for e in threshold_register.REGISTER for r in e.finding_rows}
    assert covered >= set(range(1, 42))


#: FTASKS 9.2: the nine bars the operator approved as provisional (Q-OP-21, 2026-12-16)
NINE_BARS = {
    "ECE_MAX",
    "KEPT_PRECISION_MIN",
    "RATER_MARGIN",
    "MIN_PER_CLASS_ROWS",
    "DS_MIN_ROWS",
    "KAPPA_CLOSE",
    "KAPPA_PARTIAL",
    "WORDING_SEPARATES_AUROC",
    "RELIABILITY_BINS",
}


def test_provisional_bars_approved() -> None:
    rows = {r["name"]: r for r in threshold_register.thresholds()}
    by_attr = {r["attribute"]: r for r in rows.values() if r["attribute"]}
    for attr in NINE_BARS:
        source = by_attr[attr]["source"]
        assert source["kind"] == "to_be_measured", attr
        assert source["experiment"], attr
        assert source["ref"] == "Q-OP-21", attr
    for name in threshold_register.APPROVED_BARS:
        assert rows[name]["source"]["ref"] == "Q-OP-21", name


def test_calibration_bars_carry_their_values() -> None:
    from src.services.calibration import constants

    rows = {r["name"]: r for r in threshold_register.thresholds("services.calibration.constants")}
    by_attr = {r["attribute"]: r["value"] for r in rows.values()}
    assert by_attr["ECE_MAX"] == constants.ECE_MAX == 0.05
    assert by_attr["KEPT_PRECISION_MIN"] == constants.KEPT_PRECISION_MIN == 0.80
    assert by_attr["RATER_MARGIN"] == constants.RATER_MARGIN == 0.05


@pytest.mark.parametrize("module", ["services.calibration.constants", None])
def test_module_filter(module: str | None) -> None:
    rows = threshold_register.thresholds(module)
    assert rows and all(module is None or r["module"] == module for r in rows)

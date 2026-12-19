"""027 FR-027.10 and FR-027.12 in C-6: a failing calibration gate and a small class are notes.
Neither blocks a public push (Q3, Q5); C-6 itself stays green (M-3)."""

from __future__ import annotations

from typing import Any

from src.services.publishing.checks import CheckOutcome, Outcome, evaluate_checks, push_allowed
from src.services.publishing.feature_seams import CHECKED, CalibrationFinding
from tests.unit.publishing.test_checks import _labeler, green

GATE_FAILS = {
    "verdict": "fails",
    "reason": "ECE 0.184 is above 0.05",
    "ece": 0.184,
    "ece_bins": 10,
    "kept_positive_precision": {"value": 0.77, "ci_low": 0.74, "ci_high": 0.80, "n": 900},
    "band": {"threshold_positive": 0.8, "threshold_negative": 0.2},
    "bars": {"ece_max": 0.05, "kept_precision_min": 0.8},
}


def finding(**kw: Any) -> CalibrationFinding:
    base: dict[str, Any] = {
        "recorded": True,
        "record_id": "cal_9",
        "verdict": "passes",
        "rule": "paired_rater",
        "auroc": {"value": 0.9, "ci_low": 0.88, "ci_high": 0.92, "n": 2000},
        "method_version": "dw.calibration/v2",
        "calibration_gate": None,
        "small_class": False,
    }
    base.update(kw)
    return CalibrationFinding(CHECKED, **base)


def outcomes_for(cal: CalibrationFinding) -> list[CheckOutcome]:
    return evaluate_checks(green(labelers=[_labeler(calibration=cal)]))


def one(outcomes: list[CheckOutcome], check: str) -> CheckOutcome:
    found = [o for o in outcomes if o.check == check]
    assert len(found) == 1, [o.check for o in outcomes]
    return found[0]


def test_a_failing_calibration_gate_is_one_note_and_c6_stays_green() -> None:
    outcomes = outcomes_for(finding(calibration_gate=GATE_FAILS))
    assert one(outcomes, "C-6").outcome is Outcome.GREEN
    note = one(outcomes, "N-failing_calibration")
    assert note.outcome is Outcome.NOTE
    assert "ECE 0.184" in note.reason and note.evidence["record_id"] == "cal_9"
    assert push_allowed(outcomes, "public")[0]


def test_a_small_class_is_one_note_and_c6_stays_green() -> None:
    outcomes = outcomes_for(finding(small_class=True))
    assert one(outcomes, "C-6").outcome is Outcome.GREEN
    note = one(outcomes, "N-small_class")
    assert note.outcome is Outcome.NOTE and "may be too narrow" in note.reason
    assert push_allowed(outcomes, "public")[0]


def test_a_passing_gate_and_enough_rows_add_no_note() -> None:
    passing = {**GATE_FAILS, "verdict": "passes", "reason": None, "ece": 0.02}
    checks = {o.check for o in outcomes_for(finding(calibration_gate=passing))}
    assert not checks & {"N-failing_calibration", "N-small_class"}


def test_a_record_from_before_enh018_adds_no_note() -> None:
    old = finding(method_version=None, calibration_gate=None, small_class=None)
    checks = {o.check for o in outcomes_for(old)}
    assert "C-6" in checks and not checks & {"N-failing_calibration", "N-small_class"}


def test_too_few_rows_blocks_and_says_why() -> None:
    """027 FR-027.11 amendment (operator, 2026-12-18; 027-P2 review F2): a paired rater verdict
    refused below 30 rows blocks a public push, and C-6 names the cause and both ways out."""
    outcomes = outcomes_for(finding(verdict="insufficient", rule="paired_rater", auroc=None))
    c6 = one(outcomes, "C-6")
    assert c6.outcome is Outcome.AMBER
    assert (
        "too few rows for the paired rater rule (n < 30): add rows or set an operator target"
        in c6.reason
    )
    assert "lacks a valid calibration record" not in c6.reason
    assert "lack a valid calibration record" not in c6.reason
    assert c6.evidence["cause"] == "too_few_rows"
    assert c6.evidence["too_few_rows"] == ["autotrust/JEV-9B"]
    assert not push_allowed(outcomes, "public")[0]


def test_another_insufficient_verdict_keeps_the_record_wording() -> None:
    outcomes = outcomes_for(finding(verdict="insufficient", rule=None, auroc=None))
    c6 = one(outcomes, "C-6")
    assert c6.outcome is Outcome.AMBER and "lack a valid calibration record" in c6.reason
    assert "cause" not in c6.evidence and "too_few_rows" not in c6.evidence


def test_the_wording_floor_is_the_calibration_floor() -> None:
    from src.services.calibration.constants import PAIRED_MIN_ROWS
    from src.services.publishing.checks import TOO_FEW_ROWS_TEXT

    assert f"(n < {PAIRED_MIN_ROWS})" in TOO_FEW_ROWS_TEXT

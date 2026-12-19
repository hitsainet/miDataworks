"""027 FR-027.10: the calibration gate. Both bars are inclusive (X-03), and it is a note only."""

from __future__ import annotations

import numpy as np

from src.services.calibration.constants import ECE_MAX, KEPT_PRECISION_MIN
from src.services.calibration.metrics import CalibrationFigures, calibration_figures
from src.services.calibration.verdict import decide_calibration
from src.services.labeling_rules import wilson_interval


def figs(ece: float, ci_low: float | None) -> CalibrationFigures:
    precision = (
        None if ci_low is None else {"value": 0.9, "ci_low": ci_low, "ci_high": 0.95, "n": 200}
    )
    return CalibrationFigures(
        ece, 10, precision, 400, None if precision else "the band keeps no row as positive"
    )


def test_both_bars_met_exactly_passes() -> None:
    out = decide_calibration(figs(ECE_MAX, KEPT_PRECISION_MIN))
    assert out["verdict"] == "passes" and out["reason"] is None
    assert out["bars"] == {"ece_max": 0.05, "kept_precision_min": 0.80}


def test_ece_just_above_the_bar_fails_and_says_why() -> None:
    out = decide_calibration(figs(0.0501, 0.9))
    assert out["verdict"] == "fails" and out["reason"] == "ECE 0.050 is above 0.05"


def test_precision_lower_bound_just_below_fails() -> None:
    out = decide_calibration(figs(0.01, 0.7999))
    assert out["verdict"] == "fails" and "below 0.80" in out["reason"]


def test_no_kept_positive_fails_with_the_figures_reason() -> None:
    out = decide_calibration(figs(0.01, None))
    assert out["verdict"] == "fails" and out["reason"] == "the band keeps no row as positive"


def test_without_figures_it_is_not_computed() -> None:
    out = decide_calibration(None, reason="score is discrete")
    assert out["verdict"] == "not_computed" and out["reason"] == "score is discrete"
    assert out["ece"] is None and out["kept_positive_precision"] is None


def test_a_calibrated_score_passes_and_a_shifted_one_fails() -> None:
    """F01's point: the same ranking (identical AUROC), different calibration."""
    rng = np.random.default_rng(7)
    p = rng.uniform(0, 1, 4000)
    y = (rng.uniform(0, 1, 4000) < p).astype(int)  # calibrated by construction
    shifted = np.clip(p + 0.25, 0, 1)  # same order, overconfident
    good = decide_calibration(calibration_figures(y, p, p >= 0.9, interval=wilson_interval))
    bad = decide_calibration(
        calibration_figures(y, shifted, shifted >= 0.9, interval=wilson_interval)
    )
    assert good["verdict"] == "passes", good
    assert bad["verdict"] == "fails" and bad["ece"] > 0.15, bad

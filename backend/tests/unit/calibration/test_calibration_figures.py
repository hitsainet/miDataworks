"""027 FR-027.9: ECE and kept-positive precision, checked against figures worked by hand.

The ten rows put two rows in four of the bins, so ECE's per-bin weight ``|B_m| / n`` differs from
``1 / M`` (a mutation to the unweighted mean gives 0.165, not 0.25).
"""

from __future__ import annotations

import numpy as np
import pytest

from src.services.calibration.metrics import (
    ECE_FORM,
    calibration_figures,
    expected_calibration_error,
    kept_positive_precision,
    reliability_bins,
)
from src.services.labeling_rules import wilson_interval

#: right-closed bins of width 0.1; no value sits on an edge
P = np.array([0.05, 0.15, 0.15, 0.35, 0.55, 0.55, 0.75, 0.85, 0.95, 0.95])
Y = np.array([0, 0, 1, 0, 1, 0, 1, 1, 1, 0])

# By hand, (|B_m| / n) * |mean y - mean p| per occupied bin:
#   (0.0,0.1]  1 row  |0   - 0.05| = 0.05 -> 0.1 * 0.05 = 0.005
#   (0.1,0.2]  2 rows |0.5 - 0.15| = 0.35 -> 0.2 * 0.35 = 0.070
#   (0.3,0.4]  1 row  |0   - 0.35| = 0.35 -> 0.1 * 0.35 = 0.035
#   (0.5,0.6]  2 rows |0.5 - 0.55| = 0.05 -> 0.2 * 0.05 = 0.010
#   (0.7,0.8]  1 row  |1   - 0.75| = 0.25 -> 0.1 * 0.25 = 0.025
#   (0.8,0.9]  1 row  |1   - 0.85| = 0.15 -> 0.1 * 0.15 = 0.015
#   (0.9,1.0]  2 rows |0.5 - 0.95| = 0.45 -> 0.2 * 0.45 = 0.090
ECE_BY_HAND = 0.25


def test_ece_by_hand_on_ten_rows() -> None:
    assert expected_calibration_error(Y, P, bins=10) == pytest.approx(ECE_BY_HAND, abs=1e-12)


def test_a_perfectly_calibrated_bin_adds_nothing() -> None:
    # every bin's share of positives equals its mean score
    p = np.array([0.25, 0.25, 0.25, 0.25, 0.75, 0.75, 0.75, 0.75])
    y = np.array([1, 0, 0, 0, 1, 1, 1, 0])
    assert expected_calibration_error(y, p, bins=10) == pytest.approx(0.0, abs=1e-12)


def test_reliability_bins_carry_the_mean_score() -> None:
    bins = reliability_bins(Y, P, bins=10)
    assert bins[1]["n"] == 2 and bins[1]["mean_score"] == pytest.approx(0.15)
    assert bins[1]["positive_fraction"] == pytest.approx(0.5)
    assert bins[2]["n"] == 0 and bins[2]["mean_score"] is None


def test_kept_positive_precision_uses_the_wilson_interval() -> None:
    kept = P >= 0.8  # rows 7, 8, 9: humans said 1, 1, 0
    out = kept_positive_precision(Y, kept, wilson_interval)
    value, low, high = wilson_interval(2, 3)
    assert out == {"value": value, "ci_low": low, "ci_high": high, "n": 3}
    assert value == pytest.approx(2 / 3)


def test_no_kept_positive_gives_none_with_a_reason() -> None:
    figs = calibration_figures(Y, P, np.zeros(10, dtype=bool), interval=wilson_interval)
    assert figs.kept_positive_precision is None
    assert figs.precision_reason == "the band keeps no row as positive"
    assert figs.as_dict()["ece"] == pytest.approx(ECE_BY_HAND)
    assert figs.as_dict()["ece_form"] == ECE_FORM and figs.as_dict()["ece_bins"] == 10

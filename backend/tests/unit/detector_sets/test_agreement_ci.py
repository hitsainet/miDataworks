"""027 FR-027.13 (BR-402; finding N05, trap T14): the detector-set agreement interval.

``_auroc_ci`` draws row bootstrap resamples and skips a resample holding one class only. Before 027
it neither counted the skipped resamples nor survived skipping all of them (``np.quantile([])``
raises). Now it states ``dropped`` (and ``resamples``), answers ``None`` with a reason when none is
kept, flags ``small_class`` under ``MIN_PER_CLASS_ROWS`` rows of a class, and the report's figures
carry ``method_version``.
"""

from __future__ import annotations

import numpy as np
import pytest

from src.services.calibration.constants import MIN_PER_CLASS_ROWS
from src.services.detector_sets import agreement


def test_a_one_positive_set_counts_its_dropped_resamples() -> None:
    """FR-027.13 AC: 1 positive in 10 rows: about 0.9^10 = 35% of resamples hold no positive."""
    y = np.array([1] + [0] * 9)
    s = np.linspace(1.0, 0.0, 10)
    out, reason = agreement._auroc_ci(y, s)
    assert reason is None and out is not None
    assert out["resamples"] == agreement.BOOTSTRAP
    assert 0.25 * agreement.BOOTSTRAP < out["dropped"] < 0.45 * agreement.BOOTSTRAP
    assert out["small_class"] is True


def test_a_balanced_large_set_drops_nothing_and_is_not_small() -> None:
    rng = np.random.default_rng(0)
    y = np.array([0, 1] * 30)
    s = y + rng.normal(0, 1, y.size)
    out, reason = agreement._auroc_ci(y, s)
    assert reason is None and out is not None
    assert out["dropped"] == 0 and out["small_class"] is False
    assert out["ci_low"] <= out["value"] <= out["ci_high"]


def test_small_class_is_strictly_under_the_floor() -> None:
    n = MIN_PER_CLASS_ROWS
    y = np.array([1] * n + [0] * 40)
    out, _ = agreement._auroc_ci(y, np.arange(y.size, dtype=float))
    assert out is not None and out["small_class"] is False
    y = np.array([1] * (n - 1) + [0] * 40)
    out, _ = agreement._auroc_ci(y, np.arange(y.size, dtype=float))
    assert out is not None and out["small_class"] is True


def test_all_resamples_dropped_answers_none_with_a_reason(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """FR-027.13 AC (T14): when no resample is kept the interval is ``None`` with a reason; it
    does not raise. Forced here with no resample at all (``BOOTSTRAP = 0``)."""
    monkeypatch.setattr(agreement, "BOOTSTRAP", 0)
    out, reason = agreement._auroc_ci(np.array([0, 1]), np.array([0.2, 0.8]))
    assert out is None
    assert reason is not None and "resample" in reason


def test_one_class_answers_none_with_a_reason() -> None:
    out, reason = agreement._auroc_ci(np.array([1, 1, 1]), np.array([0.1, 0.2, 0.3]))
    assert out is None and reason is not None and "one class" in reason


def test_the_method_version() -> None:
    assert agreement.METHOD_VERSION == "dw.detector-agreement/v2"
    assert MIN_PER_CLASS_ROWS == 10

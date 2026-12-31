"""Krippendorff's alpha, the one function every agreement path calls (027 FR-027.4; FTID 027 section 5).

The general computational form of Krippendorff (2011), "Computing Krippendorff's Alpha-Reliability"
(``krippendorff2011_alpha``, p.10): pairable values only, every unit's coincidences weighted by
``1 / (n_u - 1)``, and the expected disagreement taken from the POOLED value counts of all coders
(not each coder's own marginals, which is the kappa chance term).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Hashable, Sequence
from dataclasses import dataclass
from typing import Any, Literal

Metric = Literal["nominal", "interval"]


@dataclass(frozen=True)
class AlphaResult:
    value: float | None
    metric: Metric
    #: Units with at least two values (the pairable units).
    n_units: int
    #: Values in those units (``n..`` of the paper).
    n_pairable: int
    reason: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "value": self.value,
            "metric": self.metric,
            "n_units": self.n_units,
            "n_pairable": self.n_pairable,
            "reason": self.reason,
        }


def _delta2(c: Hashable, k: Hashable, metric: Metric) -> float:
    if metric == "nominal":
        return 0.0 if c == k else 1.0
    return (float(c) - float(k)) ** 2  # type: ignore[arg-type]


def krippendorff_alpha(
    units: Sequence[Sequence[Hashable | None]], *, metric: Metric = "nominal"
) -> AlphaResult:
    """Alpha over ``units`` (each a sequence of the coders' values, ``None`` = missing)."""
    if metric not in ("nominal", "interval"):
        raise ValueError(f"metric must be nominal or interval, not {metric!r}")
    counted = [Counter(v for v in unit if v is not None) for unit in units]
    counted = [c for c in counted if sum(c.values()) >= 2]
    pooled: Counter[Hashable] = Counter()
    for c in counted:
        pooled.update(c)
    n = sum(pooled.values())
    observed = 0.0
    for c in counted:
        values = list(c)
        within = sum(
            c[a] * c[b] * _delta2(a, b, metric)
            for i, a in enumerate(values)
            for b in values[i + 1 :]
        )
        observed += within / (sum(c.values()) - 1)
    pooled_values = list(pooled)
    expected = sum(
        pooled[a] * pooled[b] * _delta2(a, b, metric)
        for i, a in enumerate(pooled_values)
        for b in pooled_values[i + 1 :]
    )
    if expected == 0:
        return AlphaResult(None, metric, len(counted), n, "one value only")
    return AlphaResult(1.0 - (n - 1) * observed / expected, metric, len(counted), n)

"""The gate-2 verdict for one calibration record (FR-006.18; P-16, C3, P-02; FTID 006 §7.7).

Rule, in order:
1. a failed check on a computed gate metric that invalidates the verdict -> ``invalid``;
2. no AUROC (one human class) -> ``insufficient``;
3. ``passes`` when (a) an operator target is set and the AUROC interval's LOWER bound reaches it,
   or (b) a valid ceiling exists and the LOWER bound of the paired difference (comparison minus
   ceiling, from the shared bootstrap) reaches ``-RATER_MARGIN`` (``paired_rater``, 027
   FR-027.11), given at least ``PAIRED_MIN_ROWS`` rows: fewer answers ``insufficient`` with
   ``numbers.too_few_rows`` (FR-027.11 amendment, operator 2026-12-18); with no target and no valid ceiling, (a) uses C3's default 0.70 on the lower bound;
4. otherwise ``fails``, naming the rule tried.

This is the RANKING gate (AUROC; 027 FR-027.8). :func:`decide_calibration` is the separate
calibration gate (ECE and kept-positive precision, FR-027.10), stored beside it and never a block.
``held_out_rater`` (the comparison's point value against the ceiling's lower bound) stays in the
rule names so stored verdicts read; new records never write it.

Every comparison is ``>=`` (X-03: a value exactly on the bar passes). The verdict's enums are
exactly 008's ``CalibrationRef`` values. No input/output.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from .checks import CheckResult
from .constants import (
    C3_DEFAULT_LOWER_BOUND,
    ECE_MAX,
    KEPT_PRECISION_MIN,
    PAIRED_MIN_ROWS,
    RATER_MARGIN,
)
from .constants import RELIABILITY_BINS as RELIABILITY_BINS_DEFAULT
from .metrics import CalibrationFigures, Interval
from .registry import invalidating_metric_ids

VerdictName = Literal["passes", "fails", "invalid", "insufficient"]
#: 027 FR-027.10: the calibration gate's verdicts (the manifest's ``CalibrationGate.verdict``)
CalibrationGateVerdict = Literal["passes", "fails", "not_computed"]
RuleName = Literal["operator_target", "held_out_rater", "paired_rater", "default_c3"]
VERDICTS: tuple[str, ...] = ("passes", "fails", "invalid", "insufficient")
RULES: tuple[str, ...] = ("operator_target", "held_out_rater", "paired_rater", "default_c3")
CEILING_METRICS: frozenset[str] = frozenset({"ceiling", "comparison_auroc"})


@dataclass(frozen=True)
class Figures:
    auroc: Interval | None
    ceiling: Interval | None = None
    comparison: Interval | None = None
    #: 027: comparison minus ceiling from the shared bootstrap. None on a record computed before
    #: 027 (``figures_of`` then keeps the stored rule, FTID T10)
    difference: Interval | None = None


@dataclass(frozen=True)
class Verdict:
    verdict: VerdictName
    rule: RuleName | None
    numbers: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {"verdict": self.verdict, "rule": self.rule, "numbers": self.numbers}


def _interval(i: Interval | None) -> dict[str, float] | None:
    return None if i is None else {"value": i.value, "ci_low": i.ci_low, "ci_high": i.ci_high}


def ceiling_valid(figs: Figures, checks: Sequence[CheckResult]) -> bool:
    if figs.ceiling is None or figs.comparison is None:
        return False
    return not any(c.result == "fail" and c.metric_id in CEILING_METRICS for c in checks)


def _rater_rule(figs: Figures) -> tuple[RuleName, float, float]:
    """The rater rule and its two numbers: ``paired_rater`` (027) when the paired difference
    exists; ``held_out_rater`` only for figures rebuilt from a record computed before 027, which
    has no difference (the target-change preview keeps that record's rule, FTID T10)."""
    assert figs.ceiling is not None and figs.comparison is not None
    if figs.difference is not None:
        return "paired_rater", figs.difference.ci_low, -RATER_MARGIN
    return "held_out_rater", figs.comparison.value, figs.ceiling.ci_low


def decide(figs: Figures, checks: Sequence[CheckResult], target: float | None) -> Verdict:
    computed = {"auroc"} if figs.auroc is not None else set()
    if figs.ceiling is not None:
        computed.add("ceiling")
    if figs.comparison is not None:
        computed.add("comparison_auroc")
    failed = [
        c.check_id
        for c in checks
        if c.result == "fail"
        and c.metric_id in invalidating_metric_ids()
        and c.metric_id in computed
    ]
    valid_ceiling = ceiling_valid(figs, checks)
    numbers: dict[str, Any] = {
        "auroc": _interval(figs.auroc),
        "target": target,
        "c3_default_lower_bound": C3_DEFAULT_LOWER_BOUND,
        "ceiling": _interval(figs.ceiling),
        "comparison_auroc": _interval(figs.comparison),
        "ceiling_valid": valid_ceiling,
        "difference": _interval(figs.difference),
        "rater_margin": RATER_MARGIN,
    }
    if failed:
        return Verdict("invalid", None, {**numbers, "failed_checks": failed})
    if figs.auroc is None:
        return Verdict("insufficient", None, numbers)
    if target is not None and figs.auroc.ci_low >= target:
        return Verdict(
            "passes",
            "operator_target",
            {**numbers, "compared": figs.auroc.ci_low, "threshold": target},
        )
    # FR-027.11 amendment (operator, 2026-12-18): too few rows for the paired rule to decide. With
    # an operator target the target rule decides alone; without one the answer is insufficient.
    too_few = figs.difference is not None and figs.auroc.n < PAIRED_MIN_ROWS
    if valid_ceiling and too_few and target is None:
        return Verdict(
            "insufficient",
            "paired_rater",
            {
                **numbers,
                "too_few_rows": True,
                "n": figs.auroc.n,
                "min_rows": PAIRED_MIN_ROWS,
            },
        )
    if valid_ceiling and not too_few:
        rule, compared, threshold = _rater_rule(figs)
        if compared >= threshold:
            return Verdict(
                "passes", rule, {**numbers, "compared": compared, "threshold": threshold}
            )
    if target is None and not valid_ceiling and figs.auroc.ci_low >= C3_DEFAULT_LOWER_BOUND:
        return Verdict(
            "passes",
            "default_c3",
            {**numbers, "compared": figs.auroc.ci_low, "threshold": C3_DEFAULT_LOWER_BOUND},
        )
    if target is not None:
        tried: RuleName = "operator_target"
        compared, threshold = figs.auroc.ci_low, target
    elif valid_ceiling and not too_few:
        tried, compared, threshold = _rater_rule(figs)
    else:
        tried = "default_c3"
        compared, threshold = figs.auroc.ci_low, C3_DEFAULT_LOWER_BOUND
    return Verdict("fails", tried, {**numbers, "compared": compared, "threshold": threshold})


def decide_calibration(
    f: CalibrationFigures | None,
    *,
    ece_max: float = ECE_MAX,
    precision_min: float = KEPT_PRECISION_MIN,
    reason: str | None = None,
    band: dict[str, float | None] | None = None,
) -> dict[str, Any]:
    """The calibration gate (027 FR-027.10, E13): ``passes`` iff ECE <= ``ece_max`` and the
    kept-positive precision interval's lower bound >= ``precision_min`` (both inclusive, X-03);
    ``fails`` otherwise; ``not_computed`` without figures. The shape is the manifest's
    ``CalibrationGate``. A note, never a block (Q3)."""
    bars = {"ece_max": ece_max, "kept_precision_min": precision_min}
    if f is None:
        return {
            "verdict": "not_computed",
            "reason": reason or "no calibration figures",
            "ece": None,
            "ece_bins": RELIABILITY_BINS_DEFAULT,
            "kept_positive_precision": None,
            "band": band,
            "bars": bars,
        }
    precision = f.kept_positive_precision
    ece_ok = f.ece <= ece_max
    precision_ok = precision is not None and precision["ci_low"] >= precision_min
    if ece_ok and precision_ok:
        verdict, why = "passes", None
    else:
        parts = []
        if not ece_ok:
            parts.append(f"ECE {f.ece:.3f} is above {ece_max:.2f}")
        if precision is None:
            parts.append(f.precision_reason or "no kept-positive precision")
        elif not precision_ok:
            parts.append(
                f"kept-positive precision's lower bound {precision['ci_low']:.3f} is below "
                f"{precision_min:.2f}"
            )
        verdict, why = "fails", "; ".join(parts)
    return {
        "verdict": verdict,
        "reason": why,
        "ece": f.ece,
        "ece_bins": f.ece_bins,
        "kept_positive_precision": precision,
        "band": band,
        "bars": bars,
    }

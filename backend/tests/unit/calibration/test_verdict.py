"""Every branch of the gate-2 verdict (006 FTASKS 5.1 – 5.3; FTDD 006 section 10.2).

Fixtures are chosen so that the mutations in FTDD 006 section 10.3 change the answer: values sit
EXACTLY on each bar (X-03 ``>=``), the point estimate and the lower bound fall on opposite sides of
C3, and the rater's point and lower bound fall on opposite sides of the comparison.
"""

from __future__ import annotations

from src.services.calibration.checks import CheckResult
from src.services.calibration.metrics import Interval
from src.services.calibration.verdict import Figures, decide


def iv(value: float, lo: float, hi: float) -> Interval:
    return Interval(value, lo, hi, 1000, 2000, 0)


def check(metric: str, result: str = "pass", check_id: str = "row_alignment") -> CheckResult:
    return CheckResult(check_id, 1, metric, result, {}, "rule", None if result != "fail" else "x")  # type: ignore[arg-type]


PASSING = [check("auroc"), check("ceiling", check_id="ceiling_circularity")]


def test_invalid_beats_a_passing_auroc() -> None:
    v = decide(Figures(iv(0.95, 0.94, 0.96)), [check("auroc", "fail")], None)
    assert v.verdict == "invalid" and v.rule is None
    assert v.numbers["failed_checks"] == ["row_alignment"]


def test_insufficient_without_auroc_even_though_both_classes_failed() -> None:
    v = decide(Figures(None), [check("auroc", "fail", "both_classes")], None)
    assert v.verdict == "insufficient"


def test_operator_target_met_exactly_on_the_bar() -> None:
    v = decide(Figures(iv(0.80, 0.75, 0.85)), PASSING, 0.75)
    assert (v.verdict, v.rule) == ("passes", "operator_target")
    assert v.numbers["compared"] == 0.75 and v.numbers["threshold"] == 0.75


def test_operator_target_missed_names_the_target_rule() -> None:
    v = decide(Figures(iv(0.90, 0.749, 0.95)), PASSING, 0.75)
    assert (v.verdict, v.rule) == ("fails", "operator_target")
    assert v.numbers["compared"] == 0.749 and v.numbers["threshold"] == 0.75


def test_an_operator_target_compares_the_lower_bound_not_the_point() -> None:
    v = decide(Figures(iv(0.80, 0.70, 0.90)), PASSING, 0.75)
    assert v.verdict == "fails"


def test_rater_rule_met_exactly_at_the_margin() -> None:
    """027 FR-027.11 (T7, re-pointed): the paired rule passes when the difference's lower bound
    is exactly ``-RATER_MARGIN``."""
    figs = Figures(
        iv(0.60, 0.55, 0.65), iv(0.740, 0.731, 0.749), iv(0.731, 0.72, 0.74), iv(-0.01, -0.05, 0.03)
    )
    v = decide(figs, PASSING, None)
    assert (v.verdict, v.rule) == ("passes", "paired_rater")
    assert v.numbers["compared"] == -0.05 and v.numbers["threshold"] == -0.05
    assert v.numbers["rater_margin"] == 0.05


def test_rater_rule_compares_the_difference_not_the_comparison_point() -> None:
    """The comparison's point 0.735 is above the ceiling's lower bound 0.731 (the old rule would
    pass), but the paired difference's lower bound -0.06 misses the margin: fails."""
    figs = Figures(
        iv(0.60, 0.55, 0.65),
        iv(0.740, 0.731, 0.749),
        iv(0.735, 0.72, 0.75),
        iv(-0.005, -0.06, 0.04),
    )
    v = decide(figs, PASSING, None)
    assert (v.verdict, v.rule) == ("fails", "paired_rater")


def test_rater_rule_difference_just_inside_the_margin_passes() -> None:
    figs = Figures(
        iv(0.60, 0.55, 0.65), iv(0.740, 0.731, 0.749), iv(0.70, 0.65, 0.75), iv(-0.04, -0.0499, 0.0)
    )
    v = decide(figs, PASSING, None)
    assert (v.verdict, v.rule) == ("passes", "paired_rater")


def test_a_record_from_before_027_keeps_the_held_out_rater_rule() -> None:
    """FTID T10: figures rebuilt from a v1 record carry no difference; the preview keeps the
    stored ``held_out_rater`` reading instead of re-deciding with ``paired_rater``."""
    figs = Figures(iv(0.60, 0.55, 0.65), iv(0.740, 0.731, 0.749), iv(0.731, 0.72, 0.74))
    v = decide(figs, PASSING, None)
    assert (v.verdict, v.rule) == ("passes", "held_out_rater")
    assert v.numbers["compared"] == 0.731 and v.numbers["threshold"] == 0.731
    below = Figures(iv(0.60, 0.55, 0.65), iv(0.740, 0.731, 0.749), iv(0.7309, 0.72, 0.74))
    assert (decide(below, PASSING, None).verdict, decide(below, PASSING, None).rule) == (
        "fails",
        "held_out_rater",
    )


def test_default_c3_exactly_at_point_seven_on_the_lower_bound() -> None:
    v = decide(Figures(iv(0.72, 0.70, 0.74)), PASSING, None)
    assert (v.verdict, v.rule) == ("passes", "default_c3")
    assert v.numbers["threshold"] == 0.70 and v.numbers["compared"] == 0.70


def test_c3_compares_the_lower_bound_not_the_point() -> None:
    v = decide(Figures(iv(0.72, 0.69, 0.74)), PASSING, None)
    assert (v.verdict, v.rule) == ("fails", "default_c3")


def test_c3_is_not_applied_when_a_valid_ceiling_exists() -> None:
    """AUROC lower bound 0.80 would pass C3, but a valid ceiling the labeler misses decides."""
    figs = Figures(
        iv(0.85, 0.80, 0.90), iv(0.95, 0.94, 0.96), iv(0.85, 0.80, 0.90), iv(-0.10, -0.15, -0.05)
    )
    v = decide(figs, PASSING, None)
    assert (v.verdict, v.rule) == ("fails", "paired_rater")


def test_c3_applies_when_the_ceiling_failed_its_check() -> None:
    figs = Figures(iv(0.85, 0.80, 0.90), iv(0.995, 0.99, 1.0), iv(0.85, 0.80, 0.90))
    checks = [check("auroc"), check("ceiling", "fail", "ceiling_circularity")]
    v = decide(figs, checks, None)
    assert (v.verdict, v.rule) == ("passes", "default_c3")
    assert v.numbers["ceiling_valid"] is False


def test_c3_is_not_applied_when_a_target_is_set() -> None:
    v = decide(Figures(iv(0.80, 0.72, 0.85)), PASSING, 0.75)
    assert (v.verdict, v.rule) == ("fails", "operator_target")


def test_numbers_carry_every_compared_value_and_threshold() -> None:
    figs = Figures(iv(0.753, 0.742, 0.765), iv(0.740, 0.731, 0.749), iv(0.755, 0.74, 0.77))
    v = decide(figs, PASSING, None)
    assert v.numbers["auroc"] == {"value": 0.753, "ci_low": 0.742, "ci_high": 0.765}
    assert v.numbers["ceiling"]["ci_low"] == 0.731
    assert v.numbers["comparison_auroc"]["value"] == 0.755
    assert v.numbers["target"] is None and v.numbers["c3_default_lower_bound"] == 0.70
    assert v.numbers["compared"] == 0.755 and v.numbers["threshold"] == 0.731


def _paired(n: int) -> Figures:
    return Figures(
        Interval(0.80, 0.75, 0.85, n, 2000, 0),
        iv(0.740, 0.731, 0.749),
        iv(0.735, 0.72, 0.75),
        iv(-0.005, -0.03, 0.02),
    )


def test_paired_rule_needs_thirty_rows() -> None:
    """FR-027.11 amendment (operator, 2026-12-18): 29 rows answer insufficient, 30 decide."""
    few = decide(_paired(29), PASSING, None)
    assert (few.verdict, few.rule) == ("insufficient", "paired_rater")
    assert few.numbers["too_few_rows"] is True and few.numbers["min_rows"] == 30
    assert few.numbers["n"] == 29
    assert decide(_paired(30), PASSING, None).verdict == "passes"


def test_an_operator_target_still_decides_below_thirty_rows() -> None:
    assert decide(_paired(29), PASSING, 0.75).rule == "operator_target"


def test_below_thirty_rows_a_missed_target_fails_and_the_paired_rule_cannot_rescue_it() -> None:
    v = decide(_paired(29), PASSING, 0.80)  # lower bound 0.75 misses 0.80; paired would pass
    assert (v.verdict, v.rule) == ("fails", "operator_target")

"""027 FR-027.11 (N01): the paired rater rule does not get easier as the audit shrinks.

The finding's simulation: true quality ``t``, five human ratings ``1.5 + t + 0.8 noise`` on 0..3,
and a labeler ``t + noise * k``. Under the old rule (comparison point >= ceiling lower bound) a
labeler at noise 1.5 (AUROC about 0.80 against humans at 0.89) passed 69% at n = 15 and 48% at 30.
"""

from __future__ import annotations

import numpy as np

from src.services.calibration import ceiling as c
from src.services.calibration.metrics import Interval
from src.services.calibration.verdict import Figures, decide


def verdicts(n: int, noise: float, reps: int, seed: int = 3) -> list[str]:
    rng = np.random.default_rng(seed)
    auroc = Interval(0.8, 0.7, 0.9, n, 200, 0)  # n rows enter the AUROC
    out: list[str] = []
    for _ in range(reps):
        t = rng.normal(size=n)
        ratings = np.clip(np.round(1.5 + t[:, None] + rng.normal(size=(n, 5)) * 0.8), 0, 3)
        s = t + rng.normal(size=n) * noise
        matrix, counts = c.ratings_matrix([list(r) for r in ratings.astype(int)])
        draws = c.held_out_draws(
            matrix, counts, positive_at_or_above=2.0, negative_at_or_below=1.0, draws=20
        )
        r = c.ceiling_and_comparison(draws, s, n_rows=n, resamples=200)
        if r is None:
            continue
        v = decide(Figures(auroc, r.ceiling, r.comparison, r.difference), [], None)
        assert v.rule == "paired_rater"
        out.append(v.verdict)
    return out


def pass_rate(n: int, noise: float, reps: int, seed: int = 3) -> float:
    found = verdicts(n, noise, reps, seed)
    return found.count("passes") / len(found)


def test_a_clearly_worse_labeler_rarely_passes_at_thirty_rows() -> None:
    # the old rule passed 48% here (N01); the AC bar is 5%
    assert pass_rate(30, 1.5, reps=150) <= 0.05


def test_fifteen_rows_give_no_verdict() -> None:
    """FR-027.11 amendment (operator, 2026-12-18): below PAIRED_MIN_ROWS the rule does not decide
    (before the floor, 9.3% of these audits passed against the 5% the rule promises)."""
    assert set(verdicts(15, 1.5, reps=40)) == {"insufficient"}


def test_the_difference_comes_from_the_same_resamples() -> None:
    rng = np.random.default_rng(11)
    t = rng.normal(size=60)
    ratings = np.clip(np.round(1.5 + t[:, None] + rng.normal(size=(60, 5)) * 0.8), 0, 3)
    matrix, counts = c.ratings_matrix([list(r) for r in ratings.astype(int)])
    draws = c.held_out_draws(matrix, counts, positive_at_or_above=2.0, negative_at_or_below=1.0)
    r = c.ceiling_and_comparison(draws, t + rng.normal(size=60), n_rows=60, resamples=200)
    assert r is not None and r.difference is not None
    assert r.difference.value == r.comparison.value - r.ceiling.value
    assert r.difference.ci_low <= r.difference.value <= r.difference.ci_high


def test_an_equal_quality_labeler_does_not_pass_less_as_n_grows() -> None:
    assert pass_rate(100, 0.8, reps=40) >= pass_rate(30, 0.8, reps=40)

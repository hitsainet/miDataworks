"""027 FR-027.2: Dawid-Skene as an option (FTID 027 section 3)."""

from __future__ import annotations

import random

import pytest

from src.core.errors import UnprocessableError
from src.services.labeling import aggregation as ag

PI = (0.2, 0.8)
THETA = [
    [[0.75, 0.25], [0.40, 0.60]],
    [[0.65, 0.35], [0.30, 0.70]],
    [[0.90, 0.10], [0.20, 0.80]],
]


def test_one_e_step_on_the_worked_example() -> None:
    """Labels (1, 1, 2), i.e. category indices (0, 0, 1): posterior (0.113, 0.887)."""
    q = ag.e_step(PI, THETA, [[0, 0, 1]])
    assert q[0][0] == pytest.approx(0.1127, abs=5e-4)
    assert q[0][1] == pytest.approx(0.8873, abs=5e-4)
    assert sum(q[0]) == pytest.approx(1.0)


def test_a_missing_judge_does_not_vote_in_the_e_step() -> None:
    q = ag.e_step(PI, THETA, [[None, None, 1]])
    # 0.2 * 0.1 = 0.02 against 0.8 * 0.8 = 0.64
    assert q[0][0] == pytest.approx(0.02 / 0.66)


def synthetic(rows: int, accuracies: list[float], seed: int = 7):
    rnd = random.Random(seed)
    truth, votes = {}, {}
    for i in range(rows):
        t = "pos" if rnd.random() < 0.5 else "neg"
        other = "neg" if t == "pos" else "pos"
        truth[f"r{i:04d}"] = t
        votes[f"r{i:04d}"] = [t if rnd.random() < a else other for a in accuracies]
    return truth, votes


def test_the_fit_recovers_judges_of_known_accuracy() -> None:
    """F02 scenario 4: one judge at 95%, two at 65%, 500 rows, prevalence 0.5."""
    accuracies = [0.95, 0.65, 0.65]
    truth, votes = synthetic(500, accuracies)
    fit = ag.fit_dawid_skene(votes, label_order=("pos", "neg"))
    # Three binary judges leave the model just identified: EM is slow and may stop at the
    # FTID's 200-iteration cap with ``converged`` False. The estimates are what is pinned.
    assert fit.iterations <= ag.DS_MAX_ITERATIONS
    for j, acc in enumerate(accuracies):
        fitted = sum(fit.pi[k] * fit.theta[j][k][k] for k in range(2))
        assert abs(fitted - acc) <= 0.03, (j, fitted)
    right = sum(1 for key, t in truth.items() if fit.categories[fit.best(key)] == t)
    assert right / 500 >= 0.92


def test_the_public_path_stores_the_posterior() -> None:
    truth, votes = synthetic(400, [0.95, 0.65, 0.65, 0.65], seed=3)
    result = ag.aggregate_labels(votes, method="dawid_skene")
    assert result.method == "dawid_skene" and result.ds is not None
    assert result.ds["min_rows"] == ag.DS_MIN_ROWS
    assert isinstance(result.ds["converged"], bool) and result.ds["iterations"] >= 1
    row = result.rows["r0000"]
    assert row.posterior is not None and 0.5 < row.posterior <= 1.0
    assert row.winning_share is not None
    right = sum(1 for k, t in truth.items() if result.rows[k].label == t)
    assert right / 400 >= 0.92
    assert result.summary()["method"] == "dawid_skene"


def test_refused_with_three_labels_on_a_row() -> None:
    _, votes = synthetic(300, [0.9] * 4)
    votes["r0007"] = votes["r0007"][:3] + [None]
    with pytest.raises(UnprocessableError) as err:
        ag.aggregate_labels(votes, method="dawid_skene")
    assert err.value.code == "aggregation_method_refused" and err.value.status_code == 422
    details = err.value.details
    assert (details["rows"], details["min_labels_seen"]) == (300, 3)
    assert details["needs"] == {"min_labels_per_row": 4, "min_rows": ag.DS_MIN_ROWS}
    assert details["next"]["args"]["method"] == "plurality"


def test_refused_at_199_rows_and_accepted_at_200() -> None:
    _, votes = synthetic(200, [0.9] * 4)
    ag.aggregate_labels(votes, method="dawid_skene")
    del votes["r0000"]
    with pytest.raises(UnprocessableError) as err:
        ag.aggregate_labels(votes, method="dawid_skene")
    assert err.value.details["rows"] == 199


def test_the_bars_are_named_constants() -> None:
    assert ag.DS_MIN_ROWS == 200 and ag.DS_MIN_LABELS == 4


def test_a_label_order_category_nobody_voted_for_stays_in_the_fit() -> None:
    """Review 027 F7: a category of the rubric that no judge chose this run keeps its place in
    ``categories``, a smoothed non-zero prior and a posterior column; dropping it would renumber
    every later category against the rubric's order."""
    from src.services.labeling.aggregation import aggregate_labels, fit_dawid_skene

    votes = {f"r{i}": ["yes", "yes", "no", "yes"] if i % 3 else ["no"] * 4 for i in range(30)}
    fit = fit_dawid_skene(votes, label_order=["yes", "maybe", "no"])
    assert fit.categories == ["yes", "maybe", "no"]
    assert fit.q.shape == (30, 3)
    assert 0 < fit.pi[1] < 0.05
    assert fit.theta.shape[1:] == (3, 3)
    prior = aggregate_labels(
        {**votes, **{f"s{i}": ["yes"] * 4 for i in range(200)}},
        label_order=["yes", "maybe", "no"],
        method="dawid_skene",
    ).ds["prior"]
    assert list(prior) == ["yes", "maybe", "no"] and prior["maybe"] > 0

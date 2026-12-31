"""027 FR-027.1: plurality, named and measured (FTID 027 section 2)."""

from __future__ import annotations

import pytest

from src.services.labeling import aggregation as ag
from src.services.labeling_rules import aggregate_verdict


def one(votes: list[str | None]) -> ag.RowAggregate:
    return ag.aggregate_labels({"r": votes}).rows["r"]


def test_a_plurality_under_half_is_flagged_no_majority() -> None:
    row = one(["a", "a", "b", "c", "d"])
    assert (row.label, row.flag, row.winning_share, row.posterior) == (
        "a",
        "no_majority",
        0.4,
        None,
    )


def test_a_real_majority_keeps_the_disagreement_flag_and_its_share() -> None:
    row = one(["1", "1", "2"])
    assert (row.label, row.flag) == ("1", "disagreement")
    assert row.winning_share == pytest.approx(2 / 3)


def test_exactly_half_is_not_a_majority() -> None:
    """The FR-027.1 negative control: ``>= 0.5`` in place of ``> 0.5`` turns this red."""
    row = one(["a", "a", "b", "c"])
    assert (row.label, row.flag, row.winning_share) == ("a", "no_majority", 0.5)


def test_ties_unanimity_and_missing_votes() -> None:
    assert one(["a", "a", "b", "b"]) == ag.RowAggregate("excluded", "disagreement", 0.5, None)
    assert one(["a", "a", "a"]) == ag.RowAggregate("a", None, 1.0, None)
    assert one(["a", None]) == ag.RowAggregate("a", "missing_verdict", 1.0, None)
    assert one([None, None]) == ag.RowAggregate("excluded", "no_verdicts", None, None)


def test_excluded_is_a_vote_trap_t5() -> None:
    assert one(["positive", "excluded", "excluded"]).label == "excluded"


def test_the_wrapper_is_the_same_rule() -> None:
    for votes in (["a", "a", "b", "c", "d"], ["1", "1", "2"], ["a", "b"], ["a", None], [None]):
        row = one(list(votes))
        assert aggregate_verdict(list(votes)) == (row.label, row.flag)


def test_the_summary_counts_the_run() -> None:
    result = ag.aggregate_labels(
        {"r1": ["a", "a", "a"], "r2": ["a", "b"], "r3": ["a", "a", "b", "c"], "r4": [None]}
    )
    s = result.summary()
    assert s["method"] == "plurality" and s["method_version"] == ag.METHOD_VERSION
    assert (s["rows"], s["no_majority_rows"], s["ties"], s["ds"]) == (4, 1, 1, None)
    assert sum(b["rows"] for b in s["winning_share_histogram"]) == 3  # r4 has no share
    top = s["winning_share_histogram"][-1]
    assert (top["hi"], top["rows"]) == (1.0, 1)


def test_an_unknown_method_is_refused() -> None:
    with pytest.raises(ValueError, match="method"):
        ag.aggregate_labels({"r": ["a"]}, method="mean")  # type: ignore[arg-type]

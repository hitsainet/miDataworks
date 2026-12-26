"""027 FR-027.14: ``JlensOverlap.method`` is null for a containment report read under the
floor of 8, i.e. computed before ENH-018 (027-P2 review F3; pins ``N_MIN`` in ``method_of``)."""

from __future__ import annotations

import pytest

from src.services.jlens.overlap import N_MIN, NEAR_METHOD, NEAR_PAIRS_EXACT, method_of

EXACT = {"near_pairs": NEAR_PAIRS_EXACT}


def test_the_floor_is_eight() -> None:
    assert N_MIN == 8


@pytest.mark.parametrize("n_mins", [[5], [7], [7, 8], [8, 13, 5]])
def test_a_report_under_the_floor_has_no_method(n_mins: list[int]) -> None:
    assert method_of(EXACT, n_mins) is None


def test_reports_at_the_floor_have_a_method() -> None:
    method = method_of(EXACT, [8, 13])
    assert method is not None
    assert method["near"] == NEAR_METHOD and method["containment_n_min"] == 8


def test_no_reports_or_no_exact_confirmation_has_no_method() -> None:
    assert method_of(EXACT, []) is None
    assert method_of({}, [8]) is None and method_of(None, [8]) is None

"""027 FR-027.4: Krippendorff's alpha, the worked values of Krippendorff (2011), "Computing
Krippendorff's Alpha-Reliability" (``krippendorff2011_alpha``)."""

from __future__ import annotations

import pytest

from src.services.labeling.reliability import krippendorff_alpha

# Section A: two observers, binary data, ten units.
A_BINARY = [0, 1, 0, 0, 0, 0, 0, 0, 1, 0]
B_BINARY = [1, 1, 1, 0, 0, 1, 0, 0, 0, 0]

# Section C: four observers, twelve units, missing data (None).
_ = None
FOUR = [
    [1, 2, 3, 3, 2, 1, 4, 1, 2, _, _, _],
    [1, 2, 3, 3, 2, 2, 4, 1, 2, 5, _, 3],
    [_, 3, 3, 3, 2, 3, 4, 2, 2, 5, 1, _],
    [1, 2, 3, 3, 2, 4, 4, 1, 2, 5, 1, _],
]


def units(coders: list[list[int | None]]) -> list[list[int | None]]:
    return [list(u) for u in zip(*coders, strict=True)]


def test_binary_two_coders() -> None:
    a = krippendorff_alpha(units([A_BINARY, B_BINARY]))
    assert a.value == pytest.approx(0.095, abs=5e-4)
    assert (a.n_units, a.n_pairable, a.metric) == (10, 20, "nominal")


def test_four_coders_missing_data_nominal() -> None:
    a = krippendorff_alpha(units(FOUR))
    assert a.value == pytest.approx(0.743, abs=5e-4)
    assert (a.n_units, a.n_pairable) == (11, 40)  # unit 12 has one value: not pairable


def test_four_coders_missing_data_interval() -> None:
    a = krippendorff_alpha(units(FOUR), metric="interval")
    assert a.value == pytest.approx(0.849, abs=5e-4)


def test_one_value_only_is_undefined() -> None:
    a = krippendorff_alpha([["x", "x"], ["x", None, "x"]])
    assert a.value is None and a.reason == "one value only"
    assert a.as_dict() == {
        "value": None,
        "metric": "nominal",
        "n_units": 2,
        "n_pairable": 4,
        "reason": "one value only",
    }

"""``labeling_rules.empty_input_fields`` / ``empty_input_outcome`` (live finding 2026-12-25)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.services import labeling_rules as rules


@pytest.mark.parametrize("value", [None, "", "   \n", [], {}])
def test_an_empty_value_is_an_empty_input(value: object) -> None:
    assert rules.empty_input_fields(["label", "tokens"], {"label": value, "tokens": "a b"}) == [
        "label"
    ]


def test_a_missing_field_is_empty_and_zero_is_not() -> None:
    assert rules.empty_input_fields(["label", "n"], {"n": 0}) == ["label"]


def test_pairwise_candidates_are_exempt() -> None:
    fields = {"prompt": "", "a": "", "b": "x"}
    assert rules.empty_input_fields(["prompt", "a", "b"], fields, ("a", "b")) == ["prompt"]


def test_insufficient_when_offered_else_skipped() -> None:
    assert rules.empty_input_outcome(["agrees", "insufficient"]) == ("insufficient", None)
    assert rules.empty_input_outcome(["yes", "no"]) == ("skipped", "input_empty")


SEED = Path(__file__).resolve().parents[3] / "src" / "seed" / "jlens" / "rubrics"


@pytest.mark.parametrize("name", ["jlens_label_agreement_v1.json", "jlens_readout_class_v1.json"])
def test_the_jlens_rubrics_say_an_empty_input_is_insufficient(name: str) -> None:
    doc = json.loads((SEED / name).read_text(encoding="utf-8"))
    system = doc["body"]["messages"][0]["content"]
    assert doc["version"] == 3
    assert "answer insufficient" in system and ("empty" in system or "no readout" in system)

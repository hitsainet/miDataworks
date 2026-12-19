"""``midataworks-calibration-ref-cases.json`` against the generated schema (027 FTASKS 5.3; FTDD 3.2).

The case file is what miWorkbench (027-DV-W) and miForge (027-DV-F) run through their own
validators after re-vendoring. Each case is run here first, inside a minimal valid manifest, so a
schema change that flips a case fails in miDataworks before any consumer sees it.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from src.schemas.dataset_version import PACKAGED_SCHEMA_PATH

REPO = Path(__file__).resolve().parents[4]
CASES_PATH = REPO / "docs" / "schemas" / "midataworks-calibration-ref-cases.json"
SCHEMA_PATH = REPO / "docs" / "schemas" / "midataworks-dataset-version-v1.json"
FIXTURES = Path(__file__).resolve().parent / "fixtures"
CASES: dict[str, Any] = json.loads(CASES_PATH.read_bytes())


def _validator() -> Draft202012Validator:
    return Draft202012Validator(json.loads(SCHEMA_PATH.read_bytes()))


def _manifest(case: dict[str, Any]) -> dict[str, Any]:
    fragment = copy.deepcopy(case["document_fragment"])
    if case["target"] == "calibration":
        doc = json.loads((FIXTURES / "pre026_manifest.json").read_bytes())
        doc["content"]["calibration"] = [fragment]
        return doc
    assert case["target"] == "overlap", case["name"]
    doc = json.loads((FIXTURES / "jlens_manifests" / "fit_corpus.json").read_bytes())
    marks = [s["jlens"] for s in doc["content"]["splits"] if s.get("jlens")]
    marks[0]["overlap"] = fragment
    return doc


def test_the_file_is_well_formed() -> None:
    assert CASES["version"] == 1
    assert CASES["schema"] == SCHEMA_PATH.name
    names = [c["name"] for c in CASES["cases"]]
    assert len(names) == len(set(names))
    assert {c["expect"] for c in CASES["cases"]} == {"accept", "refuse"}
    assert {c["target"] for c in CASES["cases"]} == {"calibration", "overlap"}
    assert all(c["reason"] for c in CASES["cases"])


def test_the_packaged_schema_is_the_one_the_cases_run_against() -> None:
    assert PACKAGED_SCHEMA_PATH.read_bytes() == SCHEMA_PATH.read_bytes()


def test_both_wrappers_are_valid_without_a_case() -> None:
    validator = _validator()
    for name in ("pre026_manifest.json", "jlens_manifests/fit_corpus.json"):
        assert not list(validator.iter_errors(json.loads((FIXTURES / name).read_bytes()))), name


@pytest.mark.parametrize("case", CASES["cases"], ids=lambda c: c["name"])
def test_each_case(case: dict[str, Any]) -> None:
    errors = list(_validator().iter_errors(_manifest(case)))
    if case["expect"] == "accept":
        assert not errors, [e.message for e in errors]
    else:
        assert errors, f"{case['name']} was accepted: {case['reason']}"

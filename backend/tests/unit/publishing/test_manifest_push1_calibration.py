"""027 push 1 (027-P1; FR-027.14, FTDD 3.1): the calibration keys are known to the schema and never
written while ``EMIT_CALIBRATION_V2`` is off.

027-P2 turns the switch on; the strip stays for a rollback, so the switch-off tests below run with
the switch set off (``emission_off``), and the last two pin what push 2 writes."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from src.services.publishing import manifest_builder as mb

FIXTURES = Path(__file__).resolve().parents[1] / "contract" / "fixtures"
GATE = {
    "verdict": "passes",
    "reason": None,
    "ece": 0.02,
    "ece_bins": 10,
    "kept_positive_precision": {"value": 0.9, "ci_low": 0.82, "ci_high": 0.95, "n": 60},
    "band": {"threshold_positive": 0.7, "threshold_negative": 0.3},
    "bars": {"ece_max": 0.05, "kept_precision_min": 0.8},
}
ENTRY = {
    "labeler_fingerprint": "lab-1",
    "status": "recorded",
    "record_id": "rec-1",
    "verdict": "passes",
    "rule": "operator_target",
    "auroc": {"value": 0.91, "ci_low": 0.84, "ci_high": 0.96, "n": 80},
    "calibration_set": None,
}


def _doc(**extra: object) -> dict:
    doc = json.loads((FIXTURES / "pre026_manifest.json").read_bytes())
    doc["content"]["calibration"] = [{**copy.deepcopy(ENTRY), **extra}]
    return doc


@pytest.fixture
def emission_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """The rollback reading: push 1's switch, off."""
    monkeypatch.setattr(mb, "EMIT_CALIBRATION_V2", False)


def test_the_switch_is_on_in_push_2() -> None:
    """027-P2 (FTASKS 7.3), after 027-DV-W and 027-DV-F reached their origin/main."""
    assert mb.EMIT_CALIBRATION_V2 is True


def test_fill_added_defaults_every_new_key() -> None:
    filled = mb._fill_added(_doc())
    assert {
        k: filled["content"]["calibration"][0][k] for k in mb.CALIBRATION_V2_KEYS
    } == dict.fromkeys(mb.CALIBRATION_V2_KEYS)
    jlens = mb._fill_added(json.loads((FIXTURES / "jlens_manifests/fit_corpus.json").read_bytes()))
    overlaps = [o for s in jlens["content"]["splits"] for o in mb._overlaps(s)]
    assert overlaps and all(o["method"] is None for o in overlaps)


def test_a_stored_manifest_reads_back_without_the_keys() -> None:
    out = mb.with_publication(_doc(), _doc()["publication"])
    assert set(out["content"]["calibration"][0]) == set(ENTRY)


@pytest.mark.parametrize(
    ("key", "value"),
    [("method_version", "dw.calibration/v2"), ("calibration_gate", GATE), ("small_class", True)],
)
def test_a_premature_key_raises(key: str, value: object, emission_off: None) -> None:
    with pytest.raises(mb.PrematureCalibrationKeys):
        mb.with_publication(_doc(**{key: value}), None)


def test_a_premature_overlap_method_raises(emission_off: None) -> None:
    doc = json.loads((FIXTURES / "jlens_manifests/fit_corpus.json").read_bytes())
    mark = next(s["jlens"] for s in doc["content"]["splits"] if s.get("jlens"))
    mark["overlap"]["method"] = {
        "near": "exact_confirmed/v1",
        "containment_n_min": 8,
        "boilerplate": "doc_freq_gt10/v1",
    }
    with pytest.raises(mb.PrematureCalibrationKeys):
        mb.with_publication(doc, doc["publication"])


def test_null_keys_are_stripped_not_written(emission_off: None) -> None:
    doc = _doc(method_version=None, calibration_gate=None, small_class=None)
    out = mb.with_publication(doc, doc["publication"])
    assert set(out["content"]["calibration"][0]) == set(ENTRY)


def test_readback_strips_null_027_keys_while_emission_is_off(emission_off: None) -> None:
    """Review 027 survivor M4: a stored document holding the 027 keys as null reads back without
    them (``with_publication`` runs the strip), so no reader meets a key its schema lacks."""
    import tests.unit.contract.test_manifest_goldens as goldens

    doc = goldens._calibrated()
    for entry in doc["content"]["calibration"]:
        entry.update(method_version=None, calibration_gate=None, small_class=None)
    out = mb.with_publication(doc, doc["publication"])
    assert out["content"]["calibration"]
    for entry in out["content"]["calibration"]:
        assert not set(mb.CALIBRATION_V2_KEYS) & set(entry)


@pytest.mark.parametrize(
    ("key", "value"),
    [("method_version", "dw.calibration/v2"), ("calibration_gate", GATE), ("small_class", True)],
)
def test_push_2_writes_each_key(key: str, value: object) -> None:
    """Emission on: a value reaches the document instead of raising."""
    out = mb.with_publication(_doc(**{key: value}), None)
    assert out["content"]["calibration"][0][key] == value


def test_push_2_keeps_null_keys() -> None:
    doc = _doc(method_version=None, calibration_gate=None, small_class=None)
    out = mb.with_publication(doc, doc["publication"])
    assert set(mb.CALIBRATION_V2_KEYS) <= set(out["content"]["calibration"][0])

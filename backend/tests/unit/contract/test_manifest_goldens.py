"""Manifest goldens recorded before any 027 change (027 FTASKS 1.3; FR-027.14 AC; FTDD 3.1, M-1).

027-P0 and 027-P1 must change no manifest byte: the new ``CalibrationRef`` keys and
``JlensOverlap.method`` wait behind ``EMIT_CALIBRATION_V2`` until miWorkbench and miForge have
re-vendored the schema. 027-P2 turns emission on (task 7.3): the pre-027 goldens stay as the
rollback guard (switch off, the bytes are still the pre-027 bytes), and the ``golden_027p2``
goldens, recorded on purpose with the switch on, hold the bytes written now.

Each golden is a real document run through the two validating writers:
``build_document`` (a fresh build) and ``with_publication`` (a stored manifest read back). The
inputs are the committed pre-026 stored manifest with a labeler's calibration entries added (one
``recorded`` under ``held_out_rater``, one ``none_recorded``), and the committed J-Lens fit-corpus
manifest, whose split carries an overlap mark.

Recapture: ``MIDATAWORKS_CAPTURE_GOLDEN_027=1`` (the pre-027 set only before 027 code;
``golden_027p2`` on purpose).
"""

from __future__ import annotations

import copy
import json
import os
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from src.core.canonical_json import canonical_json
from src.services.publishing import manifest_builder
from src.services.publishing.manifest_builder import build_document, with_publication

FIXTURES = Path(__file__).resolve().parent / "fixtures"
GOLDEN = FIXTURES / "golden_pre027"
GOLDEN_P2 = FIXTURES / "golden_027p2"
CAPTURE = os.environ.get("MIDATAWORKS_CAPTURE_GOLDEN_027") == "1"

LABELER = {
    "fingerprint": "lab-1",
    "role": "classifier",
    "protocol": "openai",
    "model_id": "org/classifier",
    "model_revision": None,
    "revision_reported": False,
    "pinned": False,
    "template": None,
    "question": None,
    "label_set": ["negative", "positive"],
    "thresholds": {"positive_at_or_above": 0.7, "negative_at_or_below": 0.3},
    "excluded_share": 0.1,
    "run_ids": ["run-1"],
    "extensions": {},
}
CALIBRATION = [
    {
        "labeler_fingerprint": "lab-1",
        "status": "recorded",
        "record_id": "rec-1",
        "verdict": "passes",
        "rule": "held_out_rater",
        "auroc": {"value": 0.91, "ci_low": 0.84, "ci_high": 0.96, "n": 80},
        "calibration_set": {
            "id": "cs-1",
            "licence_class": "private_only",
            "rows_shipped": False,
        },
    },
    {
        "labeler_fingerprint": "lab-2",
        "status": "none_recorded",
        "record_id": None,
        "verdict": None,
        "rule": None,
        "auroc": None,
        "calibration_set": None,
    },
]


def _calibrated() -> dict[str, Any]:
    doc = json.loads((FIXTURES / "pre026_manifest.json").read_bytes())
    doc["content"]["labelers"] = [copy.deepcopy(LABELER)]
    doc["content"]["calibration"] = copy.deepcopy(CALIBRATION)
    return doc


def _jlens() -> dict[str, Any]:
    return json.loads((FIXTURES / "jlens_manifests" / "fit_corpus.json").read_bytes())


def _rebuild(doc: dict[str, Any]) -> dict[str, Any]:
    extensions = dict(doc.get("extensions") or {})
    basis = extensions.pop("sensitivity_basis", {})
    generated = doc["producer"]["generated_at"].rstrip("Z")
    return build_document(
        version=doc["version"],
        target=doc["target"],
        sources=doc["sources"],
        content=doc["content"],
        caveats=doc["caveats"],
        publication=doc["publication"],
        sensitivity=doc["sensitivity"],
        sensitivity_basis=basis,
        generated_at=datetime.fromisoformat(generated + "+00:00"),
        extensions=extensions,
    )


def _readback(doc: dict[str, Any]) -> dict[str, Any]:
    return with_publication(doc, doc["publication"])


SITES: dict[str, Callable[[], dict[str, Any]]] = {
    "calibrated_build": lambda: _rebuild(_calibrated()),
    "calibrated_readback": lambda: _readback(_calibrated()),
    "jlens_build": lambda: _rebuild(_jlens()),
    "jlens_readback": lambda: _readback(_jlens()),
}


@pytest.mark.parametrize("site", sorted(SITES))
def test_manifest_bytes_equal_the_pre027_golden_with_emission_off(
    site: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The rollback guard: with ``EMIT_CALIBRATION_V2`` off, every writer's bytes are the pre-027
    bytes."""
    monkeypatch.setattr(manifest_builder, "EMIT_CALIBRATION_V2", False)
    content = canonical_json(SITES[site]()) + b"\n"
    path = GOLDEN / f"{site}.json"
    if CAPTURE:
        GOLDEN.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        pytest.skip("captured; rerun without the capture switch")
    assert content == path.read_bytes(), site


@pytest.mark.parametrize("site", sorted(SITES))
def test_manifest_bytes_equal_the_027p2_golden(site: str) -> None:
    """027-P2 (FTASKS 7.3): emission is on, so every calibration entry carries the three 027 keys
    (null: this entry was computed before ENH-018) and the overlap its ``method``."""
    assert manifest_builder.EMIT_CALIBRATION_V2 is True
    content = canonical_json(SITES[site]()) + b"\n"
    path = GOLDEN_P2 / f"{site}.json"
    if CAPTURE:
        GOLDEN_P2.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        pytest.skip("captured; rerun without the capture switch")
    assert content == path.read_bytes(), site


def test_the_027p2_goldens_carry_the_new_keys() -> None:
    calibrated = json.loads((GOLDEN_P2 / "calibrated_build.json").read_bytes())
    for entry in calibrated["content"]["calibration"]:
        assert {"method_version", "calibration_gate", "small_class"} <= set(entry)
    jlens = json.loads((GOLDEN_P2 / "jlens_build.json").read_bytes())
    marks = [s["jlens"] for s in jlens["content"]["splits"] if s.get("jlens")]
    assert "method" in marks[0]["overlap"]
    pre = json.loads((GOLDEN / "calibrated_build.json").read_bytes())
    assert "method_version" not in pre["content"]["calibration"][0]


def test_the_goldens_carry_calibration_and_an_overlap_mark() -> None:
    """The goldens would see a new key: they hold calibration entries and an overlap mark."""
    calibrated = json.loads((GOLDEN / "calibrated_build.json").read_bytes())
    assert len(calibrated["content"]["calibration"]) == 2
    jlens = json.loads((GOLDEN / "jlens_build.json").read_bytes())
    marks = [s["jlens"] for s in jlens["content"]["splits"] if s.get("jlens")]
    assert marks and marks[0]["overlap"] is not None

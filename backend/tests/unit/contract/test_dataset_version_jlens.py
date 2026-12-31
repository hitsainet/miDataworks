"""A split's J-Lens mark in ``midataworks.dataset-version/v1`` (026 FR-026.4, FR-026.5; FTASKS 3.1 -
3.4; PD-026-18, PD-026-20; controls M-27, M-03).

Each J-Lens kind has a fixture manifest (``fixtures/jlens_manifests/<kind>.json``) valid under the
model AND the committed file; each violation is refused by both, at its own location and rule
(021 R1A-D6), after the valid manifest has passed first; ``jlens: null`` triggers no rule (the
``"type": "object"`` inside each ``if``, 021's null trap); the three caveat codes validate and an
unknown one is still refused; manifests stored before 026 still validate (E20).
"""

from __future__ import annotations

import copy
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from src.schemas import dataset_version as dv
from src.services.publishing.manifest_builder import _fill_added
from tests.support.manifest_fixtures import published, rows_manifest

SCHEMA = json.loads(dv.PACKAGED_SCHEMA_PATH.read_bytes())
VALIDATOR = Draft202012Validator(SCHEMA)
FIXTURES = Path(__file__).resolve().parent / "fixtures"
KINDS = (
    "fit_corpus",
    "minimal_pairs",
    "watchlist_calibration",
    "control_vocabulary",
    "annotation_features",
    "annotation_labels",
    "replication_eval",
)


def manifest(kind: str) -> dict[str, Any]:
    doc: dict[str, Any] = json.loads((FIXTURES / "jlens_manifests" / f"{kind}.json").read_bytes())
    return doc


def _schema_errors(doc: dict[str, Any]) -> list[Any]:
    """Every leaf error, descending into ``oneOf``/``anyOf``/``allOf`` contexts."""
    out: list[Any] = []
    stack = list(VALIDATOR.iter_errors(doc))
    while stack:
        error = stack.pop()
        out.append(error)
        stack.extend(error.context or [])
    return out


def test_the_fixture_set_covers_every_kind_and_no_other() -> None:
    """The kinds here are the schema's discriminator mapping, read from the committed file."""
    jlens = SCHEMA["$defs"]["Split"]["properties"]["jlens"]
    union = next(branch for branch in jlens["anyOf"] if "oneOf" in branch)
    assert union["discriminator"]["propertyName"] == "set_kind"
    assert sorted(union["discriminator"]["mapping"]) == sorted(KINDS)
    files = sorted(p.stem for p in (FIXTURES / "jlens_manifests").glob("*.json"))
    assert files == sorted(KINDS)


@pytest.mark.parametrize("kind", KINDS)
def test_each_kind_passes_both_validators(kind: str) -> None:
    """FR-026.4: one fixture manifest per ``set_kind``, valid under the model and the file, with
    the mark on at least one split (a fixture of nulls would prove nothing)."""
    for doc in (manifest(kind), published(manifest(kind))):
        marks = [s["jlens"] for s in doc["content"]["splits"] if s["jlens"] is not None]
        assert marks and {m["set_kind"] for m in marks} == {kind}
        dv.DatasetVersionManifest.model_validate(_fill_added(doc))
        assert not list(VALIDATOR.iter_errors(doc)), kind


def _another_kinds_field(d: dict[str, Any]) -> None:
    d["content"]["splits"][0]["jlens"]["uses"] = ["swap"]  # a minimal_pairs field on fit_corpus


def _fit_not_named_fit(d: dict[str, Any]) -> None:
    d["content"]["splits"][0]["name"] = "train"


def _fit_held_out(d: dict[str, Any]) -> None:
    d["content"]["splits"][0]["held_out"] = True


def _watchlist_held_out_not_held_out(d: dict[str, Any]) -> None:
    d["content"]["splits"][1]["held_out"] = False


def _duplicate_uses(d: dict[str, Any]) -> None:
    d["content"]["splits"][0]["jlens"]["uses"] = ["swap", "swap"]


def _no_use(d: dict[str, Any]) -> None:
    d["content"]["splits"][0]["jlens"]["uses"] = []


def _unknown_set_kind(d: dict[str, Any]) -> None:
    d["content"]["splits"][0]["jlens"]["set_kind"] = "everything"


def _gate_count_missing(d: dict[str, Any]) -> None:
    del d["content"]["splits"][0]["jlens"]["gate_counts"]["stale"]


def _concept_share_over_one(d: dict[str, Any]) -> None:
    d["content"]["splits"][0]["jlens"]["concept_share_cap"] = 1.5


#: (fixture kind, mutation, Pydantic ``loc`` prefix, jsonschema ``absolute_path``, rule)
VIOLATIONS: dict[
    str, tuple[str, Callable[[dict[str, Any]], None], tuple[Any, ...], tuple[Any, ...], str]
] = {
    "a field of another kind": (
        "fit_corpus",
        _another_kinds_field,
        ("content", "rows", "splits", 0, "jlens", "fit_corpus", "uses"),
        ("content", "splits", 0, "jlens"),
        "additionalProperties",
    ),
    "a fit_corpus split not named fit": (
        "fit_corpus",
        _fit_not_named_fit,
        ("content", "rows", "splits", 0),
        ("content", "splits", 0, "name"),
        "const",
    ),
    "a fit_corpus split held out": (
        "fit_corpus",
        _fit_held_out,
        ("content", "rows", "splits", 0),
        ("content", "splits", 0, "held_out"),
        "const",
    ),
    "held_out false on a held_out calibration split": (
        "watchlist_calibration",
        _watchlist_held_out_not_held_out,
        ("content", "rows", "splits", 1),
        ("content", "splits", 1, "held_out"),
        "const",
    ),
    "duplicate uses": (
        "minimal_pairs",
        _duplicate_uses,
        ("content", "rows", "splits", 0, "jlens", "minimal_pairs"),
        ("content", "splits", 0, "jlens", "uses"),
        "uniqueItems",
    ),
    "no use": (
        "minimal_pairs",
        _no_use,
        ("content", "rows", "splits", 0, "jlens", "minimal_pairs", "uses"),
        ("content", "splits", 0, "jlens", "uses"),
        "minItems",
    ),
    "an unknown set_kind": (
        "fit_corpus",
        _unknown_set_kind,
        ("content", "rows", "splits", 0, "jlens"),
        ("content", "splits", 0, "jlens"),
        "oneOf",
    ),
    "a gate decision not counted": (
        "annotation_labels",
        _gate_count_missing,
        ("content", "rows", "splits", 0, "jlens", "annotation_labels", "gate_counts", "stale"),
        ("content", "splits", 0, "jlens", "gate_counts"),
        "required",
    ),
    "a concept share over one": (
        "fit_corpus",
        _concept_share_over_one,
        ("content", "rows", "splits", 0, "jlens", "fit_corpus", "concept_share_cap"),
        ("content", "splits", 0, "jlens", "concept_share_cap"),
        "maximum",
    ),
}


@pytest.mark.parametrize("name", sorted(VIOLATIONS))
def test_each_jlens_violation_is_refused_for_its_own_reason(name: str) -> None:
    """FR-026.4, PD-026-20: the valid manifest passes first; each case then fails BOTH validators
    at its own location and rule."""
    kind, mutate, loc, path, rule = VIOLATIONS[name]
    doc = manifest(kind)
    dv.DatasetVersionManifest.model_validate(_fill_added(doc))
    assert not list(VALIDATOR.iter_errors(doc))
    mutate(doc)
    with pytest.raises(ValidationError) as caught:
        dv.DatasetVersionManifest.model_validate(_fill_added(doc))
    locs = [tuple(e["loc"]) for e in caught.value.errors()]
    assert any(found[: len(loc)] == loc for found in locs), (name, locs)
    found = {(tuple(e.absolute_path), e.validator) for e in _schema_errors(doc)}
    assert (path, rule) in found, (name, sorted(found, key=str))


@pytest.mark.parametrize("held_out", [True, False])
def test_jlens_null_does_not_trigger_rules(held_out: bool) -> None:
    """The 021 null trap, for ``jlens`` (M-27): with ``jlens: null`` on every split, a split of
    any name keeps either ``held_out`` value. Without ``"type": "object"`` in an ``if``, the
    ``properties`` test passes on null and forces ``name: "fit"`` or a ``held_out`` value."""
    doc = rows_manifest()
    for split in doc["content"]["splits"]:
        split["held_out"] = held_out
        assert split["jlens"] is None and split["name"] != "fit"
    dv.DatasetVersionManifest.model_validate(_fill_added(doc))
    assert not list(VALIDATOR.iter_errors(doc))


@pytest.mark.parametrize(
    "code", ["jlens_lens_ungated", "jlens_overlap_not_checked", "jlens_overlap_found"]
)
def test_the_three_caveat_codes_validate(code: str) -> None:
    """FR-026.5: each new code validates as a caveat in both validators."""
    doc = rows_manifest()
    doc["caveats"].append({"code": code, "severity": "amber", "message": "m", "detail": {}})
    dv.DatasetVersionManifest.model_validate(_fill_added(doc))
    assert not list(VALIDATOR.iter_errors(doc))


def test_an_unknown_caveat_code_is_still_refused() -> None:
    doc = rows_manifest()
    doc["caveats"].append(
        {"code": "jlens_other", "severity": "amber", "message": "m", "detail": {}}
    )
    with pytest.raises(ValidationError):
        dv.DatasetVersionManifest.model_validate(_fill_added(doc))
    found = {(tuple(e.absolute_path), e.validator) for e in _schema_errors(doc)}
    assert (("caveats", 1, "code"), "enum") in found


def test_pre026_manifest_validates() -> None:
    """E20, FR-026.4: a manifest a real publish stored before 026 (captured at the handoff
    commit, FTASKS 0.6) still validates against the regenerated file, with no ``jlens`` key."""
    stored = json.loads((FIXTURES / "pre026_manifest.json").read_bytes())
    assert all("jlens" not in s for s in stored["content"]["splits"])
    assert not list(VALIDATOR.iter_errors(stored))


def test_the_mark_is_never_an_extension() -> None:
    """D30 / 021-D2: the mark is a field of ``Split``, never an ``extensions`` value; the valid
    fixture states it as an explicit null."""
    doc = rows_manifest()
    assert all("jlens" in s and "jlens" not in s["extensions"] for s in doc["content"]["splits"])
    assert copy.deepcopy(doc) == rows_manifest()

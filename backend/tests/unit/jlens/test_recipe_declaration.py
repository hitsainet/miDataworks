"""``RecipeBody.jlens`` (feature 026, FR-026.9; FTDD §4.4; FTASKS 6.2).

A recipe without a declaration hashes as before 026 (the literal below was computed before 021's
change and is still the stored hash); a declaration changes the hash. Control M-30: emit
``jlens: null`` always → the hash test red.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from src.schemas.jlens import MAX_OVERLAP_VERSIONS
from src.schemas.recipes import RECIPE_LEVEL_KEYS, RecipeBody
from src.services.identity import recipe_hash

PRE_026 = {
    "format": "dw.recipe/v1",
    "steps": [{"operator": "split", "version": "1.2.0", "params": {"held_out": ["test"]}}],
}
#: the same literal as tests/unit/test_sensitivity.py's PRE_021_HASH: the stored hash of PRE_026
PRE_026_HASH = "4709165a26fbd159881fac0bbfd1f68073dcb287ec08783bcb4501259bde4160"

FIT = {
    "set_kind": "fit_corpus",
    "model_id": "meta-llama/Llama-3.1-8B",
    "params": {"n": 100, "min_chars": 200, "max_chars": 2000, "seed": 7},
}


def saved(body: dict) -> dict:
    return RecipeBody.model_validate(body).model_dump(mode="json")


def test_a_body_without_a_declaration_keeps_its_hash() -> None:
    assert saved(PRE_026) == PRE_026
    assert "jlens" not in saved(PRE_026)
    assert recipe_hash(saved(PRE_026)) == PRE_026_HASH


def test_a_declared_body_hashes_differently_and_round_trips() -> None:
    body = saved({**PRE_026, "jlens": FIT})
    assert body["jlens"]["set_kind"] == "fit_corpus"
    assert body["jlens"]["params"]["band_basis"] is None
    assert recipe_hash(body) != PRE_026_HASH
    assert saved(body) == body


def test_jlens_is_a_recipe_level_key() -> None:
    assert "jlens" in RECIPE_LEVEL_KEYS


@pytest.mark.parametrize(
    "bad",
    [
        {**FIT, "set_kind": "nope"},
        {**FIT, "extra": 1},
        {**FIT, "params": {**FIT["params"], "unknown": 1}},
        {**FIT, "params": {k: v for k, v in FIT["params"].items() if k != "n"}},
        {**FIT, "overlap_with": [f"v{i}" for i in range(MAX_OVERLAP_VERSIONS + 1)]},
        {"set_kind": "minimal_pairs", "model_id": "m", "params": {"uses": []}},
    ],
)
def test_a_malformed_declaration_is_refused(bad: dict) -> None:
    with pytest.raises(ValidationError):
        RecipeBody.model_validate({**PRE_026, "jlens": bad})


def test_fifteen_overlap_versions_are_accepted() -> None:
    ok = {**FIT, "overlap_with": [f"v{i}" for i in range(MAX_OVERLAP_VERSIONS)]}
    assert len(saved({**PRE_026, "jlens": ok})["jlens"]["overlap_with"]) == 15

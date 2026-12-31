"""Gap G-F (2026-12-19): a minimal-pairs recipe's split step with no mode keeps pairs together.

The build reads its body through ``build_orchestrator._recipe_body``; the test drives that function
(not only the helper), so removing the wiring line fails it.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

from src.services import build_orchestrator as bo


def _body(jlens_kind: str | None, split_params: dict[str, Any]) -> dict[str, Any]:
    body: dict[str, Any] = {
        "format": "dw.recipe/v1",
        "steps": [
            {"operator": "dedupe", "version": "1.0.0", "params": {}},
            {"operator": "split", "version": "1.1.0", "params": split_params},
        ],
    }
    if jlens_kind:
        body["jlens"] = {"set_kind": jlens_kind, "model_id": "m", "params": {}}
    return body


def _read(body: dict[str, Any]) -> dict[str, Any]:
    row = SimpleNamespace(canonical=json.dumps(body))
    ctx = SimpleNamespace(
        session=SimpleNamespace(get=lambda _model, _key: row), request={"recipe_hash": "h"}
    )
    return bo._recipe_body(ctx)  # type: ignore[arg-type]


def test_pairs_recipe_without_mode_keeps_source_splits() -> None:
    steps = _read(_body("minimal_pairs", {"split_names": ["train", "test"]}))["steps"]
    assert steps[1]["params"] == {"split_names": ["train", "test"], "mode": "keep_source"}
    assert steps[0]["params"] == {}


def test_explicit_mode_and_group_column_are_kept() -> None:
    explicit = _read(_body("minimal_pairs", {"mode": "reassign"}))["steps"][1]["params"]
    assert explicit == {"mode": "reassign"}
    grouped = _read(_body("minimal_pairs", {"group_column": "pair_id"}))["steps"][1]["params"]
    assert grouped == {"group_column": "pair_id"}


def test_other_recipes_keep_the_operator_default() -> None:
    assert "mode" not in _read(_body("fit_corpus", {}))["steps"][1]["params"]
    assert "mode" not in _read(_body(None, {}))["steps"][1]["params"]

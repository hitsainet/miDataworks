"""Review 2026-12-12 (coordinator relay, 054 FTASKS 5.2a): the shapes miWorkbench 054 serves on
``GET /api/v1/jlens/annotations`` (its ``JLensAnnotationRow``, ``docs/schemas/miworkbench-answers-v1.json``
at 1a599d837). ``existing_labeler`` is ``{label_source, label_model}`` or the string ``"not reported"``;
the pull must store the labeler's identity, not a Python ``repr`` of the dict, or the
``judge_is_labeler`` warning can never match a judge for a pulled set."""

from __future__ import annotations

from typing import Any

import pytest

from src.core.errors import AppError
from src.services.jlens import annotation, independence
from src.services.jlens.annotation import row_from_served


def _served(existing_labeler: Any) -> dict[str, Any]:
    return {
        "feature_index": 7,
        "surface": "decoder",
        "layer": 3,
        "model_id": "org/Model-7B",
        "lens_ref": {"slug": "l", "lens_sha256": "a" * 64, "shipped_lens_sha256": "a" * 64},
        "existing_label": "cats",
        "existing_labeler": existing_labeler,
        "lexical_disagreement": 0.1,
        "top_tokens": ["cat"],
        "workspace_class": "w",
        "lens_kurtosis": 1.0,
        "gate": {
            "applies": True,
            "state": "go",
            "lens_sha256": "a" * 64,
            "identity_check": "match",
        },
    }


def test_a_dict_labeler_stores_its_model() -> None:
    row = row_from_served(
        _served({"label_source": "llm", "label_model": "openai/gpt-4o-mini"}), "sae1"
    )
    assert row["existing_labeler"] == "openai/gpt-4o-mini"
    assert independence.matches("openai/gpt-4o-mini", row["existing_labeler"])


def test_a_dict_labeler_without_a_model_stores_its_source() -> None:
    row = row_from_served(_served({"label_source": "human", "label_model": None}), "sae1")
    assert row["existing_labeler"] == "human"


def test_an_empty_dict_labeler_reads_not_reported() -> None:
    row = row_from_served(_served({}), "sae1")
    assert row["existing_labeler"] == "not reported"


def test_a_string_labeler_is_kept() -> None:
    assert row_from_served(_served("not reported"), "sae1")["existing_labeler"] == "not reported"


# --- the pull's snapshot rule and the override's fields (review mutations M12, M13) ------------


class _Client:
    def __init__(self, totals: list[int], rows: int) -> None:
        self.totals, self.rows = totals, rows

    def openapi(self) -> dict[str, Any]:
        return {}

    def jlens_annotations(self, sae_id: str, offset: int, limit: int) -> dict[str, Any]:
        total = self.totals.pop(0)
        n = max(0, min(limit, total - offset))
        return {"total": total, "annotations": [_served("x") for _ in range(n)]}


def test_a_total_that_moves_between_pages_refuses(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(annotation, "served_fields_check", lambda doc: None)
    with pytest.raises(AppError) as err:
        annotation.pull(_Client([1000, 600], 0), "sae1")
    assert err.value.code == "jlens_pull_short_read"
    assert err.value.details["served_total"] == 600


def test_a_steady_total_pulls_every_row(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(annotation, "served_fields_check", lambda doc: None)
    assert len(annotation.pull(_Client([700, 700], 0), "sae1")[0]) == 700


@pytest.mark.parametrize("field", annotation.OVERRIDE_FIELDS)
def test_an_override_missing_any_field_does_not_pass(field: str) -> None:
    record = dict.fromkeys(annotation.OVERRIDE_FIELDS, "v") | {"lens_sha256": "a" * 64}
    record[field] = ""
    row = {"gate_decision": "no_go", "gate_lens_sha256": "a" * 64, "gate_override": record}
    assert annotation.gate_ok(row) == (False, "jlens_lens_ungated_unacknowledged")

"""023 P3 (group ``or``): the fixed-key answer models whose keys a code constant decides stay equal to
that constant, read from the live objects (no source text). A new registry state, a new schema-subset
keyword group or a new property type then fails here instead of drifting the contract."""

from __future__ import annotations

from src.operators import schema_subset
from src.operators.registry import STATES
from src.schemas.answers_operators import (
    OperatorSchemaSubsetAnswer,
    OperatorSchemaSubsetByType,
    OperatorStateCounts,
)


def test_summary_model_names_every_registry_state() -> None:
    assert set(OperatorStateCounts.model_fields) == set(STATES)


def test_schema_subset_model_names_every_key_the_route_sends() -> None:
    assert set(OperatorSchemaSubsetAnswer.model_fields) == set(schema_subset.SUBSET)
    assert set(OperatorSchemaSubsetByType.model_fields) == set(schema_subset.SUBSET["by_type"])


def test_schema_subset_answer_validates_the_live_constant() -> None:
    # The route returns SUBSET itself; the model must accept it exactly.
    OperatorSchemaSubsetAnswer.model_validate(schema_subset.SUBSET)

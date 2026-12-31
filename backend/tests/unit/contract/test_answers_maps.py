"""A map accepts any key; a fixed-key object refuses an undeclared one (023 FR-023.6; FTASKS 4.10).

Read through the validator's strict form of the COMMITTED contract: a crosstab cell's ``values`` is a
map keyed by the columns asked for, so a column nobody declared is accepted, while a key the cell
itself does not declare is refused.
"""

from __future__ import annotations

from typing import Any

from jsonschema import Draft202012Validator

from tests.support.answer_validator import answer_check

CELL = {"split": "train", "values": {"label": "pos"}, "rows": 3}


def _validator(name: str) -> Any:
    check = answer_check()
    return Draft202012Validator(
        {"$ref": check.contract["$id"] + "#/$defs/" + name}, registry=check.registry
    )


def test_a_new_key_inside_a_declared_map_is_accepted() -> None:
    cell = {**CELL, "values": {"label": "pos", "a_column_added_later": 7}}
    assert list(_validator("CrosstabCell").iter_errors(cell)) == []


def test_an_undeclared_key_on_the_object_is_refused() -> None:
    errors = list(_validator("CrosstabCell").iter_errors({**CELL, "extra": 1}))
    assert [e.validator for e in errors] == ["additionalProperties"]

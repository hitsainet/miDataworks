"""``truncate_chars@1`` (feature 026, FR-026.10; FTID I4; FTASKS 6.1).

Run through the real executor and the production registry (``run_operator``), against the three
fixture shapes (I-Q1). Controls: M-05 (registry line removed → the live registry test red), M-06
(the second ``rstrip`` dropped → the cut-point test red).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.operators.native.curation.truncate import truncate_text
from tests.support.curation_fixtures import registry, run_operator
from tests.support.jlens_fixtures import (
    BODY_ROLES,
    PLAIN,
    TEXT_ROLES,
    WIKITEXT,
    corpus_body,
    corpus_text,
    wikitext_like,
)

SHAPES = [
    pytest.param(corpus_text, "text", TEXT_ROLES, PLAIN, id="corpus_text"),
    pytest.param(corpus_body, "body", BODY_ROLES, PLAIN, id="corpus_body"),
    pytest.param(lambda: wikitext_like(), "text", TEXT_ROLES, WIKITEXT, id="wikitext_like"),
]


def _expected(value: str | None, n: int) -> str | None:
    if value is None:
        return None
    s = value.strip()[:n]
    return s.rstrip()


def test_the_live_registry_has_truncate_chars_at_1() -> None:
    reg = registry()
    assert reg.current_version("truncate_chars") == "1.0.0"
    entry = reg.entry("truncate_chars", "1.0.0")
    assert entry.manifest.kind == "mapper"
    assert entry.manifest.params_schema["required"] == ["column", "max_chars"]


@pytest.mark.parametrize(("make", "column", "roles", "texts"), SHAPES)
def test_every_row_is_stripped_cut_and_measured(
    data_dir: Path, make, column: str, roles: dict, texts: list
) -> None:
    sink: list[dict] = []
    ran = run_operator(
        "truncate_chars", {"column": column, "max_chars": 41}, make(), roles, report_sink=sink
    )
    out = ran.output.column(column).to_pylist()
    assert out == [_expected(t, 41) for t in texts]
    assert ran.output.column("original_chars").to_pylist() == [
        None if t is None else len(t) for t in texts
    ]
    for value in out:
        assert value is None or (value == value.strip() and len(value) <= 41)
    changed = [t for t in texts if t is not None and _expected(t, 41) != t]
    assert len(ran.events_by_reason("truncated")) == len(changed)
    assert sink == [
        {
            "rows": len(texts),
            "rows_cut": len(changed),
            "max_original_chars": max(len(t) for t in texts if t is not None),
        }
    ]
    assert ran.output.schema.field("original_chars").type.equals(__import__("pyarrow").int64())


def test_leading_and_trailing_whitespace_is_stripped(data_dir: Path) -> None:
    ran = run_operator(
        "truncate_chars",
        {"column": "text", "max_chars": 1000},
        corpus_text(["  a b  "]),
        TEXT_ROLES,
    )
    assert ran.output.column("text").to_pylist() == ["a b"]
    assert ran.output.column("original_chars").to_pylist() == [7]


def test_a_cut_inside_whitespace_leaves_no_trailing_whitespace(data_dir: Path) -> None:
    text = "x" * 40 + "   " + "y" * 40
    ran = run_operator(
        "truncate_chars", {"column": "text", "max_chars": 42}, corpus_text([text]), TEXT_ROLES
    )
    assert ran.output.column("text").to_pylist() == ["x" * 40]


def test_strip_false_cuts_only(data_dir: Path) -> None:
    ran = run_operator(
        "truncate_chars",
        {"column": "text", "max_chars": 4, "strip": False},
        corpus_text(["  abcdef"]),
        TEXT_ROLES,
    )
    assert ran.output.column("text").to_pylist() == ["  ab"]


def test_null_stays_null(data_dir: Path) -> None:
    ran = run_operator(
        "truncate_chars",
        {"column": "text", "max_chars": 3},
        corpus_text([None, "abcdef"]),
        TEXT_ROLES,
    )
    assert ran.output.column("text").to_pylist() == [None, "abc"]
    assert ran.output.column("original_chars").to_pylist() == [None, 6]


def test_a_missing_column_is_refused(data_dir: Path) -> None:
    from src.operators.errors import StepFailed

    with pytest.raises(StepFailed) as exc:
        run_operator(
            "truncate_chars", {"column": "nope", "max_chars": 3}, corpus_text(), TEXT_ROLES
        )
    assert exc.value.code == "params_invalid"


def test_lengths_are_code_points() -> None:
    assert truncate_text("ééé  ", 2, True) == "éé"
    assert truncate_text("a　b", 2, True) == "a"

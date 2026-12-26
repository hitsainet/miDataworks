"""026 phase 3: the latent rule and the minimal-pairs finalize check (FTASKS 11.3, 11.4)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from src.core.errors import AppError
from src.schemas.jlens import MinimalPairsDeclaration
from src.services.jlens import finalize, pairs


@pytest.mark.parametrize(
    ("text", "concept", "answer", "code"),
    [
        ("we walked through Paris in spring", "paris", "France", "concept_in_prompt"),
        ("she flew to france for bread", "Paris", "France", "answer_in_prompt"),
        ("a Parisian cafe", "Paris", "France", None),  # word boundary
        ("the city of lights", "Paris", "France", None),
        ("both Paris and France", "Paris", "France", "concept_in_prompt"),  # concept first
        ("anything", None, "", None),
        ("New York at night", "new york", "USA", "concept_in_prompt"),  # a phrase
    ],
)
def test_latent_drop(text: str, concept: Any, answer: Any, code: str | None) -> None:
    assert pairs.latent_drop(text, concept, answer) == code


def test_a_pair_goes_with_the_first_caught_row() -> None:
    rows = [("the city of lights", "Paris", "France"), ("rome by night", "Rome", "Italy")]
    assert pairs.pair_drop(rows) == "concept_in_prompt"
    assert pairs.pair_drop([rows[0]]) is None


def _decl(**params: Any) -> MinimalPairsDeclaration:
    return MinimalPairsDeclaration.model_validate(
        {
            "set_kind": "minimal_pairs",
            "model_id": "m/x",
            "params": {"uses": ["swap", "clamp"], "latent": True, "split_roles": {"dev": "dev"}}
            | params,
        }
    )


def _write(tmp: Path, name: str, rows: list[tuple[str, str]]) -> tuple[str, Path]:
    path = tmp / f"{name}.parquet"
    pq.write_table(
        pa.table(
            {
                "text": [f"t{i}" for i in range(len(rows))],
                "pair_id": [p for p, _ in rows],
                "pair_role": [r for _, r in rows],
                "concept": ["c"] * len(rows),
                "answer": ["x"] * len(rows),
            }
        ),
        path,
    )
    return name, path


def test_whole_pairs_are_marked_per_split(tmp_path: Path) -> None:
    written = [
        _write(tmp_path, "dev", [("p1", "a"), ("p1", "b"), ("p2", "b"), ("p2", "a")]),
        _write(tmp_path, "test", [("p3", "a"), ("p3", "b")]),
    ]
    marks = finalize._minimal_pairs(_decl(), written)
    assert {k: (v["pairs"], v["split_role"]) for k, v in marks.items()} == {
        "dev": (2, "dev"),
        "test": (1, "all"),
    }
    assert marks["dev"]["uses"] == ["swap", "clamp"] and marks["dev"]["latent"] is True


def test_a_pair_straddling_two_splits_is_refused(tmp_path: Path) -> None:
    written = [
        _write(tmp_path, "dev", [("p1", "a"), ("p1", "b"), ("p2", "a"), ("p2", "b")]),
        _write(tmp_path, "test", [("p2", "a"), ("p2", "b")]),
    ]
    with pytest.raises(AppError) as caught:
        finalize._minimal_pairs(_decl(), written)
    assert caught.value.code == "jlens_pair_split_straddles"
    assert caught.value.details == {"count": 1, "pair_ids": ["p2"]}


def test_a_half_pair_is_refused(tmp_path: Path) -> None:
    written = [_write(tmp_path, "dev", [("p1", "a"), ("p1", "b"), ("p2", "a")])]
    with pytest.raises(AppError) as caught:
        finalize._minimal_pairs(_decl(), written)
    assert caught.value.code == "jlens_set_unformable"
    assert caught.value.details["problem"] == "pair_incomplete"


def test_finalize_dispatches_minimal_pairs(tmp_path: Path) -> None:
    """The wiring: ``check`` reaches the minimal-pairs check (a straddle refuses through it)."""
    written = [
        _write(tmp_path, "dev", [("p1", "a"), ("p1", "b")]),
        _write(tmp_path, "test", [("p1", "a"), ("p1", "b")]),
    ]
    body = {"jlens": _decl().model_dump(mode="json")}
    with pytest.raises(AppError) as caught:
        finalize.check(None, body, written, {}, {}, [])  # type: ignore[arg-type]
    assert caught.value.code == "jlens_pair_split_straddles"

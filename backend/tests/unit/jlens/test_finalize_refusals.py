"""The fitting-corpus refusals at finalize, on a written split file (feature 026, FR-026.12;
FTID I6), reviewer's tests (026p2 review, controls R-H2 to R-H6, each survived before).

Every refusal names counts and at most ``MAX_KEYS`` row keys, never row text."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from src.core.errors import AppError
from src.services.jlens import finalize
from src.services.jlens.declaration import parse

SECRET = "zz-row-text-never-shipped"


def _decl() -> Any:
    return parse(
        {
            "jlens": {
                "set_kind": "fit_corpus",
                "model_id": "meta-llama/Llama-3.1-8B",
                "params": {
                    "n": 100,
                    "min_chars": 5,
                    "max_chars": 60,
                    "seed": 3,
                    "band_basis": {
                        "source": "operator_entered",
                        "reason": "measured",
                        "reference": "note",
                        "tokenizer_revision": None,
                        "upstream_max_chars": None,
                    },
                },
            }
        }
    )


def _write(tmp_path: Path, texts: list[Any], column: str = "text") -> Path:
    path = tmp_path / "fit.parquet"
    table = pa.table(
        {column: pa.array(texts, pa.string()), "_dw_row_key": [f"k{i}" for i in range(len(texts))]}
    )
    pq.write_table(table, path)
    return path


def _refuse(path: Path, *, held_out: bool = False, role: str = "content") -> AppError:
    with pytest.raises(AppError) as exc:
        finalize._fit_corpus(
            _decl(), [("fit", path)], {"fit": {"held_out": held_out}}, {"text": role}
        )
    return exc.value


def _ok(i: int) -> str:
    return f"fitting row number {i:04d}"


def test_a_held_out_fit_split_is_unformable(tmp_path: Path) -> None:
    """R-H5."""
    err = _refuse(_write(tmp_path, [_ok(i) for i in range(100)]), held_out=True)
    assert err.code == "jlens_set_unformable" and err.details["problem"] == "fit_held_out"


@pytest.mark.parametrize(("column", "role"), [("body", "content"), ("text", "label")])
def test_no_text_content_column_is_unformable(tmp_path: Path, column: str, role: str) -> None:
    """R-H6: a missing ``text`` column (or one that is not content) is a named refusal."""
    err = _refuse(_write(tmp_path, [_ok(i) for i in range(100)], column), role=role)
    assert err.code == "jlens_set_unformable" and err.details["problem"] == "text_column"


def test_a_null_row_is_unformable_by_key(tmp_path: Path) -> None:
    """R-H4."""
    texts: list[Any] = [_ok(i) for i in range(100)]
    texts[7] = None
    err = _refuse(_write(tmp_path, texts))
    assert err.details == {"problem": "null_text", "count": 1, "row_keys": ["k7"]}


def test_an_out_of_band_row_is_named_by_key_never_by_text(tmp_path: Path) -> None:
    """R-H2: the refusal carries the row's key, not its text."""
    texts = [_ok(i) for i in range(100)]
    texts[3] = SECRET * 4  # 100 characters, above the band's 60
    err = _refuse(_write(tmp_path, texts))
    assert err.details["problem"] == "length_out_of_band"
    assert err.details["count"] == 1 and err.details["row_keys"] == ["k3"]
    assert SECRET not in repr(err.details) and SECRET not in err.message


def test_row_keys_are_capped(tmp_path: Path) -> None:
    """R-H3: 25 bad rows are counted whole and named by at most ``MAX_KEYS`` keys."""
    texts = [_ok(i) + (" " if i < 25 else "") for i in range(100)]
    err = _refuse(_write(tmp_path, texts))
    assert err.details["problem"] == "not_stripped" and err.details["count"] == 25
    assert err.details["row_keys"] == [f"k{i}" for i in range(finalize.MAX_KEYS)]
    assert finalize.MAX_KEYS == 20

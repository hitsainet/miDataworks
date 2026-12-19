"""A fitting corpus holds exactly ``n`` rows (docs/jlens-sets.md): at manifest time and in the fixture.

``marks.shipped_jlens`` refuses a fit_corpus split whose shipped file holds a row count other than its
mark's ``n`` (``jlens_set_unformable``, ``shipped_row_count``), before it reads anything else; the
finalize-time check is held by tests/integration/jlens/test_finalize_fit_corpus.py (M-08). The
contract fixture must obey the same rule, so a reader of it never learns rows != n is a valid shape.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from src.core.errors import AppError
from src.services.jlens import marks

FIXTURE = (
    Path(__file__).resolve().parents[1]
    / "contract"
    / "fixtures"
    / "jlens_manifests"
    / "fit_corpus.json"
)


def _split(tmp_path: Path, rows: int, n: int) -> tuple[dict[str, Any], Path]:
    path = tmp_path / "fit.parquet"
    pq.write_table(pa.table({"text": ["x" * 400] * rows}), path)
    return {"name": "fit", "jlens": {"set_kind": "fit_corpus", "n": n, "overlap_with": []}}, path


@pytest.mark.parametrize("rows", [119, 121])
def test_a_shipped_fit_corpus_with_other_than_n_rows_is_refused(tmp_path: Path, rows: int) -> None:
    entry, path = _split(tmp_path, rows, 120)
    with pytest.raises(AppError) as err:
        marks.shipped_jlens(None, None, entry, path)  # type: ignore[arg-type]
    assert err.value.code == "jlens_set_unformable"
    assert err.value.details == {
        "problem": "shipped_row_count",
        "split": "fit",
        "rows": rows,
        "n": 120,
    }


def test_the_fit_corpus_fixture_holds_exactly_n_rows() -> None:
    doc = json.loads(FIXTURE.read_bytes())
    splits = [
        s
        for s in doc["content"]["splits"]
        if (s.get("jlens") or {}).get("set_kind") == "fit_corpus"
    ]
    assert splits
    for s in splits:
        assert s["rows"] == s["jlens"]["n"] == sum(s["jlens"]["origin_counts"].values())

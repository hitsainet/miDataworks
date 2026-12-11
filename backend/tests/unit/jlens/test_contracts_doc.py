"""``docs/jlens-sets.md``'s column table lists exactly ``contracts.COLUMNS`` (FTID §11; FTASKS 9.7)."""

from __future__ import annotations

import re
from pathlib import Path

from src.services.jlens.contracts import COLUMNS

DOC = Path(__file__).resolve().parents[4] / "docs" / "jlens-sets.md"


def table() -> dict[str, set[str]]:
    rows: dict[str, set[str]] = {}
    text = DOC.read_text(encoding="utf-8")
    section = text.split("## Columns per kind", 1)[1].split("\n## ", 1)[0]
    for line in section.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 2 or not cells[0].startswith("`"):
            continue
        rows[cells[0].strip("`")] = set(re.findall(r"`([a-z0-9_]+)`", cells[1]))
    return rows


def test_the_doc_lists_every_kind_with_its_columns() -> None:
    rows = table()
    assert set(rows) == set(COLUMNS), "a kind is missing from, or extra in, the doc's table"
    for kind, spec in COLUMNS.items():
        assert rows[kind] == set(spec.columns), kind
